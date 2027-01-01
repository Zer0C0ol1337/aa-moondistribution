"""Regression tests for GitHub issue #1 fixes in 0.2.6 (PAP import, parallel rounds)."""

import io
from datetime import date, timedelta

from django.utils import timezone

from moondistribution.forms import RoundForm
from moondistribution.models import Moon, Round
from moondistribution.pap_import import PapImportError, import_pap
from moondistribution.tests.test_integration import IntegrationBase


def _round(name, status=Round.Status.DRAFT):
    """A round with the dates the model requires."""
    now = timezone.now()
    return Round.objects.create(
        name=name, application_start=now - timedelta(days=1), application_end=now + timedelta(days=6),
        evaluation_start=date.today() - timedelta(days=182), evaluation_end=date.today(), status=status,
    )


def _csv(*rows):
    return io.StringIO("corp,month,pap\n" + "\n".join(rows) + "\n")


class PapParsingTests(IntegrationBase):
    """PAP cells: a decimal comma or a thousands separator is an error, not a silent 0."""

    def setUp(self):
        super().setUp()
        self.round = _round("PAP round")
        self.name = self.corp_a.corporation_name

    def test_decimal_comma_is_rejected(self):
        with self.assertRaises(PapImportError):
            import_pap(self.round, _csv(f"{self.name},2026-01,12,5"), replace=True)

    def test_thousands_separator_is_rejected(self):
        with self.assertRaises(PapImportError):
            import_pap(self.round, _csv(f'{self.name},2026-01,"1,234"'), replace=True)

    def test_negative_pap_is_rejected(self):
        with self.assertRaises(PapImportError):
            import_pap(self.round, _csv(f"{self.name},2026-01,-3"), replace=True)

    def test_plain_number_is_imported(self):
        import_pap(self.round, _csv(f"{self.name},2026-01,12.5"), replace=True)
        from moondistribution.models import PapEntry
        self.assertEqual(PapEntry.objects.get(round=self.round, corporation=self.corp_a).pap, 12.5)


class PapOverwriteTests(IntegrationBase):
    """Overwrite replaces all PAP of the round: a corp missing from the new file loses its old PAP."""

    def test_overwrite_drops_corps_missing_from_the_file(self):
        from moondistribution.models import PapEntry
        rnd = _round("PAP overwrite")
        import_pap(rnd, _csv(f"{self.corp_a.corporation_name},2026-01,10", f"{self.corp_b.corporation_name},2026-01,20"), replace=True)
        import_pap(rnd, _csv(f"{self.corp_a.corporation_name},2026-01,11"), replace=True)
        self.assertEqual(PapEntry.objects.get(round=rnd, corporation=self.corp_a).pap, 11)
        self.assertFalse(PapEntry.objects.filter(round=rnd, corporation=self.corp_b).exists())


class ParallelRoundTests(IntegrationBase):
    """A moon can be in one open or closed round at a time."""

    def test_moon_in_open_round_is_refused_in_a_second_round(self):
        moon = Moon.objects.create(name="R-ARKN I - Moon 1", rarity="R32")
        first = _round("Round one", Round.Status.OPEN)
        first.moons.add(moon)
        form = RoundForm(data={"name": "Round two", "moons": [moon.pk], "evaluation_months": 6})
        form.is_valid()
        self.assertIn("moons", form.errors, "the second round must not take a moon that is still in round one")

    def test_moon_in_a_done_round_can_be_used_again(self):
        moon = Moon.objects.create(name="R-ARKN I - Moon 2", rarity="R32")
        old = _round("Old round", Round.Status.DONE)
        old.moons.add(moon)
        form = RoundForm(data={"name": "New round", "moons": [moon.pk], "evaluation_months": 6})
        form.is_valid()
        self.assertNotIn("moons", form.errors)
