from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

from .constants import FileKind, FileStatus, PlanStatus, ProcessMode, Role
from .database import Database, json_dumps, json_loads
from .errors import (
    ActiveRunExistsError,
    FileTooLargeError,
    OutputAlreadySentError,
    RevisionConflictError,
    ValidationError,
)
from .file_io import display_column_selector, inspect_file, preview_validation, safe_filename
from .models import ReadinessResult, UserSession
from .normalization import mask_mobile
from .paths import AppPaths
from .security import hash_password, verify_password


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str = "") -> str:
    value = uuid.uuid4().hex
    return f"{prefix}_{value}" if prefix else value


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Repository:
    def __init__(self, database: Database, paths: AppPaths):
        self.db = database
        self.paths = paths

    # --- Users and authentication -------------------------------------------------
    def user_count(self) -> int:
        with self.db.connect() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def create_user(
        self,
        username: str,
        display_name: str,
        password: str,
        role: str = Role.OPERATOR,
        *,
        actor_id: str | None = None,
    ) -> str:
        username = username.strip()
        display_name = display_name.strip()
        if not username or not display_name:
            raise ValidationError("نام کاربری و نام نمایشی الزامی است.")
        try:
            role_value = Role(role).value
        except ValueError as exc:
            raise ValidationError("نقش کاربر معتبر نیست.") from exc
        password_hash, password_salt = hash_password(password)
        user_id = new_id("usr")
        now = utc_now()
        try:
            with self.db.transaction(immediate=True) as connection:
                connection.execute(
                    """INSERT INTO users(
                        id, username, display_name, password_hash, password_salt,
                        role, active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                    (user_id, username, display_name, password_hash, password_salt, role_value, now, now),
                )
                self._audit(
                    connection,
                    actor_id or user_id,
                    "USER_CREATED",
                    "User",
                    user_id,
                    after={"username": username, "display_name": display_name, "role": role_value},
                )
        except sqlite3.IntegrityError as exc:
            raise ValidationError("این نام کاربری قبلاً ثبت شده است.") from exc
        return user_id

    def authenticate(self, username: str, password: str) -> UserSession | None:
        with self.db.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE AND active = 1",
                (username.strip(),),
            ).fetchone()
            if row is None or not verify_password(password, row["password_hash"], row["password_salt"]):
                return None
            now = utc_now()
            connection.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, row["id"]))
            self._audit(connection, row["id"], "USER_LOGIN", "User", row["id"])
            return UserSession(row["id"], row["username"], row["display_name"], row["role"])

    def list_users(self) -> list[dict[str, Any]]:
        with self.db.connect() as connection:
            rows = connection.execute(
                "SELECT id, username, display_name, role, active, created_at, last_login_at FROM users ORDER BY display_name"
            ).fetchall()
            return [dict(row) for row in rows]

    def reset_password(self, user_id: str, new_password: str, actor_id: str) -> None:
        password_hash, salt = hash_password(new_password)
        with self.db.transaction(immediate=True) as connection:
            connection.execute(
                "UPDATE users SET password_hash = ?, password_salt = ?, updated_at = ? WHERE id = ?",
                (password_hash, salt, utc_now(), user_id),
            )
            self._audit(connection, actor_id, "USER_PASSWORD_RESET", "User", user_id)

    # --- Settings -----------------------------------------------------------------
    def settings(self) -> dict[str, str]:
        with self.db.connect() as connection:
            return {row["key"]: row["value"] for row in connection.execute("SELECT key, value FROM settings")}

    def update_settings(self, values: dict[str, str], actor_id: str) -> None:
        now = utc_now()
        with self.db.transaction(immediate=True) as connection:
            for key, value in values.items():
                connection.execute(
                    """INSERT INTO settings(key, value, revision, updated_by, updated_at)
                       VALUES (?, ?, 1, ?, ?)
                       ON CONFLICT(key) DO UPDATE SET
                         value = excluded.value,
                         revision = settings.revision + 1,
                         updated_by = excluded.updated_by,
                         updated_at = excluded.updated_at""",
                    (key, str(value), actor_id, now),
                )
            self._audit(connection, actor_id, "SETTINGS_UPDATED", "Settings", None, after=values)

    # --- Plans --------------------------------------------------------------------
    def create_plan(
        self,
        title: str,
        plan_date: str,
        process_mode: str,
        has_previous_sends: bool,
        actor_id: str,
    ) -> str:
        title = title.strip()
        plan_date = plan_date.strip().replace("/", "").translate(
            str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
        )
        if not title:
            raise ValidationError("عنوان برنامه الزامی است.")
        if len(plan_date) != 8 or not plan_date.isdigit():
            raise ValidationError("تاریخ برنامه باید به‌شکل ۱۴۰۵۰۶۱۰ ثبت شود.")
        try:
            mode = ProcessMode(process_mode).value
        except ValueError as exc:
            raise ValidationError("نوع پردازش معتبر نیست.") from exc
        plan_id = new_id("plan")
        now = utc_now()
        with self.db.transaction(immediate=True) as connection:
            daily_sequence = connection.execute(
                "SELECT COUNT(*) FROM daily_plans WHERE plan_date = ?", (plan_date,)
            ).fetchone()[0] + 1
            code = f"DP-{plan_date}-{daily_sequence:02d}"
            connection.execute(
                """INSERT INTO daily_plans(
                    id, code, title, plan_date, process_mode, previous_send_declared,
                    owner_id, status, revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (
                    plan_id, code, title, plan_date, mode, int(has_previous_sends),
                    actor_id, PlanStatus.DRAFT, now, now,
                ),
            )
            connection.execute(
                "INSERT INTO plan_revisions(id, plan_id, revision_no, changes_json, created_by, created_at) VALUES (?, ?, 1, ?, ?, ?)",
                (new_id("rev"), plan_id, json_dumps({"created": True}), actor_id, now),
            )
            self._audit(connection, actor_id, "PLAN_CREATED", "DailyPlan", plan_id, after={"code": code, "title": title})
        return plan_id

    def update_plan(
        self,
        plan_id: str,
        revision_expected: int,
        actor_id: str,
        *,
        title: str | None = None,
        process_mode: str | None = None,
        has_previous_sends: bool | None = None,
    ) -> int:
        changes: dict[str, Any] = {}
        if title is not None:
            title = title.strip()
            if not title:
                raise ValidationError("عنوان برنامه الزامی است.")
            changes["title"] = title
        if process_mode is not None:
            changes["process_mode"] = ProcessMode(process_mode).value
        if has_previous_sends is not None:
            changes["previous_send_declared"] = int(has_previous_sends)
        if not changes:
            return revision_expected
        with self.db.transaction(immediate=True) as connection:
            row = connection.execute("SELECT * FROM daily_plans WHERE id = ?", (plan_id,)).fetchone()
            if row is None:
                raise ValidationError("برنامه یافت نشد.")
            if row["revision"] != revision_expected:
                raise RevisionConflictError()
            updates = ", ".join(f"{key} = ?" for key in changes)
            new_revision = revision_expected + 1
            new_status = self._status_after_effective_change(row["status"])
            connection.execute(
                f"UPDATE daily_plans SET {updates}, status = ?, revision = ?, updated_at = ? WHERE id = ?",
                (*changes.values(), new_status, new_revision, utc_now(), plan_id),
            )
            self._record_revision(connection, plan_id, new_revision, changes, actor_id)
            self._audit(connection, actor_id, "PLAN_UPDATED", "DailyPlan", plan_id, before=dict(row), after=changes)
            return new_revision

    def list_plans(self, *, limit: int = 200, include_archived: bool = False) -> list[dict[str, Any]]:
        where = "" if include_archived else "WHERE p.status <> 'ARCHIVED'"
        with self.db.connect() as connection:
            rows = connection.execute(
                f"""SELECT p.*,
                       (SELECT COUNT(*) FROM campaigns c WHERE c.plan_id = p.id AND c.active = 1) AS campaign_count,
                       (SELECT COUNT(*) FROM file_bindings b WHERE b.plan_id = p.id AND b.active = 1) AS file_count,
                       (SELECT r.progress FROM processing_runs r WHERE r.plan_id = p.id ORDER BY r.created_at DESC LIMIT 1) AS last_progress,
                       (SELECT r.status FROM processing_runs r WHERE r.plan_id = p.id ORDER BY r.created_at DESC LIMIT 1) AS last_run_status
                    FROM daily_plans p {where}
                    ORDER BY p.plan_date DESC, p.created_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self.db.connect() as connection:
            plan = row_to_dict(connection.execute("SELECT * FROM daily_plans WHERE id = ?", (plan_id,)).fetchone())
            if plan is None:
                return None
            plan["campaigns"] = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM campaigns WHERE plan_id = ? AND active = 1 ORDER BY priority", (plan_id,)
                )
            ]
            plan["files"] = [
                dict(row)
                for row in connection.execute(
                    """SELECT b.id AS binding_id, b.campaign_id, b.order_no, b.active,
                              f.*, v.sheet_name, v.mobile_column, v.status AS validation_status,
                              v.preview_count, v.valid_preview_count, v.invalid_preview_count,
                              v.warnings_json
                       FROM file_bindings b
                       JOIN file_assets f ON f.id = b.file_id
                       LEFT JOIN file_validations v ON v.file_id = f.id
                       WHERE b.plan_id = ? AND b.active = 1
                       ORDER BY COALESCE(b.campaign_id, ''), b.order_no""",
                    (plan_id,),
                )
            ]
            return plan

    def archive_plan(self, plan_id: str, actor_id: str) -> None:
        with self.db.transaction(immediate=True) as connection:
            connection.execute(
                "UPDATE daily_plans SET status = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
                (PlanStatus.ARCHIVED, utc_now(), plan_id),
            )
            self._audit(connection, actor_id, "PLAN_ARCHIVED", "DailyPlan", plan_id)

    def add_campaign(
        self,
        plan_id: str,
        code: str,
        name: str,
        product_name: str,
        chunk_size: int,
        actor_id: str,
    ) -> str:
        code = reformat_campaign_code(code)
        name = name.strip()
        if not code or not name:
            raise ValidationError("کد و نام کمپین الزامی است.")
        settings = self.settings()
        minimum = int(settings["min_chunk_size"])
        maximum = int(settings["max_chunk_size"])
        if not minimum <= int(chunk_size) <= maximum:
            raise ValidationError(f"اندازه چانک باید بین {minimum:,} و {maximum:,} باشد.")
        campaign_id = new_id("cmp")
        now = utc_now()
        try:
            with self.db.transaction(immediate=True) as connection:
                priority = connection.execute(
                    "SELECT COALESCE(MAX(priority), 0) + 1 FROM campaigns WHERE plan_id = ? AND active = 1",
                    (plan_id,),
                ).fetchone()[0]
                connection.execute(
                    """INSERT INTO campaigns(
                        id, plan_id, code, name, product_name, priority, chunk_size,
                        active, pending_incremental, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)""",
                    (campaign_id, plan_id, code, name, product_name.strip(), priority, int(chunk_size), now, now),
                )
                self._touch_plan(connection, plan_id, actor_id, {"campaign_added": campaign_id})
                self._audit(connection, actor_id, "CAMPAIGN_CREATED", "Campaign", campaign_id, after={"code": code, "name": name})
        except sqlite3.IntegrityError as exc:
            raise ValidationError("کد کمپین تکراری است.") from exc
        return campaign_id

    def reorder_campaigns(self, plan_id: str, ordered_campaign_ids: list[str], actor_id: str) -> None:
        with self.db.transaction(immediate=True) as connection:
            current = [
                row["id"] for row in connection.execute(
                    "SELECT id FROM campaigns WHERE plan_id = ? AND active = 1 ORDER BY priority", (plan_id,)
                )
            ]
            if set(current) != set(ordered_campaign_ids):
                raise ValidationError("فهرست کمپین‌ها برای تغییر اولویت معتبر نیست.")
            for offset, campaign_id in enumerate(ordered_campaign_ids, start=1):
                connection.execute("UPDATE campaigns SET priority = ? WHERE id = ?", (-offset, campaign_id))
            for priority, campaign_id in enumerate(ordered_campaign_ids, start=1):
                connection.execute(
                    "UPDATE campaigns SET priority = ?, updated_at = ? WHERE id = ?",
                    (priority, utc_now(), campaign_id),
                )
            self._touch_plan(connection, plan_id, actor_id, {"campaign_order": ordered_campaign_ids})
            self._audit(connection, actor_id, "CAMPAIGN_ORDER_CHANGED", "DailyPlan", plan_id, after={"order": ordered_campaign_ids})

    def deactivate_campaign(self, campaign_id: str, actor_id: str) -> None:
        with self.db.transaction(immediate=True) as connection:
            row = connection.execute("SELECT plan_id FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            if row is None:
                return
            connection.execute("UPDATE campaigns SET active = 0, updated_at = ? WHERE id = ?", (utc_now(), campaign_id))
            self._touch_plan(connection, row["plan_id"], actor_id, {"campaign_deactivated": campaign_id})
            self._audit(connection, actor_id, "CAMPAIGN_DEACTIVATED", "Campaign", campaign_id)

    # --- Files --------------------------------------------------------------------
    def add_file(
        self,
        plan_id: str,
        source_path: Path,
        actor_id: str,
        *,
        campaign_id: str | None,
        kind: str,
        sheet_name: str | None = None,
        mobile_column: str | None = None,
    ) -> str:
        file_kind = FileKind(kind)
        if file_kind == FileKind.CAMPAIGN_INPUT and not campaign_id:
            raise ValidationError("فایل ورودی باید به یک کمپین متصل شود.")
        if file_kind == FileKind.PREVIOUS_SEND:
            campaign_id = None
        inspection = inspect_file(source_path)
        max_size = int(self.settings()["max_file_size_mb"]) * 1024 * 1024
        if inspection.size_bytes > max_size:
            raise FileTooLargeError()
        selected_sheet = sheet_name if sheet_name is not None else inspection.suggested_sheet
        selected_column = mobile_column or inspection.suggested_column
        if selected_sheet is None or selected_column is None:
            raise ValidationError("Sheet و ستون موبایل باید انتخاب شوند.")
        if selected_column not in inspection.columns_by_sheet.get(selected_sheet, []):
            raise ValidationError("ستون انتخاب‌شده در Sheet وجود ندارد.")

        preview_total, preview_valid, preview_invalid = preview_validation(
            inspection.path, selected_sheet, selected_column
        )
        warnings = list(inspection.warnings)
        if preview_total == 0:
            warnings.append("فایل داده‌ای برای پردازش ندارد.")
        elif preview_invalid / preview_total >= 0.20:
            warnings.append("بیش از ۲۰٪ رکوردهای نمونه نامعتبر هستند.")
        validation_status = FileStatus.WARNING if warnings else FileStatus.VALID
        file_id = new_id("file")
        binding_id = new_id("bind")
        stored_dir = self.paths.files / plan_id
        stored_dir.mkdir(parents=True, exist_ok=True)
        stored_path = stored_dir / f"{file_id}_{safe_filename(inspection.path.name)}"
        shutil.copy2(inspection.path, stored_path)
        now = utc_now()
        try:
            with self.db.transaction(immediate=True) as connection:
                order_no = connection.execute(
                    """SELECT COALESCE(MAX(order_no), 0) + 1 FROM file_bindings
                       WHERE plan_id = ? AND active = 1 AND campaign_id IS ?""",
                    (plan_id, campaign_id),
                ).fetchone()[0]
                connection.execute(
                    """INSERT INTO file_assets(
                        id, kind, original_name, stored_path, sha256, size_bytes,
                        uploader_id, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        file_id, file_kind.value, inspection.path.name, str(stored_path),
                        inspection.sha256, inspection.size_bytes, actor_id,
                        validation_status.value, now,
                    ),
                )
                connection.execute(
                    "INSERT INTO file_bindings(id, file_id, plan_id, campaign_id, order_no, active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
                    (binding_id, file_id, plan_id, campaign_id, order_no, now),
                )
                connection.execute(
                    """INSERT INTO file_validations(
                        id, file_id, sheet_name, mobile_column, columns_json,
                        preview_count, valid_preview_count, invalid_preview_count,
                        warnings_json, status, validated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_id("val"), file_id, selected_sheet, selected_column,
                        json_dumps(inspection.columns_by_sheet), preview_total, preview_valid,
                        preview_invalid, json_dumps(warnings), validation_status.value, now,
                    ),
                )
                self._touch_plan(connection, plan_id, actor_id, {"file_added": file_id})
                self._audit(
                    connection, actor_id, "FILE_ATTACHED", "FileAsset", file_id,
                    after={"kind": file_kind.value, "name": inspection.path.name, "campaign_id": campaign_id},
                )
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise
        return file_id

    def detach_file(self, binding_id: str, actor_id: str) -> None:
        with self.db.transaction(immediate=True) as connection:
            row = connection.execute("SELECT plan_id, file_id FROM file_bindings WHERE id = ?", (binding_id,)).fetchone()
            if row is None:
                return
            connection.execute("UPDATE file_bindings SET active = 0 WHERE id = ?", (binding_id,))
            connection.execute("UPDATE file_assets SET status = ? WHERE id = ?", (FileStatus.DETACHED, row["file_id"]))
            self._touch_plan(connection, row["plan_id"], actor_id, {"file_detached": row["file_id"]})
            self._audit(connection, actor_id, "FILE_DETACHED", "FileAsset", row["file_id"])

    def readiness(self, plan_id: str) -> ReadinessResult:
        plan = self.get_plan(plan_id)
        if plan is None:
            return ReadinessResult(False, ["برنامه یافت نشد."], [])
        errors: list[str] = []
        warnings: list[str] = []
        campaigns = plan["campaigns"]
        if not campaigns:
            errors.append("حداقل یک کمپین فعال لازم است.")
        campaign_file_counts = {campaign["id"]: 0 for campaign in campaigns}
        previous_count = 0
        for file_item in plan["files"]:
            if file_item["kind"] == FileKind.PREVIOUS_SEND:
                previous_count += 1
            elif file_item["campaign_id"] in campaign_file_counts:
                campaign_file_counts[file_item["campaign_id"]] += 1
            if file_item.get("validation_status") not in (FileStatus.VALID, FileStatus.WARNING):
                errors.append(f"فایل {file_item['original_name']} معتبر نیست.")
            if file_item.get("validation_status") == FileStatus.WARNING:
                warnings.append(f"فایل {file_item['original_name']} دارای هشدار اعتبارسنجی است.")
        for campaign in campaigns:
            if campaign_file_counts[campaign["id"]] == 0:
                errors.append(f"کمپین «{campaign['name']}» فایل معتبر ندارد.")
        if bool(plan["previous_send_declared"]) and previous_count == 0:
            errors.append("وجود ارسال قبلی اعلام شده اما فایلی برای آن بارگذاری نشده است.")
        if plan["process_mode"] == ProcessMode.INCREMENTAL and not plan.get("active_output_version_id"):
            errors.append("پردازش افزایشی به یک نسخه خروجی مبنا نیاز دارد.")
        return ReadinessResult(not errors, errors, warnings)

    # --- Output and audit views ----------------------------------------------------
    def list_runs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    """SELECT r.*, p.title AS plan_title, p.code AS plan_code, p.plan_date
                       FROM processing_runs r JOIN daily_plans p ON p.id = r.plan_id
                       ORDER BY r.created_at DESC LIMIT ?""",
                    (limit,),
                )
            ]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.db.connect() as connection:
            run = row_to_dict(connection.execute("SELECT * FROM processing_runs WHERE id = ?", (run_id,)).fetchone())
            if run is None:
                return None
            run["campaign_results"] = [
                dict(row)
                for row in connection.execute(
                    """SELECT cr.*, c.name AS campaign_name, c.code AS campaign_code
                       FROM campaign_results cr JOIN campaigns c ON c.id = cr.campaign_id
                       WHERE cr.run_id = ? ORDER BY c.priority""",
                    (run_id,),
                )
            ]
            run["quality_checks"] = [
                dict(row) for row in connection.execute("SELECT * FROM quality_checks WHERE run_id = ?", (run_id,))
            ]
            run["overlaps"] = [
                dict(row)
                for row in connection.execute(
                    """SELECT o.*, w.name AS winner_name, l.name AS loser_name
                       FROM overlap_stats o
                       JOIN campaigns w ON w.id = o.winner_campaign_id
                       JOIN campaigns l ON l.id = o.loser_campaign_id
                       WHERE o.run_id = ?""",
                    (run_id,),
                )
            ]
            return run

    def list_outputs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.connect() as connection:
            versions = [
                dict(row)
                for row in connection.execute(
                    """SELECT ov.*, p.code AS plan_code, p.title AS plan_title, p.plan_date,
                              (SELECT COUNT(*) FROM output_files f WHERE f.output_version_id = ov.id) AS file_count,
                              (SELECT COALESCE(SUM(row_count), 0) FROM output_files f WHERE f.output_version_id = ov.id) AS row_count
                       FROM output_versions ov JOIN daily_plans p ON p.id = ov.plan_id
                       ORDER BY ov.created_at DESC LIMIT ?""",
                    (limit,),
                )
            ]
            return versions

    def get_output_version(self, output_version_id: str) -> dict[str, Any] | None:
        with self.db.connect() as connection:
            version = row_to_dict(
                connection.execute(
                    """SELECT ov.*, p.code AS plan_code, p.title AS plan_title, p.plan_date
                       FROM output_versions ov JOIN daily_plans p ON p.id = ov.plan_id
                       WHERE ov.id = ?""",
                    (output_version_id,),
                ).fetchone()
            )
            if version is None:
                return None
            version["files"] = [
                dict(row)
                for row in connection.execute(
                    """SELECT f.*, c.code AS campaign_code, c.name AS campaign_name
                       FROM output_files f JOIN campaigns c ON c.id = f.campaign_id
                       WHERE f.output_version_id = ? ORDER BY c.priority, f.chunk_no""",
                    (output_version_id,),
                )
            ]
            return version

    def register_download(self, output_file_id: str, actor_id: str) -> Path:
        with self.db.transaction(immediate=True) as connection:
            row = connection.execute("SELECT stored_path FROM output_files WHERE id = ?", (output_file_id,)).fetchone()
            if row is None:
                raise ValidationError("فایل خروجی یافت نشد.")
            path = Path(row["stored_path"])
            if not path.is_file():
                raise ValidationError("فایل خروجی روی دیسک موجود نیست.")
            connection.execute("UPDATE output_files SET downloaded_at = ? WHERE id = ?", (utc_now(), output_file_id))
            self._audit(connection, actor_id, "OUTPUT_DOWNLOADED", "OutputFile", output_file_id)
            return path

    def mark_output_sent(self, output_version_id: str, actor_id: str, sent_at: str, reason: str = "") -> None:
        with self.db.transaction(immediate=True) as connection:
            row = connection.execute("SELECT * FROM output_versions WHERE id = ?", (output_version_id,)).fetchone()
            if row is None:
                raise ValidationError("نسخه خروجی یافت نشد.")
            if row["status"] == "SENT":
                raise OutputAlreadySentError()
            connection.execute("UPDATE output_versions SET status = 'SENT' WHERE id = ?", (output_version_id,))
            connection.execute(
                """INSERT INTO send_registrations(
                    id, output_version_id, output_file_id, sent_at, registered_by,
                    status, reason, created_at
                ) VALUES (?, ?, NULL, ?, ?, 'SENT', ?, ?)""",
                (new_id("send"), output_version_id, sent_at, actor_id, reason.strip(), utc_now()),
            )
            connection.execute(
                "UPDATE daily_plans SET status = ?, updated_at = ? WHERE id = ?",
                (PlanStatus.SENT, utc_now(), row["plan_id"]),
            )
            self._audit(connection, actor_id, "OUTPUT_MARKED_SENT", "OutputVersion", output_version_id, after={"sent_at": sent_at, "reason": reason})

    def list_audit_events(self, limit: int = 500) -> list[dict[str, Any]]:
        with self.db.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    """SELECT a.*, u.username, u.display_name
                       FROM audit_events a LEFT JOIN users u ON u.id = a.actor_id
                       ORDER BY a.created_at DESC LIMIT ?""",
                    (limit,),
                )
            ]

    # --- Internal helpers ----------------------------------------------------------
    def _touch_plan(self, connection: sqlite3.Connection, plan_id: str, actor_id: str, changes: dict[str, Any]) -> int:
        row = connection.execute("SELECT revision, status FROM daily_plans WHERE id = ?", (plan_id,)).fetchone()
        if row is None:
            raise ValidationError("برنامه یافت نشد.")
        revision = int(row["revision"]) + 1
        status = self._status_after_effective_change(row["status"])
        connection.execute(
            "UPDATE daily_plans SET revision = ?, status = ?, updated_at = ? WHERE id = ?",
            (revision, status, utc_now(), plan_id),
        )
        self._record_revision(connection, plan_id, revision, changes, actor_id)
        return revision

    @staticmethod
    def _status_after_effective_change(current_status: str) -> str:
        if current_status in (PlanStatus.COMPLETED, PlanStatus.SENT):
            return PlanStatus.OUTDATED
        if current_status in (PlanStatus.PROCESSING,):
            raise ActiveRunExistsError()
        return PlanStatus.DRAFT

    @staticmethod
    def _record_revision(
        connection: sqlite3.Connection,
        plan_id: str,
        revision: int,
        changes: dict[str, Any],
        actor_id: str,
    ) -> None:
        connection.execute(
            "INSERT INTO plan_revisions(id, plan_id, revision_no, changes_json, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (new_id("rev"), plan_id, revision, json_dumps(changes), actor_id, utc_now()),
        )

    @staticmethod
    def _audit(
        connection: sqlite3.Connection,
        actor_id: str | None,
        action: str,
        entity_type: str,
        entity_id: str | None,
        *,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        connection.execute(
            """INSERT INTO audit_events(
                id, actor_id, action, entity_type, entity_id, before_json,
                after_json, correlation_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                new_id("audit"), actor_id, action, entity_type, entity_id,
                json_dumps(sanitize_for_audit(before)) if before is not None else None,
                json_dumps(sanitize_for_audit(after)) if after is not None else None,
                new_id("corr"), utc_now(),
            ),
        )


def sanitize_for_audit(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            lower = str(key).lower()
            if any(token in lower for token in ("password", "secret", "token", "salt", "hash")):
                sanitized[key] = "[REDACTED]"
            elif "mobile" in lower or "phone" in lower or "msisdn" in lower:
                sanitized[key] = mask_mobile(str(item))
            else:
                sanitized[key] = sanitize_for_audit(item)
        return sanitized
    if isinstance(value, list):
        return [sanitize_for_audit(item) for item in value]
    return value


def reformat_campaign_code(code: str) -> str:
    allowed = "".join(ch for ch in code.strip().upper().replace(" ", "_") if ch.isalnum() or ch in "_-" )
    return allowed[:32]
