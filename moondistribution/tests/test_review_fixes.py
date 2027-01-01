"""Regression tests for the CrayRayner review (0.2.6): join dates kept, SIG claims block leftover approval."""

from datetime import date, timedelta
from unittest import mock

from django.contrib.auth.models import Group
from django.utils import timezone

from moondistribution.leftovers import LeftoverError, approve_leftover
from moondistribution.models import CorporationProbation, DistributionSettings, LeftoverClaim, Moon, Sig, SigClaim
from moondistribution.probation import update_join_dates
from moondistribution.tests.test_fixes_helpers import round_for_test
from moondistribution.views import _claim_rounds
from moondistribution.tests.test_integration import IntegrationBase


class JoinDateTests(IntegrationBase):
    """ESI answers about the alliance membership are stored, so a corp that left stays out."""

    def test_esi_says_not_in_alliance_clears_the_date_and_stays_out_later(self):
        """ESI says the corp left the alliance: its date is cleared, and it stays out even if ESI fails later."""
        settings = DistributionSettings.get_solo()
        settings.alliance_id = self.corp_a.alliance.alliance_id
        settings.save()
        CorporationProbation.objects.create(corporation=self.corp_a, joined_at=timezone.now() - timedelta(days=30))
        from moondistribution.probation import not_in_alliance
        with mock.patch("moondistribution.probation.fetch_join_date", return_value=None):
            stats = update_join_dates([self.corp_a])
        self.assertEqual(stats["left"], [self.corp_a.corporation_id])
        self.assertIsNone(CorporationProbation.objects.get(corporation=self.corp_a).joined_at)
        with mock.patch("moondistribution.probation.fetch_join_date", side_effect=ConnectionError("ESI down")):
            update_join_dates([self.corp_a])
        self.assertEqual(not_in_alliance([self.corp_a]), {self.corp_a.corporation_id})


class SigLeftoverTests(IntegrationBase):
    """A moon claimed by a SIG is not handed out as a leftover."""

    def test_leftover_approval_is_refused_while_a_sig_claims_the_moon(self):
        rnd = round_for_test("Leftover round", status="done")
        moon = Moon.objects.create(name="R-ARKN I - Moon 9", rarity="R32")
        rnd.moons.add(moon)
        group = Group.objects.create(name="SIG G-9")
        sig = Sig.objects.create(group=group, name="G-9")
        SigClaim.objects.create(round=rnd, sig=sig, moon=moon, reason="reserved", requested_by=self.ceo_a)
        claim = LeftoverClaim.objects.create(
            round=rnd, moon=moon, corporation=self.corp_b, requested_by=self.ceo_b,
            status=LeftoverClaim.Status.PENDING,
        )
        with self.assertRaises(LeftoverError):
            approve_leftover(claim, self.ceo_a)
        claim.refresh_from_db()
        self.assertEqual(claim.status, LeftoverClaim.Status.PENDING)


class SigRoundListTests(IntegrationBase):
    """Rounds waiting for the distribution stay on the SIG page; distributed rounds leave it."""

    def test_closed_round_is_listed_and_done_round_is_not(self):
        closed = round_for_test("Closed round", status="closed")
        done = round_for_test("Done round", status="done")
        listed = set(_claim_rounds().values_list("pk", flat=True))
        self.assertIn(closed.pk, listed)
        self.assertNotIn(done.pk, listed)


class RoundBannerTests(IntegrationBase):
    """The banner and the re-run button match the state of a closed round."""

    def _page(self, approved):
        from django.urls import reverse
        rnd = round_for_test("Banner round", status="closed")
        rnd.distribution_approved = approved
        rnd.save()
        self.client.force_login(self.officer)
        return self.client.get(reverse("moondistribution:round_detail", args=[rnd.pk])).content.decode()

    def test_waiting_round_does_not_claim_the_distribution_runs(self):
        """Closed but not approved: the waiting text, no running text."""
        html = self._page(approved=False)
        self.assertIn("waiting for your approval", html)
        self.assertNotIn("the distribution is running", html)

    def test_running_distribution_has_no_re_run_button(self):
        """Approved and running: the running text and no 're-run' button."""
        html = self._page(approved=True)
        self.assertIn("the distribution is running", html)
        self.assertIn("Distribution running", html)
        self.assertNotIn("Re-run distribution", html)

