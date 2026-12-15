"""Regression test: the round ID in the hidden meta sheet is read as a number.

Google Sheets saves 109 as 109.0. A text comparison ("109.0" != "109") rejected such files with
"template of another round", although they belonged to the round.
"""

from io import BytesIO

from django.test import SimpleTestCase
from openpyxl import Workbook

from moondistribution.excel_template import _same_round, read_template


class _Round:
    """Only the primary key is needed by read_template."""

    def __init__(self, pk):
        self.pk = pk


def _upload(meta_value):
    """Build an in-memory template with the given value in meta!B2, like a file saved by Google Sheets."""
    wb = Workbook()
    wb.active.title = "Moons 卫星"
    meta = wb.create_sheet("meta")
    meta["A1"], meta["B1"] = "app", "aa-moondistribution"
    meta["A2"], meta["B2"] = "round", meta_value
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.size = len(buf.getvalue())
    buf.name = "test.xlsx"
    return buf


class RoundIdTests(SimpleTestCase):
    def test_float_round_id_is_accepted(self):
        """109.0 from Google Sheets belongs to round 109."""
        self.assertTrue(_same_round(109.0, 109))

    def test_int_and_text_round_id_are_accepted(self):
        """109 and "109" also belong to round 109."""
        self.assertTrue(_same_round(109, 109))
        self.assertTrue(_same_round("109", 109))

    def test_other_round_is_rejected(self):
        """A template of round 108 must not be accepted for round 109."""
        self.assertFalse(_same_round(108.0, 109))
        self.assertFalse(_same_round(None, 109))
        self.assertFalse(_same_round("abc", 109))

    def test_read_template_accepts_google_sheets_float(self):
        """read_template does not return the round error for a 109.0 file of round 109."""
        data = read_template(_upload(109.0), _Round(109))
        self.assertNotIn("error", data)
        self.assertEqual(data["moon_ids"], [])

    def test_read_template_rejects_other_round(self):
        """read_template still reports a template of another round."""
        data = read_template(_upload(108.0), _Round(109))
        self.assertIn("error", data)
