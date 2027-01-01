"""Officer upload of the PAP statistics CSV on the round page (live system, no shell needed)."""

from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from moondistribution.models import PapEntry, Round
from moondistribution.tests.test_integration import IntegrationBase

CSV_TEXT = (
    "month,corp,ticker,pilots,fat,pap,fat_pap,kills,left_alliance\n"
    "2026-06,Alpha Corp,ALPHA,10,132,51,183,5,\n"
    "2026-07,Alpha Corp,ALPHA,10,10,4,14,1,\n"
    "2026-06,Bravo Corp,BRAVO,10,0,7,7,0,\n"
    "2026-06,Nobody Corp,NOBODY,5,0,9,9,0,\n"
)


class PapUploadTests(IntegrationBase):
    def setUp(self):
        """A round in the application phase; the base class provides the corps, the officer and the CEOs."""
        super().setUp()
        from datetime import date, timedelta

        from django.utils import timezone

        self.round = Round.objects.create(
            name="Moon Distribution H2/2026", application_start=timezone.now(),
            application_end=timezone.now() + timedelta(days=7),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
        )

    def _upload(self, text=CSV_TEXT, replace=False):
        """Post the CSV to the round's PAP view as an officer; returns the response."""
        self.client.force_login(self.officer)
        data = {"pap_file": SimpleUploadedFile("stats.csv", text.encode("utf-8"), content_type="text/csv")}
        if replace:
            data["replace"] = "on"
        return self.client.post(reverse("moondistribution:round_pap_import", args=[self.round.pk]), data, follow=True)

    def test_officer_upload_stores_pap_of_matched_corps(self):
        """PAP of the matched corps are saved; the unknown corp is reported, not saved."""
        resp = self._upload()
        self.assertEqual(PapEntry.objects.get(round=self.round, corporation=self.corp_a).pap, 55)
        self.assertEqual(PapEntry.objects.get(round=self.round, corporation=self.corp_b).pap, 7)
        self.assertContains(resp, "PAP of 2 corp(s) imported")
        self.assertContains(resp, "Nobody Corp")

    def test_second_upload_needs_overwrite(self):
        """A round that has PAP refuses a second upload unless 'overwrite' is ticked."""
        self._upload()
        resp = self._upload()
        self.assertContains(resp, "already has imported PAP")
        resp = self._upload(replace=True)
        self.assertContains(resp, "PAP of 2 corp(s) imported")

    def test_file_without_pap_column_is_refused(self):
        """A CSV without the pap column is not imported."""
        resp = self._upload(text="month,corp,ticker,fat\n2026-06,Alpha Corp,ALPHA,5\n")
        self.assertContains(resp, "needs the columns")
        self.assertFalse(PapEntry.objects.filter(round=self.round).exists())

    def test_members_cannot_upload(self):
        """A CEO without the Mining Officer permission gets no access to the upload."""
        self.client.force_login(self.ceo_a)
        resp = self.client.post(
            reverse("moondistribution:round_pap_import", args=[self.round.pk]),
            {"pap_file": SimpleUploadedFile("stats.csv", CSV_TEXT.encode("utf-8"))},
        )
        self.assertNotEqual(resp.status_code, 200)
        self.assertFalse(PapEntry.objects.filter(round=self.round).exists())


class PapColumnTests(IntegrationBase):
    def test_pap_is_shown_next_to_fat(self):
        """Fleets shows the FAT only, the PAP sit in their own column right next to it."""
        from moondistribution.models import CorporationScore

        from datetime import date, timedelta

        from django.utils import timezone

        round_obj = Round.objects.create(
            name="Moon Distribution H2/2026 PAP column", application_start=timezone.now(),
            application_end=timezone.now() + timedelta(days=7),
            evaluation_start=date(2026, 6, 1), evaluation_end=date(2026, 11, 30),
            status=Round.Status.DONE,
        )
        score = CorporationScore.objects.create(
            round=round_obj, corporation=self.corp_a, fleet_participations=127, pap_participations=100,
        )
        self.assertEqual(score.fat_participations, 27)
        self.client.force_login(self.officer)
        resp = self.client.get(reverse("moondistribution:round_detail", args=[round_obj.pk]))
        self.assertContains(resp, ">PAP<")
        self.assertContains(resp, "27")
        self.assertContains(resp, "100")
