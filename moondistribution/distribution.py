"""Scoring and automatic moon allocation.

The pure functions (normalize_scores, rank_corporations, allocate_moons) don't
touch the database and are unit tested. run_distribution() wires them together
with the data providers and stores the result.
"""


from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext

from allianceauth.services.hooks import get_extension_logger
from allianceauth.notifications import notify

from . import probation, providers, sigs
from .models import MoonHandover
from .models import (
    ActivityType, Allocation, Application, ApplicationWish, CorporationScore, DistributionSettings, FleetTypeFactor,
    LeftoverClaim, Moon, Round, same_kind_rounds,
)

logger = get_extension_logger(__name__)

CRITERIA = ("pvp", "members", "fleet", "activity", "intel", "platforms")
# criteria that are never divided by the members in per-member mode
_NOT_PER_MEMBER = ("members", "activity")
# criteria that need Auth data: not rated for corps without Auth access
_NO_AUTH_CRITERIA = _NOT_PER_MEMBER + ("platforms",)


def normalize_scores(raw: dict, weights: dict, per_member: bool = False, skip: dict | None = None) -> dict:
    """Turn raw activity values into sub-scores (0–100) and a weighted total.

    raw:     {corp_id: {"pvp": x, "members": active, "fleet": x, "activity": rate in %, "intel": points,
              "platforms": linked Discord/Mumble users}}
    weights: {"pvp": w, ...} – a weight of 0 removes the criterion.
    skip:    {corp_id: {"members", "activity"}} – criteria that are not rated for this corp
             (no Auth data); its total is the weighted average of its remaining criteria.
    Every criterion is scaled against the best applicant (best = 100).
    """
    skip = skip or {}
    values = {}
    for cid, data in raw.items():
        members = data.get("members") or 0
        row = {}
        for crit in CRITERIA:
            value = float(data.get(crit) or 0)
            if per_member and crit not in _NOT_PER_MEMBER:
                value = value / members if members > 0 else 0.0
            row[crit] = value
        values[cid] = row

    maxima = {
        crit: max((v[crit] for cid, v in values.items() if crit not in skip.get(cid, ())), default=0.0)
        for crit in CRITERIA
    }

    result = {}
    for cid, row in values.items():
        skipped = skip.get(cid, set())
        subs = {
            crit: (row[crit] / maxima[crit] * 100.0) if maxima[crit] > 0 and crit not in skipped else 0.0
            for crit in CRITERIA
        }
        rated = [crit for crit in CRITERIA if crit not in skipped]
        weight_sum = sum(weights.get(crit) or 0 for crit in rated)
        total = (
            sum(subs[crit] * (weights.get(crit) or 0) for crit in rated) / weight_sum
            if weight_sum > 0 else 0.0
        )
        result[cid] = {**{f"score_{c}": round(subs[c], 2) for c in CRITERIA}, "total": round(total, 2)}
    return result


def rank_corporations(scores: dict, submitted_order: list) -> list:
    """Corp IDs sorted by total score (desc); ties go to the earlier application."""
    position = {cid: i for i, cid in enumerate(submitted_order)}
    return sorted(scores, key=lambda cid: (-scores[cid]["total"], position.get(cid, len(position))))


def compensation_bonus(corp_ids: list, previous: dict | None, bonus_no_moon: int, bonus_no_r32: int) -> dict:
    """Automatic bonus for corps that did badly in the previous round.

    previous: {corp_id: [rarity of each moon received]} for every corp that APPLIED last round,
              or None if there is no previous round.
    - applied, got no moon at all      → bonus_no_moon
    - applied, got moons but no R32    → bonus_no_r32
    - got an R32 / did not apply       → 0
    """
    result = {cid: 0 for cid in corp_ids}
    if not previous:
        return result
    for cid in corp_ids:
        if cid not in previous:
            continue
        received = previous[cid]
        if not received:
            result[cid] = bonus_no_moon
        elif "R32" not in received:
            result[cid] = bonus_no_r32
    return result


# Rarity preference for the allocation: lower = better. Unknown rarity is served last.
RARITY_PREFERENCE = {"R32": 0, "R16": 1, "R8": 2, "R4": 3}


def _rarity_pref(rarity: str) -> int:
    """Sort key of a rarity in the allocation (R32 first)."""
    return RARITY_PREFERENCE.get(rarity, len(RARITY_PREFERENCE))


def allocate_moons(ranking: list, wishes: dict, max_per_corp: int,
                   moon_rarity: dict | None = None, rarity_limits: dict | None = None,
                   moon_quality: dict | None = None) -> list:
    """Draft-style allocation.

    In every pass each corp (in ranking order) receives its best wish that is still free
    (rarity first, then priority), until all corps hit max_per_corp or no wish can be served.
    rarity_limits ({"R32": 1, ...}) cap how many moons of a rarity one corp can get;
    a wish over the limit is skipped and the corp takes its next free wish instead.
    Rarity comes first: a corp takes its best still-free moon by rarity (R32, then R16, R8, R4),
    whatever its wish priority. Within one rarity the better moon (share of the valuable ore,
    moon_quality = rarity_sort) comes first; the wish priority only decides if the quality is equal.

    wishes: {corp_id: [(priority, moon_id), ...]}
    returns [{"pick": n, "corp": id, "moon": id, "priority": p}, ...]
    """
    moon_rarity = moon_rarity or {}
    rarity_limits = rarity_limits or {}
    moon_quality = moon_quality or {}
    taken, picks = set(), []
    counts = {cid: 0 for cid in ranking}
    rarity_counts = {cid: {} for cid in ranking}
    while True:
        progress = False
        for cid in ranking:
            if counts[cid] >= max_per_corp:
                continue
            ordered = sorted(
                wishes.get(cid, []),
                key=lambda w: (_rarity_pref(moon_rarity.get(w[1], "")), -moon_quality.get(w[1], 0), w[0], w[1]),
            )
            for priority, moon_id in ordered:
                if moon_id in taken:
                    continue
                rarity = moon_rarity.get(moon_id, "")
                limit = rarity_limits.get(rarity)
                if limit is not None and rarity_counts[cid].get(rarity, 0) >= limit:
                    continue
                taken.add(moon_id)
                counts[cid] += 1
                rarity_counts[cid][rarity] = rarity_counts[cid].get(rarity, 0) + 1
                picks.append({"pick": len(picks) + 1, "corp": cid, "moon": moon_id, "priority": priority})
                progress = True
                break
        if not progress:
            return picks


def prune_finished_rounds(keep: Round) -> int:
    """Delete the older finished rounds of the same kind (live or TEST) as `keep`. Returns the count deleted.

    `keep` is the round that was just distributed. The newest earlier round of the same kind is kept as well:
    it is the base of the compensation bonus, so re-running `keep` still finds it.
    """
    earlier = same_kind_rounds(
        Round.objects.filter(status=Round.Status.DONE).exclude(pk=keep.pk), keep,
    ).order_by("-created_at", "-pk")
    newest_earlier = earlier.first()
    old = earlier.exclude(pk=newest_earlier.pk) if newest_earlier else earlier
    count = old.count()
    old.delete()
    if count:
        logger.info("Deleted %s older distributed round(s) after round %s finished", count, keep.pk)
    return count


def previous_round_results(round_obj: Round) -> dict | None:
    """Result of the last distributed round before this one: {corp_id: [rarities received]} per applicant."""
    previous = same_kind_rounds(
        Round.objects.filter(status=Round.Status.DONE, created_at__lt=round_obj.created_at).exclude(pk=round_obj.pk),
        round_obj,
    ).order_by("-created_at").first()
    if previous is None:
        return None
    # corps the probation kept out of the previous round did not apply for real: no bonus for them later
    snapshot = previous.settings_snapshot or {}
    excluded_ids = set(snapshot.get("probation_excluded_ids", [])) | set(snapshot.get("not_in_alliance_ids", []))
    result = {
        cid: [] for cid in previous.applications.values_list("corporation__corporation_id", flat=True)
        if cid not in excluded_ids
    }
    for cid, rarity in previous.allocations.values_list("corporation__corporation_id", "moon__rarity"):
        result.setdefault(cid, []).append(rarity)
    return result


def _progress(round_obj: Round, percent: float, label: str) -> None:
    """Store the stage of the running distribution (round page progress bar).

    Also sets the values on the in-memory object, so a later round_obj.save() does not write old values back.
    """
    round_obj.progress_percent = min(100, int(percent))
    round_obj.progress_label = label[:120]
    Round.objects.filter(pk=round_obj.pk).update(
        progress_percent=round_obj.progress_percent, progress_label=round_obj.progress_label,
    )



def _collect_per_start(corp_ids, starts, collect):
    """Call collect(corp_ids, start) once per distinct start day and merge the results."""
    groups = {}
    for cid in corp_ids:
        groups.setdefault(starts[cid], []).append(cid)
    merged = {}
    for day, ids in groups.items():
        merged.update(collect(ids, day))
    return merged


def _collect_pvp_per_start(round_obj, corp_ids, starts, end):
    """zKillboard kills per corp, each from its own first full month. Returns (kills, corps with errors)."""
    groups, kills, errors, done = {}, {}, set(), 0
    for cid in corp_ids:
        groups.setdefault(starts[cid], []).append(cid)
    for day, ids in groups.items():
        base = done
        result, errs = providers.collect_pvp(
            ids, day, end,
            progress=lambda i, n, base=base: _progress(
                round_obj, 15 + 65 * (base + i) / len(corp_ids), f"zKillboard: {base + i} of {len(corp_ids)} corps"),
        )
        kills.update(result)
        errors |= errs
        done += len(ids)
    return kills, errors


def pap_for_round(round_obj) -> dict:
    """PAP of a round as {corporation_id: pap}. Empty if none were imported."""
    return {p.corporation.corporation_id: p.pap for p in round_obj.pap_entries.select_related("corporation")}

def run_distribution(round_obj: Round) -> None:
    """Collect activity for all applicants, score them, allocate the moons and store everything.

    Raises on unexpected errors – the caller stores the message in round.last_error.
    """
    settings = DistributionSettings.get_solo()
    all_applications = list(
        round_obj.applications.select_related("corporation", "submitted_by").prefetch_related("wishes")
    )
    # 0) join dates of the applicants from ESI (needed for the probation and for counting only from the join on)
    join_stats = probation.update_join_dates([a.corporation for a in all_applications])
    # corps that ESI says are no longer in the alliance take no part at all (their months would count wrongly)
    left = set(join_stats.get("left", [])) | probation.not_in_alliance([a.corporation for a in all_applications])
    blocked = probation.blocked_corporation_ids([a.corporation for a in all_applications]) - left
    applications = [
        a for a in all_applications if a.corporation.corporation_id not in blocked | left
    ]
    excluded = [a for a in all_applications if a.corporation.corporation_id in blocked]
    not_in_alliance = [a for a in all_applications if a.corporation.corporation_id in left]
    corp_ids = [a.corporation.corporation_id for a in applications]
    start, end = round_obj.evaluation_start, round_obj.evaluation_end
    _progress(round_obj, 1, "Starting")

    # 1) collect raw activity (zKill first – slowest, done outside the transaction)
    members = providers.collect_members(corp_ids, settings.active_days)
    _progress(round_obj, 6, "Members counted")
    # Only data from a corp's join date on counts: fleets from that day, zKillboard from the first full month.
    # Corps without a known join date keep the whole window (logged).
    joined = probation.join_dates(corp_ids)
    daily_start = {cid: probation.counting_start(joined[cid], start) for cid in corp_ids}
    monthly_start = {cid: probation.counting_start(joined[cid], start, monthly=True) for cid in corp_ids}
    unknown_join = sorted(cid for cid in corp_ids if joined[cid] is None)
    if unknown_join:
        logger.warning("Round %s: join date unknown for %s corp(s) – their whole window counts", round_obj.pk,
                       len(unknown_join))
    fleets = _collect_per_start(corp_ids, daily_start, lambda ids, day: providers.collect_fleets(ids, day, end))
    _progress(round_obj, 12, "FAT counted")
    intel = providers.collect_intel(corp_ids, round_obj) if settings.weight_intel else {}
    platforms = providers.collect_platforms(corp_ids) if settings.weight_platforms else {}
    pvp, pvp_errors = _collect_pvp_per_start(round_obj, corp_ids, monthly_start, end) if settings.weight_pvp else (
        {}, set())
    if pvp_errors:
        # a missing PvP count would decide the moon on a wrong basis: the round waits for an officer's re-run instead
        raise RuntimeError(
            f"zKillboard not reachable for {len(pvp_errors)} corp(s) – distribution stopped. "
            "Use 'Re-run distribution' when zKillboard is back."
        )

    raw = {
        cid: {
            "pvp": pvp.get(cid, 0),
            "members": members[cid]["active"],
            "fleet": fleets.get(cid, 0),
            "activity": members[cid]["rate"],
            "intel": intel.get(cid, 0),
            "platforms": platforms.get(cid, 0),
        }
        for cid in corp_ids
    }

    # 1b) imported statistics (CSV) replace the live values of the corps they contain
    # only test rounds (name starts with 'TEST') may use imported statistics; live rounds ignore them
    imported = {}
    if round_obj.name.upper().startswith("TEST"):
        imported = {
            s.corporation.corporation_id: s for s in round_obj.imported_stats.select_related("corporation")
        }
    elif round_obj.imported_stats.exists():
        logger.warning("Round %s has imported statistics but is not a test round – ignored", round_obj.pk)

    for cid, s_ in imported.items():
        if cid in raw:
            raw[cid] = {
                "pvp": s_.pvp,
                "members": s_.members,
                "fleet": s_.fleet,
                "activity": s_.activity,
                "intel": raw[cid]["intel"],
                "platforms": raw[cid]["platforms"],
            }

    # 1c) PAP (imported, see import_pap_csv) are added to the fleet value of the corps – test and live rounds alike
    pap_map = pap_for_round(round_obj)
    for cid in raw:
        raw[cid]["pap"] = pap_map.get(cid, 0)
        raw[cid]["fleet"] = raw[cid]["fleet"] + raw[cid]["pap"]

    _progress(round_obj, 82, "Scoring")
    # 2) score + bonuses
    # Corps without Auth access (no registered player, application entered by an officer, e.g. via the
    # Excel template) have no Auth data – members and activity rate are not rated for them instead of 0
    no_auth = {
        a.corporation.corporation_id for a in applications
        if a.entered_by_officer and not members[a.corporation.corporation_id]["total"]
        and a.corporation.corporation_id not in imported
    }
    scores = normalize_scores(
        raw, settings.weights, settings.per_member, skip={cid: _NO_AUTH_CRITERIA for cid in no_auth},
    )
    auto_bonus = compensation_bonus(
        corp_ids, previous_round_results(round_obj), settings.bonus_no_moon, settings.bonus_no_r32,
    )
    manual = {b.corporation.corporation_id: b for b in round_obj.bonuses.select_related("corporation")}
    for cid in corp_ids:
        base = scores[cid]["total"]
        manual_points = manual[cid].points if cid in manual else 0
        scores[cid]["base"] = base
        scores[cid]["auto"] = auto_bonus[cid]
        scores[cid]["manual"] = manual_points
        scores[cid]["note"] = manual[cid].reason if cid in manual else ""
        scores[cid]["total"] = round(max(0.0, base + auto_bonus[cid] + manual_points), 2)

    _progress(round_obj, 88, "Allocating moons")
    # 3) rank + allocate
    ranking = rank_corporations(scores, corp_ids)  # applications are ordered by submitted_at
    # moons without a known rarity are not distributed: their value is unknown (a moon added from Corptools
    # before the sheet had it could otherwise go out next to its R64 twin)
    pool_qs = round_obj.moons.exclude(rarity=Moon.Rarity.UNKNOWN)
    if settings.exclude_r64:
        pool_qs = pool_qs.exclude(rarity=Moon.Rarity.R64)
    # moons reserved for a SIG (approved claim) are not distributed
    reserved = sigs.reserved_moon_ids(round_obj)
    pool_qs = pool_qs.exclude(pk__in=reserved)
    # leftover moons approved after an earlier run stay with their corp (added again below)
    kept_leftovers = list(
        LeftoverClaim.objects.filter(round=round_obj, status=LeftoverClaim.Status.APPROVED)
        .select_related("corporation").order_by("created_at", "pk")
    )
    pool_qs = pool_qs.exclude(pk__in=[claim.moon_id for claim in kept_leftovers])
    pool_moons = list(pool_qs)
    moon_rarity = {m.pk: m.rarity for m in pool_moons}
    moon_quality = {m.pk: m.rarity_sort for m in pool_moons}
    wishes = {
        a.corporation.corporation_id: [(w.priority, w.moon_id) for w in a.wishes.all() if w.moon_id in moon_rarity]
        for a in applications
    }
    picks = allocate_moons(
        ranking, wishes, settings.max_moons_per_corp, moon_rarity, settings.rarity_limits, moon_quality,
    )

    _progress(round_obj, 94, "Saving result")
    # 4) store result atomically
    corp_by_id = {a.corporation.corporation_id: a.corporation for a in applications}
    with transaction.atomic():
        round_obj.scores.all().delete()
        round_obj.allocations.all().delete()
        MoonHandover.objects.filter(round=round_obj).delete()  # confirmations of the old allocations are void
        CorporationScore.objects.bulk_create([
            CorporationScore(
                round=round_obj,
                corporation=corp_by_id[cid],
                pvp_kills=raw[cid]["pvp"],
                members_total=members[cid]["total"],
                members_active=members[cid]["active"],
                members_ingame=members[cid]["ingame"],
                chars_active=members[cid]["chars_active"],
                activity_rate=members[cid]["rate"],
                fleet_participations=raw[cid]["fleet"],
                pap_participations=raw[cid]["pap"],
                intel_points=raw[cid]["intel"],
                platforms_linked=raw[cid]["platforms"],
                score_pvp=scores[cid]["score_pvp"],
                score_members=scores[cid]["score_members"],
                score_fleet=scores[cid]["score_fleet"],
                score_activity=scores[cid]["score_activity"],
                score_intel=scores[cid]["score_intel"],
                score_platforms=scores[cid]["score_platforms"],
                base_score=scores[cid]["base"],
                bonus_auto=scores[cid]["auto"],
                bonus_manual=scores[cid]["manual"],
                bonus_note=scores[cid]["note"][:500],
                total_score=scores[cid]["total"],
                rank=rank,
                pvp_error=cid in pvp_errors,
                no_auth_data=cid in no_auth,
            )
            for rank, cid in enumerate(ranking, start=1)
        ])
        allocations = [
            Allocation(
                round=round_obj,
                moon_id=p["moon"],
                corporation=corp_by_id[p["corp"]],
                wish_priority=p["priority"],
                pick_number=p["pick"],
            )
            for p in picks
        ]
        # approved leftover moons keep their corp; they come after the picks of this run
        last_pick = max((p["pick"] for p in picks), default=0)
        for offset, claim in enumerate(kept_leftovers, start=1):
            allocations.append(Allocation(
                round=round_obj, moon_id=claim.moon_id, corporation=claim.corporation,
                wish_priority=0, pick_number=last_pick + offset,
            ))
        Allocation.objects.bulk_create(allocations)
        round_obj.status = Round.Status.DONE
        round_obj.progress_percent = 100
        round_obj.progress_label = "Distributed"
        round_obj.distributed_at = timezone.now()
        round_obj.last_error = (
            f"zKillboard not reachable for {len(pvp_errors)} corp(s) – PvP counted as 0." if pvp_errors else ""
        )
        round_obj.settings_snapshot = {
            "weights": settings.weights,
            "default_fleet_factor": settings.default_fleet_factor,
            "fleet_factors": {f.name: f.factor for f in FleetTypeFactor.objects.all()},
            "activity_points": {t.name: t.points for t in ActivityType.objects.all()},
            "per_member": settings.per_member,
            "max_moons_per_corp": settings.max_moons_per_corp,
            "active_days": settings.active_days,
            "exclude_r64": settings.exclude_r64,
            "rarity_limits": settings.rarity_limits,
            "bonus_no_moon": settings.bonus_no_moon,
            "bonus_no_r32": settings.bonus_no_r32,
            "probation_months": settings.probation_months,
            "probation_excluded": sorted(a.corporation.corporation_name for a in excluded),
            "probation_excluded_ids": sorted(a.corporation.corporation_id for a in excluded),
            "not_in_alliance": sorted(a.corporation.corporation_name for a in not_in_alliance),
            "not_in_alliance_ids": sorted(a.corporation.corporation_id for a in not_in_alliance),
            "sig_reserved": len(reserved),
            "sig_reserved_ids": sorted(reserved),
        }
        round_obj.save()
        # Keep the last finished round until the next distribution is finished (it is the base of the
        # bonus for corps with poor results); only then the older finished rounds are deleted.
        prune_finished_rounds(keep=round_obj)

    _notify_applicants(round_obj, applications, picks)
    _notify_excluded(round_obj, excluded, settings.probation_months)
    _notify_not_in_alliance(round_obj, not_in_alliance)
    logger.info("Round %s distributed: %s applicants, %s moons assigned", round_obj.pk, len(applications), len(picks))


def _notify_applicants(round_obj: Round, applications: list, picks: list) -> None:
    """Send an AA notification with the result to everyone who submitted an application."""
    won = {}
    for p in picks:
        won.setdefault(p["corp"], []).append(p["moon"])
    moon_names = dict(round_obj.moons.values_list("id", "name"))
    for app in applications:
        if not app.submitted_by:
            continue
        got = won.get(app.corporation.corporation_id, [])
        if got:
            msg = f"{app.corporation.corporation_name} received: " + ", ".join(moon_names.get(m, "?") for m in got)
            level = "success"
        else:
            msg = f"{app.corporation.corporation_name} did not receive a moon this round."
            level = "info"
        try:
            notify(app.submitted_by, f"Moon Distribution: {round_obj.name}", msg, level)
        except Exception:  # notifications must never break the distribution
            logger.exception("Could not notify user %s", app.submitted_by_id)


def _notify_excluded(round_obj: Round, excluded: list, months: int) -> None:
    """Tell applicants whose corp was not considered because it is still in its probation."""
    for app in excluded:
        if not app.submitted_by:
            continue
        msg = (
            f"{app.corporation.corporation_name} was not considered: corps can take part after "
            f"{months} months in the alliance."
        )
        try:
            notify(app.submitted_by, f"Moon Distribution: {round_obj.name}", msg, "warning")
        except Exception:  # notifications must never break the distribution
            logger.exception("Could not notify user %s", app.submitted_by_id)


def _notify_not_in_alliance(round_obj: Round, left: list) -> None:
    """Tell applicants whose corp is no longer in the alliance and therefore was not considered."""
    for app in left:
        if not app.submitted_by:
            continue
        msg = f"{app.corporation.corporation_name} was not considered: the corp is no longer in the alliance."
        try:
            notify(app.submitted_by, f"Moon Distribution: {round_obj.name}", msg, "warning")
        except Exception:  # notifications must never break the distribution
            logger.exception("Could not notify user %s", app.submitted_by_id)


def application_summary(round_obj: Round) -> list:
    """Applications of a round with their wishes – used by the officer view."""
    return list(
        Application.objects.filter(round=round_obj)
        .select_related("corporation", "submitted_by__profile__main_character")
        .prefetch_related("wishes__moon")
    )


def unassigned_wishes(round_obj) -> list:
    """Wishes that were not granted, each with the reason – nothing is dropped without being shown."""
    settings = DistributionSettings.get_solo()
    snapshot = round_obj.settings_snapshot or {}
    pool = {m.pk: m for m in round_obj.moons.all()}
    # the reasons describe the distribution as it ran: the settings and reservations stored with it
    exclude_r64 = snapshot.get("exclude_r64", settings.exclude_r64)
    reserved = set(snapshot["sig_reserved_ids"]) if "sig_reserved_ids" in snapshot else sigs.reserved_moon_ids(round_obj)
    # moons that exist in the round but are left out by a setting or a SIG reservation
    r64_excluded = {pk for pk, m in pool.items() if exclude_r64 and m.rarity == Moon.Rarity.R64}
    granted = set(round_obj.allocations.values_list("moon_id", flat=True))

    rows = []
    wishes = ApplicationWish.objects.filter(application__round=round_obj).select_related(
        "application__corporation", "moon",
    )
    for wish in wishes:
        if wish.moon_id in granted:
            continue
        # the first matching reason is shown
        if wish.moon_id not in pool:
            reason = gettext("not in this round's moon list")
        elif not pool[wish.moon_id].rarity:
            reason = gettext("rarity of the moon unknown")
        elif wish.moon_id in r64_excluded:
            reason = gettext("R64 excluded by setting")
        elif wish.moon_id in reserved:
            reason = gettext("reserved for a SIG")
        else:
            reason = gettext("not granted – another corp got it or a limit was reached")
        rows.append({
            "corporation": wish.application.corporation,
            "moon": wish.moon,
            "priority": wish.priority,
            "reason": reason,
        })
    return rows
