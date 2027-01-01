"""Re-running or adding a distribution must not lose data: the live round, the previous round, approved leftover moons."""

from unittest import mock

from moondistribution.leftovers import approve_leftover, leftover_moons
from moondistribution.models import Allocation, LeftoverClaim, Round
from moondistribution.tasks import distribute_round
from moondistribution.tests.test_integration import FairnessIntegrationTest


class RerunSafetyTests(FairnessIntegrationTest):
    # inherits the fixtures only; the inherited tests are run by their own class
    def _rerun(self, r):
        """Restart a distributed round the same way the 'Re-run distribution' button does (status closed, then the task)."""
        Round.objects.filter(pk=r.pk).update(status=Round.Status.CLOSED)
        with mock.patch("moondistribution.distribution.notify"):
            distribute_round(r.pk)
        r.refresh_from_db()
        self.assertEqual(r.status, Round.Status.DONE, "the re-run did not finish")
        return r

    def test_test_round_does_not_delete_live_round(self):
        """Distributing a TEST round keeps the finished live round with its allocations and scores."""
        live = self._round(ended=True)
        self._apply(live, self.corp_a, self.ceo_a, [self.moon2])
        self._distribute(live)

        test = self._round(ended=True)
        test.name = "TEST R1"
        test.save()
        self._apply(test, self.corp_b, self.ceo_b, [self.moon2])
        self._distribute(test)

        self.assertTrue(Round.objects.filter(pk=live.pk).exists())
        self.assertTrue(Allocation.objects.filter(round=live).exists())

    def test_rerun_keeps_compensation_bonus(self):
        """Re-running a round still finds the round before it, so the automatic bonus stays."""
        first = self._round(ended=True)
        self._apply(first, self.corp_a, self.ceo_a, [self.moon2])
        self._apply(first, self.corp_b, self.ceo_b, [self.moon2])
        self._distribute(first)

        second = self._round(ended=True)
        self._apply(second, self.corp_b, self.ceo_b, [self.moon2])
        second = self._distribute(second)
        self.assertEqual(second.scores.get(corporation=self.corp_b).bonus_auto, 15)

        second = self._rerun(second)
        self.assertEqual(second.scores.get(corporation=self.corp_b).bonus_auto, 15)

    def test_rerun_keeps_approved_leftover_moon(self):
        """A leftover moon approved after a distribution stays with its corp when the round is re-run."""
        r = self._round(ended=True)
        self._apply(r, self.corp_a, self.ceo_a, [self.moon1])
        r = self._distribute(r)
        self.assertEqual([m.pk for m in leftover_moons(r)], [self.moon2.pk])

        claim = LeftoverClaim.objects.create(
            round=r, moon=self.moon2, corporation=self.corp_b,
            status=LeftoverClaim.Status.PENDING, requested_by=self.ceo_b,
        )
        approve_leftover(claim, self.officer)

        r = self._rerun(r)
        self.assertTrue(
            Allocation.objects.filter(round=r, moon=self.moon2, corporation=self.corp_b).exists(),
            "the approved leftover moon must still belong to the corp after the re-run",
        )
