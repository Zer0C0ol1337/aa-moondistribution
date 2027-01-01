"""Regression tests for the CrayRayner review: Excel template (sheet order, header row, submitter) and percent values."""

from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from openpyxl import Workbook

from moondistribution.excel_template import read_template
from moondistribution.rarity import parse_percent
from moondistribution.tests.test_fixes_helpers import round_for_test
from moondistribution.tests.test_integration import IntegrationBase


class PercentTests(SimpleTestCase):
    """A plain number is a percentage; only a decimal value can be a scan fraction."""

    def test_plain_number_is_percent(self):
        self.assertEqual(parse_percent("1"), 1.0)
        self.assertEqual(parse_percent("24"), 24.0)

    def test_decimal_fraction_is_scaled(self):
        self.assertEqual(parse_percent("0.30"), 30.0)
        self.assertEqual(parse_percent("0,30"), 30.0)

    def test_explicit_percent_is_not_scaled(self):
        self.assertEqual(parse_percent("24,5 %"), 24.5)
        self.assertEqual(parse_percent("1%"), 1.0)

    def test_one_point_zero_is_fraction(self):
        self.assertEqual(parse_percent("1.0"), 100.0)


class TemplateSheetTests(TestCase):
    """The moon sheet is found even if the meta sheet is the first tab; the header row is searched."""

    def _upload(self, round_pk, meta_first=True, header_row=6):
        wb = Workbook()
        moons = wb.active
        moons.title = "Moons"
        moons["B3"] = "[ABC]"
        moons.cell(row=header_row, column=1, value="Mark")
        moons.cell(row=header_row, column=8, value="ID")
        moons.cell(row=header_row + 1, column=1, value="x")
        moons.cell(row=header_row + 1, column=8, value=1234)
        meta = wb.create_sheet("meta")
        meta["A1"] = "round"
        meta["B1"] = round_pk
        if meta_first:
            wb.move_sheet("meta", offset=-1)
        buffer = BytesIO()
        wb.save(buffer)
        return SimpleUploadedFile("template.xlsx", buffer.getvalue())

    def test_moon_sheet_is_found_when_meta_is_first(self):
        rnd = round_for_test("Template round")
        data = read_template(self._upload(rnd.pk, meta_first=True), rnd)
        self.assertEqual(data, {"ticker": "ABC", "moon_ids": [1234]})

    def test_header_row_is_searched(self):
        rnd = round_for_test("Template round 2")
        data = read_template(self._upload(rnd.pk, header_row=9), rnd)
        self.assertEqual(data, {"ticker": "ABC", "moon_ids": [1234]})


class ReviewBatchTests(IntegrationBase):
    """Smaller review points: deleted SIG claims are not written back, duplicate moon rows are reported,
    the deadline is read as EVE time."""

    def test_decision_on_a_deleted_claim_does_not_recreate_it(self):
        from django.contrib.auth.models import Group, User
        from django.urls import reverse

        from moondistribution.models import Moon, Sig, SigClaim

        rnd = round_for_test("SIG round")
        moon = Moon.objects.create(name="R-ARKN I - Moon 21", rarity="R32")
        rnd.moons.add(moon)
        sig = Sig.objects.create(group=Group.objects.create(name="SIG G-21"), name="G-21")
        requester = User.objects.create_user("sigleader", password="x")
        claim = SigClaim.objects.create(round=rnd, sig=sig, moon=moon, reason="r", requested_by=requester)
        claim_id = claim.pk
        SigClaim.objects.filter(pk=claim_id).delete()  # the SIG leader replaced the claim meanwhile
        self.client.force_login(self.officer)
        resp = self.client.post(reverse("moondistribution:sig_claim_decide", args=[claim_id]),
                                {"decision": "approve"})
        # the claim is gone and stays gone: the decision does not write it back
        self.assertEqual(resp.status_code, 404, resp.get("Location", ""))
        self.assertFalse(SigClaim.objects.filter(pk=claim_id).exists())

    def test_duplicate_moon_rows_are_reported_not_overwritten(self):
        from moondistribution.models import Moon
        from moondistribution.rarity import apply_moon_data

        Moon.objects.create(name="R-ARKN I - Moon 22", rarity="")
        stats = apply_moon_data({
            "R-ARKN I - Moon 22": "R32",
            "r-arkn i  -  moon 22": "R16",
        })
        self.assertEqual(stats["duplicates"], 1)
        self.assertEqual(Moon.objects.get(name="R-ARKN I - Moon 22").rarity, "R32")

    def test_deadline_is_eve_time_whatever_the_server_zone(self):
        from datetime import timezone as dt_timezone

        from moondistribution.views import _parse_local_datetime

        parsed = _parse_local_datetime("2027-01-01T03:00")
        self.assertEqual(parsed.tzinfo, dt_timezone.utc)
        self.assertEqual(parsed.hour, 3)
        self.assertIsNone(_parse_local_datetime("kaputt"))


class UnknownRarityTests(IntegrationBase):
    """A moon without a known rarity is not distributed (review item 4)."""

    def test_moon_without_rarity_is_not_distributed(self):
        from unittest import mock

        from moondistribution.models import Application, ApplicationWish, Round
        from moondistribution.tasks import distribute_round, process_rounds

        self.moon1.rarity = ""
        self.moon1.save()
        r = self._round(ended=True)
        app = Application.objects.create(round=r, corporation=self.corp_a, submitted_by=self.ceo_a)
        ApplicationWish.objects.create(application=app, moon=self.moon1, priority=1)
        with mock.patch.object(distribute_round, "delay", side_effect=distribute_round):
            process_rounds()
        r.refresh_from_db()
        self.assertEqual(r.status, Round.Status.DONE, r.last_error)
        self.assertEqual(r.allocations.count(), 0)
