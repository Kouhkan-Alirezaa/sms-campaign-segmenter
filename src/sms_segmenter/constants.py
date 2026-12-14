from __future__ import annotations

from enum import StrEnum


APP_NAME_FA = "سامانه سگمنت و آماده‌سازی پیامک"
APP_NAME_EN = "SMS Campaign Segmenter"
APP_VERSION = "1.0.0"
DB_SCHEMA_VERSION = 1


class PlanStatus(StrEnum):
    DRAFT = "DRAFT"
    READY = "READY"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    OUTDATED = "OUTDATED"
    SENT = "SENT"
    ARCHIVED = "ARCHIVED"


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    RETRYING = "RETRYING"


class FileKind(StrEnum):
    CAMPAIGN_INPUT = "CAMPAIGN_INPUT"
    PREVIOUS_SEND = "PREVIOUS_SEND"


class FileStatus(StrEnum):
    QUEUED = "QUEUED"
    VALIDATING = "VALIDATING"
    VALID = "VALID"
    WARNING = "WARNING"
    ACTION_REQUIRED = "ACTION_REQUIRED"
    INVALID = "INVALID"
    REPLACED = "REPLACED"
    DETACHED = "DETACHED"


class ProcessMode(StrEnum):
    FULL = "FULL"
    INCREMENTAL = "INCREMENTAL"


class OutputStatus(StrEnum):
    READY = "READY"
    SENT = "SENT"
    REVERSED = "REVERSED"


class QualityStatus(StrEnum):
    PENDING = "PENDING"
    PASSED = "PASSED"
    FAILED = "FAILED"


class Role(StrEnum):
    VIEWER = "VIEWER"
    OPERATOR = "OPERATOR"
    SUPERVISOR = "SUPERVISOR"
    OUTPUT_MANAGER = "OUTPUT_MANAGER"
    BUSINESS_MANAGER = "BUSINESS_MANAGER"
    ADMIN = "ADMIN"
    TECH_SUPPORT = "TECH_SUPPORT"
    AUDITOR = "AUDITOR"


ROLE_LABELS_FA = {
    Role.VIEWER: "مشاهده‌گر",
    Role.OPERATOR: "کارشناس عملیات",
    Role.SUPERVISOR: "ناظر پردازش",
    Role.OUTPUT_MANAGER: "مسئول خروجی",
    Role.BUSINESS_MANAGER: "مدیر کسب‌وکار",
    Role.ADMIN: "مدیر سامانه",
    Role.TECH_SUPPORT: "پشتیبان فنی",
    Role.AUDITOR: "ممیز",
}


PLAN_STATUS_LABELS_FA = {
    PlanStatus.DRAFT: "پیش‌نویس",
    PlanStatus.READY: "آماده پردازش",
    PlanStatus.PROCESSING: "در حال پردازش",
    PlanStatus.COMPLETED: "پردازش‌شده",
    PlanStatus.FAILED: "ناموفق",
    PlanStatus.OUTDATED: "نیازمند پردازش مجدد",
    PlanStatus.SENT: "ارسال‌شده",
    PlanStatus.ARCHIVED: "بایگانی‌شده",
}


RUN_STAGE_LABELS_FA = {
    "PREPARING": "آماده‌سازی و ساخت Snapshot",
    "READING_PREVIOUS": "خواندن ارسال‌های قبلی",
    "READING_CAMPAIGNS": "خواندن و نرمال‌سازی کمپین‌ها",
    "DEDUPLICATING": "حذف تکرار داخلی",
    "EXCLUDING_PREVIOUS": "حذف ارسال‌های قبلی",
    "RESOLVING_OVERLAPS": "رفع هم‌پوشانی",
    "CHUNKING": "تولید چانک‌ها",
    "QUALITY_CHECK": "کنترل کیفیت",
    "FINALIZING": "نهایی‌سازی",
}


DEFAULT_SETTINGS = {
    "max_file_size_mb": "250",
    "default_chunk_size": "100000",
    "min_chunk_size": "1",
    "max_chunk_size": "1000000",
    "input_retention_days": "90",
    "temp_retention_hours": "24",
    "csv_encoding": "utf-8-sig",
    "mobile_header": "mobile",
    "allow_multiple_plans_per_date": "1",
}


PERMISSIONS_BY_ROLE = {
    Role.VIEWER: {"view"},
    Role.OPERATOR: {"view", "manage_plans", "upload"},
    Role.SUPERVISOR: {"view", "run", "retry", "cancel"},
    Role.OUTPUT_MANAGER: {"view", "download", "mark_sent"},
    Role.BUSINESS_MANAGER: {"view", "reports"},
    Role.ADMIN: {
        "view", "manage_plans", "upload", "run", "retry", "cancel",
        "download", "mark_sent", "reports", "audit", "manage_users",
        "manage_settings", "reverse_send",
    },
    Role.TECH_SUPPORT: {"view", "technical_logs"},
    Role.AUDITOR: {"view", "audit", "reports"},
}

