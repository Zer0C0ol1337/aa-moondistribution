"""Leftover moons: after a distribution, corps can request moons nobody got; an officer approves them."""

from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

from moondistribution.leftovers import leftover_moons, leftover_round
from moondistribution.models import Allocation, LeftoverClaim, Moon, Round
from moondistribution.tests.test_integration import IntegrationBase


class LeftoverTests(IntegrationBase):
    def setUp(self):
        """A distributed round: moon1 went to Alpha, moon2 was left over; the base class provides corps and users."""
        super().setUp()
        self.round = Round.objects.create(
            name="Moon Distribution H2/2026", status=Round.Status.DONE, distributed_at=timezone.now(),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
        )
        self.round.moons.add(self.moon1, self.moon2)
        Allocation.objects.create(
            round=self.round, moon=self.moon1, corporation=self.corp_a, wish_priority=1, pick_number=1,
        )

    def _request(self, user, corp, moon=None):
        """Corp asks for a leftover moon (default moon2); returns the response."""
        self.client.force_login(user)
        return self.client.post(
            reverse("moondistribution:leftover_request", args=[self.round.pk, (moon or self.moon2).pk]),
            {"corporation_id": corp.corporation_id}, follow=True,
        )

    def _decide(self, claim, decision, note=""):
        """Officer approves or rejects one request."""
        self.client.force_login(self.officer)
        return self.client.post(
            reverse("moondistribution:leftover_decide", args=[claim.pk]),
            {"decision": decision, "note": note}, follow=True,
        )

    def test_only_unassigned_moons_are_leftover(self):
        """moon1 was allocated, moon2 was not – only moon2 is offered."""
        self.assertEqual([m.pk for m in leftover_moons(self.round)], [self.moon2.pk])

    def test_window_open_after_distribution(self):
        """Right after the distribution the leftover window of this round is open."""
        self.assertEqual(leftover_round().pk, self.round.pk)

    def test_window_closes_when_next_round_opens(self):
        """Opening a new round closes the window – no leftover moons can be requested any more."""
        Round.objects.create(
            name="Moon Distribution H1/2027", status=Round.Status.OPEN,
            application_start=timezone.now(), application_end=timezone.now() + timedelta(days=7),
            evaluation_start=date(2026, 12, 1), evaluation_end=date(2027, 5, 31),
        )
        self.assertIsNone(leftover_round())
        self._request(self.ceo_b, self.corp_b)
        self.assertFalse(LeftoverClaim.objects.exists())

    def test_corp_request_is_pending(self):
        """A corp's request is saved as waiting for approval and nothing is assigned yet."""
        self._request(self.ceo_b, self.corp_b)
        claim = LeftoverClaim.objects.get()
        self.assertEqual(claim.status, LeftoverClaim.Status.PENDING)
        self.assertEqual(claim.corporation, self.corp_b)
        self.assertFalse(Allocation.objects.filter(moon=self.moon2, round=self.round).exists())

    def test_approval_assigns_moon(self):
        """Officer approves: the moon becomes an allocation of the round and is no longer leftover."""
        self._request(self.ceo_b, self.corp_b)
        claim = LeftoverClaim.objects.get()
        self._decide(claim, "approve")
        claim.refresh_from_db()
        self.assertEqual(claim.status, LeftoverClaim.Status.APPROVED)
        allocation = Allocation.objects.get(round=self.round, moon=self.moon2)
        self.assertEqual(allocation.corporation, self.corp_b)
        self.assertEqual(allocation.wish_priority, 0)  # not from a wish
        self.assertEqual(leftover_moons(self.round), [])

    def test_second_corp_is_rejected_after_approval(self):
        """Two corps asked for the same moon: after one approval the other request is rejected, not assigned."""
        self._request(self.ceo_b, self.corp_b)
        self._request(self.ceo_a, self.corp_a)
        claim_b = LeftoverClaim.objects.get(corporation=self.corp_b)
        claim_a = LeftoverClaim.objects.get(corporation=self.corp_a)
        self._decide(claim_b, "approve")
        claim_a.refresh_from_db()
        self.assertEqual(claim_a.status, LeftoverClaim.Status.REJECTED)
        self.assertEqual(Allocation.objects.filter(moon=self.moon2, round=self.round).count(), 1)

    def test_rejection_assigns_nothing(self):
        """Officer rejects: the moon stays unassigned and the request is closed."""
        self._request(self.ceo_b, self.corp_b)
        claim = LeftoverClaim.objects.get()
        self._decide(claim, "reject", note="not wanted")
        claim.refresh_from_db()
        self.assertEqual(claim.status, LeftoverClaim.Status.REJECTED)
        self.assertFalse(Allocation.objects.filter(moon=self.moon2, round=self.round).exists())
        self.assertEqual([m.pk for m in leftover_moons(self.round)], [self.moon2.pk])

    def test_same_request_twice_creates_one_claim(self):
        """A corp that asks twice for the same moon gets one open request, not two."""
        self._request(self.ceo_b, self.corp_b)
        self._request(self.ceo_b, self.corp_b)
        self.assertEqual(LeftoverClaim.objects.filter(corporation=self.corp_b).count(), 1)

    def test_allocated_moon_cannot_be_requested(self):
        """moon1 went to Alpha in the distribution – a request for it is refused."""
        self._request(self.ceo_b, self.corp_b, moon=self.moon1)
        self.assertFalse(LeftoverClaim.objects.exists())
