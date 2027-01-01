"""Leftover moons: moons a round did not distribute can be requested by corps until the next round is opened."""

from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import Allocation, DistributionSettings, LeftoverClaim, Moon, Round, SigClaim
from .sigs import reserved_moon_ids


class LeftoverError(Exception):
    """A leftover request or approval can't be done; the message is shown to the officer or corp."""


def leftover_round():
    """The distributed round whose leftover moons can be requested right now, or None.

    The window stays open from the distribution until the next round is opened (status open or closed).
    """
    # TEST rounds neither open nor close the window of the live rounds
    live = Round.objects.exclude(name__istartswith="TEST")
    if live.filter(status__in=[Round.Status.OPEN, Round.Status.CLOSED]).exists():
        return None
    return live.filter(status=Round.Status.DONE).order_by("-distributed_at", "-pk").first()


def leftover_moons(round_obj) -> list:
    """Moons of the round that were not assigned: no allocation, no approved SIG claim, no approved leftover request."""
    settings = DistributionSettings.get_solo()
    taken = set(Allocation.objects.filter(round=round_obj).values_list("moon_id", flat=True))
    taken |= reserved_moon_ids(round_obj)
    taken |= set(LeftoverClaim.objects.filter(
        round=round_obj, status=LeftoverClaim.Status.APPROVED,
    ).values_list("moon_id", flat=True))
    qs = round_obj.moons.select_related("owner_corporation")
    if settings.exclude_r64:
        qs = qs.exclude(rarity=Moon.Rarity.R64)  # R64 stays with the alliance, never handed out
    moons = [m for m in qs if m.pk not in taken]
    moons.sort(key=lambda m: (-m.rarity_sort, m.name))
    return moons


def approve_leftover(claim, user, note: str = "") -> list:
    """Approve one leftover request: the moon becomes an allocation of its round.

    Returns the other pending requests for the same moon, which were rejected because the moon is now taken.
    """
    with transaction.atomic():
        # lock the moon row so two approvals at the same time can't assign it twice
        Moon.objects.select_for_update().get(pk=claim.moon_id)
        # the pick order of the round is set under this lock: two approvals can't take the same pick number
        Round.objects.select_for_update().get(pk=claim.round_id)
        if SigClaim.objects.filter(round=claim.round, moon_id=claim.moon_id).exclude(
                status=SigClaim.Status.REJECTED).exists():
            raise LeftoverError(_("This moon is claimed by a SIG."))
        if LeftoverClaim.objects.filter(moon_id=claim.moon_id, status=LeftoverClaim.Status.APPROVED).exists():
            raise LeftoverError(_("This moon has already been assigned."))
        if Allocation.objects.filter(round=claim.round, moon_id=claim.moon_id).exists():
            raise LeftoverError(_("This moon has already been assigned."))
        last_pick = Allocation.objects.filter(round=claim.round).aggregate(Max("pick_number"))["pick_number__max"] or 0
        # wish_priority 0 = not from a wish, the moon was left over and given out later
        Allocation.objects.create(
            round=claim.round, moon_id=claim.moon_id, corporation=claim.corporation,
            wish_priority=0, pick_number=last_pick + 1,
        )
        now = timezone.now()
        claim.status = LeftoverClaim.Status.APPROVED
        claim.decided_by, claim.decided_at, claim.decision_note = user, now, note[:255]
        claim.save()
        others = list(
            LeftoverClaim.objects.filter(moon_id=claim.moon_id, status=LeftoverClaim.Status.PENDING)
            .exclude(pk=claim.pk).select_related("requested_by", "corporation", "moon")
        )
        LeftoverClaim.objects.filter(pk__in=[o.pk for o in others]).update(
            status=LeftoverClaim.Status.REJECTED, decided_by=user, decided_at=now,
            decision_note=_("moon already assigned to another corp")[:255],
        )
    return others


def leftover_context(user, round_obj, eligible, blocked_ids, is_officer: bool):
    """Data for the leftover section of the round page; None when the window is closed for this round."""
    if round_obj.status != Round.Status.DONE:
        return None
    window_round = leftover_round()
    if window_round is None or window_round.pk != round_obj.pk:
        return None
    pending = list(
        LeftoverClaim.objects.filter(round=round_obj, status=LeftoverClaim.Status.PENDING)
        .select_related("moon", "corporation", "requested_by")
    )
    pending_by_moon = {}
    for claim in pending:
        # corps only see their own requests, officers see all
        if is_officer or claim.corporation in eligible:
            pending_by_moon.setdefault(claim.moon_id, []).append(claim)
    rows = [
        {"moon": moon, "pending": pending_by_moon.get(moon.pk, [])}
        for moon in leftover_moons(round_obj)
    ]
    return {
        "rows": rows,
        "corps": [c for c in eligible if c.corporation_id not in blocked_ids],
        "is_officer": is_officer,
        "approved": list(
            LeftoverClaim.objects.filter(round=round_obj, status=LeftoverClaim.Status.APPROVED)
            .select_related("moon", "corporation")
        ),
    }
