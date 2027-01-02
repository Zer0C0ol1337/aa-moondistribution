"""0.2.5: activity period in months, unassigned wishes with reasons, My Moons handovers."""

from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from moondistribution.distribution import unassigned_wishes
from moondistribution.forms import RoundPeriodForm, apply_activity_window
from moondistribution.handover import handover_rows
from moondistribution.models import Allocation, Application, ApplicationWish, DistributionSettings, MoonHandover, Round
from moondistribution.tests.test_integration import IntegrationBase


class ActivityPeriodTests(IntegrationBase):
    def test_six_months_end_at_application_end(self):
        """The window ends at the end of applications and reaches back about six months."""
        round_obj = Round(application_end=timezone.make_aware(timezone.datetime(2026, 12, 31, 14, 48)))
        apply_activity_window(round_obj, 6)
        self.assertEqual(round_obj.evaluation_end, date(2026, 12, 31))
        self.assertEqual(round_obj.evaluation_end - round_obj.evaluation_start, timedelta(days=183))

    def test_period_form_changes_only_the_window(self):
        """Editing a distributed round: only the period is saved, the stored window follows the new month count."""
        round_obj = Round.objects.create(
            name="Moon Distribution Test", status=Round.Status.DONE,
            application_end=timezone.now(), evaluation_start=date(2026, 12, 15), evaluation_end=date(2026, 12, 31),
        )
        form = RoundPeriodForm({"evaluation_months": 6}, instance=round_obj)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        round_obj.refresh_from_db()
        self.assertEqual(round_obj.evaluation_start, round_obj.evaluation_end - timedelta(days=183))


class UnassignedWishTests(IntegrationBase):
    def setUp(self):
        """A distributed round: moon1 went to Alpha, moon2 was requested by Bravo but not granted."""
        super().setUp()
        self.round = Round.objects.create(
            name="Moon Distribution Test", status=Round.Status.DONE, distributed_at=timezone.now(),
            application_end=timezone.now(), evaluation_start=date(2026, 6, 30), evaluation_end=date(2026, 12, 31),
        )
        self.round.moons.add(self.moon1, self.moon2)
        Allocation.objects.create(
            round=self.round, moon=self.moon1, corporation=self.corp_a, wish_priority=1, pick_number=1,
        )
        self.app_b = Application.objects.create(round=self.round, corporation=self.corp_b, submitted_by=self.ceo_b)
        ApplicationWish.objects.create(application=self.app_b, moon=self.moon2, priority=1)

    def test_not_granted_wish_has_a_reason(self):
        """A wish on a pool moon that nobody got is listed with the generic reason."""
        rows = unassigned_wishes(self.round)
        self.assertEqual([(r["moon"].pk, r["corporation"].pk) for r in rows], [(self.moon2.pk, self.corp_b.pk)])
        self.assertIn("not granted", rows[0]["reason"])

    def test_wish_outside_the_pool_is_listed(self):
        """A wish on a moon that is not in the round's moon list is listed, not dropped."""
        self.round.moons.remove(self.moon2)
        rows = unassigned_wishes(self.round)
        self.assertEqual(len(rows), 1)
        self.assertIn("not in this round", rows[0]["reason"])

    def test_r64_excluded_by_setting_is_listed(self):
        """R64 moons left out by the setting show that reason."""
        settings = DistributionSettings.get_solo()
        settings.exclude_r64 = True
        settings.save()
        ApplicationWish.objects.create(application=self.app_b, moon=self.moon_r64, priority=2)
        self.round.moons.add(self.moon_r64)
        reasons = {r["moon"].pk: r["reason"] for r in unassigned_wishes(self.round)}
        self.assertIn("R64", reasons[self.moon_r64.pk])


class MyMoonsTests(IntegrationBase):
    def setUp(self):
        """moon1 belongs to Alpha and goes to Bravo; moon2 belongs to Bravo and stays there."""
        super().setUp()
        self.moon1.owner_corporation = self.corp_a
        self.moon1.save()
        self.moon2.owner_corporation = self.corp_b
        self.moon2.save()
        self.round = Round.objects.create(
            name="Moon Distribution Test", status=Round.Status.DONE, distributed_at=timezone.now(),
            application_end=timezone.now(), evaluation_start=date(2026, 6, 30), evaluation_end=date(2026, 12, 31),
        )
        Allocation.objects.create(round=self.round, moon=self.moon1, corporation=self.corp_b, wish_priority=1, pick_number=1)
        Allocation.objects.create(round=self.round, moon=self.moon2, corporation=self.corp_b, wish_priority=2, pick_number=2)

    def test_receiver_sees_new_and_stays(self):
        """Bravo: moon1 must be transferred to it (confirmable), moon2 stays with it."""
        rows = handover_rows([self.corp_b], self.round)
        status = {r["moon"].pk: (r["status"], r["can_confirm"], r["side"]) for r in rows}
        self.assertEqual(status[self.moon1.pk][1:], (True, "receive"))
        self.assertEqual(status[self.moon2.pk][1:], (False, "receive"))
        self.assertIn("stays", status[self.moon2.pk][0])

    def test_giver_sees_must_be_given_up(self):
        """Alpha owns moon1 today and it goes to Bravo: Alpha sees the moon to hand over."""
        rows = handover_rows([self.corp_a], self.round)
        self.assertEqual([(r["moon"].pk, r["side"]) for r in rows], [(self.moon1.pk, "give")])
        self.assertIn("given up", rows[0]["status"])

    def test_receiver_confirms_handover(self):
        """Bravo confirms moon1: a handover is stored and the row shows it as done."""
        self.client.force_login(self.ceo_b)
        self.client.post(reverse("moondistribution:handover_confirm", args=[self.round.pk, self.moon1.pk]))
        self.assertTrue(MoonHandover.objects.filter(round=self.round, moon=self.moon1).exists())
        rows = handover_rows([self.corp_b], self.round)
        self.assertFalse(next(r for r in rows if r["moon"].pk == self.moon1.pk)["can_confirm"])

    def test_other_corp_cannot_confirm(self):
        """Alpha is the giving corp: it may not confirm the receipt."""
        self.client.force_login(self.ceo_a)
        self.client.post(reverse("moondistribution:handover_confirm", args=[self.round.pk, self.moon1.pk]))
        self.assertFalse(MoonHandover.objects.exists())

    def test_my_moons_page_renders(self):
        """The My Moons page loads for a CEO and shows the round."""
        self.client.force_login(self.ceo_b)
        response = self.client.get(reverse("moondistribution:my_moons"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Moon Distribution Test")


class MyMoonsOfficerTests(MyMoonsTests):
    """Officers see every alliance corp on My Moons, not only their own."""

    def test_officer_sees_all_corporations(self):
        """The officer page lists rows of both corps (Alpha gives, Bravo receives)."""
        self.client.force_login(self.officer)
        response = self.client.get(reverse("moondistribution:my_moons"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alpha Corp")
        self.assertContains(response, "Bravo Corp")
        self.assertContains(response, "officer view")


class ApprovalGateTests(IntegrationBase):
    """A closed round waits for the officer's approval; only then the distribution starts."""

    def _ended_round(self):
        """An open round whose application time is over, with both moons in the pool."""
        now = timezone.now()
        round_obj = Round.objects.create(
            name="Moon Distribution Gate", status=Round.Status.OPEN,
            application_start=now - timedelta(days=7), application_end=now - timedelta(minutes=1),
            evaluation_start=date(2026, 6, 30), evaluation_end=date(2026, 12, 31),
        )
        round_obj.moons.set([self.moon1, self.moon2])
        # one application with a wish, so that the distribution has something to hand out
        app = Application.objects.create(round=round_obj, corporation=self.corp_b, submitted_by=self.ceo_b)
        ApplicationWish.objects.create(application=app, moon=self.moon2, priority=1)
        return round_obj

    def test_closed_round_waits_for_approval(self):
        """Closing applications does not distribute; the round stays closed until approved."""
        from moondistribution.tasks import process_rounds
        round_obj = self._ended_round()
        process_rounds()
        round_obj.refresh_from_db()
        self.assertEqual(round_obj.status, Round.Status.CLOSED)
        self.assertFalse(round_obj.distribution_approved)

    def test_approval_starts_distribution(self):
        """The officer's approval sets the flag and queues the distribution for this round."""
        from unittest.mock import patch
        from moondistribution.tasks import process_rounds
        round_obj = self._ended_round()
        process_rounds()
        self.client.force_login(self.officer)
        with patch("moondistribution.views.distribute_round.delay") as queued:
            self.client.post(reverse("moondistribution:round_approve", args=[round_obj.pk]))
        round_obj.refresh_from_db()
        self.assertTrue(round_obj.distribution_approved)
        queued.assert_called_once_with(round_obj.pk)

    def test_redistribute_refused_before_approval(self):
        """A closed round that was not approved cannot be distributed through 'Redistribute'."""
        from moondistribution.tasks import process_rounds
        round_obj = self._ended_round()
        process_rounds()
        self.client.force_login(self.officer)
        self.client.post(reverse("moondistribution:round_redistribute", args=[round_obj.pk]))
        round_obj.refresh_from_db()
        self.assertEqual(round_obj.status, Round.Status.CLOSED)

    def test_redistribute_clears_an_earlier_approval(self):
        """An approval from an earlier run does not carry over: redistribute asks for a new one and queues nothing."""
        from unittest.mock import patch
        from moondistribution.tasks import process_rounds
        round_obj = self._ended_round()
        process_rounds()
        Round.objects.filter(pk=round_obj.pk).update(status=Round.Status.DONE, distribution_approved=True)
        self.client.force_login(self.officer)
        with patch("moondistribution.views.distribute_round.delay") as queued:
            self.client.post(reverse("moondistribution:round_redistribute", args=[round_obj.pk]))
        round_obj.refresh_from_db()
        self.assertEqual(round_obj.status, Round.Status.CLOSED)
        self.assertFalse(round_obj.distribution_approved)
        queued.assert_not_called()

    def test_redistribute_of_unapproved_done_round_does_not_run(self):
        """A finished round without approval (e.g. from 0.2.4) is closed again and waits; nothing is queued."""
        from unittest.mock import patch
        from moondistribution.tasks import process_rounds
        round_obj = self._ended_round()
        process_rounds()
        Round.objects.filter(pk=round_obj.pk).update(status=Round.Status.DONE, distribution_approved=False)
        self.client.force_login(self.officer)
        with patch("moondistribution.views.distribute_round.delay") as queued:
            self.client.post(reverse("moondistribution:round_redistribute", args=[round_obj.pk]))
        round_obj.refresh_from_db()
        self.assertEqual(round_obj.status, Round.Status.CLOSED)
        queued.assert_not_called()


class EsiOperationsTests(TestCase):
    """The ESI client must load the character operation used for the CEO name."""

    def test_character_operation_is_loaded(self):
        from unittest.mock import patch
        import moondistribution.probation as probation
        probation._esi = None
        with patch("esi.openapi_clients.ESIClientProvider") as provider:
            probation._esi_client()
        ops = provider.call_args.kwargs["operations"]
        self.assertIn("GetCharactersCharacterId", ops)
        self.assertIn("GetCorporationsCorporationIdAlliancehistory", ops)
        probation._esi = None


class PapAndOfficerConfirmTests(IntegrationBase):
    """PAP can be imported into a distributed round; officers may confirm any handover."""

    def setUp(self):
        """A distributed round in which moon1 goes to Bravo, which is not the officer's corp."""
        super().setUp()
        self.round = Round.objects.create(
            name="Moon Distribution Officer", status=Round.Status.DONE, distributed_at=timezone.now(),
            application_end=timezone.now(), evaluation_start=date(2026, 6, 30), evaluation_end=date(2026, 12, 31),
        )
        Allocation.objects.create(round=self.round, moon=self.moon1, corporation=self.corp_b, wish_priority=1, pick_number=1)

    def test_officer_can_confirm_handover_of_any_corp(self):
        """An officer confirms the handover even for a corp that is not theirs."""
        self.client.force_login(self.officer)
        self.client.post(reverse("moondistribution:handover_confirm", args=[self.round.pk, self.moon1.pk]))
        self.assertTrue(MoonHandover.objects.filter(round=self.round, moon=self.moon1).exists())

    def test_pap_import_allowed_for_done_round(self):
        """The import view accepts a distributed round: without a file it asks for one instead of refusing."""
        self.round.status = Round.Status.DONE
        self.round.save(update_fields=["status"])
        self.client.force_login(self.officer)
        response = self.client.post(
            reverse("moondistribution:round_pap_import", args=[self.round.pk]), {}, follow=True,
        )
        self.assertContains(response, "Please choose a statistics CSV file.")
        self.assertNotContains(response, "anymore")
        page = self.client.get(reverse("moondistribution:round_detail", args=[self.round.pk]))
        self.assertContains(page, "Import PAP")


class RankingSortTests(IntegrationBase):
    """The ranking can be sorted by corporation name."""

    def test_ranking_table_is_sortable_by_corporation(self):
        """The ranking table carries the sortable marker and the corporation header is sortable."""
        round_obj = self._round(status=Round.Status.DONE)
        self.client.force_login(self.officer)
        page = self.client.get(reverse("moondistribution:round_detail", args=[round_obj.pk])).content.decode()
        self.assertIn('md-sortable', page)
        self.assertIn('<th data-sort="text">', page)
