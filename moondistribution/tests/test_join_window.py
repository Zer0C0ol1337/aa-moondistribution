"""Counting only from a corp's join date on (no data from before it joined the alliance)."""

import io
from datetime import date, datetime, timezone as dt_timezone

from allianceauth.eveonline.models import EveCorporationInfo
from django.test import TestCase

from moondistribution import distribution, probation
from moondistribution.models import CorporationProbation, PapEntry, Round
from moondistribution.pap_import import PapImportError, import_pap


class CountingStartTests(TestCase):
    def test_daily_data_starts_on_the_join_day(self):
        self.assertEqual(probation.counting_start(date(2026, 8, 15), date(2026, 6, 1)), date(2026, 8, 15))

    def test_monthly_data_starts_with_the_first_full_month_after_the_join(self):
        self.assertEqual(probation.counting_start(date(2026, 8, 15), date(2026, 6, 1), monthly=True), date(2026, 9, 1))

    def test_join_on_the_first_counts_that_month(self):
        self.assertEqual(probation.counting_start(date(2026, 8, 1), date(2026, 6, 1), monthly=True), date(2026, 8, 1))

    def test_never_before_the_window_start(self):
        self.assertEqual(probation.counting_start(date(2025, 1, 10), date(2026, 6, 1)), date(2026, 6, 1))

    def test_unknown_join_keeps_the_whole_window(self):
        self.assertEqual(probation.counting_start(None, date(2026, 6, 1), monthly=True), date(2026, 6, 1))

    def test_datetime_join_is_used_by_its_date(self):
        joined = datetime(2026, 8, 15, 23, 30, tzinfo=dt_timezone.utc)
        self.assertEqual(probation.counting_start(joined, date(2026, 6, 1)), date(2026, 8, 15))


class CollectPerStartTests(TestCase):
    def test_each_start_day_is_collected_once_and_merged(self):
        calls = []

        def collect(ids, day):
            calls.append((sorted(ids), day))
            return {cid: cid * 10 for cid in ids}

        starts = {1: date(2026, 6, 1), 2: date(2026, 8, 15), 3: date(2026, 6, 1)}
        merged = distribution._collect_per_start([1, 2, 3], starts, collect)
        self.assertEqual(merged, {1: 10, 2: 20, 3: 30})
        self.assertEqual(sorted(calls), [([1, 3], date(2026, 6, 1)), ([2], date(2026, 8, 15))])


class PapJoinDateTests(TestCase):
    def setUp(self):
        self.round = Round.objects.create(
            name="Moon Distribution H2/2026", application_start=datetime(2026, 6, 1, tzinfo=dt_timezone.utc),
            application_end=datetime(2026, 7, 1, tzinfo=dt_timezone.utc),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
        )
        self.joined = EveCorporationInfo.objects.create(
            corporation_id=98100001, corporation_name="New Corp", corporation_ticker="NEW1",
            member_count=5, ceo_id=5101,
        )
        self.old = EveCorporationInfo.objects.create(
            corporation_id=98100002, corporation_name="Old Corp", corporation_ticker="OLD1",
            member_count=5, ceo_id=5102,
        )

    def _csv(self, rows):
        lines = ["month,corp,pap"] + [f"{m},{c},{p}" for m, c, p in rows]
        return io.StringIO("\n".join(lines) + "\n")

    def test_pap_before_the_join_month_is_not_counted(self):
        CorporationProbation.objects.create(
            corporation=self.joined, joined_at=datetime(2026, 8, 15, 12, tzinfo=dt_timezone.utc),
        )
        rows = [("2026-06", "New Corp", 10), ("2026-08", "New Corp", 5), ("2026-09", "New Corp", 7)]
        res = import_pap(self.round, self._csv(rows))
        self.assertEqual(PapEntry.objects.get(round=self.round, corporation=self.joined).pap, 7)
        self.assertEqual(res["unknown_join"], [])

    def test_unknown_join_date_counts_all_months_and_is_reported(self):
        rows = [("2026-06", "Old Corp", 10), ("2026-07", "Old Corp", 5)]
        res = import_pap(self.round, self._csv(rows))
        self.assertEqual(PapEntry.objects.get(round=self.round, corporation=self.old).pap, 15)
        self.assertEqual(res["unknown_join"], ["Old Corp"])

    def test_file_without_month_column_is_refused(self):
        with self.assertRaises(PapImportError):
            import_pap(self.round, io.StringIO("corp,pap\nOld Corp,10\n"))
