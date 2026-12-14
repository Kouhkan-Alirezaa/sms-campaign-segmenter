from __future__ import annotations

import unittest

from sms_segmenter.normalization import mask_mobile, normalize_mobile


class NormalizeMobileTests(unittest.TestCase):
    def test_supported_prefixes_and_digits(self):
        cases = {
            "09123456789": "09123456789",
            "+989123456789": "09123456789",
            "00989123456789": "09123456789",
            "989123456789": "09123456789",
            "9123456789": "09123456789",
            "۰۹۱۲۳۴۵۶۷۸۹": "09123456789",
            "٠٩١٢٣٤٥٦٧٨٩": "09123456789",
            "(0912) 345-6789": "09123456789",
            9123456789: "09123456789",
            9123456789.0: "09123456789",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_mobile(raw).normalized, expected)

    def test_invalid_reasons(self):
        self.assertEqual(normalize_mobile(None).reason_code, "EMPTY")
        self.assertEqual(normalize_mobile("=1+1").reason_code, "FORMULA")
        self.assertEqual(normalize_mobile("123").reason_code, "INVALID_LENGTH")
        self.assertEqual(normalize_mobile("08123456789").reason_code, "INVALID_PREFIX")
        self.assertEqual(normalize_mobile("0912ABC6789").reason_code, "NON_NUMERIC")

    def test_mask(self):
        self.assertEqual(mask_mobile("09123456789"), "0912***6789")


if __name__ == "__main__":
    unittest.main()

