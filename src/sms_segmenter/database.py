from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .constants import DB_SCHEMA_VERSION, DEFAULT_SETTINGS


SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS schema_info (
    version INTEGER NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    role TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK(must_change_password IN (0,1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_plans (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    plan_date TEXT NOT NULL,
    process_mode TEXT NOT NULL CHECK(process_mode IN ('FULL','INCREMENTAL')),
    previous_send_declared INTEGER NOT NULL DEFAULT 0 CHECK(previous_send_declared IN (0,1)),
    owner_id TEXT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    active_output_version_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_daily_plans_date_status ON daily_plans(plan_date, status);

CREATE TABLE IF NOT EXISTS plan_revisions (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES daily_plans(id),
    revision_no INTEGER NOT NULL,
    changes_json TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE(plan_id, revision_no)
);

CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES daily_plans(id),
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    product_name TEXT,
    priority INTEGER NOT NULL,
    chunk_size INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    pending_incremental INTEGER NOT NULL DEFAULT 1 CHECK(pending_incremental IN (0,1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(plan_id, code),
    UNIQUE(plan_id, priority)
);

CREATE INDEX IF NOT EXISTS idx_campaigns_plan_priority ON campaigns(plan_id, active, priority);

CREATE TABLE IF NOT EXISTS file_assets (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    original_name TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    uploader_id TEXT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_file_assets_sha ON file_assets(sha256);

CREATE TABLE IF NOT EXISTS file_bindings (
    id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES file_assets(id),
    plan_id TEXT NOT NULL REFERENCES daily_plans(id),
    campaign_id TEXT REFERENCES campaigns(id),
    order_no INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_campaign_file_order
ON file_bindings(campaign_id, order_no) WHERE active = 1 AND campaign_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS file_validations (
    id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES file_assets(id),
    sheet_name TEXT NOT NULL DEFAULT '',
    mobile_column TEXT NOT NULL,
    columns_json TEXT NOT NULL,
    preview_count INTEGER NOT NULL DEFAULT 0,
    valid_preview_count INTEGER NOT NULL DEFAULT 0,
    invalid_preview_count INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    validated_at TEXT NOT NULL,
    UNIQUE(file_id)
);

CREATE TABLE IF NOT EXISTS plan_snapshots (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES daily_plans(id),
    revision_no INTEGER NOT NULL,
    config_json TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processing_runs (
    id TEXT PRIMARY KEY,
    snapshot_id TEXT NOT NULL REFERENCES plan_snapshots(id),
    plan_id TEXT NOT NULL REFERENCES daily_plans(id),
    mode TEXT NOT NULL,
    base_output_version_id TEXT,
    retry_of_run_id TEXT,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    current_stage TEXT,
    processed_rows INTEGER NOT NULL DEFAULT 0,
    started_by TEXT NOT NULL REFERENCES users(id),
    started_at TEXT,
    ended_at TEXT,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_plan_created ON processing_runs(plan_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_run_per_plan
ON processing_runs(plan_id) WHERE status IN ('QUEUED','RUNNING','RETRYING','CANCEL_REQUESTED');

CREATE TABLE IF NOT EXISTS run_stages (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES processing_runs(id),
    stage_code TEXT NOT NULL,
    status TEXT NOT NULL,
    counts_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    ended_at TEXT,
    UNIQUE(run_id, stage_code)
);

CREATE TABLE IF NOT EXISTS campaign_results (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES processing_runs(id),
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    input_count INTEGER NOT NULL DEFAULT 0,
    valid_count INTEGER NOT NULL DEFAULT 0,
    invalid_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    previous_send_count INTEGER NOT NULL DEFAULT 0,
    overlap_lost_count INTEGER NOT NULL DEFAULT 0,
    output_count INTEGER NOT NULL DEFAULT 0,
    exclusions_path TEXT,
    UNIQUE(run_id, campaign_id)
);

CREATE TABLE IF NOT EXISTS overlap_stats (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES processing_runs(id),
    winner_campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    loser_campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    unique_count INTEGER NOT NULL,
    UNIQUE(run_id, winner_campaign_id, loser_campaign_id)
);

CREATE TABLE IF NOT EXISTS output_versions (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES daily_plans(id),
    run_id TEXT NOT NULL UNIQUE REFERENCES processing_runs(id),
    version_no INTEGER NOT NULL,
    base_output_version_id TEXT REFERENCES output_versions(id),
    status TEXT NOT NULL,
    quality_status TEXT NOT NULL,
    output_directory TEXT NOT NULL,
    manifest_path TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(plan_id, version_no)
);

CREATE TABLE IF NOT EXISTS output_files (
    id TEXT PRIMARY KEY,
    output_version_id TEXT NOT NULL REFERENCES output_versions(id),
    campaign_id TEXT NOT NULL REFERENCES campaigns(id),
    chunk_no INTEGER NOT NULL,
    row_count INTEGER NOT NULL,
    stored_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    inherited_from_output_file_id TEXT REFERENCES output_files(id),
    downloaded_at TEXT,
    UNIQUE(output_version_id, campaign_id, chunk_no)
);

CREATE TABLE IF NOT EXISTS send_registrations (
    id TEXT PRIMARY KEY,
    output_version_id TEXT NOT NULL REFERENCES output_versions(id),
    output_file_id TEXT REFERENCES output_files(id),
    sent_at TEXT NOT NULL,
    registered_by TEXT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_checks (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES processing_runs(id),
    check_code TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK(passed IN (0,1)),
    details_json TEXT NOT NULL DEFAULT '{}',
    checked_at TEXT NOT NULL,
    UNIQUE(run_id, check_code)
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    actor_id TEXT REFERENCES users(id),
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    before_json TEXT,
    after_json TEXT,
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events(created_at DESC);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def initialize(self, now: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(SCHEMA_SQL)
            current = connection.execute("SELECT MAX(version) AS version FROM schema_info").fetchone()["version"]
            if current is None:
                connection.execute(
                    "INSERT INTO schema_info(version, applied_at) VALUES (?, ?)",
                    (DB_SCHEMA_VERSION, now),
                )
            elif current != DB_SCHEMA_VERSION:
                raise RuntimeError(f"Unsupported database schema version: {current}")
            for key, value in DEFAULT_SETTINGS.items():
                connection.execute(
                    "INSERT OR IGNORE INTO settings(key, value, updated_at) VALUES (?, ?, ?)",
                    (key, value, now),
                )

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def json_dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def json_loads(value: str | None, default: object) -> object:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default

