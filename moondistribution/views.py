"""Views of Moon Distribution."""

import io
from datetime import datetime, timedelta

from django.apps import apps
from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from allianceauth.services.hooks import get_extension_logger
from allianceauth.eveonline.models import EveCorporationInfo

from . import __version__
from .decorators import check_access, officer_required
from .distribution import application_summary, unassigned_wishes
from .handover import handover_rows
from .excel_template import MAX_FILES_PER_IMPORT, export_round, import_templates
from .pap_import import PapImportError, import_pap
from .forms import (
    distributable_moons,
    ActivityEntryForm, ActivityTypeForm, FleetTypeFactorForm, MoonForm, RoundBonusForm, RoundForm, RoundPeriodForm,
    SettingsForm, parse_selection,
)
from .models import (
    ActivityEntry, ActivityType, Allocation, Application, ApplicationWish, CorporationProbation, DistributionSettings,
    FleetTypeFactor, LeftoverClaim, MoonHandover, Moon, Round, RoundBonus, Sig, SigClaim,
)
from .leftovers import LeftoverError, approve_leftover, leftover_context, leftover_moons, leftover_round
from .probation import blocked_corporation_ids, probation_status
from .sigs import claimed_moon_ids, notify_officers, notify_user, reserved_moon_ids, sigs_led_by
from .providers import alliance_corporations, collect_members, eligible_corporations_for
from .rarity import parse_paste
from .tasks import distribute_round, import_moon_data, sync_moons, update_join_dates
from .utils import reset_open_rounds_count

logger = get_extension_logger(__name__)


def _ctx(request, **extra) -> dict:
    """Common template context (version, officer flag, length of the application phase)."""
    return {
        "app_version": __version__,
        "is_officer": request.user.has_perm("moondistribution.mining_officer"),
        "application_days": DistributionSettings.get_solo().application_days,
        # "SIGs" tab for officers and SIG leaders
        "show_sig_tab": request.user.has_perm("moondistribution.mining_officer") or sigs_led_by(request.user).exists(),
        **extra,
    }


def _queue(request, task, *args) -> bool:
    """Queue a Celery task; if the broker is unreachable show a message instead of an error page."""
    try:
        task.delay(*args)
        return True
    except Exception:  # broker down (kombu OperationalError etc.)
        logger.exception("Could not queue task %s", task.name)
        messages.warning(request, _(
            "The task queue is not reachable right now – please try again in a few minutes."
        ))
        return False


def ids_from_csv(value: str) -> list:
    """'12,15,99' → [12, 15, 99] – large selections are sent as ONE field to stay below
    Django's DATA_UPLOAD_MAX_NUMBER_FIELDS (1000) even with thousands of moons."""
    return [int(v) for v in (value or "").split(",") if v.strip().isdigit()]


def round_form_data(post):
    """POST data for RoundForm with the moon selection taken from the single 'moon_ids' field."""
    data = post.copy()
    data.setlist("moons", [str(i) for i in ids_from_csv(post.get("moon_ids", ""))])
    return data


def group_by_region(items, moon_of=lambda item: item) -> list:
    """Group moons (or rows containing a moon) by region for the region tabs.

    Returns [{'region': 'Esoteria', 'slug': 'region-esoteria', 'items': [...]}, ...] sorted by region,
    moons without a known region last under 'Other'.
    """
    groups = {}
    for item in items:
        region = moon_of(item).region_name or ""
        groups.setdefault(region, []).append(item)
    ordered = sorted(groups, key=lambda r: (r == "", r))
    return [
        {"region": r or _("Other"), "slug": "region-" + (slugify(r) or "other"), "items": groups[r]}
        for r in ordered
    ]


def _visible_rounds(request):
    """Officers see all rounds, everyone else only published ones (not drafts)."""
    rounds = Round.objects.annotate(n_apps=Count("applications", distinct=True), n_moons=Count("moons", distinct=True))
    if request.user.has_perm("moondistribution.mining_officer"):
        return rounds
    return rounds.exclude(status=Round.Status.DRAFT)


# ---------------------------------------------------------------------------
# Member views
# ---------------------------------------------------------------------------

@check_access()
def index(request):
    """Overview: open rounds, past rounds and the corps the user may apply for."""
    rounds = _visible_rounds(request)
    eligible = list(eligible_corporations_for(request.user, include_officer=False))
    open_rounds = [r for r in rounds if r.status == Round.Status.OPEN]
    my_apps = {
        (a.round_id, a.corporation.corporation_id): a
        for a in Application.objects.filter(
            round__in=open_rounds, corporation__in=eligible,
        ).select_related("corporation")
    }
    open_info = [
        {
            "round": r,
            "corps": [{"corp": c, "application": my_apps.get((r.pk, c.corporation_id))} for c in eligible],
        }
        for r in open_rounds
    ]
    settings = DistributionSettings.get_solo()
    return render(request, "moondistribution/index.html", _ctx(
        request,
        open_info=open_info,
        past_rounds=[r for r in rounds if r.status != Round.Status.OPEN],
        eligible=eligible,
        alliance_corps=alliance_corporations() if request.user.has_perm("moondistribution.mining_officer") else [],
        no_alliance=settings.alliance_id is None,
    ))


@check_access()
def round_progress(request, round_id: int):
    """JSON for the progress bar of a round: status, percent, label and the last error."""
    round_obj = get_object_or_404(_visible_rounds(request), pk=round_id)
    percent, label = round_obj.progress_percent, round_obj.progress_label
    if round_obj.status == Round.Status.DONE:
        percent, label = 100, "Distributed"
    elif round_obj.status == Round.Status.OPEN and round_obj.application_start and round_obj.application_end:
        # while applications are open: share of the application window that has passed
        span = (round_obj.application_end - round_obj.application_start).total_seconds()
        passed = (timezone.now() - round_obj.application_start).total_seconds()
        percent = int(min(100, max(0, 100 * passed / span))) if span > 0 else 0
        label = "Applications open"
    elif round_obj.status == Round.Status.DRAFT:
        percent, label = 0, "Draft – not opened yet"
    elif round_obj.status == Round.Status.CLOSED and not label:
        label = "Waiting for the distribution to start"
    return JsonResponse({
        "status": round_obj.status,
        "percent": percent,
        "label": label,
        # the raw error text is for officers only
        "error": round_obj.last_error if request.user.has_perm("moondistribution.mining_officer") else "",
    })


@check_access()
def round_detail(request, round_id: int):
    """Details of a round: moon pool, results (when distributed), own/all applications."""
    round_obj = get_object_or_404(_visible_rounds(request), pk=round_id)
    is_officer = request.user.has_perm("moondistribution.mining_officer")
    eligible = list(eligible_corporations_for(request.user))

    allocations = list(round_obj.allocations.select_related("moon", "corporation"))
    moon_owner = {a.moon_id: a for a in allocations}
    # Officers: how many corps have each moon on their wishlist (live during the application week)
    wish_counts = {}
    if is_officer:
        wish_counts = dict(
            ApplicationWish.objects.filter(application__round=round_obj)
            .values_list("moon_id").annotate(n=Count("id"))
        )
    # SIG claims: approved = reserved (not distributed), pending only shown to officers
    sig_claims = claimed_moon_ids(round_obj)
    moons = [
        {"moon": m, "allocation": moon_owner.get(m.pk), "wishes": wish_counts.get(m.pk, 0), "sig": sig_claims.get(m.pk)}
        for m in round_obj.moons.select_related("owner_corporation")
    ]
    # Default order: most wanted first (officers), then rarity + best share, so the good moons are on top
    moons.sort(key=lambda row: (-row["wishes"], -row["moon"].rarity_sort, row["moon"].name))

    if is_officer:
        applications = application_summary(round_obj)
    else:
        applications = [a for a in application_summary(round_obj) if a.corporation in eligible]
    # Live member numbers per applying corp (until the round is distributed – then the ranking shows them)
    if applications and round_obj.status != Round.Status.DONE:
        stats = collect_members([a.corporation.corporation_id for a in applications],
                                DistributionSettings.get_solo().active_days)
        for app in applications:
            app.member_stats = stats.get(app.corporation.corporation_id)

    # Probation: which of the applying / own corps are still in their probation
    own_corps = list(eligible_corporations_for(request.user, include_officer=False))
    probation_blocked = (
        blocked_corporation_ids([a.corporation for a in applications] + own_corps)
        if round_obj.status != Round.Status.DONE else set()
    )
    return render(request, "moondistribution/round_detail.html", _ctx(
        request,
        round=round_obj,
        moons=moons,
        moon_regions=group_by_region(moons, lambda row: row["moon"]),
        has_owner=any(row["moon"].owner_display for row in moons),
        has_rental=any(row["moon"].rental_isk for row in moons),
        sig_reserved=[c for c in sig_claims.values() if c.status == SigClaim.Status.APPROVED],
        sig_pending=[c for c in sig_claims.values() if c.status == SigClaim.Status.PENDING] if is_officer else [],
        scores=list(round_obj.scores.select_related("corporation")) if round_obj.status == Round.Status.DONE else [],
        allocations=allocations,
        unassigned=unassigned_wishes(round_obj) if round_obj.status == Round.Status.DONE else [],
        applications=applications,
        eligible=eligible,
        snapshot=round_obj.settings_snapshot or {},
        bonuses=list(round_obj.bonuses.select_related("corporation", "created_by__profile__main_character")),
        bonus_form=RoundBonusForm(corporations=alliance_corporations()) if is_officer else None,
        activity_entries=list(round_obj.activity_entries.select_related("corporation", "activity_type")),
        activity_form=ActivityEntryForm(corporations=alliance_corporations()) if is_officer else None,
        activity_types=list(ActivityType.objects.all()) if is_officer else [],
        intel_active=DistributionSettings.get_solo().weight_intel > 0,
        alliance_corps=alliance_corporations() if is_officer else [],
        own_corps=own_corps,
        probation_blocked=probation_blocked,
        # leftover moons: only while the window is open (after the distribution, until the next round opens)
        leftover=leftover_context(request.user, round_obj, eligible, probation_blocked, is_officer),
    ))


@check_access()
def apply(request, round_id: int, corporation_id: int):
    """Create or change the application of a corp: tick the wanted moons, all are wanted equally."""
    round_obj = get_object_or_404(Round, pk=round_id)
    corporation = get_object_or_404(eligible_corporations_for(request.user), corporation_id=corporation_id)
    if not round_obj.is_open:
        messages.error(request, _("Applications for this round are not open."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)

    settings = DistributionSettings.get_solo()
    # Probation: corps that joined the alliance too recently can't apply (unless an officer made an exception)
    status = probation_status(corporation, months=settings.probation_months)
    if status["blocked"]:
        messages.error(request, _(
            "%(corp)s has been in the alliance since %(joined)s – corps can apply after %(months)s months, "
            "i.e. from %(end)s."
        ) % {
            "corp": corporation.corporation_name, "joined": status["joined_at"].strftime("%Y-%m-%d"),
            "months": settings.probation_months, "end": status["ends_at"].strftime("%Y-%m-%d"),
        })
        if request.user.has_perm("moondistribution.mining_officer"):
            messages.info(request, _("Officers can make an exception on the Corps page."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    moons_qs = round_obj.moons.select_related("owner_corporation")
    if settings.exclude_r64:
        moons_qs = moons_qs.exclude(rarity=Moon.Rarity.R64)
    moons_qs = moons_qs.exclude(pk__in=reserved_moon_ids(round_obj))  # reserved for a SIG – not offered
    moons = list(moons_qs)
    application = Application.objects.filter(round=round_obj, corporation=corporation).first()
    selected = set(application.wishes.values_list("moon_id", flat=True)) if application else set()
    comment = application.comment if application else ""

    own_corps = list(eligible_corporations_for(request.user, include_officer=False))
    if request.method == "POST":
        posted_ids = ids_from_csv(request.POST.get("moon_ids", ""))
        chosen, errors = parse_selection(posted_ids, moons, settings.max_wishes)
        comment = (request.POST.get("comment") or "").strip()[:2000]
        if errors:
            for err in errors:
                messages.error(request, err)
            selected = set(posted_ids)
        else:
            with transaction.atomic():
                # lock the round row (it always exists): two saves at the same time wait for each other, so they
                # can't create a second application (unique constraint) or mix their wishlists
                Round.objects.select_for_update().get(pk=round_obj.pk)
                application, _created = Application.objects.get_or_create(
                    round=round_obj, corporation=corporation,
                    defaults={"submitted_by": request.user, "comment": comment},
                )
                application.comment = comment
                application.submitted_by = request.user
                # entered by an officer for a corp he is not CEO/director of (e.g. corp without Auth access)
                application.entered_by_officer = corporation not in own_corps
                application.save()
                application.wishes.all().delete()
                ApplicationWish.objects.bulk_create([
                    ApplicationWish(application=application, moon=moon, priority=1) for moon in chosen
                ])
            messages.success(request, _("Application for %(corp)s saved.") % {"corp": corporation.corporation_name})
            return redirect("moondistribution:round_detail", round_id=round_obj.pk)

    rows = [{"moon": m, "selected": m.pk in selected} for m in moons]
    # Ticked moons first, then the rest by rarity + best share
    rows.sort(key=lambda r: (not r["selected"], -r["moon"].rarity_sort, r["moon"].name))
    return render(request, "moondistribution/apply.html", _ctx(
        request, round=round_obj, corporation=corporation, rows=rows, comment=comment,
        application=application, max_wishes=settings.max_wishes, selected_count=len(selected),
        row_regions=group_by_region(rows, lambda row: row["moon"]),
        has_owner=any(row["moon"].owner_display for row in rows),
        has_rental=any(row["moon"].rental_isk for row in rows),
    ))


@check_access()
@require_POST
def withdraw(request, round_id: int, corporation_id: int):
    """Withdraw the application of a corp while the round is still open."""
    round_obj = get_object_or_404(Round, pk=round_id)
    corporation = get_object_or_404(eligible_corporations_for(request.user), corporation_id=corporation_id)
    if not round_obj.is_open:
        messages.error(request, _("The round is no longer open."))
    else:
        Application.objects.filter(round=round_obj, corporation=corporation).delete()
        messages.info(request, _("Application withdrawn."))
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


# Languages offered by Alliance Auth → guide template name
GUIDE_LANGUAGES = [
    ("en", "English"), ("de", "Deutsch"), ("es", "Español"), ("fr", "Français"), ("it", "Italiano"),
    ("nl", "Nederlands"), ("pl", "Polski"), ("ru", "Русский"), ("uk", "Українська"),
    ("ja", "日本語"), ("ko", "한국어"), ("zh_hans", "简体中文"),
]


def _guide_lang(code: str) -> str:
    """AA language code ('fr-fr', 'zh-hans', 'ko-kr') → guide template name ('fr', 'zh_hans', 'ko')."""
    code = (code or "en").lower().replace("-", "_")
    available = {c for c, _label in GUIDE_LANGUAGES}
    if code in available:
        return code
    short = code.split("_")[0]
    return short if short in available else "en"


@check_access()
def guide(request):
    """'How it works' page for the corps – in the user's AA language (or ?lang=xx), with the current settings."""
    lang = _guide_lang(request.GET.get("lang") or getattr(request, "LANGUAGE_CODE", "en"))
    return render(request, f"moondistribution/guide/{lang}.html", _ctx(
        request, s=DistributionSettings.get_solo(), guide_lang=lang, guide_languages=GUIDE_LANGUAGES,
        # current value of one FAT per fleet type and the points per intel / wormhole report
        fleet_factors=FleetTypeFactor.objects.all(), activity_types=ActivityType.objects.all(),
    ))


# ---------------------------------------------------------------------------
# Officer views – rounds
# ---------------------------------------------------------------------------

def _moon_checkbox_regions(form) -> list:
    """The moon checkboxes of the round form grouped by region (one tab per region)."""
    moons = {str(m.pk): m for m in form.fields["moons"].queryset}
    boxes = [box for box in form["moons"] if str(box.data["value"]) in moons]
    return group_by_region(boxes, lambda box: moons[str(box.data["value"])])


@officer_required
def round_create(request):
    """Create a new round (draft). The application week starts only when the round is opened."""
    settings = DistributionSettings.get_solo()
    if request.method == "POST":
        form = RoundForm(round_form_data(request.POST))
        if form.is_valid():
            round_obj = form.save(commit=False)
            round_obj.created_by = request.user
            round_obj.save()
            form.save_m2m()
            messages.success(request, _("Round created as draft. Open it when everything is set."))
            return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    else:
        # Activity window default: the 6 months before the (expected) end of the application phase
        expected_end = timezone.now() + timedelta(days=settings.application_days)
        ev_start, ev_end = Round.default_evaluation_window(expected_end)
        form = RoundForm(initial={"evaluation_start": ev_start, "evaluation_end": ev_end})
    return render(request, "moondistribution/round_form.html", _ctx(
        request, form=form, round=None, moon_regions=_moon_checkbox_regions(form),
    ))


@officer_required
def round_edit(request, round_id: int):
    """Edit a round. Before distribution everything can change; afterwards only the activity period."""
    round_obj = get_object_or_404(Round, pk=round_id)
    if round_obj.status == Round.Status.DONE:
        # distributed round: only the activity period, then the round is redistributed by hand
        period = RoundPeriodForm(request.POST if request.method == "POST" else None, instance=round_obj)
        if request.method == "POST" and period.is_valid():
            period.save()
            messages.success(request, _("Activity period saved. Redistribute the round to apply it."))
            return redirect("moondistribution:round_detail", round_id=round_obj.pk)
        return render(request, "moondistribution/round_period.html", _ctx(request, form=period, round=round_obj))
    data = round_form_data(request.POST) if request.method == "POST" else None
    if data is not None:
        # moons the form does not offer (not distributable) are not posted: keep them in the round
        offered = set(distributable_moons().values_list("pk", flat=True))
        kept = [str(m.pk) for m in round_obj.moons.all() if m.pk not in offered]
        if kept:
            data = data.copy()
            data.setlist("moons", data.getlist("moons") + kept)
    form = RoundForm(data, instance=round_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        # Wishes for moons that left the pool are removed, and every affected applicant is told which ones
        removed = ApplicationWish.objects.filter(application__round=round_obj).exclude(moon__in=round_obj.moons.all())
        by_application = {}
        for wish in removed.select_related("application__submitted_by", "moon"):
            by_application.setdefault(wish.application, []).append(wish.moon.name)
        for application, names in by_application.items():
            notify_user(
                application.submitted_by,
                f"Moon Distribution: {round_obj.name}",
                _("These moons were removed from the round, so your wishes for them were dropped: %(moons)s")
                % {"moons": ", ".join(sorted(names))},
                "warning",
            )
        removed.delete()
        messages.success(request, _("Round saved."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    return render(request, "moondistribution/round_form.html", _ctx(
        request, form=form, round=round_obj, moon_regions=_moon_checkbox_regions(form),
    ))


@officer_required
@require_POST
def round_open(request, round_id: int):
    """Open a draft: applications run for the configured days (default 1 week), then it is distributed once."""
    round_obj = get_object_or_404(Round, pk=round_id, status=Round.Status.DRAFT)
    if not round_obj.moons.exists():
        messages.error(request, _("Add at least one moon to the round first."))
    else:
        now = timezone.now()
        round_obj.application_start = now
        # optional fixed end (local date and time); without it the application phase lasts the configured days
        fixed_end = _parse_local_datetime(request.POST.get("application_end", ""))
        if fixed_end and fixed_end > now:
            round_obj.application_end = fixed_end
        else:
            round_obj.application_end = now + timedelta(days=DistributionSettings.get_solo().application_days)
        round_obj.status = Round.Status.OPEN
        round_obj.save(update_fields=["application_start", "application_end", "status"])
        reset_open_rounds_count()
        # the leftover window closes with the new round: open leftover requests are rejected
        pending = list(LeftoverClaim.objects.filter(status=LeftoverClaim.Status.PENDING).select_related("requested_by", "moon"))
        LeftoverClaim.objects.filter(pk__in=[c.pk for c in pending]).update(
            status=LeftoverClaim.Status.REJECTED, decided_at=timezone.now(),
            decision_note="leftover window closed – new round opened",
        )
        for claim in pending:
            notify_user(
                claim.requested_by, f"Moon Distribution: {claim.moon.name}",
                _("Your leftover request was rejected: a new round has opened and the leftover window is closed."),
                "warning",
            )
        if DistributionSettings.get_solo().probation_months:
            _queue(request, update_join_dates)  # fresh join dates for the probation check
        messages.success(request, _("Round is open for applications until %(end)s EVE time – then it waits for your approval.") % {
            "end": round_obj.application_end.strftime("%Y-%m-%d %H:%M"),
        })
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


def _parse_local_datetime(text: str):
    """Parse a 'YYYY-MM-DDTHH:MM' value from a datetime-local field. The field is EVE time (UTC), whatever
    time zone the server runs in. Returns None if it is empty or not a date."""
    from datetime import timezone as dt_timezone
    if not text:
        return None
    try:
        naive = datetime.strptime(text, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return naive.replace(tzinfo=dt_timezone.utc)


@officer_required
@require_POST
def round_close_now(request, round_id: int):
    """End the application phase now. The distribution waits for the officer's approval."""
    round_obj = get_object_or_404(Round, pk=round_id, status=Round.Status.OPEN)
    round_obj.application_end = timezone.now()
    round_obj.status = Round.Status.CLOSED
    round_obj.save(update_fields=["application_end", "status"])
    reset_open_rounds_count()
    messages.success(request, _("Applications closed. The distribution starts after your approval."))
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def round_approve(request, round_id: int):
    """Officer approves a closed round: the distribution starts now (after the data import)."""
    round_obj = get_object_or_404(Round, pk=round_id, status=Round.Status.CLOSED)
    # set the flag first; if the queue is unreachable the flag is reset so the approval can be repeated
    Round.objects.filter(pk=round_obj.pk).update(distribution_approved=True)
    if _queue(request, distribute_round, round_obj.pk):
        messages.success(request, _("Approved – distribution is running, reload in a moment."))
    else:
        Round.objects.filter(pk=round_obj.pk).update(distribution_approved=False)
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def round_redistribute(request, round_id: int):
    """Re-run evaluation and distribution (e.g. after zKillboard was down)."""
    round_obj = get_object_or_404(Round, pk=round_id, status__in=[Round.Status.CLOSED, Round.Status.DONE])
    if round_obj.status == Round.Status.CLOSED and not round_obj.distribution_approved:
        messages.error(request, _("Approve the round first – the distribution starts only after approval."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    if round_obj.status == Round.Status.CLOSED and round_obj.distribution_approved and not round_obj.last_error:
        messages.error(request, _("The distribution is running – wait until it has finished."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    # every redistribution needs a new approval: the old one is cleared, the round waits in 'closed',
    # and nothing is queued here – 'Approve and distribute' starts it
    Round.objects.filter(pk=round_obj.pk).update(
        status=Round.Status.CLOSED, distribution_approved=False, last_error="", progress_percent=0, progress_label="",
    )
    messages.info(request, _("Round is closed again – press 'Approve and distribute' to start the new distribution."))
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def round_delete(request, round_id: int):
    """Delete a round that is still a draft."""
    round_obj = get_object_or_404(Round, pk=round_id, status=Round.Status.DRAFT)
    round_obj.delete()
    reset_open_rounds_count()
    messages.info(request, _("Draft deleted."))
    return redirect("moondistribution:index")


@officer_required
@require_POST
def bonus_save(request, round_id: int):
    """Add or replace the manual bonus of a corp (only before the round is distributed)."""
    round_obj = get_object_or_404(Round, pk=round_id)
    if round_obj.status == Round.Status.DONE:
        messages.error(request, _("The round is already distributed – bonuses can't be changed anymore."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    if not (request.POST.get("corporation") or "").isdigit():
        messages.error(request, _("Please choose a corporation."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    existing = RoundBonus.objects.filter(round=round_obj, corporation_id=request.POST.get("corporation")).first()
    form = RoundBonusForm(request.POST, instance=existing, corporations=alliance_corporations())
    if form.is_valid():
        bonus = form.save(commit=False)
        bonus.round = round_obj
        bonus.created_by = request.user
        bonus.save()
        messages.success(request, _("Bonus saved."))
    else:
        for errors in form.errors.values():
            for err in errors:
                messages.error(request, err)
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def bonus_delete(request, round_id: int, bonus_id: int):
    """Remove a manual bonus (only before the round is distributed)."""
    bonus = get_object_or_404(RoundBonus, pk=bonus_id, round_id=round_id)
    if bonus.round.status == Round.Status.DONE:
        messages.error(request, _("The round is already distributed – bonuses can't be changed anymore."))
    else:
        bonus.delete()
        messages.info(request, _("Bonus removed."))
    return redirect("moondistribution:round_detail", round_id=round_id)


@officer_required
def officer_apply(request, round_id: int):
    """Officer shortcut: pick any alliance corp to apply for it (message instead of 404 if nothing valid was picked)."""
    round_obj = get_object_or_404(Round, pk=round_id)
    corp_id = (request.GET.get("corporation_id") or "").strip()
    if corp_id.isdigit() and alliance_corporations().filter(corporation_id=int(corp_id)).exists():
        return redirect("moondistribution:apply", round_id=round_obj.pk, corporation_id=int(corp_id))
    if not alliance_corporations().exists():
        messages.error(request, _("No alliance corps found – check the Alliance ID in the settings."))
    else:
        messages.error(request, _("Please choose a corp of the alliance."))
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


# ---------------------------------------------------------------------------
# Officer views – moons & settings
# ---------------------------------------------------------------------------

@officer_required
def moons(request):
    """List of all moons with filter (rarity / missing rarity / search), bulk edit and rarity import."""
    rarity_filter = request.GET.get("rarity", "")
    region_filter = request.GET.get("region", "")
    search = (request.GET.get("q") or "").strip()
    moon_list = Moon.objects.select_related("owner_corporation").prefetch_related(
        Prefetch(
            "allocations",
            queryset=Allocation.objects.select_related("corporation", "round").order_by("-round__created_at"),
        )
    )
    if rarity_filter == "missing":
        moon_list = moon_list.filter(rarity="")
    elif rarity_filter:
        moon_list = moon_list.filter(rarity=rarity_filter)
    if region_filter == "other":
        moon_list = moon_list.filter(region_name="")
    elif region_filter:
        moon_list = moon_list.filter(region_name=region_filter)
    if search:
        moon_list = moon_list.filter(Q(name__icontains=search) | Q(system_name__icontains=search))
    counts = {r or "missing": n for r, n in Moon.objects.values_list("rarity").annotate(n=Count("id"))}
    regions = list(Moon.objects.values_list("region_name").annotate(n=Count("id")).order_by("region_name"))
    return render(request, "moondistribution/moons.html", _ctx(
        request, moons=moon_list, rarity_filter=rarity_filter, search=search, counts=counts,
        region_filter=region_filter, regions=regions,
        rarity_choices=[c for c in Moon.Rarity.choices if c[0]],
        moonmining_installed=apps.is_installed("moonmining"),
    ))


@officer_required
@require_POST
def moon_bulk(request):
    """Set rarity / active flag for all ticked moons at once."""
    ids = ids_from_csv(request.POST.get("moon_ids_csv", "")) or [
        int(i) for i in request.POST.getlist("moon_ids") if i.isdigit()
    ]
    action = request.POST.get("action", "")
    qs = Moon.objects.filter(pk__in=ids)
    if not ids:
        messages.error(request, _("No moons selected."))
    elif action in {c[0] for c in Moon.Rarity.choices}:
        n = qs.update(rarity=action)
        messages.success(request, _("Rarity set for %(n)s moons.") % {"n": n})
    elif action in ("activate", "deactivate"):
        n = qs.update(is_active=action == "activate")
        messages.success(request, _("%(n)s moons updated.") % {"n": n})
    else:
        messages.error(request, _("Unknown action."))
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("moondistribution:moons")


@officer_required
@require_POST
def moon_rarity_import(request):
    """Add / update moons from pasted sheet rows, moon scans or a 'moon; R32' list, or from aa-moonmining.

    Quick check here (does the paste contain moons at all?), the import itself runs as a task –
    the officer gets an AA notification with the result.
    """
    source = "moonmining" if request.POST.get("source") == "moonmining" else "paste"
    paste = request.POST.get("paste", "")
    if source == "paste" and not parse_paste(paste):
        messages.error(request, _("No moons recognised in the pasted text."))
        return redirect("moondistribution:moons")
    if _queue(request, import_moon_data, paste, request.POST.get("overwrite") == "on",
              request.POST.get("create") == "on", request.user.pk, source):
        messages.info(request, _("Import started – you get a notification with the result in a moment."))
    return redirect("moondistribution:moons")


@officer_required
def moon_edit(request, moon_id: int | None = None):
    """Add a moon manually or edit rarity/notes/active of an existing one."""
    moon = get_object_or_404(Moon, pk=moon_id) if moon_id else None
    form = MoonForm(request.POST or None, instance=moon)
    if request.method == "POST" and form.is_valid():
        moon = form.save(commit=False)
        # keep the AA corp link in sync with the typed owner name
        moon.owner_corporation = EveCorporationInfo.objects.filter(
            corporation_name__iexact=moon.owner_name.strip(),
        ).first() if moon.owner_name.strip() else None
        moon.save()
        messages.success(request, _("Moon saved."))
        return redirect("moondistribution:moons")
    return render(request, "moondistribution/moon_form.html", _ctx(request, form=form, moon=moon))


@officer_required
@require_POST
def moon_delete(request, moon_id: int):
    """Delete a moon. Its allocations, applications' wishes and SIG claims go with it (CASCADE)."""
    moon = get_object_or_404(Moon, pk=moon_id)
    name = moon.name
    allocations = Allocation.objects.filter(moon=moon).count()
    moon.delete()
    messages.success(request, _("Moon %(name)s deleted (%(count)s allocations removed).") % {
        "name": name, "count": allocations,
    })
    return redirect("moondistribution:moons")


@officer_required
@require_POST
def moon_sync(request):
    """Start the Corptools import now (instead of waiting for the daily task) – result as notification."""
    if _queue(request, sync_moons, request.user.pk):
        messages.info(request, _("Import from Corptools started – you get a notification with the result."))
    return redirect("moondistribution:moons")


@officer_required
def settings_view(request):
    """Settings: alliance, weights and limits."""
    settings = DistributionSettings.get_solo()
    form = SettingsForm(request.POST or None, instance=settings)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Settings saved."))
        return redirect("moondistribution:settings")
    alliance_corp_count = alliance_corporations().count()
    alliance = None
    if settings.alliance_id:
        corp = EveCorporationInfo.objects.filter(alliance__alliance_id=settings.alliance_id).select_related("alliance").first()
        alliance = corp.alliance if corp else None
    return render(request, "moondistribution/settings.html", _ctx(
        request, form=form, alliance=alliance, alliance_corp_count=alliance_corp_count,
        fleet_factors=FleetTypeFactor.objects.all(), fleet_factor_form=FleetTypeFactorForm(),
        activity_types=ActivityType.objects.all(), activity_type_form=ActivityTypeForm(),
    ))


def _flash_form_errors(request, form) -> None:
    """Show every validation error of a form as a message."""
    for errors in form.errors.values():
        for err in errors:
            messages.error(request, err)


@officer_required
@require_POST
def fleet_factor_save(request):
    """Add a fleet type factor or replace the one with the same name (case is ignored)."""
    form = FleetTypeFactorForm(request.POST)
    if form.is_valid():
        name, factor = form.cleaned_data["name"], form.cleaned_data["factor"]
        existing = FleetTypeFactor.objects.filter(name__iexact=name).first()
        if existing:
            existing.factor = factor
            existing.save(update_fields=["factor"])
        else:
            FleetTypeFactor.objects.create(name=name, factor=factor)
        messages.success(request, _("Fleet type factor saved."))
    else:
        _flash_form_errors(request, form)
    return redirect("moondistribution:settings")


@officer_required
@require_POST
def fleet_factor_delete(request, factor_id: int):
    """Remove a fleet type factor (its fleets use the default factor again)."""
    get_object_or_404(FleetTypeFactor, pk=factor_id).delete()
    messages.info(request, _("Fleet type factor removed."))
    return redirect("moondistribution:settings")


@officer_required
@require_POST
def activity_type_save(request):
    """Add an activity type (e.g. wormhole report) or change the points of the one with the same name."""
    form = ActivityTypeForm(request.POST)
    if form.is_valid():
        name, points = form.cleaned_data["name"], form.cleaned_data["points"]
        existing = ActivityType.objects.filter(name__iexact=name).first()
        if existing:
            existing.points = points
            existing.save(update_fields=["points"])
        else:
            ActivityType.objects.create(name=name, points=points)
        messages.success(request, _("Report type saved."))
    else:
        _flash_form_errors(request, form)
    return redirect("moondistribution:settings")


@officer_required
@require_POST
def activity_type_delete(request, type_id: int):
    """Remove an activity type together with all entries made with it."""
    get_object_or_404(ActivityType, pk=type_id).delete()
    messages.info(request, _("Report type removed."))
    return redirect("moondistribution:settings")


@officer_required
@require_POST
def activity_save(request, round_id: int):
    """Enter or replace how many reports of a type a corp has in this round (only before distribution)."""
    round_obj = get_object_or_404(Round, pk=round_id)
    if round_obj.status == Round.Status.DONE:
        messages.error(request, _("The round is already distributed – entries can't be changed anymore."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    if not ((request.POST.get("corporation") or "").isdigit() and (request.POST.get("activity_type") or "").isdigit()):
        messages.error(request, _("Please choose a corporation and an activity type."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    existing = ActivityEntry.objects.filter(
        round=round_obj, corporation_id=request.POST.get("corporation"), activity_type_id=request.POST.get("activity_type"),
    ).first()
    form = ActivityEntryForm(request.POST, instance=existing, corporations=alliance_corporations())
    if form.is_valid():
        entry = form.save(commit=False)
        entry.round = round_obj
        entry.created_by = request.user
        entry.save()
        messages.success(request, _("Entry saved."))
    else:
        _flash_form_errors(request, form)
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def activity_delete(request, round_id: int, entry_id: int):
    """Remove an entry (only before the round is distributed)."""
    entry = get_object_or_404(ActivityEntry, pk=entry_id, round_id=round_id)
    if entry.round.status == Round.Status.DONE:
        messages.error(request, _("The round is already distributed – entries can't be changed anymore."))
    else:
        entry.delete()
        messages.info(request, _("Entry removed."))
    return redirect("moondistribution:round_detail", round_id=round_id)


@officer_required
def corps(request):
    """Alliance corps with EVE members, alliance join date and probation state; exceptions per corp."""
    settings = DistributionSettings.get_solo()
    corporations = list(alliance_corporations())
    records = {r.corporation_id: r for r in CorporationProbation.objects.filter(corporation__in=corporations)}
    now = timezone.now()
    rows = [
        {"corp": c, "record": records.get(c.pk),
         **probation_status(c, records.get(c.pk), settings.probation_months, now)}
        for c in corporations
    ]
    registered = _registered_counts(corporations)
    for row in rows:
        row["registered"] = registered.get(row["corp"].corporation_id, 0)
    no_auth = [row for row in rows if not row["registered"]]
    last_check = max((r.checked_at for r in records.values() if r.checked_at), default=None)
    return render(request, "moondistribution/corps.html", _ctx(
        request, rows=rows, probation_months=settings.probation_months, last_check=last_check,
        no_alliance=settings.alliance_id is None, no_auth=no_auth,
    ))


def _registered_counts(corporations) -> dict:
    """Number of AA users whose main character is in each corp: {corporation_id: n}."""
    return dict(
        User.objects.filter(profile__main_character__corporation_id__in=[c.corporation_id for c in corporations])
        .values_list("profile__main_character__corporation_id")
        .annotate(n=Count("id"))
    )


@officer_required
@require_POST
def corp_exempt(request, corporation_id: int):
    """Set or remove the probation exception of a corp (with a reason)."""
    corporation = get_object_or_404(alliance_corporations(), corporation_id=corporation_id)
    record, _created = CorporationProbation.objects.get_or_create(corporation=corporation)
    record.exempt = request.POST.get("exempt") == "1"
    record.exempt_reason = (request.POST.get("reason") or "").strip()[:255] if record.exempt else ""
    record.exempt_by = request.user if record.exempt else None
    record.save(update_fields=["exempt", "exempt_reason", "exempt_by"])
    if record.exempt:
        messages.success(request, _("%(corp)s may apply despite its probation.") % {"corp": corporation.corporation_name})
    else:
        messages.info(request, _("Exception for %(corp)s removed.") % {"corp": corporation.corporation_name})
    return redirect("moondistribution:corps")


@officer_required
@require_POST
def corps_refresh(request):
    """Refresh the alliance join dates of all alliance corps from ESI (background task)."""
    if _queue(request, update_join_dates, request.user.pk):
        messages.info(request, _("Join dates are being updated from ESI – you get a notification when done."))
    return redirect("moondistribution:corps")


@officer_required
def round_export(request, round_id: int):
    """Download the Excel template of a round – for corps that cannot log in (e.g. behind the Chinese firewall)."""
    round_obj = get_object_or_404(Round, pk=round_id, status__in=[Round.Status.DRAFT, Round.Status.OPEN])
    response = HttpResponse(
        export_round(round_obj),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="moon-distribution-{slugify(round_obj.name) or round_obj.pk}.xlsx"'
    return response


@officer_required
@require_POST
def round_pap_import(request, round_id: int):
    """Officer upload of a statistics CSV: adds the PAP of each corp to the fleet value of the round."""
    round_obj = get_object_or_404(Round, pk=round_id)
    upload = request.FILES.get("pap_file")
    if not upload:
        messages.error(request, _("Please choose a statistics CSV file."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    if upload.size > 5 * 1024 * 1024:
        messages.error(request, _("The file is larger than 5 MB."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    raw = upload.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # Excel's default on Windows
    try:
        res = import_pap(round_obj, io.StringIO(text, newline=""), replace=bool(request.POST.get("replace")))
    except PapImportError as exc:
        messages.error(request, _("PAP not imported: %(reason)s") % {"reason": str(exc)})
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    messages.success(request, _("PAP of %(n)s corp(s) imported.") % {"n": res["saved"]})
    if round_obj.status == Round.Status.DONE:
        messages.info(request, _("The round is already distributed – redistribute it to apply the new PAP."))
    if res["unmatched"]:
        messages.warning(request, _("Not matched to a corp (check the names): %(names)s") % {"names": ", ".join(res["unmatched"])})
    if res["unknown_join"]:
        messages.warning(request, _(
            "No join date known – all months were counted for: %(names)s"
        ) % {"names": ", ".join(res["unknown_join"])})
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def round_import(request, round_id: int):
    """Import the returned Excel templates (several files at once) as applications of the corps named in them."""
    round_obj = get_object_or_404(Round, pk=round_id)
    if not round_obj.is_open:
        messages.error(request, _("Applications for this round are not open."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    files = request.FILES.getlist("files")
    if not files:
        messages.error(request, _("Please choose at least one file."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    if len(files) > MAX_FILES_PER_IMPORT:
        messages.error(request, _("At most %(n)s files at once – please import the rest separately.") % {
            "n": MAX_FILES_PER_IMPORT,
        })
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    for res in import_templates(round_obj, files, request.user):
        if res["ok"]:
            messages.success(request, _("%(file)s: application of %(corp)s with %(n)s moons saved.") % {
                "file": res["file"], "corp": res["corp"], "n": res["count"],
            } + (f" ({res['message']})" if res["message"] else ""))
        else:
            messages.error(request, _("%(file)s: not imported – %(reason)s") % {
                "file": res["file"], "reason": (res["corp"] + ": " if res["corp"] else "") + res["message"],
            })
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


# ---------------------------------------------------------------------------
# SIGs – reserve moons for a round before the distribution
# ---------------------------------------------------------------------------

def _claim_rounds():
    """Rounds in which SIGs can still claim moons: drafts, rounds open for applications and rounds closed
    and waiting for the distribution (their reservations still count until the distribution runs)."""
    return Round.objects.filter(
        status__in=[Round.Status.DRAFT, Round.Status.OPEN, Round.Status.CLOSED],
    ).order_by("-pk")


def _may_claim_for(user, sig) -> bool:
    """Officers may manage every SIG, SIG leaders only their own."""
    return user.has_perm("moondistribution.mining_officer") or sigs_led_by(user).filter(pk=sig.pk).exists()


@check_access()
def sigs(request):
    """SIG tab: SIG leaders see their SIGs and claims per round, officers additionally approve claims and manage SIGs."""
    is_officer = request.user.has_perm("moondistribution.mining_officer")
    led = list(sigs_led_by(request.user))
    if not is_officer and not led:
        messages.info(request, _("You do not lead a SIG."))
        return redirect("moondistribution:index")
    rounds = list(_claim_rounds())
    claims = SigClaim.objects.filter(round__in=rounds).select_related("sig", "moon", "round", "requested_by__profile__main_character")
    if not is_officer:
        claims = claims.filter(sig__in=led)
    known_groups = set(Sig.objects.values_list("group_id", flat=True))
    return render(request, "moondistribution/sigs.html", _ctx(
        request,
        rounds=rounds,
        my_sigs=Sig.objects.filter(is_active=True) if is_officer else led,
        claims=list(claims.order_by("round_id", "sig__name", "moon__name")),
        all_sigs=list(Sig.objects.select_related("group")) if is_officer else [],
        free_groups=Group.objects.exclude(pk__in=known_groups).order_by("name") if is_officer else [],
    ))


@check_access()
def sig_claim(request, round_id: int, sig_id: int):
    """Tick the moons a SIG wants to reserve for this round; changes go back to 'waiting for approval'."""
    round_obj = get_object_or_404(_claim_rounds(), pk=round_id)
    sig = get_object_or_404(Sig, pk=sig_id, is_active=True)
    if not _may_claim_for(request.user, sig):
        messages.error(request, _("Only the leaders of %(sig)s can claim moons for it.") % {"sig": sig.name})
        return redirect("moondistribution:sigs")

    settings = DistributionSettings.get_solo()
    pool = round_obj.moons.select_related("owner_corporation")
    if settings.exclude_r64:
        pool = pool.exclude(rarity=Moon.Rarity.R64)
    pool = list(pool)
    others = claimed_moon_ids(round_obj, exclude_sig=sig)  # moons another SIG already claimed
    own = {c.moon_id: c for c in SigClaim.objects.filter(round=round_obj, sig=sig)}

    if request.method == "POST":
        # one row per moon and round: a moon with any row of another SIG (also a rejected one) can't be claimed
        taken_by_other = set(
            SigClaim.objects.filter(round=round_obj).exclude(sig=sig).exclude(status=SigClaim.Status.REJECTED)
            .values_list("moon_id", flat=True)
        )
        wanted = {mid for mid in ids_from_csv(request.POST.get("moon_ids", "")) if mid not in taken_by_other}
        wanted &= {m.pk for m in pool}
        reason = (request.POST.get("reason") or "").strip()[:255]
        new = 0
        with transaction.atomic():
            # unticked → pending claim withdrawn; an approved claim stays (only an officer can take it back),
            # also when its moon has left the pool meanwhile
            SigClaim.objects.filter(round=round_obj, sig=sig).exclude(moon_id__in=wanted).exclude(
                status=SigClaim.Status.APPROVED).delete()
            for moon_id in wanted:
                claim = own.get(moon_id)
                if claim is None:
                    # a rejected claim of another SIG releases the moon: its row makes room for this one
                    SigClaim.objects.filter(round=round_obj, moon_id=moon_id).exclude(sig=sig).delete()
                    SigClaim.objects.create(round=round_obj, sig=sig, moon_id=moon_id, reason=reason,
                                            requested_by=request.user)
                    new += 1
                elif claim.status == SigClaim.Status.REJECTED:
                    claim.status, claim.reason, claim.requested_by = SigClaim.Status.PENDING, reason, request.user
                    claim.decided_by, claim.decided_at, claim.decision_note = None, None, ""
                    claim.save()
                    new += 1
                elif reason and claim.reason != reason:
                    claim.reason = reason
                    claim.save(update_fields=["reason"])
        if new:
            notify_officers(
                f"Moon Distribution: SIG claims ({sig.name})",
                f"{sig.name} claims {new} moon(s) for {round_obj.name} – please approve or reject them on the SIG page.",
            )
        messages.success(request, _("Claims of %(sig)s saved – %(n)s new, waiting for approval by a Mining Officer.") % {
            "sig": sig.name, "n": new,
        })
        return redirect("moondistribution:sigs")

    rows = [{"moon": m, "own": own.get(m.pk), "other": others.get(m.pk)} for m in pool]
    rows.sort(key=lambda r: (r["own"] is None, r["other"] is not None, -r["moon"].rarity_sort, r["moon"].name))
    return render(request, "moondistribution/sig_claim.html", _ctx(
        request, round=round_obj, sig=sig, rows=rows, row_regions=group_by_region(rows, lambda row: row["moon"]),
        has_rental=any(r["moon"].rental_isk for r in rows),
        reason=next((c.reason for c in own.values() if c.reason), ""),
    ))


@officer_required
@require_POST
def sig_claim_decide(request, claim_id: int):
    """Officer approves or rejects one SIG claim (with an optional note); the requester gets a notification."""
    claim = get_object_or_404(SigClaim.objects.select_related("sig", "moon", "round"), pk=claim_id)
    if claim.round.status not in (Round.Status.DRAFT, Round.Status.OPEN):
        messages.error(request, _("The round is already closed."))
        return redirect("moondistribution:sigs")
    approve = request.POST.get("decision") == "approve"
    # update() instead of save(): a claim that the SIG leader replaced meanwhile must not be written back
    updated = SigClaim.objects.filter(pk=claim.pk).update(
        status=SigClaim.Status.APPROVED if approve else SigClaim.Status.REJECTED,
        decided_by=request.user, decided_at=timezone.now(),
        decision_note=(request.POST.get("note") or "").strip()[:255],
    )
    if not updated:
        messages.error(request, _("This claim no longer exists – the SIG has changed its request."))
        return redirect("moondistribution:sigs")
    notify_user(
        claim.requested_by, f"Moon Distribution: SIG claim {'approved' if approve else 'rejected'}",
        f"{claim.moon.name} for {claim.sig.name} ({claim.round.name}): {'approved' if approve else 'rejected'}"
        + (f" – {claim.decision_note}" if claim.decision_note else ""),
        "success" if approve else "warning",
    )
    messages.success(request, _("Claim updated."))
    return redirect("moondistribution:sigs")


@officer_required
@require_POST
def sig_claims_approve_all(request, round_id: int, sig_id: int):
    """Officer approves all waiting claims of one SIG in a round at once."""
    round_obj = get_object_or_404(_claim_rounds(), pk=round_id)
    sig = get_object_or_404(Sig, pk=sig_id)
    pending = SigClaim.objects.filter(round=round_obj, sig=sig, status=SigClaim.Status.PENDING)
    requesters = set(pending.values_list("requested_by", flat=True))
    count = pending.update(status=SigClaim.Status.APPROVED, decided_by=request.user, decided_at=timezone.now())
    for user in User.objects.filter(pk__in=requesters):
        notify_user(user, "Moon Distribution: SIG claims approved",
                    f"{count} claim(s) of {sig.name} for {round_obj.name} approved.", "success")
    messages.success(request, _("%(n)s claims of %(sig)s approved.") % {"n": count, "sig": sig.name})
    return redirect("moondistribution:sigs")


@officer_required
@require_POST
def sig_save(request):
    """Officer marks an AA group as SIG (its group leaders may then claim moons)."""
    group_id = request.POST.get("group_id") or ""
    group = get_object_or_404(Group, pk=int(group_id) if group_id.isdigit() else 0)
    name = (request.POST.get("name") or "").strip()[:100] or group.name
    sig, created = Sig.objects.get_or_create(group=group, defaults={"name": name})
    if not created:
        sig.name, sig.is_active = name, True
        sig.save()
    messages.success(request, _("SIG %(sig)s saved.") % {"sig": sig.name})
    return redirect("moondistribution:sigs")


@officer_required
@require_POST
def sig_toggle(request, sig_id: int):
    """Officer switches a SIG on or off (inactive SIGs can't claim; existing claims stay)."""
    sig = get_object_or_404(Sig, pk=sig_id)
    sig.is_active = not sig.is_active
    sig.save(update_fields=["is_active"])
    messages.info(request, _("SIG %(sig)s is now %(state)s.") % {
        "sig": sig.name, "state": _("active") if sig.is_active else _("inactive"),
    })
    return redirect("moondistribution:sigs")



@check_access()
@require_POST
def leftover_request(request, round_id: int, moon_id: int):
    """A corp asks for one leftover moon of a distributed round; an officer approves or rejects it afterwards."""
    round_obj = get_object_or_404(Round, pk=round_id, status=Round.Status.DONE)
    window_round = leftover_round()
    if window_round is None or window_round.pk != round_obj.pk:
        messages.error(request, _("The leftover window is closed."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    moon = get_object_or_404(Moon, pk=moon_id, rounds=round_obj)
    corp_id = request.POST.get("corporation_id", "")
    if not corp_id.isdigit():
        messages.error(request, _("Please choose a corp of the alliance."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    corporation = get_object_or_404(eligible_corporations_for(request.user), corporation_id=int(corp_id))
    if moon.pk not in {m.pk for m in leftover_moons(round_obj)}:
        messages.error(request, _("This moon is not available any more."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)

    settings = DistributionSettings.get_solo()
    status = probation_status(corporation, months=settings.probation_months)
    if status["blocked"]:
        messages.error(request, _(
            "%(corp)s has been in the alliance since %(joined)s – corps can apply after %(months)s months, "
            "i.e. from %(end)s."
        ) % {
            "corp": corporation.corporation_name, "joined": status["joined_at"].strftime("%Y-%m-%d"),
            "months": settings.probation_months, "end": status["ends_at"].strftime("%Y-%m-%d"),
        })
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)

    try:
        with transaction.atomic():
            # lock the moon row, so two requests for it at the same time are handled one after the other
            # (MariaDB cannot enforce the partial unique constraints, so the checks below do it)
            locked_moon = Moon.objects.select_for_update().get(pk=moon.pk)
            if LeftoverClaim.objects.filter(
                moon=locked_moon, corporation=corporation, status=LeftoverClaim.Status.PENDING,
            ).exists():
                messages.info(request, _("This request is already waiting for approval."))
                return redirect("moondistribution:round_detail", round_id=round_obj.pk)
            if LeftoverClaim.objects.filter(moon=locked_moon, status=LeftoverClaim.Status.APPROVED).exists():
                messages.error(request, _("This moon has already been assigned."))
                return redirect("moondistribution:round_detail", round_id=round_obj.pk)
            LeftoverClaim.objects.create(
                round=round_obj, moon=locked_moon, corporation=corporation, requested_by=request.user,
            )
    except IntegrityError:
        # the same corp already asked for this moon and is still waiting
        messages.info(request, _("This request is already waiting for approval."))
        return redirect("moondistribution:round_detail", round_id=round_obj.pk)
    notify_officers(
        "Moon Distribution: leftover moon requested",
        f"{corporation.corporation_name} asks for {moon.name} ({round_obj.name}) – please approve or reject it.",
    )
    messages.success(request, _("Request for %(moon)s sent for %(corp)s – an officer will approve it.") % {
        "moon": moon.name, "corp": corporation.corporation_name,
    })
    return redirect("moondistribution:round_detail", round_id=round_obj.pk)


@officer_required
@require_POST
def leftover_decide(request, claim_id: int):
    """Officer approves or rejects one leftover request; approved moons are assigned to the corp at once."""
    claim = get_object_or_404(
        LeftoverClaim.objects.select_related("moon", "corporation", "round", "requested_by"),
        pk=claim_id, status=LeftoverClaim.Status.PENDING,
    )
    window_round = leftover_round()
    if window_round is None or window_round.pk != claim.round_id:
        messages.error(request, _("The leftover window is closed."))
        return redirect("moondistribution:round_detail", round_id=claim.round_id)
    note = (request.POST.get("note") or "").strip()[:255]
    if request.POST.get("decision") == "approve":
        try:
            others = approve_leftover(claim, request.user, note)
        except LeftoverError as exc:
            messages.error(request, str(exc))
            return redirect("moondistribution:round_detail", round_id=claim.round_id)
        notify_user(
            claim.requested_by, "Moon Distribution: leftover moon approved",
            f"{claim.moon.name} is assigned to {claim.corporation.corporation_name} ({claim.round.name}).",
            "success",
        )
        for other in others:
            notify_user(
                other.requested_by, "Moon Distribution: leftover moon not assigned",
                f"{other.moon.name} was assigned to another corp ({claim.round.name}).", "warning",
            )
        messages.success(request, _("Moon assigned to %(corp)s.") % {"corp": claim.corporation.corporation_name})
    else:
        claim.status = LeftoverClaim.Status.REJECTED
        claim.decided_by, claim.decided_at, claim.decision_note = request.user, timezone.now(), note
        claim.save()
        notify_user(
            claim.requested_by, "Moon Distribution: leftover moon rejected",
            f"{claim.moon.name} for {claim.corporation.corporation_name} ({claim.round.name}): rejected"
            + (f" – {note}" if note else ""),
            "warning",
        )
        messages.success(request, _("Request updated."))
    return redirect("moondistribution:round_detail", round_id=claim.round_id)


@check_access()
def my_moons(request):
    """My Moons: for the user's corps, which moons they keep, receive or must give up in the latest distributed round."""
    latest = Round.objects.filter(status=Round.Status.DONE).order_by("-distributed_at", "-pk").first()
    own_corps = list(eligible_corporations_for(request.user, include_officer=False))
    # Mining Officers see every corp of the alliance, so they can follow all handovers
    is_officer = request.user.has_perm("moondistribution.mining_officer")
    corps = list(alliance_corporations()) if is_officer else own_corps
    rows = handover_rows(corps, latest) if latest and corps else []
    return render(request, "moondistribution/my_moons.html", _ctx(
        request, round=latest, rows=rows, own_corps=own_corps, is_officer=is_officer,
    ))


@check_access()
@require_POST
def handover_confirm(request, round_id: int, moon_id: int):
    """The receiving corp confirms that the moon has been handed over to it."""
    round_obj = get_object_or_404(Round, pk=round_id, status=Round.Status.DONE)
    alloc = get_object_or_404(Allocation.objects.select_related("corporation"), round=round_obj, moon_id=moon_id)
    own_ids = {c.corporation_id for c in eligible_corporations_for(request.user, include_officer=False)}
    is_officer = request.user.has_perm("moondistribution.mining_officer")
    if alloc.moon.owner_corporation_id == alloc.corporation_id:
        messages.error(request, _("This moon stays with its corporation – there is no handover to confirm."))
        return redirect("moondistribution:my_moons")
    if alloc.corporation.corporation_id not in own_ids and not is_officer:
        messages.error(request, _("Only the receiving corporation can confirm this handover."))
        return redirect("moondistribution:my_moons")
    _handover, created = MoonHandover.objects.get_or_create(
        round=round_obj, moon_id=moon_id,
        defaults={"corporation": alloc.corporation, "confirmed_by": request.user},
    )
    if created:
        messages.success(request, _("Handover confirmed."))
    else:
        messages.info(request, _("This handover was already confirmed."))
    return redirect("moondistribution:my_moons")
