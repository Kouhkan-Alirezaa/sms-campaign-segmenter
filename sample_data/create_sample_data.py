from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import Workbook


ROOT = Path(__file__).resolve().parent


def write_csv(name: str, values: list[str]) -> None:
    with (ROOT / name).open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["mobile"])
        writer.writerows([[value] for value in values])


def main() -> None:
    write_csv(
        "campaign_high_priority.csv",
        ["09120000001", "+989120000002", "09120000002", "invalid", "09120000003"],
    )
    write_csv("campaign_low_priority.csv", ["09120000002", "۰۹۱۲۰۰۰۰۰۰۴", "09120000005"])
    write_csv("previous_sends.csv", ["09120000003"])
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Segment"
    sheet.append(["customer_id", "mobile"])
    sheet.append([1, "09121111111"])
    sheet.append([2, "989122222222"])
    workbook.save(ROOT / "campaign_excel.xlsx")
    print(ROOT)


if __name__ == "__main__":
    main()

