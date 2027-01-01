"""Data collection: PvP, members, activity rate and fleet activity per corp, plus moon import from Corptools.

Every activity is attributed via the *main character* of the AA user. That way
alt corps count for the corp of the player's main.
"""

import re
import time
from datetime import date, timedelta

import requests

from django.apps import apps
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.utils import timezone

from allianceauth.services.hooks import get_extension_logger
from allianceauth.eveonline.models import EveCharacter, EveCorporationInfo

from . import app_settings
from .models import ActivityEntry, DistributionSettings, FleetTypeFactor, Moon

logger = get_extension_logger(__name__)

# Path from a corptools CharacterAudit to the corp ID of the owner's main
_MAIN_CORP = "character_ownership__user__profile__main_character__corporation_id"


# ---------------------------------------------------------------------------
# Alliance / eligibility helpers
# ---------------------------------------------------------------------------

def alliance_corporations():
    """All corps of the configured alliance (empty queryset if no alliance is set)."""
    alliance_id = DistributionSettings.get_solo().alliance_id
    if alliance_id is None:
        return EveCorporationInfo.objects.none()
    return EveCorporationInfo.objects.filter(alliance__alliance_id=alliance_id).order_by("corporation_name")


def eligible_corporations_for(user: User, include_officer: bool = True):
    """Corps the user may apply for: CEO (or director, if allowed) of an alliance corp.

    Mining Officers may apply for every alliance corp (e.g. on behalf of a CEO);
    include_officer=False returns only the corps the user leads himself.
    """
    corps = alliance_corporations()
    if include_officer and user.has_perm("moondistribution.mining_officer"):
        return corps

    chars = EveCharacter.objects.filter(character_ownership__user=user)
    char_ids = set(chars.values_list("character_id", flat=True))
    allowed_ids = set(corps.filter(ceo_id__in=char_ids).values_list("corporation_id", flat=True))

    if DistributionSettings.get_solo().allow_directors and apps.is_installed("corptools"):
        from corptools.models import CharacterRoles

        # only characters whose Corptools audit is active, so stale role data of left/abandoned chars doesn't count
        director_corp_ids = CharacterRoles.objects.filter(
            character__character__in=chars, character__active=True, director=True,
        ).values_list("character__character__corporation_id", flat=True)
        allowed_ids |= set(director_corp_ids)

    return corps.filter(corporation_id__in=allowed_ids)


# ---------------------------------------------------------------------------
# Activity collectors – each returns {corporation_id: value}
# ---------------------------------------------------------------------------

def collect_members(corp_ids: list, active_days: int) -> dict:
    """Member numbers per corp.

    - ingame:       members of the corp according to EVE (EveCorporationInfo.member_count, characters)
    - total:        AA users whose main character is in the corp
    - active:       of those, users with a character login within active_days (Corptools)
    - chars_active: characters currently in the corp that logged in within active_days (Corptools)
    - rate:         chars_active / ingame in percent (0–100) – how much of the corp is really active
    """
    result = {
        cid: {"ingame": 0, "total": 0, "active": 0, "chars_active": 0, "rate": 0.0}
        for cid in corp_ids
    }

    for cid, count in EveCorporationInfo.objects.filter(corporation_id__in=corp_ids).values_list(
        "corporation_id", "member_count",
    ):
        result[cid]["ingame"] = count or 0

    totals = (
        User.objects.filter(profile__main_character__corporation_id__in=corp_ids)
        .values("profile__main_character__corporation_id")
        .annotate(n=Count("id"))
    )
    for row in totals:
        result[row["profile__main_character__corporation_id"]]["total"] = row["n"]

    has_login_data = False
    if apps.is_installed("corptools"):
        from corptools.models import CharacterAudit

        since = timezone.now() - timedelta(days=active_days)
        recent = CharacterAudit.objects.filter(last_known_login__gte=since)
        # active players, attributed to the corp of their main
        active = (
            recent.filter(**{f"character__{_MAIN_CORP}__in": corp_ids})
            .values(f"character__{_MAIN_CORP}")
            .annotate(n=Count("character__character_ownership__user", distinct=True))
        )
        for row in active:
            result[row[f"character__{_MAIN_CORP}"]]["active"] = row["n"]
            has_login_data = True
        # active characters that are in the corp right now (for the activity rate)
        chars = (
            recent.filter(character__corporation_id__in=corp_ids)
            .values("character__corporation_id")
            .annotate(n=Count("id"))
        )
        for row in chars:
            result[row["character__corporation_id"]]["chars_active"] = row["n"]
            has_login_data = True

    if not has_login_data:
        # Without any login data (missing scope) all registered members count as active, the rate stays 0 for all
        logger.info("No login data from Corptools – using total members as active members")
        for v in result.values():
            v["active"] = v["total"]
        return result

    for v in result.values():
        # member_count can lag behind (AA updates it daily) – never more than 100 %
        base = v["ingame"] or v["chars_active"]
        v["rate"] = round(min(100.0, v["chars_active"] / base * 100.0), 1) if base else 0.0
    return result


def fleet_factor_table() -> tuple:
    """Fleet type factors from the settings: ({lower-case type name: factor}, default factor)."""
    table = {f.name.strip().lower(): f.factor for f in FleetTypeFactor.objects.all()}
    return table, DistributionSettings.get_solo().default_fleet_factor


def _weighted_fat_total(rows, key: str, type_key: str, table: dict, default: float) -> dict:
    """Sum FAT counts per corp, every FAT weighted with the factor of its fleet type.

    rows: queryset values with `key` (corp), `type_key` (fleet type text) and `n` (number of FATs).
    """
    result = {}
    for row in rows:
        factor = table.get((row[type_key] or "").strip().lower(), default)
        result[row[key]] = result.get(row[key], 0.0) + row["n"] * factor
    return result


def collect_fleets(corp_ids: list, start: date, end: date, table: dict | None = None,
                   default_factor: float | None = None) -> dict:
    """Weighted fleet participations per corp – aFAT if installed, otherwise the AA built-in FAT.

    Every FAT counts with the factor of its fleet type (settings, e.g. Mining = 0.5); types without a
    factor – and all fleets of the AA built-in FAT, which has no fleet types – use the default factor.
    Registered players count for the corp of their main; with aFAT, unregistered fleet members
    count for their current corp.
    """
    if table is None or default_factor is None:
        table, default_factor = fleet_factor_table()
    result = {cid: 0.0 for cid in corp_ids}

    if apps.is_installed("afat"):
        from afat.models import Fat

        key, type_key = f"character__{_MAIN_CORP}", "fatlink__fleet_type"
        rows = (
            Fat.objects.filter(
                fatlink__created__date__gte=start, fatlink__created__date__lte=end,
                **{f"character__{_MAIN_CORP}__in": corp_ids},
            )
            .values(key, type_key)
            .annotate(n=Count("id"))
        )
    elif apps.is_installed("allianceauth.fleetactivitytracking"):
        from allianceauth.fleetactivitytracking.models import Fat

        key = "user__profile__main_character__corporation_id"
        rows = (
            Fat.objects.filter(
                fatlink__fatdatetime__date__gte=start, fatlink__fatdatetime__date__lte=end,
                user__profile__main_character__corporation_id__in=corp_ids,
            )
            .values(key)
            .annotate(n=Count("id"))
        )
        # the built-in FAT has no fleet types: every FAT uses the default factor
        for row in rows:
            result[row[key]] = row["n"] * default_factor
        return {cid: round(v, 2) for cid, v in result.items()}
    else:
        logger.warning("Neither aFAT nor the AA fleet activity tracking is installed – fleet score is 0")
        return result

    for cid, value in _weighted_fat_total(rows, key, type_key, table, default_factor).items():
        result[cid] = value

    # Fleet members that are not registered in the Auth (e.g. players behind the Chinese firewall)
    # count for the corp they are in right now – aFAT knows them from the ESI fleet
    ukey = "character__corporation_id"
    unregistered = (
        Fat.objects.filter(
            fatlink__created__date__gte=start, fatlink__created__date__lte=end,
            character__character_ownership__isnull=True,
            character__corporation_id__in=corp_ids,
        )
        .values(ukey, type_key)
        .annotate(n=Count("id"))
    )
    for cid, value in _weighted_fat_total(unregistered, ukey, type_key, table, default_factor).items():
        result[cid] = result.get(cid, 0.0) + value
    return {cid: round(v, 2) for cid, v in result.items()}


def collect_platforms(corp_ids: list) -> dict:
    """Players per corp who linked a Discord or Mumble account in Alliance Auth.

    Only the registration counts, not the last use. Like the members, every AA user is counted
    for the corp of his main character. Services that are not installed are skipped.
    """
    result = {cid: 0 for cid in corp_ids}
    linked = Q()
    if apps.is_installed("allianceauth.services.modules.discord"):
        linked |= Q(discord__isnull=False)
    if apps.is_installed("allianceauth.services.modules.mumble"):
        linked |= Q(mumble__isnull=False)
    if not linked or not corp_ids:
        return result
    rows = (
        User.objects.filter(profile__main_character__corporation_id__in=corp_ids)
        .filter(linked)
        .values("profile__main_character__corporation_id")
        .annotate(n=Count("id", distinct=True))
    )
    for row in rows:
        result[row["profile__main_character__corporation_id"]] = row["n"]
    return result


def collect_intel(corp_ids: list, round_obj) -> dict:
    """Intel / wormhole report points per corp: entries of the round (count x points of the type)."""
    result = {cid: 0.0 for cid in corp_ids}
    entries = ActivityEntry.objects.filter(
        round=round_obj, corporation__corporation_id__in=corp_ids,
    ).select_related("activity_type", "corporation")
    for entry in entries:
        result[entry.corporation.corporation_id] += entry.points
    return {cid: round(v, 2) for cid, v in result.items()}


def fetch_zkill_kills(corporation_id: int, start: date, end: date) -> int:
    """Ships destroyed by a corp in the window, from the zKillboard monthly stats.

    Raises requests.RequestException if zKillboard is not reachable.
    """
    url = f"https://zkillboard.com/api/stats/corporationID/{corporation_id}/"
    response = requests.get(
        url,
        headers={"User-Agent": app_settings.MOONDIST_ZKILL_USER_AGENT, "Accept-Encoding": "gzip"},
        timeout=app_settings.MOONDIST_ZKILL_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json() or {}
    if not isinstance(data, dict) or data.get("error"):
        # zKillboard answers 200 with an error text for unknown or invalid ids: that is a failure, the round waits
        raise ValueError(f"zKillboard answer with error: {str(data)[:120]}")
    # no 'months' and no error: the corp has no kills in the stats, which is a real zero
    months = data.get("months") or {}

    first = start.year * 100 + start.month
    last = end.year * 100 + end.month
    kills = 0
    for month in months.values():
        key = int(month.get("year", 0)) * 100 + int(month.get("month", 0))
        if first <= key <= last:
            kills += int(month.get("shipsDestroyed") or 0)
    return kills


def collect_pvp(corp_ids: list, start: date, end: date, progress=None) -> tuple:
    """Kills per corp from zKillboard. Returns ({corp_id: kills}, {corp_ids with errors})."""
    result, errors = {}, set()
    for i, cid in enumerate(corp_ids):
        if i:
            time.sleep(1)  # be nice to zKillboard
        try:
            result[cid] = fetch_zkill_kills(cid, start, end)
        except (requests.RequestException, ValueError) as exc:
            logger.warning("zKillboard request for corp %s failed: %s", cid, exc)
            result[cid] = 0
            errors.add(cid)
        if progress:
            progress(i + 1, len(corp_ids))
    return result, errors


# ---------------------------------------------------------------------------
# Moon import
# ---------------------------------------------------------------------------

# A moon as the ESI/Corptools name shows it, e.g. "DIBH-Q VI - Moon 3" or "02V-BK 6 - Moon 15".
# Stargates ("Stargate (O4T-Z5)"), planets ("JO-32L VII") and other objects do not match.
MOON_NAME_RE = re.compile(r"^.+ - Moon \d+$")


def is_moon_name(name: str) -> bool:
    """True if the celestial name is a moon (planet name plus ' - Moon N')."""
    return bool(name) and MOON_NAME_RE.match(name.strip()) is not None


def sync_moons_from_corptools() -> dict:
    """Create/update moons from the refineries (Athanor/Tatara) of all alliance corps in Corptools."""
    stats = {"created": 0, "updated": 0, "skipped": 0}
    settings = DistributionSettings.get_solo()
    if settings.alliance_id is None:
        raise ValueError("No alliance configured in the Moon Distribution settings.")
    if not apps.is_installed("corptools"):
        raise ValueError("Corptools is not installed.")

    from corptools.models import Structure

    structures = Structure.objects.filter(
        type_id__in=app_settings.MOONDIST_REFINERY_TYPE_IDS,
        corporation__corporation__alliance__alliance_id=settings.alliance_id,
    ).select_related("closest_celestial", "system_name", "corporation__corporation")

    from .rarity import moon_key  # same key for 'VI' and '6' and for pasted sheet names

    now = timezone.now()
    seen_names: set[str] = set()
    known = {moon_key(m.name): m for m in Moon.objects.all()}
    for structure in structures:
        celestial = structure.closest_celestial
        moon_name = celestial.celestial_name if celestial and celestial.celestial_name else ""
        if not moon_name:
            stats["skipped"] += 1  # celestial not resolved yet by Corptools
            continue
        if not is_moon_name(moon_name):
            stats["not_a_moon"] = stats.get("not_a_moon", 0) + 1  # stargate, planet or other object
            continue
        if moon_name in seen_names:
            stats["duplicate"] = stats.get("duplicate", 0) + 1  # one refinery per moon
            continue
        seen_names.add(moon_name)
        fields = {
            "name": moon_name,
            "system_name": structure.system_name.name if structure.system_name else "",
            "structure_name": structure.name,
            "owner_corporation": structure.corporation.corporation,
            "owner_name": structure.corporation.corporation.corporation_name,
            "last_seen": now,
        }
        # an existing moon (pasted from a sheet, or known by the same key) is updated, not duplicated;
        # its rarity is not touched, so an R64 from the sheet stays excluded
        moon = Moon.objects.filter(structure_id=structure.structure_id).first() or known.get(moon_key(moon_name))
        if moon is None:
            moon = Moon.objects.create(structure_id=structure.structure_id, **fields)
            created = True
        else:
            for field, value in fields.items():
                setattr(moon, field, value)
            moon.structure_id = structure.structure_id
            moon.save()
            created = False
        known[moon_key(moon_name)] = moon
        stats["created" if created else "updated"] += 1

    # Imports from earlier versions may hold non-moon names (stargates, planets): deactivate, do not delete,
    # so allocations and history stay intact.
    stale = Moon.objects.filter(structure_id__isnull=False, is_active=True).exclude(
        structure_id__in=[st.structure_id for st in structures],
    )
    stats["deactivated"] = 0
    for moon in stale:
        if not is_moon_name(moon.name):
            moon.is_active = False
            moon.save(update_fields=["is_active"])
            stats["deactivated"] += 1

    # Fill missing rarities from aa-moonmining (never overwrites a rarity that is already set)
    from .rarity import apply_rarities, fill_missing_regions, rarities_from_moonmining

    mm = rarities_from_moonmining()
    stats["rarity_from_moonmining"] = apply_rarities(mm)["updated"] if mm else 0
    stats["regions"] = fill_missing_regions()
    logger.info("Moon sync finished: %s", stats)
    return stats
