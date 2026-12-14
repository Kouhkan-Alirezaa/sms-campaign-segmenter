from __future__ import annotations


class AppError(Exception):
    code = "APP_ERROR"
    user_message = "عملیات با خطا مواجه شد."

    def __init__(self, message: str | None = None, *, details: str | None = None):
        super().__init__(message or self.user_message)
        self.details = details


class ValidationError(AppError):
    code = "VALIDATION_ERROR"
    user_message = "اطلاعات واردشده معتبر نیست."


class PlanNotReadyError(AppError):
    code = "PLAN_NOT_READY"
    user_message = "برنامه آماده پردازش نیست."


class RevisionConflictError(AppError):
    code = "PLAN_REVISION_CONFLICT"
    user_message = "برنامه توسط کاربر دیگری تغییر کرده است."


class ActiveRunExistsError(AppError):
    code = "ACTIVE_RUN_EXISTS"
    user_message = "برای این برنامه یک پردازش فعال وجود دارد."


class FileTypeNotAllowedError(AppError):
    code = "FILE_TYPE_NOT_ALLOWED"
    user_message = "فرمت فایل مجاز نیست. فقط CSV و XLSX قابل استفاده‌اند."


class FileTooLargeError(AppError):
    code = "FILE_TOO_LARGE"
    user_message = "حجم فایل بیش از سقف تنظیم‌شده است."


class OutputAlreadySentError(AppError):
    code = "OUTPUT_ALREADY_SENT"
    user_message = "این نسخه قبلاً به‌عنوان ارسال‌شده ثبت شده است."


class PermissionDeniedError(AppError):
    code = "PERMISSION_DENIED"
    user_message = "برای انجام این عملیات دسترسی کافی ندارید."


class ProcessingCancelled(AppError):
    code = "RUN_CANCELLED"
    user_message = "پردازش با درخواست کاربر متوقف شد."

