from __future__ import annotations

import json
import shutil
import sqlite3
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from .database import Database
from .paths import AppPaths
from .repository import Repository, utc_now


class MaintenanceService:
    def __init__(self, repository: Repository):
        self.repository = repository
        self.paths = repository.paths

    def create_backup(self, actor_id: str) -> Path:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_path = self.paths.backups / f"SmsSegmenter_Backup_{timestamp}.zip"
        database_copy = self.paths.temp / f"backup_{timestamp}.sqlite3"
        source = self.repository.db.connect()
        target = sqlite3.connect(database_copy)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        metadata = {
            "created_at": utc_now(),
            "application": "SMS Campaign Segmenter",
            "database_file": "segmenter.sqlite3",
        }
        try:
            with zipfile.ZipFile(backup_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                archive.write(database_copy, "segmenter.sqlite3")
                archive.writestr("backup.json", json.dumps(metadata, ensure_ascii=False, indent=2))
                for root_name, root_path in (("files", self.paths.files), ("outputs", self.paths.outputs)):
                    if not root_path.exists():
                        continue
                    for path in root_path.rglob("*"):
                        if path.is_file():
                            archive.write(path, str(Path(root_name) / path.relative_to(root_path)))
            with self.repository.db.transaction(immediate=True) as connection:
                self.repository._audit(
                    connection, actor_id, "BACKUP_CREATED", "Backup", backup_path.name,
                    after={"filename": backup_path.name, "size_bytes": backup_path.stat().st_size},
                )
            return backup_path
        finally:
            database_copy.unlink(missing_ok=True)

    def cleanup_expired_temp(self) -> int:
        retention_hours = int(self.repository.settings().get("temp_retention_hours", "24"))
        cutoff = time.time() - retention_hours * 3600
        removed = 0
        for child in self.paths.temp.iterdir():
            if child.stat().st_mtime >= cutoff:
                continue
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
            removed += 1
        return removed

