"""Reproductions for GitHub issue #1, items 4 and 5 (moons, zKillboard). Fixed in 0.2.6; kept as regression tests."""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import requests
from django.utils import timezone

from allianceauth.eveonline.models import EveCorporationInfo

from moondistribution.models import Allocation, ApplicationWish, Application, DistributionSettings, Moon, Round
from moondistribution.providers import sync_moons_from_corptools
from moondistribution.tasks import distribute_round, process_rounds
from moondistribution.tests.test_integration import IntegrationBase


class _FakeQuerySet(list):
    """Stands in for the Corptools queryset: select_related() returns the same rows."""

    def select_related(self, *args):
        return self


def _structure(structure_id, moon_name, corp):
    """A refinery as Corptools shows it, with the moon it sits on."""
    return SimpleNamespace(
        structure_id=structure_id,
        name=f"Refinery {structure_id}",
        closest_celestial=SimpleNamespace(celestial_name=moon_name),
        system_name=SimpleNamespace(name="R-ARKN"),
        corporation=SimpleNamespace(corporation=corp),
    )


class MoonSyncDuplicateTests(IntegrationBase):
    """Item 4: a moon that already exists from a pasted sheet must not get a second entry from the sync."""

    def test_sync_does_not_duplicate_a_pasted_moon_and_keeps_r64_excluded(self):
        settings = DistributionSettings.get_solo()
        settings.alliance_id = self.corp_a.alliance.alliance_id
        settings.save()
        # the moon was pasted from a sheet first: rarity R64, no refinery yet
        pasted = Moon.objects.create(name="R-ARKN III - Moon 7", rarity="R64")

        fake = _FakeQuerySet([_structure(990001, "R-ARKN III - Moon 7", self.corp_a)])
        with mock.patch("corptools.models.Structure.objects.filter", return_value=fake):
            sync_moons_from_corptools()

        same_name = Moon.objects.filter(name="R-ARKN III - Moon 7")
        self.assertEqual(same_name.count(), 1, "the sync created a second entry for the same moon")
        pasted.refresh_from_db()
        self.assertEqual(pasted.rarity, "R64", "the pasted rarity must not be lost")


class SyncRarityTests(IntegrationBase):
    """Item 4, second part: the entry created by the sync must not lose the R64 exclusion."""

    def test_sync_entry_keeps_r64_from_sheet(self):
        settings = DistributionSettings.get_solo()
        settings.alliance_id = self.corp_a.alliance.alliance_id
        settings.exclude_r64 = True
        settings.save()
        Moon.objects.create(name="R-ARKN III - Moon 8", rarity="R64")
        fake = _FakeQuerySet([_structure(990002, "R-ARKN III - Moon 8", self.corp_a)])
        with mock.patch("corptools.models.Structure.objects.filter", return_value=fake):
            sync_moons_from_corptools()
        for moon in Moon.objects.filter(name="R-ARKN III - Moon 8"):
            self.assertEqual(moon.rarity, "R64", f"moon {moon.pk} (structure {moon.structure_id}) lost its rarity")


class ZkillboardOutcomeTests(IntegrationBase):
    """Item 5: a failed zKillboard request changes who wins the moon in the same round."""

    def _zkill_response(self, corp_id, kills, months_payload=None):
        today = date.today()
        payload = months_payload if months_payload is not None else {
            "0": {"year": today.year, "month": today.month, "shipsDestroyed": kills},
        }
        response = mock.Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"months": payload}
        return response

    def _distribute_with_zkill(self, corp_a_fails):
        """Two corps want the same moon; corp_b applied first, so with equal scores corp_b would win the tie."""
        settings = DistributionSettings.get_solo()
        settings.weight_pvp = 30
        settings.save()
        r = Round.objects.create(
            name="H1 pvp", application_start=timezone.now() - timedelta(days=7),
            application_end=timezone.now() - timedelta(minutes=1),
            evaluation_start=date.today() - timedelta(days=182), evaluation_end=date.today(),
            status=Round.Status.OPEN, distribution_approved=True,
        )
        r.moons.set([self.moon1])
        app_b = Application.objects.create(round=r, corporation=self.corp_b, submitted_by=self.ceo_b)
        ApplicationWish.objects.create(application=app_b, moon=self.moon1, priority=1)
        app_a = Application.objects.create(round=r, corporation=self.corp_a, submitted_by=self.ceo_a)
        ApplicationWish.objects.create(application=app_a, moon=self.moon1, priority=1)

        def fake_get(url, **kwargs):
            if f"corporationID/{self.corp_a.corporation_id}/" in url:
                if corp_a_fails:
                    raise requests.ConnectionError("zKillboard down")
                return self._zkill_response(self.corp_a.corporation_id, kills=5000)
            return self._zkill_response(self.corp_b.corporation_id, kills=10)

        with mock.patch("moondistribution.providers.requests.get", side_effect=fake_get), \
                mock.patch("moondistribution.providers.time.sleep"), \
                mock.patch("moondistribution.distribution.notify"), \
                mock.patch.object(distribute_round, "delay", side_effect=distribute_round):
            process_rounds()
        r.refresh_from_db()
        winner = Allocation.objects.filter(round=r, moon=self.moon1).values_list("corporation__corporation_id", flat=True).first()
        return r, winner

    def test_failed_zkill_request_stops_the_round(self):
        """With zKillboard up, corp_a's kills win the moon. With corp_a's request failing, the round must not be
        distributed on a missing count: it stays closed with the error, and no moon is handed out."""
        r, winner_up = self._distribute_with_zkill(corp_a_fails=False)
        self.assertEqual(winner_up, self.corp_a.corporation_id)

        Allocation.objects.all().delete()
        Round.objects.all().delete()
        r, winner_down = self._distribute_with_zkill(corp_a_fails=True)
        r.refresh_from_db()
        self.assertEqual(r.status, Round.Status.CLOSED, "the round must wait for a re-run")
        self.assertIn("zKillboard", r.last_error)
        self.assertIsNone(winner_down, "no moon may be handed out while a PvP count is missing")

    def test_200_without_months_is_flagged_as_error(self):
        """A 200 answer without a 'months' key is an error, not a count of zero."""
        from moondistribution.providers import collect_pvp

        broken = mock.Mock()
        broken.raise_for_status.return_value = None
        broken.json.return_value = {"error": "rate limited"}
        with mock.patch("moondistribution.providers.requests.get", return_value=broken), \
                mock.patch("moondistribution.providers.time.sleep"):
            kills, errors = collect_pvp([self.corp_a.corporation_id], date.today() - timedelta(days=30), date.today())
        self.assertIn(self.corp_a.corporation_id, errors, "an answer without 'months' should be flagged")

    def test_answer_without_months_and_without_error_is_zero(self):
        """No 'months' and no error text: the corp has no kills in the stats, a real zero."""
        from moondistribution.providers import collect_pvp

        no_kills = mock.Mock()
        no_kills.raise_for_status.return_value = None
        no_kills.json.return_value = {}
        with mock.patch("moondistribution.providers.requests.get", return_value=no_kills), \
                mock.patch("moondistribution.providers.time.sleep"):
            kills, errors = collect_pvp([self.corp_a.corporation_id], date.today() - timedelta(days=30), date.today())
        self.assertEqual(kills[self.corp_a.corporation_id], 0)
        self.assertNotIn(self.corp_a.corporation_id, errors)

    def test_empty_months_is_a_real_zero_without_error(self):
        """'months': {} is a corp without kills: zero, and no error."""
        from moondistribution.providers import collect_pvp

        empty = self._zkill_response(self.corp_a.corporation_id, kills=0, months_payload={})
        with mock.patch("moondistribution.providers.requests.get", return_value=empty), \
                mock.patch("moondistribution.providers.time.sleep"):
            kills, errors = collect_pvp([self.corp_a.corporation_id], date.today() - timedelta(days=30), date.today())
        self.assertEqual(kills[self.corp_a.corporation_id], 0)
        self.assertNotIn(self.corp_a.corporation_id, errors)
