"""PAP from the statistics CSV.

The CSV has the columns fat, pap and fat_pap. FAT goes to the fleet value as before; PAP are stored as PapEntry
and added to the fleet value of the round (test and live rounds alike). import_pap_csv imports them into one round.
"""

import csv
import os
import tempfile
from datetime import date, timedelta

from allianceauth.eveonline.models import EveCorporationInfo
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from moondistribution.distribution import pap_for_round
from moondistribution.models import ImportedStat, PapEntry, Round

FIELDS = ["month", "corp", "ticker", "pilots", "fat", "pap", "fat_pap", "kills", "left_alliance"]


class PapImportTests(TestCase):
    def setUp(self):
        self.corp = EveCorporationInfo.objects.create(
            corporation_id=98000001, corporation_name="Abyssal Echoes", corporation_ticker="EKKOS",
            member_count=11, ceo_id=5001,
        )
        self.test_round = Round.objects.create(
            name="TEST R1", application_start=timezone.now(), application_end=timezone.now() + timedelta(days=7),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
        )
        self.live_round = Round.objects.create(
            name="Moon Distribution H2/2026", application_start=timezone.now(),
            application_end=timezone.now() + timedelta(days=7),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
        )

    def _csv(self, rows):
        """Write rows to a temporary CSV file and return its path."""
        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        self.addCleanup(os.remove, path)
        return path

    def _rows(self):
        return [
            {"month": "2026-06", "corp": "Abyssal Echoes", "ticker": "EKKOS", "pilots": 11, "fat": 132, "pap": 51,
             "fat_pap": 183, "kills": 259, "left_alliance": ""},
            {"month": "2026-07", "corp": "Abyssal Echoes", "ticker": "EKKOS", "pilots": 11, "fat": 10, "pap": 4,
             "fat_pap": 14, "kills": 3, "left_alliance": ""},
        ]

    def _quiet(self):
        return open(os.devnull, "w")

    def test_stats_import_keeps_fat_and_stores_pap_separately(self):
        """The test import stores FAT as fleet value and the PAP sum as its own entry."""
        call_command("import_stats_csv", self._csv(self._rows()), prefix="TEST R", stdout=self._quiet())
        stat = ImportedStat.objects.get(round=self.test_round, corporation=self.corp)
        self.assertEqual(stat.fleet, 132 + 10)
        self.assertEqual(PapEntry.objects.get(round=self.test_round, corporation=self.corp).pap, 51 + 4)

    def test_pap_import_into_live_round(self):
        """import_pap_csv adds the PAP sum to a live round and leaves its ImportedStat values alone."""
        call_command("import_pap_csv", self._csv(self._rows()), round="Moon Distribution H2/2026", stdout=self._quiet())
        self.assertEqual(PapEntry.objects.get(round=self.live_round, corporation=self.corp).pap, 55)
        self.assertFalse(ImportedStat.objects.filter(round=self.live_round).exists())

    def test_pap_are_used_for_the_fleet_value(self):
        """pap_for_round gives the PAP per corp id, which the distribution adds to the fleet value."""
        PapEntry.objects.create(round=self.live_round, corporation=self.corp, pap=55)
        self.assertEqual(pap_for_round(self.live_round), {98000001: 55})

    def test_second_import_needs_replace(self):
        """A round that already has PAP is only overwritten with --replace."""
        path = self._csv(self._rows())
        call_command("import_pap_csv", path, round="Moon Distribution H2/2026", stdout=self._quiet())
        with self.assertRaises(CommandError):
            call_command("import_pap_csv", path, round="Moon Distribution H2/2026", stdout=self._quiet())
        call_command("import_pap_csv", path, round="Moon Distribution H2/2026", replace=True, stdout=self._quiet())
        self.assertEqual(PapEntry.objects.filter(round=self.live_round).count(), 1)

    def test_clear_removes_pap(self):
        """--clear removes the imported PAP of the round again."""
        call_command("import_pap_csv", self._csv(self._rows()), round="Moon Distribution H2/2026", stdout=self._quiet())
        call_command("import_pap_csv", round="Moon Distribution H2/2026", clear=True, stdout=self._quiet())
        self.assertFalse(PapEntry.objects.filter(round=self.live_round).exists())

    def test_unknown_round_is_refused(self):
        """The round name must match exactly."""
        with self.assertRaises(CommandError):
            call_command("import_pap_csv", self._csv(self._rows()), round="Moon Distribution H1/2026", stdout=self._quiet())
