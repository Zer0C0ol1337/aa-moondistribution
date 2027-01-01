"""Probation: corps may only apply after being in the alliance for a configurable number of months.

The join date is taken from the public EVE alliance history of the corp (ESI, no token needed)
and stored in CorporationProbation. Requests never call ESI for join dates – they only read the
stored date; the Celery task update_join_dates refreshes it (when a round is opened, on the
officer's button and right before a round is distributed). The one exception is the CEO name
shown on My Moons, which handover.py looks up from ESI when Alliance Auth has no record (cached).
"""

import calendar
from datetime import date, datetime, timedelta, timezone as dt_timezone

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from allianceauth.services.hooks import get_extension_logger

from . import __version__
from .models import CorporationProbation, DistributionSettings

logger = get_extension_logger(__name__)

ESI_COMPATIBILITY_DATE = "2025-12-16"
_esi = None
_LOOKUP = object()  # "record not passed – look it up"


def _esi_client():
    """ESI client limited to the public operations we need (created on first use, not at import)."""
    global _esi
    if _esi is None:
        from esi.openapi_clients import ESIClientProvider

        _esi = ESIClientProvider(
            compatibility_date=ESI_COMPATIBILITY_DATE,
            ua_appname="aa-moondistribution",
            ua_version=__version__,
            ua_url="https://github.com/Zer0C0ol1337/aa-moondistribution",
            operations=["GetCorporationsCorporationIdAlliancehistory", "GetCharactersCharacterId"],
        )
    return _esi.client


def _field(entry, name):
    """Read a field from an ESI result entry (object or dict)."""
    if isinstance(entry, dict):
        return entry.get(name)
    return getattr(entry, name, None)


def _as_datetime(value):
    """ESI date (datetime or ISO string) → aware datetime."""
    if isinstance(value, str):
        value = parse_datetime(value)
    if isinstance(value, datetime) and timezone.is_naive(value):
        value = timezone.make_aware(value, dt_timezone.utc)
    return value


def join_date_from_history(history, alliance_id: int):
    """Start of the CURRENT membership in the alliance from an alliance history list.

    The newest entry (highest record_id) is the current one. Returns None if the corp is
    not (or no longer) in that alliance according to the history.
    """
    entries = sorted(history or [], key=lambda e: _field(e, "record_id") or 0, reverse=True)
    if not entries:
        return None
    current = entries[0]
    if _field(current, "alliance_id") != alliance_id:
        return None
    return _as_datetime(_field(current, "start_date"))


def fetch_join_date(corporation_id: int, alliance_id: int):
    """Ask ESI for the alliance history of one corp. Raises on ESI errors."""
    history = _esi_client().Corporation.GetCorporationsCorporationIdAlliancehistory(
        corporation_id=corporation_id,
    ).result()
    return join_date_from_history(history, alliance_id)


def _is_not_modified(exc) -> bool:
    """True if the exception is the ESI '304 Not Modified' answer (the client cache is still valid)."""
    try:
        from esi.exceptions import HTTPNotModified
    except ImportError:  # esi not installed in this environment (e.g. unit tests)
        return False
    return isinstance(exc, HTTPNotModified)


def update_join_dates(corporations) -> dict:
    """Refresh the stored join date of the given corps from ESI. ESI errors keep the old value; 304 keeps it too."""
    settings = DistributionSettings.get_solo()
    stats = {"updated": 0, "failed": 0}
    if not settings.alliance_id:
        return stats
    for corp in corporations:
        try:
            joined = fetch_join_date(corp.corporation_id, settings.alliance_id)
        except Exception as exc:
            # 304 Not Modified: ESI says the history did not change since our last call.
            # The stored join date is still correct, so only the check time is refreshed.
            if _is_not_modified(exc):
                stored = CorporationProbation.objects.filter(corporation=corp).first()
                if stored is not None:
                    stored.checked_at = timezone.now()
                    stored.save(update_fields=["checked_at"])
                    if stored.joined_at is None and not stored.exempt:
                        # the last ESI answer was "not in the alliance" – still true
                        stats.setdefault("left", []).append(corp.corporation_id)
                    else:
                        stats["unchanged"] = stats.get("unchanged", 0) + 1
                    continue
            # ESI down / timeout – never block anybody because of that
            logger.warning("Alliance history of one corp not available from ESI", exc_info=True)
            stats["failed"] += 1
            continue
        if joined is None:
            # ESI answers: the corp is NOT in our alliance (any more). The record keeps that answer, so the corp stays
            # out of the distribution even when ESI fails later (see not_in_alliance).
            logger.warning("Corp %s is not in the alliance according to ESI – left out of the distribution",
                           corp.corporation_id)
            CorporationProbation.objects.update_or_create(
                corporation=corp, defaults={"joined_at": None, "checked_at": timezone.now()},
            )
            stats.setdefault("left", []).append(corp.corporation_id)
            continue
        CorporationProbation.objects.update_or_create(
            corporation=corp, defaults={"joined_at": joined, "checked_at": timezone.now()},
        )
        stats["updated"] += 1
    return stats


def not_in_alliance(corporations) -> set:
    """IDs of the given corps that ESI showed as no longer in the alliance.

    Such a record has no join date (it is cleared when ESI says so). Officer exceptions are not counted here.
    """
    return set(
        CorporationProbation.objects.filter(
            corporation__in=list(corporations), joined_at__isnull=True, exempt=False,
        ).values_list("corporation__corporation_id", flat=True)
    )


def add_months(value: datetime, months: int) -> datetime:
    """value + months (end of month safe: Nov 30 + 3 months → Feb 28/29)."""
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def probation_status(corporation, record=_LOOKUP, months=None, now=None) -> dict:
    """Probation state of a corp.

    Returns {"blocked": bool, "joined_at", "ends_at", "unknown": bool, "exempt": bool, "reason": str}.
    blocked = still in probation and no exception. Unknown join dates never block.
    """
    if months is None:
        months = DistributionSettings.get_solo().probation_months
    if record is _LOOKUP:
        record = CorporationProbation.objects.filter(corporation=corporation).first()
    now = now or timezone.now()
    joined = record.joined_at if record else None
    exempt = bool(record and record.exempt)
    ends = add_months(joined, months) if joined and months else None
    return {
        "joined_at": joined,
        "ends_at": ends,
        "unknown": record is None or record.joined_at is None,
        "exempt": exempt,
        "reason": record.exempt_reason if record else "",
        "in_probation": bool(ends and ends > now),
        "blocked": bool(ends and ends > now and not exempt),
    }


def blocked_corporation_ids(corporations) -> set:
    """IDs of the given corps that are still in their probation (without exception)."""
    months = DistributionSettings.get_solo().probation_months
    if not months:
        return set()
    corps = list(corporations)
    records = {r.corporation_id: r for r in CorporationProbation.objects.filter(corporation__in=corps)}
    now = timezone.now()
    return {
        c.corporation_id for c in corps
        if probation_status(c, records.get(c.pk), months, now)["blocked"]
    }


def _as_date(value):
    """The date part of a datetime (join dates are stored as datetimes)."""
    return value.date() if isinstance(value, datetime) else value


def join_dates(corp_ids) -> dict:
    """Stored alliance join dates as {corporation_id: date or None}. Corps without a stored date get None."""
    result = {cid: None for cid in corp_ids}
    records = CorporationProbation.objects.filter(
        corporation__corporation_id__in=list(corp_ids),
    ).select_related("corporation")
    for record in records:
        if record.joined_at:
            result[record.corporation.corporation_id] = _as_date(record.joined_at)
    return result


def counting_start(joined, window_start: date, monthly: bool = False) -> date:
    """First day whose data counts for a corp: nothing from before it joined the alliance.

    Monthly data (zKillboard) counts from the first full month after the join, so a month in which the corp
    joined is not counted. A join date that is unknown (None) keeps the whole window.
    """
    if joined is None:
        return window_start
    day = _as_date(joined)
    if monthly and day.day != 1:
        day = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return max(day, window_start)
