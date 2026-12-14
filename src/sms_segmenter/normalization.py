from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from .models import MobileRecord


_DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
_DECORATION_RE = re.compile(r"[\s\-()（）\[\]{}]+")
_VALID_MOBILE_RE = re.compile(r"^09\d{9}$")
_INTEGERISH_RE = re.compile(r"^\d+(?:\.0+)?$")


def normalize_mobile(value: Any, row_number: int = 0) -> MobileRecord:
    if value is None:
        return MobileRecord(value, row_number, None, "EMPTY")

    if isinstance(value, bool):
        return MobileRecord(value, row_number, None, "NON_NUMERIC")

    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return MobileRecord(value, row_number, None, "NON_NUMERIC")
        if not value.is_integer():
            return MobileRecord(value, row_number, None, "NON_NUMERIC")
        text = str(int(value))
    elif isinstance(value, Decimal):
        if value != value.to_integral_value():
            return MobileRecord(value, row_number, None, "NON_NUMERIC")
        text = format(value.quantize(Decimal("1")), "f")
    else:
        text = str(value).strip().translate(_DIGIT_TRANSLATION)

    if not text.strip():
        return MobileRecord(value, row_number, None, "EMPTY")

    text = text.strip().translate(_DIGIT_TRANSLATION)
    if text.startswith(("=", "@")):
        return MobileRecord(value, row_number, None, "FORMULA")

    text = _DECORATION_RE.sub("", text)
    if text.startswith("+") and not text.startswith("+98"):
        return MobileRecord(value, row_number, None, "INVALID_PREFIX")

    if text.startswith("+98"):
        text = "0" + text[3:]
    elif text.startswith("0098"):
        text = "0" + text[4:]
    elif text.startswith("98") and len(text) == 12:
        text = "0" + text[2:]
    elif len(text) == 10 and text.startswith("9"):
        text = "0" + text

    if "." in text and _INTEGERISH_RE.fullmatch(text):
        try:
            decimal = Decimal(text)
            if decimal == decimal.to_integral_value():
                text = format(decimal.quantize(Decimal("1")), "f")
                if len(text) == 10 and text.startswith("9"):
                    text = "0" + text
        except InvalidOperation:
            pass

    if not text.isdigit():
        return MobileRecord(value, row_number, None, "NON_NUMERIC")
    if len(text) != 11:
        return MobileRecord(value, row_number, None, "INVALID_LENGTH")
    if not _VALID_MOBILE_RE.fullmatch(text):
        return MobileRecord(value, row_number, None, "INVALID_PREFIX")
    return MobileRecord(value, row_number, text, None)


def mask_mobile(mobile: str | None) -> str:
    if not mobile:
        return ""
    text = str(mobile)
    if len(text) < 7:
        return "*" * len(text)
    return f"{text[:4]}***{text[-4:]}"
