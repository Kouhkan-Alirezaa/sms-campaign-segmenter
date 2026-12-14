from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..constants import ProcessMode, ROLE_LABELS_FA, Role
from ..file_io import display_column_selector
from ..models import FileInspection, ReadinessResult


def show_error(parent, title: str, error: Exception) -> None:
    message = getattr(error, "user_message", str(error))
    details = getattr(error, "details", None)
    box = QMessageBox(QMessageBox.Critical, title, message, QMessageBox.Ok, parent)
    if details:
        box.setDetailedText(str(details))
    box.exec()


class SetupAdminDialog(QDialog):
    def __init__(self, repository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.setWindowTitle("راه‌اندازی اولیه")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        title = QLabel("ایجاد مدیر اولیه سامانه")
        title.setObjectName("PageTitle")
        note = QLabel("این مرحله فقط در اولین اجرا نمایش داده می‌شود. رمز عبور حداقل ۸ نویسه باشد.")
        note.setWordWrap(True)
        form = QFormLayout()
        self.username = QLineEdit("admin")
        self.display_name = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.confirm = QLineEdit()
        self.confirm.setEchoMode(QLineEdit.Password)
        form.addRow("نام کاربری", self.username)
        form.addRow("نام و نام خانوادگی", self.display_name)
        form.addRow("رمز عبور", self.password)
        form.addRow("تکرار رمز عبور", self.confirm)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("ایجاد مدیر")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(title)
        layout.addWidget(note)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _save(self) -> None:
        if self.password.text() != self.confirm.text():
            QMessageBox.warning(self, "رمز عبور", "رمز عبور و تکرار آن یکسان نیستند.")
            return
        try:
            self.repository.create_user(
                self.username.text(), self.display_name.text(), self.password.text(), Role.ADMIN
            )
            self.accept()
        except Exception as exc:
            show_error(self, "ایجاد مدیر", exc)


class LoginDialog(QDialog):
    def __init__(self, repository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.session = None
        self.setWindowTitle("ورود به سامانه")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        title = QLabel("سامانه سگمنت و آماده‌سازی پیامک")
        title.setObjectName("PageTitle")
        subtitle = QLabel("برای ادامه نام کاربری و رمز عبور را وارد کنید.")
        form = QFormLayout()
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.returnPressed.connect(self._login)
        form.addRow("نام کاربری", self.username)
        form.addRow("رمز عبور", self.password)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("ورود")
        buttons.button(QDialogButtonBox.Cancel).setText("خروج")
        buttons.accepted.connect(self._login)
        buttons.rejected.connect(self.reject)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(10)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _login(self) -> None:
        session = self.repository.authenticate(self.username.text(), self.password.text())
        if session is None:
            QMessageBox.warning(self, "ورود ناموفق", "نام کاربری یا رمز عبور صحیح نیست.")
            self.password.clear()
            return
        self.session = session
        self.accept()


class NewPlanDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("برنامه روزانه جدید")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit()
        self.plan_date = QLineEdit()
        self.plan_date.setPlaceholderText("مثال: ۱۴۰۵۰۶۱۰")
        self.mode = QComboBox()
        self.mode.addItem("پردازش کامل", ProcessMode.FULL.value)
        self.mode.addItem("پردازش افزایشی", ProcessMode.INCREMENTAL.value)
        self.previous = QComboBox()
        self.previous.addItem("خیر؛ ارسال قبلی نداریم", False)
        self.previous.addItem("بله؛ فایل ارسال قبلی بارگذاری می‌شود", True)
        form.addRow("عنوان برنامه *", self.title)
        form.addRow("تاریخ شمسی برنامه *", self.plan_date)
        form.addRow("نوع پردازش", self.mode)
        form.addRow("ارسال قبلی وجود دارد؟", self.previous)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("ایجاد برنامه")
        buttons.button(QDialogButtonBox.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "title": self.title.text(),
            "plan_date": self.plan_date.text(),
            "process_mode": self.mode.currentData(),
            "has_previous_sends": bool(self.previous.currentData()),
        }


class CampaignDialog(QDialog):
    def __init__(self, default_chunk_size: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("افزودن کمپین")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText("مثال: SHOP")
        self.name = QLineEdit()
        self.product = QLineEdit()
        self.chunk_size = QSpinBox()
        self.chunk_size.setRange(1, 1_000_000)
        self.chunk_size.setValue(default_chunk_size)
        self.chunk_size.setSingleStep(50_000)
        self.chunk_size.setGroupSeparatorShown(True)
        form.addRow("کد کمپین *", self.code)
        form.addRow("نام کمپین *", self.name)
        form.addRow("محصول / واحد", self.product)
        form.addRow("اندازه چانک", self.chunk_size)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("افزودن")
        buttons.button(QDialogButtonBox.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "code": self.code.text(),
            "name": self.name.text(),
            "product_name": self.product.text(),
            "chunk_size": self.chunk_size.value(),
        }


class FileSelectionDialog(QDialog):
    def __init__(self, inspection: FileInspection, parent=None):
        super().__init__(parent)
        self.inspection = inspection
        self.setWindowTitle("انتخاب Sheet و ستون موبایل")
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        info = QLabel(f"فایل: {inspection.path.name}\nحجم: {inspection.size_bytes / 1024 / 1024:.2f} MB")
        info.setWordWrap(True)
        form = QFormLayout()
        self.sheet = QComboBox()
        for sheet in inspection.sheets:
            self.sheet.addItem(sheet or "CSV", sheet)
        self.column = QComboBox()
        self.sheet.currentIndexChanged.connect(self._load_columns)
        form.addRow("Sheet", self.sheet)
        form.addRow("ستون موبایل", self.column)
        warnings = QLabel("\n".join(inspection.warnings))
        warnings.setWordWrap(True)
        warnings.setStyleSheet("color:#9a4b00")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("تأیید")
        buttons.button(QDialogButtonBox.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(info)
        layout.addLayout(form)
        if inspection.warnings:
            layout.addWidget(warnings)
        layout.addWidget(buttons)
        if inspection.suggested_sheet is not None:
            index = self.sheet.findData(inspection.suggested_sheet)
            if index >= 0:
                self.sheet.setCurrentIndex(index)
        self._load_columns()

    def _load_columns(self) -> None:
        self.column.clear()
        sheet = self.sheet.currentData()
        for selector in self.inspection.columns_by_sheet.get(sheet, []):
            self.column.addItem(display_column_selector(selector), selector)
        if sheet == self.inspection.suggested_sheet and self.inspection.suggested_column:
            index = self.column.findData(self.inspection.suggested_column)
            if index >= 0:
                self.column.setCurrentIndex(index)

    def values(self) -> tuple[str, str]:
        return str(self.sheet.currentData()), str(self.column.currentData())


class ReviewRunDialog(QDialog):
    def __init__(self, plan: dict, readiness: ReadinessResult, parent=None):
        super().__init__(parent)
        self.setWindowTitle("مرور نهایی و شروع پردازش")
        self.setMinimumSize(570, 420)
        layout = QVBoxLayout(self)
        summary = QLabel(
            f"برنامه: {plan['title']}\nتاریخ: {plan['plan_date']}\n"
            f"تعداد کمپین: {len(plan['campaigns'])}\nتعداد فایل: {len(plan['files'])}\n"
            f"نوع پردازش: {'کامل' if plan['process_mode'] == 'FULL' else 'افزایشی'}"
        )
        summary.setWordWrap(True)
        details = QPlainTextEdit()
        details.setReadOnly(True)
        lines = []
        if readiness.errors:
            lines.append("خطاهای مسدودکننده:\n" + "\n".join(f"• {item}" for item in readiness.errors))
        if readiness.warnings:
            lines.append("هشدارها:\n" + "\n".join(f"• {item}" for item in readiness.warnings))
        if not lines:
            lines.append("تمام کنترل‌های آمادگی با موفقیت انجام شدند.")
        details.setPlainText("\n\n".join(lines))
        self.ack = QCheckBox("هشدارها را مطالعه کردم و مسئولیت شروع پردازش را می‌پذیرم.")
        self.ack.setVisible(bool(readiness.warnings))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setText("ساخت Snapshot و شروع")
        self.ok_button.setEnabled(readiness.ready and not readiness.warnings)
        buttons.button(QDialogButtonBox.Cancel).setText("بازگشت")
        self.ack.toggled.connect(lambda checked: self.ok_button.setEnabled(readiness.ready and checked))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(summary)
        layout.addWidget(details, 1)
        layout.addWidget(self.ack)
        layout.addWidget(buttons)


class MarkSentDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ثبت ارسال خروجی")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        warning = QLabel("ثبت ارسال مستقل از دانلود است و نسخه را قفل می‌کند.")
        warning.setWordWrap(True)
        form = QFormLayout()
        self.sent_at = QLineEdit(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.reason = QLineEdit()
        form.addRow("زمان ارسال", self.sent_at)
        form.addRow("توضیح", self.reason)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("ثبت قطعی ارسال")
        buttons.button(QDialogButtonBox.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(warning)
        layout.addLayout(form)
        layout.addWidget(buttons)


class UserDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("کاربر جدید")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.username = QLineEdit()
        self.display_name = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.role = QComboBox()
        for role, label in ROLE_LABELS_FA.items():
            self.role.addItem(label, role.value)
        form.addRow("نام کاربری", self.username)
        form.addRow("نام نمایشی", self.display_name)
        form.addRow("رمز موقت", self.password)
        form.addRow("نقش", self.role)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("ایجاد")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "username": self.username.text(),
            "display_name": self.display_name.text(),
            "password": self.password.text(),
            "role": self.role.currentData(),
        }

