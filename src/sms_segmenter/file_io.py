from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from pathlib import Path
from typing import Any, Iterator

from openpyxl import load_workbook

from .errors import FileTypeNotAllowedError, ValidationError
from .models import FileInspection
from .normalization import normalize_mobile


ALLOWED_SUFFIXES = {".csv", ".xlsx"}
MOBILE_HEADER_HINTS = {
    "mobile", "mobile_number", "mobilenumber", "phone", "phone_number",
    "phonenumber", "msisdn", "شماره", "شماره موبایل", "شماره همراه", "موبایل",
}
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\-\u0600-\u06FF]+")


def sha256_file(path: Path, block_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_filename(name: str) -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", Path(name).name).strip("._")
    return cleaned[:160] or "file"


def make_column_selector(index: int, header: Any) -> str:
    label = str(header).strip() if header is not None else ""
    return f"{index}::{label or f'ستون {index + 1}'}"


def parse_column_selector(selector: str) -> int:
    try:
        return int(selector.split("::", 1)[0])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValidationError("ستون موبایل معتبر نیست.") from exc


def display_column_selector(selector: str) -> str:
    parts = selector.split("::", 1)
    return parts[1] if len(parts) == 2 else selector


def _detect_csv(path: Path) -> tuple[str, csv.Dialect]:
    raw = path.read_bytes()[:64 * 1024]
    if b"\x00" in raw:
        raise FileTypeNotAllowedError("فایل CSV شامل داده دودویی نامعتبر است.")
    encoding = "utf-8-sig"
    text = ""
    for candidate in ("utf-8-sig", "utf-8", "cp1256"):
        try:
            text = raw.decode(candidate)
            encoding = candidate
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValidationError("Encoding فایل CSV قابل تشخیص نیست.")
    try:
        dialect = csv.Sniffer().sniff(text, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return encoding, dialect


def _validate_actual_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise FileTypeNotAllowedError()
    if suffix == ".xlsx":
        try:
            with zipfile.ZipFile(path) as archive:
                if "[Content_Types].xml" not in archive.namelist() or "xl/workbook.xml" not in archive.namelist():
                    raise FileTypeNotAllowedError("ساختار داخلی فایل XLSX معتبر نیست.")
        except zipfile.BadZipFile as exc:
            raise FileTypeNotAllowedError("فایل XLSX معتبر نیست یا رمزگذاری شده است.") from exc
    else:
        _detect_csv(path)
    return suffix[1:].upper()


def inspect_file(path: Path, preview_rows: int = 200) -> FileInspection:
    path = Path(path).resolve()
    if not path.is_file():
        raise ValidationError("فایل انتخاب‌شده وجود ندارد.")
    file_type = _validate_actual_type(path)
    sheets: list[str] = []
    columns_by_sheet: dict[str, list[str]] = {}
    warnings: list[str] = []

    if file_type == "CSV":
        encoding, dialect = _detect_csv(path)
        with path.open("r", encoding=encoding, newline="") as handle:
            reader = csv.reader(handle, dialect)
            header = next(reader, [])
        sheets = [""]
        columns_by_sheet[""] = [make_column_selector(i, value) for i, value in enumerate(header)]
        if not header:
            warnings.append("فایل CSV خالی است.")
    else:
        try:
            workbook = load_workbook(path, read_only=True, data_only=False)
        except Exception as exc:
            raise ValidationError("فایل Excel قابل خواندن نیست؛ رمزگذاری و سلامت فایل را بررسی کنید.") from exc
        try:
            sheets = list(workbook.sheetnames)
            for sheet_name in sheets:
                sheet = workbook[sheet_name]
                first_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), tuple())
                columns_by_sheet[sheet_name] = [make_column_selector(i, value) for i, value in enumerate(first_row)]
        finally:
            workbook.close()
        if not sheets:
            warnings.append("فایل Excel هیچ Sheet قابل استفاده‌ای ندارد.")

    suggested_sheet = sheets[0] if sheets else None
    suggested_column: str | None = None
    if suggested_sheet is not None:
        columns = columns_by_sheet.get(suggested_sheet, [])
        for selector in columns:
            label = display_column_selector(selector).strip().lower().replace("‌", " ")
            normalized_label = re.sub(r"[\s\-_]+", "_", label)
            if label in MOBILE_HEADER_HINTS or normalized_label in MOBILE_HEADER_HINTS:
                suggested_column = selector
                break
        if suggested_column is None and len(columns) == 1:
            suggested_column = columns[0]
        if suggested_column is None and columns:
            warnings.append("ستون موبایل به‌صورت قطعی تشخیص داده نشد و باید توسط کاربر انتخاب شود.")

    return FileInspection(
        path=path,
        file_type=file_type,
        sheets=sheets,
        columns_by_sheet=columns_by_sheet,
        suggested_sheet=suggested_sheet,
        suggested_column=suggested_column,
        size_bytes=path.stat().st_size,
        sha256=sha256_file(path),
        warnings=warnings,
    )


def iter_mobile_values(path: Path, sheet_name: str, column_selector: str) -> Iterator[tuple[Any, int]]:
    path = Path(path)
    file_type = _validate_actual_type(path)
    column_index = parse_column_selector(column_selector)
    if file_type == "CSV":
        encoding, dialect = _detect_csv(path)
        with path.open("r", encoding=encoding, newline="") as handle:
            reader = csv.reader(handle, dialect)
            next(reader, None)
            for row_number, row in enumerate(reader, start=2):
                value = row[column_index] if column_index < len(row) else None
                yield value, row_number
        return

    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        if sheet_name not in workbook.sheetnames:
            raise ValidationError("Sheet انتخاب‌شده در فایل وجود ندارد.")
        sheet = workbook[sheet_name]
        for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
            value = row[column_index] if column_index < len(row) else None
            yield value, row_number
    finally:
        workbook.close()


def preview_validation(path: Path, sheet_name: str, column_selector: str, limit: int = 500) -> tuple[int, int, int]:
    total = valid = invalid = 0
    for raw, row_number in iter_mobile_values(path, sheet_name, column_selector):
        record = normalize_mobile(raw, row_number)
        total += 1
        if record.normalized:
            valid += 1
        else:
            invalid += 1
        if total >= limit:
            break
    return total, valid, invalid


def write_mobile_csv(path: Path, mobiles: Iterator[str] | list[str], header: str = "mobile") -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow([header])
        for mobile in mobiles:
            writer.writerow([mobile])
            count += 1
    return count

