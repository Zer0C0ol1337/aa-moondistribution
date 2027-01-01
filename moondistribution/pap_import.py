"""Import the PAP of a statistics CSV into one round. Used by the officer upload and by import_pap_csv.

The PAP are stored per corp in PapEntry and added to the fleet value of the round (test and live rounds alike).
Column used: pap (summed over all months of the file). Corps that left the alliance are skipped; corps that are
not in the file get nothing. Live FAT and all other values stay unchanged.
"""
import csv
import math
from datetime import date, datetime

from allianceauth.eveonline.models import EveCorporationInfo
from django.utils.translation import gettext as _

from . import probation
from .models import PapEntry


class PapImportError(Exception):
    """The file or the round can't take a PAP import; the message is shown to the officer."""


def _pap_value(value, name):
    """PAP from a CSV cell: empty is 0; a decimal comma, a thousands separator, text or a negative value is an error."""
    text = (value or "").strip()
    if not text:
        return 0.0
    try:
        number = float(text)
    except ValueError:
        raise PapImportError(_("invalid PAP '%(value)s' for %(corp)s – use a plain number with a dot, e.g. 12.5") % {"value": text, "corp": name}) from None
    if not math.isfinite(number) or number < 0:
        raise PapImportError(_("PAP for %(corp)s must not be negative, got '%(value)s'") % {"corp": name, "value": text})
    return number


def _month(value):
    """First day of the month of a 'YYYY-MM' (or 'YYYY-MM-DD') cell, None if it is not a month."""
    try:
        return datetime.strptime((value or "").strip()[:7], "%Y-%m").date()
    except ValueError:
        return None


def import_pap(round_obj, text_stream, replace=False) -> dict:
    """Read the CSV from text_stream and store the PAP of every matched corp for round_obj.

    Only months from a corp's join date on are summed: PAP from before it joined the alliance do not count.
    Returns {"saved": n, "unmatched": [names], "left": [names], "unknown_join": [names]}. Raises PapImportError if
    the round already has PAP and replace is False, or if the file has no pap, corp or month column.
    """
    if not replace and PapEntry.objects.filter(round=round_obj).exists():
        raise PapImportError(_("this round already has imported PAP – tick 'overwrite' to replace them"))

    reader = csv.DictReader(text_stream)
    if not reader.fieldnames or "pap" not in reader.fieldnames or "corp" not in reader.fieldnames:
        raise PapImportError(_("the file needs the columns 'corp' and 'pap' (statistics CSV)"))
    if "month" not in reader.fieldnames:
        raise PapImportError(_("the file needs the column 'month' (YYYY-MM) – PAP count only from the join date on"))

    per_corp, left = {}, set()
    for row in reader:
        name = (row.get("corp") or "").strip()
        if not name:
            continue
        if None in row:
            # more cells than columns: an unquoted decimal comma ("12,5") splits the number, so it must not be read as 12
            raise PapImportError(_("row for %(corp)s has too many cells – use a dot for decimals or quote the number") % {"corp": name})
        if (row.get("left_alliance") or "").strip():
            left.add(name)
            continue
        month = _month(row.get("month"))
        if month is None:
            raise PapImportError(_("invalid month '%(value)s' for %(corp)s – expected YYYY-MM") % {"value": row.get("month"), "corp": name})
        months = per_corp.setdefault(name, {})
        months[month] = months.get(month, 0.0) + _pap_value(row.get("pap"), name)

    by_name = {c.corporation_name: c for c in EveCorporationInfo.objects.all()}
    by_ticker = {c.corporation_ticker: c for c in EveCorporationInfo.objects.all()}
    matched, unmatched = {}, []
    for name in per_corp:
        if name in left:
            continue
        corp = by_name.get(name) or by_ticker.get(name)
        if corp is None:
            unmatched.append(name)
        else:
            matched[name] = corp

    # the stored join dates of the matched corps (refreshed from ESI when a round opens and at every distribution);
    # no ESI call per corp here, so a large alliance cannot time out the upload
    joined = probation.join_dates([corp.corporation_id for corp in matched.values()])
    unknown_join, saved = [], 0
    if replace:
        # overwrite = the round's PAP are exactly what this file says; corps missing from the file lose theirs
        PapEntry.objects.filter(round=round_obj).delete()
    for name, corp in matched.items():
        counted_from = probation.counting_start(joined[corp.corporation_id], date.min, monthly=True)
        if joined[corp.corporation_id] is None:
            unknown_join.append(name)
        pap = sum(value for month, value in per_corp[name].items() if month >= counted_from)
        PapEntry.objects.update_or_create(round=round_obj, corporation=corp, defaults={"pap": pap})
        saved += 1
    return {
        "saved": saved, "unmatched": sorted(unmatched), "left": sorted(left), "unknown_join": sorted(unknown_join),
    }
