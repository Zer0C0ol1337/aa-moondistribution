"""My Moons: which moon a corp keeps, receives or has to give up, and the confirmation of a handover."""

from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext as _

from allianceauth.eveonline.models import EveCharacter
from allianceauth.services.hooks import get_extension_logger

from .models import Allocation, MoonHandover, Round
from .probation import _esi_client

logger = get_extension_logger(__name__)

CEO_CACHE_SECONDS = 24 * 3600  # CEO names change rarely; cache them for a day


def corp_ceo_name(corp) -> str:
    """Name of the corp's CEO: Alliance Auth first, then ESI (cached for a day). Falls back to the ID."""
    ceo_id = corp.ceo_id
    if not ceo_id:
        return ""
    known = EveCharacter.objects.filter(character_id=ceo_id).first()
    if known:
        return known.character_name
    key = f"moondist-ceo-{ceo_id}"
    name = cache.get(key)
    if name:
        return name
    try:
        name = _esi_client().Character.GetCharactersCharacterId(character_id=ceo_id).result().name
    except Exception:  # ESI down or unknown ID: show the ID, do not cache the failure
        logger.exception("Could not load the CEO name for character %s", ceo_id)
        return f"ID {ceo_id}"
    cache.set(key, name, CEO_CACHE_SECONDS)
    return name


def _owner_corp_id(moon):
    """Corp ID of the moon's current owner, or None if the owner is not linked to a corp."""
    return moon.owner_corporation.corporation_id if moon.owner_corporation_id else None


def handover_rows(corps, round_obj) -> list:
    """Rows for the corps of one user: moons they receive, and moons they must give up in this round."""
    own_ids = {c.corporation_id: c for c in corps}
    confirmed = {h.moon_id: h for h in MoonHandover.objects.filter(round=round_obj)}
    rows = []
    allocations = Allocation.objects.filter(round=round_obj).select_related(
        "moon__owner_corporation", "corporation",
    )
    for alloc in allocations:
        receiver = alloc.corporation
        owner_id = _owner_corp_id(alloc.moon)
        stays = owner_id is not None and owner_id == receiver.corporation_id
        status_done = alloc.moon_id in confirmed

        # the receiving corp (if it is one of ours)
        if receiver.corporation_id in own_ids:
            if stays:
                status, can_confirm = _("stays with us"), False
            elif status_done:
                status, can_confirm = _("handed over"), False
            else:
                status, can_confirm = _("new, must be transferred to us"), True
            giver = alloc.moon.owner_corporation
            rows.append({
                "corporation": receiver,
                "side": "receive",
                "moon": alloc.moon,
                "pick": alloc.pick_number,
                "status": status,
                "stays": stays,
                "counterpart": giver.corporation_name if giver else alloc.moon.owner_name,
                "counterpart_ceo": corp_ceo_name(giver) if giver else "",
                "can_confirm": can_confirm,
                "confirmed": confirmed.get(alloc.moon_id),
            })

        # the corp that owns the moon today, if it is one of ours and the moon goes elsewhere
        if owner_id in own_ids and not stays:
            status = _("handed over") if status_done else _("must be given up")
            rows.append({
                "corporation": alloc.moon.owner_corporation,
                "side": "give",
                "moon": alloc.moon,
                "pick": alloc.pick_number,
                "status": status,
                "stays": False,
                "counterpart": receiver.corporation_name,
                "counterpart_ceo": corp_ceo_name(receiver),
                "can_confirm": False,
                "confirmed": confirmed.get(alloc.moon_id),
            })
    rows.sort(key=lambda r: (r["corporation"].corporation_name, r["moon"].name))
    return rows
