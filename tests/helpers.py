from __future__ import annotations

import csv
from pathlib import Path

from sms_segmenter.database import Database
from sms_segmenter.paths import AppPaths
from sms_segmenter.repository import Repository, utc_now


def make_repository(root: Path) -> tuple[Repository, str]:
    paths = AppPaths(
        root=root,
        database=root / "segmenter.sqlite3",
        files=root / "files",
        outputs=root / "outputs",
        temp=root / "temp",
        backups=root / "backups",
        logs=root / "logs",
    )
    paths.ensure()
    database = Database(paths.database)
    database.initialize(utc_now())
    repository = Repository(database, paths)
    user_id = repository.create_user("admin", "Test Admin", "StrongPass123!", "ADMIN")
    return repository, user_id


def write_csv(path: Path, values: list[object], header: str = "mobile") -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow([header])
        for value in values:
            writer.writerow([value])
    return path

