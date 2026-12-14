from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator


@dataclass(slots=True)
class UserSession:
    user_id: str
    username: str
    display_name: str
    role: str


@dataclass(slots=True)
class FileInspection:
    path: Path
    file_type: str
    sheets: list[str]
    columns_by_sheet: dict[str, list[str]]
    suggested_sheet: str | None
    suggested_column: str | None
    size_bytes: int
    sha256: str
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MobileRecord:
    raw_value: Any
    row_number: int
    normalized: str | None
    reason_code: str | None


@dataclass(slots=True)
class ProcessingRequest:
    plan_id: str
    actor_id: str
    mode: str
    base_output_version_id: str | None = None
    retry_of_run_id: str | None = None
    acknowledged_warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ProgressEvent:
    stage: str
    percent: int
    message: str
    processed_rows: int = 0


ProgressCallback = Callable[[ProgressEvent], None]
CancelCheck = Callable[[], bool]


@dataclass(slots=True)
class ProcessingResult:
    run_id: str
    output_version_id: str
    version_no: int
    output_directory: Path
    manifest_path: Path
    campaign_results: list[dict[str, Any]]
    quality_checks: list[dict[str, Any]]


@dataclass(slots=True)
class ReadinessResult:
    ready: bool
    errors: list[str]
    warnings: list[str]


MobileIterator = Iterator[tuple[Any, int]]
