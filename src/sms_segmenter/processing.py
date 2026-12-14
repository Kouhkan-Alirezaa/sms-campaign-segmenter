from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import sqlite3
import traceback
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from .constants import (
    FileKind,
    OutputStatus,
    PlanStatus,
    ProcessMode,
    QualityStatus,
    RunStatus,
)
from .database import json_dumps
from .errors import ActiveRunExistsError, PlanNotReadyError, ProcessingCancelled, ValidationError
from .file_io import iter_mobile_values, sha256_file
from .models import (
    CancelCheck,
    ProcessingRequest,
    ProcessingResult,
    ProgressCallback,
    ProgressEvent,
)
from .normalization import normalize_mobile
from .repository import Repository, new_id, utc_now


WORK_SCHEMA = r"""
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
CREATE TABLE previous_sent (mobile TEXT PRIMARY KEY);
CREATE TABLE reserved (
    mobile TEXT PRIMARY KEY,
    owner_campaign_id TEXT NOT NULL
);
CREATE TABLE candidates (
    campaign_id TEXT NOT NULL,
    mobile TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    source_file_id TEXT NOT NULL,
    source_row INTEGER NOT NULL,
    PRIMARY KEY(campaign_id, mobile)
);
CREATE INDEX idx_candidates_order ON candidates(campaign_id, sequence_no);
CREATE TABLE exclusions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT,
    mobile_or_value TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    source_file_id TEXT,
    source_row INTEGER,
    winner_campaign_id TEXT
);
CREATE INDEX idx_exclusions_campaign ON exclusions(campaign_id, id);
CREATE TABLE overlap_counts (
    winner_campaign_id TEXT NOT NULL,
    loser_campaign_id TEXT NOT NULL,
    unique_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(winner_campaign_id, loser_campaign_id)
);
"""


class CsvChunkWriter:
    def __init__(
        self,
        directory: Path,
        campaign: dict[str, Any],
        plan_date: str,
        version_no: int,
        mobile_header: str,
    ):
        self.directory = directory
        self.campaign = campaign
        self.plan_date = plan_date
        self.version_no = version_no
        self.header = mobile_header
        self.chunk_size = int(campaign["chunk_size"])
        self.chunk_no = 0
        self.current_count = 0
        self.total_count = 0
        self.handle = None
        self.writer = None
        self.current_path: Path | None = None
        self.files: list[dict[str, Any]] = []

    def write(self, mobile: str) -> None:
        if self.handle is None or self.current_count >= self.chunk_size:
            self._rotate()
        self.writer.writerow([mobile])
        self.current_count += 1
        self.total_count += 1

    def close(self) -> list[dict[str, Any]]:
        self._close_current()
        return self.files

    def _rotate(self) -> None:
        self._close_current()
        self.chunk_no += 1
        self.current_count = 0
        filename = f"{self.campaign['code']}_{self.plan_date}_v{self.version_no:02d}_{self.chunk_no:03d}.csv"
        self.current_path = self.directory / filename
        self.handle = self.current_path.open("w", encoding="utf-8-sig", newline="")
        self.writer = csv.writer(self.handle, lineterminator="\n")
        self.writer.writerow([self.header])

    def _close_current(self) -> None:
        if self.handle is None or self.current_path is None:
            return
        self.handle.flush()
        os.fsync(self.handle.fileno())
        self.handle.close()
        self.files.append(
            {
                "id": new_id("out"),
                "campaign_id": self.campaign["id"],
                "chunk_no": self.chunk_no,
                "row_count": self.current_count,
                "relative_name": self.current_path.name,
                "sha256": sha256_file(self.current_path),
                "size_bytes": self.current_path.stat().st_size,
                "inherited_from_output_file_id": None,
            }
        )
        self.handle = None
        self.writer = None
        self.current_path = None


class ProcessingEngine:
    def __init__(self, repository: Repository):
        self.repository = repository
        self.db = repository.db
        self.paths = repository.paths

    def run(
        self,
        request: ProcessingRequest,
        progress_callback: ProgressCallback | None = None,
        cancel_check: CancelCheck | None = None,
    ) -> ProcessingResult:
        callback = progress_callback or (lambda _event: None)
        should_cancel = cancel_check or (lambda: False)
        readiness = self.repository.readiness(request.plan_id)
        if not readiness.ready:
            raise PlanNotReadyError(details="\n".join(readiness.errors))

        plan = self.repository.get_plan(request.plan_id)
        if plan is None:
            raise ValidationError("برنامه یافت نشد.")
        mode = ProcessMode(request.mode)
        base_version_id = request.base_output_version_id
        if mode == ProcessMode.INCREMENTAL:
            base_version_id = base_version_id or plan.get("active_output_version_id")
            if not base_version_id:
                raise ValidationError("نسخه مبنای پردازش افزایشی مشخص نیست.")

        retry_snapshot: tuple[str, str] | None = None
        if request.retry_of_run_id:
            with self.db.connect() as connection:
                retry_row = connection.execute(
                    """SELECT r.snapshot_id, r.plan_id, r.mode, r.base_output_version_id,
                              s.revision_no, s.snapshot_hash
                       FROM processing_runs r JOIN plan_snapshots s ON s.id = r.snapshot_id
                       WHERE r.id = ?""",
                    (request.retry_of_run_id,),
                ).fetchone()
            if retry_row is None or retry_row["plan_id"] != request.plan_id:
                raise ValidationError("Run مبنا برای Retry معتبر نیست.")
            if int(retry_row["revision_no"]) != int(plan["revision"]):
                raise ValidationError("برنامه پس از Run قبلی تغییر کرده است؛ Retry از Snapshot قبلی مجاز نیست.")
            mode = ProcessMode(retry_row["mode"])
            base_version_id = retry_row["base_output_version_id"]
            retry_snapshot = (retry_row["snapshot_id"], retry_row["snapshot_hash"])

        run_id, snapshot_id, snapshot_hash, version_no = self._start_run(
            plan, request.actor_id, mode, base_version_id,
            retry_of_run_id=request.retry_of_run_id,
            retry_snapshot=retry_snapshot,
        )
        staging_dir = self.paths.temp / run_id
        final_dir = self.paths.outputs / request.plan_id / f"v{version_no:02d}"
        work_db_path = staging_dir / "work.sqlite3"
        output_version_id = new_id("ov")
        processed_campaign_ids: set[str] = set()

        try:
            staging_dir.mkdir(parents=True, exist_ok=False)
            work = sqlite3.connect(work_db_path)
            work.row_factory = sqlite3.Row
            work.executescript(WORK_SCHEMA)
            settings = self.repository.settings()
            campaigns = sorted(plan["campaigns"], key=lambda item: item["priority"])
            campaign_by_id = {item["id"]: item for item in campaigns}
            files = plan["files"]
            file_by_id = {item["id"]: item for item in files}
            stats = {
                campaign["id"]: {
                    "campaign_id": campaign["id"],
                    "input_count": 0,
                    "valid_count": 0,
                    "invalid_count": 0,
                    "duplicate_count": 0,
                    "previous_send_count": 0,
                    "overlap_lost_count": 0,
                    "output_count": 0,
                    "exclusions_path": None,
                }
                for campaign in campaigns
            }
            output_files: list[dict[str, Any]] = []
            total_processed = 0

            self._emit(run_id, callback, "PREPARING", 2, "کنترل Snapshot و هش فایل‌ها", 0)
            self._verify_snapshot_files(files)
            self._check_cancel(should_cancel)

            if mode == ProcessMode.INCREMENTAL:
                self._emit(run_id, callback, "PREPARING", 7, "رزرو خروجی معتبر مبنا", total_processed)
                inherited, inherited_stats = self._inherit_base_output(
                    work, base_version_id, staging_dir, plan, version_no, campaign_by_id, settings["mobile_header"]
                )
                output_files.extend(inherited)
                for campaign_id, count in inherited_stats.items():
                    if campaign_id in stats:
                        stats[campaign_id]["output_count"] += count

            self._emit(run_id, callback, "READING_PREVIOUS", 10, "خواندن ارسال‌های قبلی", total_processed)
            total_processed += self._load_registered_sent_outputs(work, plan["plan_date"])
            previous_files = [item for item in files if item["kind"] == FileKind.PREVIOUS_SEND]
            for item in sorted(previous_files, key=lambda value: value["order_no"]):
                for raw, row_number in iter_mobile_values(
                    Path(item["stored_path"]), item["sheet_name"], item["mobile_column"]
                ):
                    record = normalize_mobile(raw, row_number)
                    if record.normalized:
                        work.execute("INSERT OR IGNORE INTO previous_sent(mobile) VALUES (?)", (record.normalized,))
                    total_processed += 1
                    if total_processed % 10_000 == 0:
                        self._check_cancel(should_cancel)
            work.commit()

            if mode == ProcessMode.FULL:
                campaigns_to_process = campaigns
            else:
                campaigns_to_process = [campaign for campaign in campaigns if campaign["pending_incremental"]]
            if mode == ProcessMode.INCREMENTAL and not campaigns_to_process:
                raise ValidationError("هیچ کمپین جدیدی برای پردازش افزایشی وجود ندارد.")

            self._emit(run_id, callback, "READING_CAMPAIGNS", 18, "خواندن فایل‌های کمپین", total_processed)
            sequence = 0
            for campaign_index, campaign in enumerate(campaigns_to_process, start=1):
                processed_campaign_ids.add(campaign["id"])
                campaign_files = sorted(
                    [item for item in files if item["campaign_id"] == campaign["id"]],
                    key=lambda value: value["order_no"],
                )
                for item in campaign_files:
                    for raw, row_number in iter_mobile_values(
                        Path(item["stored_path"]), item["sheet_name"], item["mobile_column"]
                    ):
                        self._check_cancel_periodically(should_cancel, total_processed)
                        sequence += 1
                        total_processed += 1
                        stat = stats[campaign["id"]]
                        stat["input_count"] += 1
                        record = normalize_mobile(raw, row_number)
                        if not record.normalized:
                            stat["invalid_count"] += 1
                            self._record_exclusion(
                                work,
                                campaign["id"],
                                self._safe_export_value(raw),
                                record.reason_code or "INVALID",
                                item["id"],
                                row_number,
                            )
                            continue
                        stat["valid_count"] += 1
                        cursor = work.execute(
                            """INSERT OR IGNORE INTO candidates(
                                campaign_id, mobile, sequence_no, source_file_id, source_row
                            ) VALUES (?, ?, ?, ?, ?)""",
                            (campaign["id"], record.normalized, sequence, item["id"], row_number),
                        )
                        if cursor.rowcount == 0:
                            stat["duplicate_count"] += 1
                            self._record_exclusion(
                                work, campaign["id"], record.normalized,
                                "DUPLICATE_WITHIN_CAMPAIGN", item["id"], row_number,
                            )
                work.commit()
                percent = 18 + int(25 * campaign_index / max(1, len(campaigns_to_process)))
                self._emit(
                    run_id, callback, "READING_CAMPAIGNS", percent,
                    f"فایل‌های کمپین «{campaign['name']}» خوانده شد", total_processed,
                )

            self._emit(run_id, callback, "RESOLVING_OVERLAPS", 48, "حذف ارسال قبلی و رفع هم‌پوشانی", total_processed)
            for campaign_index, campaign in enumerate(campaigns_to_process, start=1):
                writer = CsvChunkWriter(staging_dir, campaign, plan["plan_date"], version_no, settings["mobile_header"])
                rows = work.execute(
                    "SELECT mobile, source_file_id, source_row FROM candidates WHERE campaign_id = ? ORDER BY sequence_no",
                    (campaign["id"],),
                )
                for candidate in rows:
                    self._check_cancel_periodically(should_cancel, total_processed)
                    mobile = candidate["mobile"]
                    previous = work.execute("SELECT 1 FROM previous_sent WHERE mobile = ?", (mobile,)).fetchone()
                    if previous is not None:
                        stats[campaign["id"]]["previous_send_count"] += 1
                        self._record_exclusion(
                            work, campaign["id"], mobile, "PREVIOUSLY_SENT",
                            candidate["source_file_id"], candidate["source_row"],
                        )
                        continue
                    owner = work.execute("SELECT owner_campaign_id FROM reserved WHERE mobile = ?", (mobile,)).fetchone()
                    if owner is not None:
                        winner_campaign_id = owner["owner_campaign_id"]
                        stats[campaign["id"]]["overlap_lost_count"] += 1
                        self._record_exclusion(
                            work, campaign["id"], mobile, "OVERLAP_LOST",
                            candidate["source_file_id"], candidate["source_row"], winner_campaign_id,
                        )
                        work.execute(
                            """INSERT INTO overlap_counts(winner_campaign_id, loser_campaign_id, unique_count)
                               VALUES (?, ?, 1)
                               ON CONFLICT(winner_campaign_id, loser_campaign_id)
                               DO UPDATE SET unique_count = unique_count + 1""",
                            (winner_campaign_id, campaign["id"]),
                        )
                        continue
                    work.execute(
                        "INSERT INTO reserved(mobile, owner_campaign_id) VALUES (?, ?)",
                        (mobile, campaign["id"]),
                    )
                    writer.write(mobile)
                    stats[campaign["id"]]["output_count"] += 1
                output_files.extend(writer.close())
                work.commit()
                percent = 48 + int(25 * campaign_index / max(1, len(campaigns_to_process)))
                self._emit(
                    run_id, callback, "CHUNKING", percent,
                    f"خروجی کمپین «{campaign['name']}» تولید شد", total_processed,
                )

            self._emit(run_id, callback, "CHUNKING", 76, "ساخت گزارش حذف‌ها و Manifest", total_processed)
            exclusion_files = self._write_exclusions(
                work, staging_dir, campaigns, file_by_id, campaign_by_id, plan["plan_date"], version_no
            )
            for campaign_id, path in exclusion_files.items():
                stats[campaign_id]["exclusions_path"] = str(path)

            self._emit(run_id, callback, "QUALITY_CHECK", 84, "اجرای کنترل‌های کیفیت", total_processed)
            quality_checks = self._quality_check(
                work, staging_dir, output_files, campaigns, stats, settings["mobile_header"]
            )
            if not all(item["passed"] for item in quality_checks):
                failed = ", ".join(item["check_code"] for item in quality_checks if not item["passed"])
                raise ValidationError(f"کنترل کیفیت خروجی ناموفق بود: {failed}")

            self._emit(run_id, callback, "FINALIZING", 92, "نهایی‌سازی نسخه خروجی", total_processed)
            overlap_rows = [dict(row) for row in work.execute("SELECT * FROM overlap_counts")]
            manifest = self._build_manifest(
                run_id=run_id,
                snapshot_id=snapshot_id,
                snapshot_hash=snapshot_hash,
                plan=plan,
                version_no=version_no,
                mode=mode.value,
                base_output_version_id=base_version_id,
                output_files=output_files,
                exclusion_files=exclusion_files,
                stats=stats,
                overlaps=overlap_rows,
                quality_checks=quality_checks,
            )
            manifest_path = staging_dir / f"manifest_v{version_no:02d}.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

            work.close()
            work_db_path.unlink(missing_ok=True)
            for suffix in ("-wal", "-shm"):
                Path(str(work_db_path) + suffix).unlink(missing_ok=True)
            final_dir.parent.mkdir(parents=True, exist_ok=True)
            if final_dir.exists():
                raise ValidationError("پوشه نسخه خروجی از قبل وجود دارد؛ عملیات برای جلوگیری از بازنویسی متوقف شد.")
            shutil.move(str(staging_dir), str(final_dir))
            final_manifest_path = final_dir / manifest_path.name

            self._commit_success(
                request=request,
                run_id=run_id,
                output_version_id=output_version_id,
                version_no=version_no,
                base_output_version_id=base_version_id,
                final_dir=final_dir,
                manifest_path=final_manifest_path,
                output_files=output_files,
                stats=stats,
                overlaps=overlap_rows,
                quality_checks=quality_checks,
                processed_campaign_ids=processed_campaign_ids,
            )
            self._emit(run_id, callback, "FINALIZING", 100, "پردازش با موفقیت پایان یافت", total_processed)
            return ProcessingResult(
                run_id=run_id,
                output_version_id=output_version_id,
                version_no=version_no,
                output_directory=final_dir,
                manifest_path=final_manifest_path,
                campaign_results=list(stats.values()),
                quality_checks=quality_checks,
            )
        except Exception as exc:
            shutil.rmtree(staging_dir, ignore_errors=True)
            if isinstance(exc, ProcessingCancelled):
                self._commit_failure(run_id, request.plan_id, request.actor_id, RunStatus.CANCELLED, exc.code, str(exc))
            else:
                error_code = getattr(exc, "code", "RUN_FAILED")
                self._commit_failure(run_id, request.plan_id, request.actor_id, RunStatus.FAILED, error_code, str(exc))
            raise

    def _start_run(
        self,
        plan: dict[str, Any],
        actor_id: str,
        mode: ProcessMode,
        base_output_version_id: str | None,
        *,
        retry_of_run_id: str | None = None,
        retry_snapshot: tuple[str, str] | None = None,
    ) -> tuple[str, str, str, int]:
        now = utc_now()
        run_id = new_id("run")
        snapshot_id = retry_snapshot[0] if retry_snapshot else new_id("snap")
        snapshot_config = {
            "plan": {key: plan[key] for key in ("id", "code", "title", "plan_date", "revision")},
            "mode": mode.value,
            "base_output_version_id": base_output_version_id,
            "campaigns": [
                {key: campaign[key] for key in ("id", "code", "name", "priority", "chunk_size", "pending_incremental")}
                for campaign in plan["campaigns"]
            ],
            "files": [
                {
                    "id": item["id"],
                    "campaign_id": item["campaign_id"],
                    "kind": item["kind"],
                    "sha256": item["sha256"],
                    "sheet_name": item["sheet_name"],
                    "mobile_column": item["mobile_column"],
                    "order_no": item["order_no"],
                }
                for item in plan["files"]
            ],
            "settings": self.repository.settings(),
        }
        config_json = json_dumps(snapshot_config)
        calculated_snapshot_hash = hashlib.sha256(config_json.encode("utf-8")).hexdigest()
        snapshot_hash = retry_snapshot[1] if retry_snapshot else calculated_snapshot_hash
        if retry_snapshot and calculated_snapshot_hash != snapshot_hash:
            raise ValidationError("Snapshot فعلی با Snapshot Run قبلی یکسان نیست.")
        try:
            with self.db.transaction(immediate=True) as connection:
                active = connection.execute(
                    """SELECT id FROM processing_runs WHERE plan_id = ?
                       AND status IN ('QUEUED','RUNNING','RETRYING','CANCEL_REQUESTED')""",
                    (plan["id"],),
                ).fetchone()
                if active is not None:
                    raise ActiveRunExistsError()
                current = connection.execute("SELECT revision FROM daily_plans WHERE id = ?", (plan["id"],)).fetchone()
                if current is None or current["revision"] != plan["revision"]:
                    raise ValidationError("برنامه هم‌زمان تغییر کرده است؛ صفحه را تازه‌سازی کنید.")
                version_no = connection.execute(
                    "SELECT COALESCE(MAX(version_no), 0) + 1 FROM output_versions WHERE plan_id = ?",
                    (plan["id"],),
                ).fetchone()[0]
                if retry_snapshot is None:
                    connection.execute(
                        "INSERT INTO plan_snapshots(id, plan_id, revision_no, config_json, snapshot_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (snapshot_id, plan["id"], plan["revision"], config_json, snapshot_hash, now),
                    )
                connection.execute(
                    """INSERT INTO processing_runs(
                        id, snapshot_id, plan_id, mode, base_output_version_id, retry_of_run_id, status,
                        progress, current_stage, processed_rows, started_by,
                        started_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'PREPARING', 0, ?, ?, ?)""",
                    (
                        run_id, snapshot_id, plan["id"], mode.value, base_output_version_id,
                        retry_of_run_id, RunStatus.RUNNING, actor_id, now, now,
                    ),
                )
                connection.execute(
                    "UPDATE daily_plans SET status = ?, updated_at = ? WHERE id = ?",
                    (PlanStatus.PROCESSING, now, plan["id"]),
                )
                self.repository._audit(
                    connection, actor_id, "RUN_STARTED", "ProcessingRun", run_id,
                    after={"snapshot_id": snapshot_id, "mode": mode.value, "plan_id": plan["id"]},
                )
        except sqlite3.IntegrityError as exc:
            raise ActiveRunExistsError() from exc
        return run_id, snapshot_id, snapshot_hash, int(version_no)

    def _verify_snapshot_files(self, files: list[dict[str, Any]]) -> None:
        for item in files:
            path = Path(item["stored_path"])
            if not path.is_file():
                raise ValidationError(f"فایل {item['original_name']} در فضای ذخیره‌سازی موجود نیست.")
            if sha256_file(path) != item["sha256"]:
                raise ValidationError(f"محتوای فایل {item['original_name']} پس از اعتبارسنجی تغییر کرده است.")

    def _inherit_base_output(
        self,
        work: sqlite3.Connection,
        base_version_id: str | None,
        staging_dir: Path,
        plan: dict[str, Any],
        version_no: int,
        campaign_by_id: dict[str, dict[str, Any]],
        mobile_header: str,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        if not base_version_id:
            raise ValidationError("نسخه مبنای پردازش افزایشی مشخص نیست.")
        base = self.repository.get_output_version(base_version_id)
        if base is None or base["plan_id"] != plan["id"]:
            raise ValidationError("نسخه مبنای پردازش افزایشی معتبر نیست.")
        if base["quality_status"] != QualityStatus.PASSED:
            raise ValidationError("نسخه مبنا کنترل کیفیت موفق ندارد.")
        inherited_files: list[dict[str, Any]] = []
        inherited_stats: dict[str, int] = defaultdict(int)
        for item in base["files"]:
            campaign = campaign_by_id.get(item["campaign_id"])
            if campaign is None:
                raise ValidationError("کمپین موجود در نسخه مبنا دیگر فعال نیست؛ پردازش کامل لازم است.")
            source = Path(item["stored_path"])
            if not source.is_file() or sha256_file(source) != item["sha256"]:
                raise ValidationError("یکی از فایل‌های نسخه مبنا موجود نیست یا تغییر کرده است.")
            should_publish_inherited = base["status"] != OutputStatus.SENT
            target_name = f"{campaign['code']}_{plan['plan_date']}_v{version_no:02d}_{item['chunk_no']:03d}.csv"
            target = staging_dir / target_name
            read_path = source
            if should_publish_inherited:
                shutil.copy2(source, target)
                read_path = target
            actual_rows = 0
            with read_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                header = next(reader, [])
                if not header or header[0] != mobile_header:
                    raise ValidationError("Header یکی از فایل‌های نسخه مبنا معتبر نیست.")
                for row in reader:
                    if not row:
                        continue
                    record = normalize_mobile(row[0])
                    if not record.normalized:
                        raise ValidationError("شماره نامعتبر در نسخه خروجی مبنا یافت شد.")
                    cursor = work.execute(
                        "INSERT OR IGNORE INTO reserved(mobile, owner_campaign_id) VALUES (?, ?)",
                        (record.normalized, item["campaign_id"]),
                    )
                    if cursor.rowcount == 0:
                        raise ValidationError("شماره تکراری در خروجی نسخه مبنا یافت شد.")
                    actual_rows += 1
            if actual_rows != item["row_count"]:
                raise ValidationError("تعداد ردیف فایل نسخه مبنا با Manifest سازگار نیست.")
            if should_publish_inherited:
                inherited_stats[item["campaign_id"]] += actual_rows
                inherited_files.append(
                    {
                        "id": new_id("out"),
                        "campaign_id": item["campaign_id"],
                        "chunk_no": item["chunk_no"],
                        "row_count": actual_rows,
                        "relative_name": target_name,
                        "sha256": sha256_file(target),
                        "size_bytes": target.stat().st_size,
                        "inherited_from_output_file_id": item["id"],
                    }
                )
        work.commit()
        return inherited_files, inherited_stats

    def _load_registered_sent_outputs(self, work: sqlite3.Connection, plan_date: str) -> int:
        loaded = 0
        with self.db.connect() as connection:
            rows = connection.execute(
                """SELECT f.stored_path, f.sha256
                   FROM output_files f
                   JOIN output_versions v ON v.id = f.output_version_id
                   JOIN daily_plans p ON p.id = v.plan_id
                   WHERE p.plan_date = ? AND v.status = 'SENT'""",
                (plan_date,),
            ).fetchall()
        for item in rows:
            path = Path(item["stored_path"])
            if not path.is_file() or sha256_file(path) != item["sha256"]:
                raise ValidationError("یکی از خروجی‌های ثبت‌ارسال‌شده موجود نیست یا تغییر کرده است.")
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                next(reader, None)
                for row in reader:
                    if not row:
                        continue
                    record = normalize_mobile(row[0])
                    if record.normalized:
                        work.execute("INSERT OR IGNORE INTO previous_sent(mobile) VALUES (?)", (record.normalized,))
                        loaded += 1
        work.commit()
        return loaded

    def _write_exclusions(
        self,
        work: sqlite3.Connection,
        staging_dir: Path,
        campaigns: list[dict[str, Any]],
        file_by_id: dict[str, dict[str, Any]],
        campaign_by_id: dict[str, dict[str, Any]],
        plan_date: str,
        version_no: int,
    ) -> dict[str, Path]:
        result: dict[str, Path] = {}
        for campaign in campaigns:
            count = work.execute("SELECT COUNT(*) FROM exclusions WHERE campaign_id = ?", (campaign["id"],)).fetchone()[0]
            if count == 0:
                continue
            path = staging_dir / f"{campaign['code']}_{plan_date}_v{version_no:02d}_exclusions.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, lineterminator="\n")
                writer.writerow(["mobile_or_value", "reason_code", "source_file", "source_row", "winner_campaign"])
                rows = work.execute(
                    """SELECT mobile_or_value, reason_code, source_file_id, source_row, winner_campaign_id
                       FROM exclusions WHERE campaign_id = ? ORDER BY id""",
                    (campaign["id"],),
                )
                for row in rows:
                    source = file_by_id.get(row["source_file_id"], {})
                    winner = campaign_by_id.get(row["winner_campaign_id"], {})
                    writer.writerow(
                        [
                            self._csv_safe(row["mobile_or_value"]),
                            row["reason_code"],
                            source.get("original_name", ""),
                            row["source_row"] or "",
                            winner.get("code", ""),
                        ]
                    )
            result[campaign["id"]] = path
        return result

    def _quality_check(
        self,
        work: sqlite3.Connection,
        staging_dir: Path,
        output_files: list[dict[str, Any]],
        campaigns: list[dict[str, Any]],
        stats: dict[str, dict[str, Any]],
        mobile_header: str,
    ) -> list[dict[str, Any]]:
        campaign_by_id = {item["id"]: item for item in campaigns}
        qc_seen: set[str] = set()
        overlaps = 0
        previous_hits = 0
        header_errors = 0
        row_mismatches = 0
        chunk_limit_errors = 0
        sums: dict[str, int] = defaultdict(int)
        for item in output_files:
            path = staging_dir / item["relative_name"]
            actual_rows = 0
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                header = next(reader, [])
                if header != [mobile_header]:
                    header_errors += 1
                for row in reader:
                    if not row:
                        continue
                    mobile = row[0]
                    actual_rows += 1
                    if mobile in qc_seen:
                        overlaps += 1
                    qc_seen.add(mobile)
                    if work.execute("SELECT 1 FROM previous_sent WHERE mobile = ?", (mobile,)).fetchone():
                        previous_hits += 1
            if actual_rows != item["row_count"]:
                row_mismatches += 1
            sums[item["campaign_id"]] += actual_rows
            campaign = campaign_by_id[item["campaign_id"]]
            if actual_rows > int(campaign["chunk_size"]):
                chunk_limit_errors += 1
        total_mismatch = sum(
            1 for campaign_id, stat in stats.items() if sums[campaign_id] != stat["output_count"]
        )
        return [
            {"check_code": "NO_CROSS_CAMPAIGN_OVERLAP", "passed": overlaps == 0, "details": {"duplicate_count": overlaps}},
            {"check_code": "NO_PREVIOUS_SEND_IN_OUTPUT", "passed": previous_hits == 0, "details": {"hit_count": previous_hits}},
            {"check_code": "CHUNK_SIZE_LIMIT", "passed": chunk_limit_errors == 0, "details": {"error_count": chunk_limit_errors}},
            {"check_code": "CSV_HEADER_AND_ENCODING", "passed": header_errors == 0, "details": {"error_count": header_errors}},
            {"check_code": "FILE_ROW_COUNT", "passed": row_mismatches == 0, "details": {"error_count": row_mismatches}},
            {"check_code": "CAMPAIGN_TOTAL_RECONCILIATION", "passed": total_mismatch == 0, "details": {"error_count": total_mismatch}},
        ]

    def _build_manifest(self, **values: Any) -> dict[str, Any]:
        plan = values["plan"]
        output_files = values["output_files"]
        exclusion_files = values["exclusion_files"]
        stats = values["stats"]
        return {
            "schema_version": 1,
            "generated_at": utc_now(),
            "run_id": values["run_id"],
            "snapshot_id": values["snapshot_id"],
            "snapshot_hash": values["snapshot_hash"],
            "plan": {
                "id": plan["id"],
                "code": plan["code"],
                "title": plan["title"],
                "plan_date": plan["plan_date"],
                "revision": plan["revision"],
            },
            "output_version": values["version_no"],
            "mode": values["mode"],
            "base_output_version_id": values["base_output_version_id"],
            "files": [
                {
                    "file_name": item["relative_name"],
                    "campaign_id": item["campaign_id"],
                    "chunk_no": item["chunk_no"],
                    "row_count": item["row_count"],
                    "size_bytes": item["size_bytes"],
                    "sha256": item["sha256"],
                    "inherited_from_output_file_id": item["inherited_from_output_file_id"],
                }
                for item in output_files
            ],
            "exclusion_files": [
                {
                    "campaign_id": campaign_id,
                    "file_name": path.name,
                    "size_bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                }
                for campaign_id, path in exclusion_files.items()
            ],
            "campaign_results": list(stats.values()),
            "overlaps": values["overlaps"],
            "quality_checks": values["quality_checks"],
        }

    def _commit_success(
        self,
        *,
        request: ProcessingRequest,
        run_id: str,
        output_version_id: str,
        version_no: int,
        base_output_version_id: str | None,
        final_dir: Path,
        manifest_path: Path,
        output_files: list[dict[str, Any]],
        stats: dict[str, dict[str, Any]],
        overlaps: list[dict[str, Any]],
        quality_checks: list[dict[str, Any]],
        processed_campaign_ids: set[str],
    ) -> None:
        now = utc_now()
        with self.db.transaction(immediate=True) as connection:
            connection.execute(
                """INSERT INTO output_versions(
                    id, plan_id, run_id, version_no, base_output_version_id,
                    status, quality_status, output_directory, manifest_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    output_version_id, request.plan_id, run_id, version_no, base_output_version_id,
                    OutputStatus.READY, QualityStatus.PASSED, str(final_dir), str(manifest_path), now,
                ),
            )
            for item in output_files:
                connection.execute(
                    """INSERT INTO output_files(
                        id, output_version_id, campaign_id, chunk_no, row_count,
                        stored_path, sha256, size_bytes, inherited_from_output_file_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        item["id"], output_version_id, item["campaign_id"], item["chunk_no"],
                        item["row_count"], str(final_dir / item["relative_name"]), item["sha256"],
                        item["size_bytes"], item["inherited_from_output_file_id"],
                    ),
                )
            for stat in stats.values():
                exclusion_path = stat["exclusions_path"]
                if exclusion_path:
                    exclusion_path = str(final_dir / Path(exclusion_path).name)
                connection.execute(
                    """INSERT INTO campaign_results(
                        id, run_id, campaign_id, input_count, valid_count, invalid_count,
                        duplicate_count, previous_send_count, overlap_lost_count,
                        output_count, exclusions_path
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_id("cr"), run_id, stat["campaign_id"], stat["input_count"],
                        stat["valid_count"], stat["invalid_count"], stat["duplicate_count"],
                        stat["previous_send_count"], stat["overlap_lost_count"],
                        stat["output_count"], exclusion_path,
                    ),
                )
            for overlap in overlaps:
                connection.execute(
                    """INSERT INTO overlap_stats(
                        id, run_id, winner_campaign_id, loser_campaign_id, unique_count
                    ) VALUES (?, ?, ?, ?, ?)""",
                    (
                        new_id("ovl"), run_id, overlap["winner_campaign_id"],
                        overlap["loser_campaign_id"], overlap["unique_count"],
                    ),
                )
            for check in quality_checks:
                connection.execute(
                    """INSERT INTO quality_checks(
                        id, run_id, check_code, passed, details_json, checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        new_id("qc"), run_id, check["check_code"], int(check["passed"]),
                        json_dumps(check["details"]), now,
                    ),
                )
            connection.execute(
                """UPDATE processing_runs SET status = ?, progress = 100,
                   current_stage = 'FINALIZING', ended_at = ? WHERE id = ?""",
                (RunStatus.SUCCEEDED, now, run_id),
            )
            connection.execute(
                """UPDATE daily_plans SET status = ?, active_output_version_id = ?, updated_at = ?
                   WHERE id = ?""",
                (PlanStatus.COMPLETED, output_version_id, now, request.plan_id),
            )
            if processed_campaign_ids:
                placeholders = ",".join("?" for _ in processed_campaign_ids)
                connection.execute(
                    f"UPDATE campaigns SET pending_incremental = 0 WHERE id IN ({placeholders})",
                    tuple(processed_campaign_ids),
                )
            self.repository._audit(
                connection, request.actor_id, "RUN_SUCCEEDED", "ProcessingRun", run_id,
                after={"output_version_id": output_version_id, "version_no": version_no},
            )

    def _commit_failure(
        self,
        run_id: str,
        plan_id: str,
        actor_id: str,
        status: RunStatus,
        error_code: str,
        error_message: str,
    ) -> None:
        sanitized_message = error_message[:1000]
        with self.db.transaction(immediate=True) as connection:
            connection.execute(
                """UPDATE processing_runs SET status = ?, ended_at = ?, error_code = ?, error_message = ?
                   WHERE id = ?""",
                (status, utc_now(), error_code, sanitized_message, run_id),
            )
            connection.execute(
                "UPDATE daily_plans SET status = ?, updated_at = ? WHERE id = ?",
                (PlanStatus.FAILED, utc_now(), plan_id),
            )
            self.repository._audit(
                connection, actor_id, "RUN_FAILED" if status == RunStatus.FAILED else "RUN_CANCELLED",
                "ProcessingRun", run_id, after={"error_code": error_code, "message": sanitized_message},
            )

    def _emit(
        self,
        run_id: str,
        callback: ProgressCallback,
        stage: str,
        percent: int,
        message: str,
        processed_rows: int,
    ) -> None:
        percent = max(0, min(100, int(percent)))
        with self.db.transaction() as connection:
            connection.execute(
                "UPDATE processing_runs SET progress = ?, current_stage = ?, processed_rows = ? WHERE id = ?",
                (percent, stage, processed_rows, run_id),
            )
            row = connection.execute(
                "SELECT id FROM run_stages WHERE run_id = ? AND stage_code = ?", (run_id, stage)
            ).fetchone()
            if row is None:
                connection.execute(
                    "INSERT INTO run_stages(id, run_id, stage_code, status, counts_json, started_at) VALUES (?, ?, ?, 'RUNNING', ?, ?)",
                    (new_id("stage"), run_id, stage, json_dumps({"processed_rows": processed_rows}), utc_now()),
                )
            else:
                connection.execute(
                    "UPDATE run_stages SET counts_json = ? WHERE run_id = ? AND stage_code = ?",
                    (json_dumps({"processed_rows": processed_rows}), run_id, stage),
                )
        callback(ProgressEvent(stage, percent, message, processed_rows))

    @staticmethod
    def _record_exclusion(
        work: sqlite3.Connection,
        campaign_id: str,
        mobile_or_value: str,
        reason_code: str,
        source_file_id: str | None,
        source_row: int | None,
        winner_campaign_id: str | None = None,
    ) -> None:
        work.execute(
            """INSERT INTO exclusions(
                campaign_id, mobile_or_value, reason_code, source_file_id,
                source_row, winner_campaign_id
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            (campaign_id, mobile_or_value, reason_code, source_file_id, source_row, winner_campaign_id),
        )

    @staticmethod
    def _safe_export_value(raw: Any) -> str:
        if raw is None:
            return ""
        text = str(raw).replace("\r", " ").replace("\n", " ").strip()
        return text[:128]

    @staticmethod
    def _csv_safe(value: str) -> str:
        text = str(value)
        if text.startswith(("=", "+", "-", "@")):
            return "'" + text
        return text

    @staticmethod
    def _check_cancel(cancel_check: CancelCheck) -> None:
        if cancel_check():
            raise ProcessingCancelled()

    def _check_cancel_periodically(self, cancel_check: CancelCheck, processed_rows: int) -> None:
        if processed_rows % 2_000 == 0:
            self._check_cancel(cancel_check)
