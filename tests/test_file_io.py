from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from sms_segmenter.file_io import inspect_file, iter_mobile_values

from .helpers import write_csv


class FileIoTests(unittest.TestCase):
    def test_csv_inspection_and_streaming(self):
        with tempfile.TemporaryDirectory() as temp:
            path = write_csv(Path(temp) / "input.csv", ["09123456789", "09120000000"])
            inspection = inspect_file(path)
            self.assertEqual(inspection.file_type, "CSV")
            self.assertIsNotNone(inspection.suggested_column)
            rows = list(iter_mobile_values(path, "", inspection.suggested_column))
            self.assertEqual(rows[0], ("09123456789", 2))

    def test_xlsx_sheet_and_column_detection(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Segment"
            sheet.append(["name", "mobile"])
            sheet.append(["A", "09123456789"])
            workbook.save(path)
            inspection = inspect_file(path)
            self.assertEqual(inspection.suggested_sheet, "Segment")
            self.assertIn("mobile", inspection.suggested_column)
            rows = list(iter_mobile_values(path, "Segment", inspection.suggested_column))
            self.assertEqual(rows, [("09123456789", 2)])


if __name__ == "__main__":
    unittest.main()

