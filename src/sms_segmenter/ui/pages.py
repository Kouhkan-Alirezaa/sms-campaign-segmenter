from __future__ import annotations

import json
import shutil
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..constants import (
    FileKind,
    PLAN_STATUS_LABELS_FA,
    ROLE_LABELS_FA,
    RUN_STAGE_LABELS_FA,
    PlanStatus,
    ProcessMode,
    Role,
)
from ..file_io import display_column_selector, inspect_file
from ..security import has_permission
from .dialogs import (
    CampaignDialog,
    FileSelectionDialog,
    MarkSentDialog,
    NewPlanDialog,
    ReviewRunDialog,
    UserDialog,
    show_error,
)


def configure_table(table: QTableWidget, headers: list[str]) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.setSortingEnabled(False)


def set_item(table: QTableWidget, row: int, column: int, value, *, user_data=None) -> QTableWidgetItem:
    item = QTableWidgetItem("" if value is None else str(value))
    item.setTextAlignment(Qt.AlignVCenter | Qt.AlignRight)
    if user_data is not None:
        item.setData(Qt.UserRole, user_data)
    table.setItem(row, column, item)
    return item


def page_header(title: str, subtitle: str) -> tuple[QWidget, QHBoxLayout]:
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 6)
    texts = QVBoxLayout()
    title_label = QLabel(title)
    title_label.setObjectName("PageTitle")
    subtitle_label = QLabel(subtitle)
    subtitle_label.setObjectName("PageSubtitle")
    subtitle_label.setWordWrap(True)
    texts.addWidget(title_label)
    texts.addWidget(subtitle_label)
    layout.addLayout(texts, 1)
    return container, layout


class BasePage(QWidget):
    def __init__(self, repository, session, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.session = session

    def refresh(self) -> None:
        pass


class MetricCard(QFrame):
    def __init__(self, title: str, value: str = "۰", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("MetricValue")
        title_label = QLabel(title)
        title_label.setObjectName("MetricTitle")
        layout.addWidget(self.value_label)
        layout.addWidget(title_label)

    def set_value(self, value) -> None:
        self.value_label.setText(str(value))


class DashboardPage(BasePage):
    create_plan_requested = Signal()

    def __init__(self, repository, session, parent=None):
        super().__init__(repository, session, parent)
        layout = QVBoxLayout(self)
        header, header_layout = page_header(
            "داشبورد",
            "نمای سریع برنامه‌ها، پردازش‌های جاری و خروجی‌های آماده؛ بدون نمایش شماره کامل موبایل.",
        )
        create_button = QPushButton("برنامه روزانه جدید")
        create_button.setObjectName("PrimaryButton")
        create_button.clicked.connect(self.create_plan_requested)
        create_button.setEnabled(has_permission(session, "manage_plans"))
        header_layout.addWidget(create_button)
        layout.addWidget(header)

        cards = QHBoxLayout()
        self.today_card = MetricCard("برنامه‌های فعال")
        self.running_card = MetricCard("در حال پردازش")
        self.ready_card = MetricCard("خروجی آماده")
        self.action_card = MetricCard("نیازمند اقدام")
        for card in (self.today_card, self.running_card, self.ready_card, self.action_card):
            cards.addWidget(card)
        layout.addLayout(cards)

        recent_group = QGroupBox("برنامه‌های اخیر")
        recent_layout = QVBoxLayout(recent_group)
        self.table = QTableWidget()
        configure_table(self.table, ["کد", "عنوان", "تاریخ", "کمپین", "فایل", "وضعیت"])
        recent_layout.addWidget(self.table)
        layout.addWidget(recent_group, 1)

    def refresh(self) -> None:
        plans = self.repository.list_plans(limit=30)
        runs = self.repository.list_runs(limit=100)
        outputs = self.repository.list_outputs(limit=100)
        self.today_card.set_value(len(plans))
        self.running_card.set_value(sum(1 for run in runs if run["status"] in ("RUNNING", "QUEUED", "RETRYING")))
        self.ready_card.set_value(sum(1 for output in outputs if output["status"] == "READY"))
        self.action_card.set_value(sum(1 for plan in plans if plan["status"] in ("FAILED", "OUTDATED", "DRAFT")))
        self.table.setRowCount(len(plans))
        for row, plan in enumerate(plans):
            values = [
                plan["code"], plan["title"], plan["plan_date"], plan["campaign_count"],
                plan["file_count"], PLAN_STATUS_LABELS_FA.get(plan["status"], plan["status"]),
            ]
            for column, value in enumerate(values):
                set_item(self.table, row, column, value)
        self.table.resizeColumnsToContents()


class PlansPage(BasePage):
    process_requested = Signal(str, str, object)

    def __init__(self, repository, session, parent=None):
        super().__init__(repository, session, parent)
        self.current_plan_id: str | None = None
        layout = QVBoxLayout(self)
        header, header_layout = page_header(
            "برنامه‌های روزانه",
            "تعریف کمپین‌ها، بارگذاری فایل‌ها، تعیین اولویت و شروع پردازش کنترل‌شده.",
        )
        self.new_button = QPushButton("برنامه جدید")
        self.new_button.setObjectName("PrimaryButton")
        self.new_button.clicked.connect(self.create_plan)
        self.refresh_button = QPushButton("به‌روزرسانی")
        self.refresh_button.clicked.connect(self.refresh)
        header_layout.addWidget(self.refresh_button)
        header_layout.addWidget(self.new_button)
        layout.addWidget(header)

        splitter = QSplitter(Qt.Vertical)
        plans_box = QGroupBox("فهرست برنامه‌ها")
        plans_layout = QVBoxLayout(plans_box)
        self.plans_table = QTableWidget()
        configure_table(self.plans_table, ["کد", "عنوان", "تاریخ", "نوع", "نسخه", "وضعیت"])
        self.plans_table.itemSelectionChanged.connect(self._plan_selected)
        plans_layout.addWidget(self.plans_table)
        splitter.addWidget(plans_box)

        details_box = QGroupBox("جزئیات برنامه انتخاب‌شده")
        details_layout = QVBoxLayout(details_box)
        self.detail_label = QLabel("یک برنامه را انتخاب کنید.")
        self.detail_label.setWordWrap(True)
        details_layout.addWidget(self.detail_label)
        actions = QHBoxLayout()
        self.add_campaign_button = QPushButton("افزودن کمپین")
        self.add_file_button = QPushButton("فایل کمپین")
        self.add_previous_button = QPushButton("فایل ارسال قبلی")
        self.move_up_button = QPushButton("اولویت بالاتر")
        self.move_down_button = QPushButton("اولویت پایین‌تر")
        self.run_button = QPushButton("مرور و شروع پردازش")
        self.run_button.setObjectName("PrimaryButton")
        self.archive_button = QPushButton("بایگانی")
        self.archive_button.setObjectName("DangerButton")
        self.add_campaign_button.clicked.connect(self.add_campaign)
        self.add_file_button.clicked.connect(lambda: self.add_file(FileKind.CAMPAIGN_INPUT))
        self.add_previous_button.clicked.connect(lambda: self.add_file(FileKind.PREVIOUS_SEND))
        self.move_up_button.clicked.connect(lambda: self.move_campaign(-1))
        self.move_down_button.clicked.connect(lambda: self.move_campaign(1))
        self.run_button.clicked.connect(self.review_and_run)
        self.archive_button.clicked.connect(self.archive_plan)
        for button in (
            self.add_campaign_button, self.add_file_button, self.add_previous_button,
            self.move_up_button, self.move_down_button, self.archive_button, self.run_button,
        ):
            actions.addWidget(button)
        actions.addStretch(1)
        details_layout.addLayout(actions)
        tabs = QTabWidget()
        self.campaigns_table = QTableWidget()
        configure_table(self.campaigns_table, ["اولویت", "کد", "نام", "محصول", "چانک", "افزایشی جدید"])
        self.files_table = QTableWidget()
        configure_table(self.files_table, ["نوع", "کمپین", "نام فایل", "Sheet", "ستون موبایل", "اعتبارسنجی"])
        tabs.addTab(self.campaigns_table, "کمپین‌ها")
        tabs.addTab(self.files_table, "فایل‌ها")
        details_layout.addWidget(tabs, 1)
        splitter.addWidget(details_box)
        splitter.setSizes([300, 420])
        layout.addWidget(splitter, 1)

        can_manage = has_permission(session, "manage_plans")
        for button in (self.new_button, self.add_campaign_button, self.add_file_button, self.add_previous_button,
                       self.move_up_button, self.move_down_button, self.archive_button):
            button.setEnabled(can_manage)
        self.run_button.setEnabled(has_permission(session, "run"))

    def refresh(self) -> None:
        selected = self.current_plan_id
        plans = self.repository.list_plans(limit=200)
        self.plans_table.setRowCount(len(plans))
        row_to_select = -1
        for row, plan in enumerate(plans):
            mode = "کامل" if plan["process_mode"] == ProcessMode.FULL else "افزایشی"
            values = [
                plan["code"], plan["title"], plan["plan_date"], mode, plan["revision"],
                PLAN_STATUS_LABELS_FA.get(plan["status"], plan["status"]),
            ]
            for column, value in enumerate(values):
                set_item(self.plans_table, row, column, value, user_data=plan["id"] if column == 0 else None)
            if plan["id"] == selected:
                row_to_select = row
        self.plans_table.resizeColumnsToContents()
        if row_to_select >= 0:
            self.plans_table.selectRow(row_to_select)
        elif plans:
            self.plans_table.selectRow(0)
        else:
            self.current_plan_id = None
            self._load_detail(None)

    def create_plan(self) -> None:
        dialog = NewPlanDialog(self)
        if dialog.exec() != QDialogAccepted:
            return
        try:
            self.current_plan_id = self.repository.create_plan(actor_id=self.session.user_id, **dialog.values())
            self.refresh()
        except Exception as exc:
            show_error(self, "ایجاد برنامه", exc)

    def _plan_selected(self) -> None:
        items = self.plans_table.selectedItems()
        if not items:
            return
        self.current_plan_id = self.plans_table.item(items[0].row(), 0).data(Qt.UserRole)
        self._load_detail(self.current_plan_id)

    def _load_detail(self, plan_id: str | None) -> None:
        self.campaigns_table.setRowCount(0)
        self.files_table.setRowCount(0)
        if not plan_id:
            self.detail_label.setText("یک برنامه را انتخاب کنید.")
            return
        plan = self.repository.get_plan(plan_id)
        if plan is None:
            return
        self.detail_label.setText(
            f"{plan['code']} | {plan['title']} | تاریخ {plan['plan_date']} | "
            f"Revision {plan['revision']} | وضعیت {PLAN_STATUS_LABELS_FA.get(plan['status'], plan['status'])}"
        )
        self.campaigns_table.setRowCount(len(plan["campaigns"]))
        campaign_names = {campaign["id"]: campaign["name"] for campaign in plan["campaigns"]}
        for row, campaign in enumerate(plan["campaigns"]):
            values = [
                campaign["priority"], campaign["code"], campaign["name"], campaign["product_name"],
                f"{campaign['chunk_size']:,}", "بله" if campaign["pending_incremental"] else "خیر",
            ]
            for column, value in enumerate(values):
                set_item(self.campaigns_table, row, column, value, user_data=campaign["id"] if column == 0 else None)
        self.files_table.setRowCount(len(plan["files"]))
        for row, item in enumerate(plan["files"]):
            kind = "ارسال قبلی" if item["kind"] == FileKind.PREVIOUS_SEND else "ورودی کمپین"
            values = [
                kind, campaign_names.get(item["campaign_id"], "—"), item["original_name"],
                item.get("sheet_name") or "CSV", display_column_selector(item.get("mobile_column") or ""),
                item.get("validation_status") or item["status"],
            ]
            for column, value in enumerate(values):
                set_item(self.files_table, row, column, value, user_data=item["binding_id"] if column == 0 else None)
        self.campaigns_table.resizeColumnsToContents()
        self.files_table.resizeColumnsToContents()

    def add_campaign(self) -> None:
        if not self.current_plan_id:
            return
        default_chunk = int(self.repository.settings()["default_chunk_size"])
        dialog = CampaignDialog(default_chunk, self)
        if dialog.exec() != QDialogAccepted:
            return
        try:
            self.repository.add_campaign(self.current_plan_id, actor_id=self.session.user_id, **dialog.values())
            self.refresh()
        except Exception as exc:
            show_error(self, "افزودن کمپین", exc)

    def add_file(self, kind: FileKind) -> None:
        if not self.current_plan_id:
            return
        plan = self.repository.get_plan(self.current_plan_id)
        if plan is None:
            return
        campaign_id = None
        if kind == FileKind.CAMPAIGN_INPUT:
            if not plan["campaigns"]:
                QMessageBox.information(self, "کمپین", "ابتدا یک کمپین ایجاد کنید.")
                return
            labels = [f"{item['priority']} | {item['name']} ({item['code']})" for item in plan["campaigns"]]
            selected, accepted = QInputDialog.getItem(self, "انتخاب کمپین", "فایل به کدام کمپین متصل شود؟", labels, 0, False)
            if not accepted:
                return
            campaign_id = plan["campaigns"][labels.index(selected)]["id"]
        filename, _ = QFileDialog.getOpenFileName(self, "انتخاب فایل", "", "فایل داده (*.csv *.xlsx)")
        if not filename:
            return
        try:
            inspection = inspect_file(Path(filename))
            selection = FileSelectionDialog(inspection, self)
            if selection.exec() != QDialogAccepted:
                return
            sheet, column = selection.values()
            self.repository.add_file(
                self.current_plan_id,
                Path(filename),
                self.session.user_id,
                campaign_id=campaign_id,
                kind=kind.value,
                sheet_name=sheet,
                mobile_column=column,
            )
            self.refresh()
        except Exception as exc:
            show_error(self, "بارگذاری فایل", exc)

    def move_campaign(self, direction: int) -> None:
        if not self.current_plan_id:
            return
        row = self.campaigns_table.currentRow()
        if row < 0:
            return
        target = row + direction
        if target < 0 or target >= self.campaigns_table.rowCount():
            return
        ids = [self.campaigns_table.item(index, 0).data(Qt.UserRole) for index in range(self.campaigns_table.rowCount())]
        ids[row], ids[target] = ids[target], ids[row]
        try:
            self.repository.reorder_campaigns(self.current_plan_id, ids, self.session.user_id)
            self.refresh()
            self.campaigns_table.selectRow(target)
        except Exception as exc:
            show_error(self, "تغییر اولویت", exc)

    def review_and_run(self) -> None:
        if not self.current_plan_id:
            return
        plan = self.repository.get_plan(self.current_plan_id)
        readiness = self.repository.readiness(self.current_plan_id)
        dialog = ReviewRunDialog(plan, readiness, self)
        if dialog.exec() == QDialogAccepted:
            self.process_requested.emit(self.current_plan_id, plan["process_mode"], None)

    def archive_plan(self) -> None:
        if not self.current_plan_id:
            return
        if QMessageBox.question(self, "بایگانی برنامه", "برنامه انتخاب‌شده بایگانی شود؟") != QMessageBox.Yes:
            return
        try:
            self.repository.archive_plan(self.current_plan_id, self.session.user_id)
            self.current_plan_id = None
            self.refresh()
        except Exception as exc:
            show_error(self, "بایگانی", exc)


class RunsPage(BasePage):
    retry_requested = Signal(str, str)
    cancel_requested = Signal(str)

    def __init__(self, repository, session, parent=None):
        super().__init__(repository, session, parent)
        layout = QVBoxLayout(self)
        header, header_layout = page_header("پردازش‌ها", "مراحل اجرا، پیشرفت، خطا و Retry از Snapshot قبلی.")
        refresh = QPushButton("به‌روزرسانی")
        refresh.clicked.connect(self.refresh)
        self.retry_button = QPushButton("Retry")
        self.cancel_button = QPushButton("توقف کنترل‌شده")
        self.retry_button.clicked.connect(self.retry_selected)
        self.cancel_button.clicked.connect(self.cancel_selected)
        header_layout.addWidget(refresh)
        header_layout.addWidget(self.retry_button)
        header_layout.addWidget(self.cancel_button)
        layout.addWidget(header)
        self.table = QTableWidget()
        configure_table(self.table, ["Run", "برنامه", "تاریخ", "نوع", "مرحله", "پیشرفت", "وضعیت", "شروع"])
        layout.addWidget(self.table, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.message = QLabel("پردازش فعالی در این پنجره وجود ندارد.")
        layout.addWidget(self.progress)
        layout.addWidget(self.message)
        self.retry_button.setEnabled(has_permission(session, "retry"))
        self.cancel_button.setEnabled(has_permission(session, "cancel"))

    def refresh(self) -> None:
        runs = self.repository.list_runs()
        self.table.setRowCount(len(runs))
        for row, run in enumerate(runs):
            values = [
                run["id"][-10:], run["plan_title"], run["plan_date"], run["mode"],
                RUN_STAGE_LABELS_FA.get(run["current_stage"], run["current_stage"]),
                f"{run['progress']}٪", run["status"], run["started_at"] or "—",
            ]
            for column, value in enumerate(values):
                data = {"run_id": run["id"], "plan_id": run["plan_id"], "status": run["status"]} if column == 0 else None
                set_item(self.table, row, column, value, user_data=data)
        self.table.resizeColumnsToContents()

    def update_progress(self, event) -> None:
        self.progress.setValue(event.percent)
        self.message.setText(f"{event.message} | {event.processed_rows:,} ردیف")
        if event.percent in (100,) or event.percent % 10 == 0:
            self.refresh()

    def _selected(self):
        row = self.table.currentRow()
        if row < 0:
            return None
        return self.table.item(row, 0).data(Qt.UserRole)

    def retry_selected(self) -> None:
        selected = self._selected()
        if not selected:
            return
        if selected["status"] not in ("FAILED", "CANCELLED"):
            QMessageBox.information(self, "Retry", "فقط Run ناموفق یا متوقف‌شده قابل Retry است.")
            return
        self.retry_requested.emit(selected["plan_id"], selected["run_id"])

    def cancel_selected(self) -> None:
        selected = self._selected()
        if selected and selected["status"] in ("RUNNING", "QUEUED", "RETRYING"):
            self.cancel_requested.emit(selected["run_id"])


class OutputsPage(BasePage):
    def __init__(self, repository, session, parent=None):
        super().__init__(repository, session, parent)
        self.current_version_id: str | None = None
        layout = QVBoxLayout(self)
        header, header_layout = page_header("خروجی‌ها", "دانلود فایل‌ها و ثبت مستقل وضعیت ارسال هر نسخه.")
        refresh = QPushButton("به‌روزرسانی")
        refresh.clicked.connect(self.refresh)
        self.download_button = QPushButton("دانلود فایل انتخاب‌شده")
        self.open_folder_button = QPushButton("بازکردن پوشه نسخه")
        self.sent_button = QPushButton("ثبت ارسال نسخه")
        self.sent_button.setObjectName("PrimaryButton")
        self.download_button.clicked.connect(self.download_selected)
        self.open_folder_button.clicked.connect(self.open_folder)
        self.sent_button.clicked.connect(self.mark_sent)
        for button in (refresh, self.download_button, self.open_folder_button, self.sent_button):
            header_layout.addWidget(button)
        layout.addWidget(header)
        splitter = QSplitter(Qt.Vertical)
        self.versions_table = QTableWidget()
        configure_table(self.versions_table, ["برنامه", "تاریخ", "نسخه", "فایل", "ردیف", "کیفیت", "وضعیت"])
        self.versions_table.itemSelectionChanged.connect(self._version_selected)
        self.files_table = QTableWidget()
        configure_table(self.files_table, ["کمپین", "چانک", "نام فایل", "ردیف", "حجم", "دانلود"])
        splitter.addWidget(self.versions_table)
        splitter.addWidget(self.files_table)
        splitter.setSizes([300, 350])
        layout.addWidget(splitter, 1)
        self.download_button.setEnabled(has_permission(session, "download"))
        self.sent_button.setEnabled(has_permission(session, "mark_sent"))

    def refresh(self) -> None:
        versions = self.repository.list_outputs()
        self.versions_table.setRowCount(len(versions))
        target_row = -1
        for row, version in enumerate(versions):
            values = [
                version["plan_title"], version["plan_date"], f"v{version['version_no']:02d}",
                version["file_count"], f"{version['row_count']:,}", version["quality_status"], version["status"],
            ]
            for column, value in enumerate(values):
                set_item(self.versions_table, row, column, value, user_data=version["id"] if column == 0 else None)
            if version["id"] == self.current_version_id:
                target_row = row
        self.versions_table.resizeColumnsToContents()
        if target_row >= 0:
            self.versions_table.selectRow(target_row)
        elif versions:
            self.versions_table.selectRow(0)
        else:
            self.current_version_id = None
            self.files_table.setRowCount(0)

    def _version_selected(self) -> None:
        row = self.versions_table.currentRow()
        if row < 0:
            return
        self.current_version_id = self.versions_table.item(row, 0).data(Qt.UserRole)
        version = self.repository.get_output_version(self.current_version_id)
        if version is None:
            return
        self.files_table.setRowCount(len(version["files"]))
        for index, item in enumerate(version["files"]):
            values = [
                item["campaign_name"], item["chunk_no"], Path(item["stored_path"]).name,
                f"{item['row_count']:,}", f"{item['size_bytes'] / 1024:.1f} KB", item["downloaded_at"] or "—",
            ]
            for column, value in enumerate(values):
                set_item(self.files_table, index, column, value, user_data=item["id"] if column == 0 else None)
        self.files_table.resizeColumnsToContents()

    def download_selected(self) -> None:
        row = self.files_table.currentRow()
        if row < 0:
            return
        output_file_id = self.files_table.item(row, 0).data(Qt.UserRole)
        version = self.repository.get_output_version(self.current_version_id)
        item = next(value for value in version["files"] if value["id"] == output_file_id)
        destination, _ = QFileDialog.getSaveFileName(self, "ذخیره خروجی", Path(item["stored_path"]).name, "CSV (*.csv)")
        if not destination:
            return
        try:
            source = self.repository.register_download(output_file_id, self.session.user_id)
            shutil.copy2(source, destination)
            QMessageBox.information(self, "دانلود", "فایل با موفقیت ذخیره شد. وضعیت ارسال تغییری نکرد.")
            self._version_selected()
        except Exception as exc:
            show_error(self, "دانلود خروجی", exc)

    def open_folder(self) -> None:
        if not self.current_version_id:
            return
        version = self.repository.get_output_version(self.current_version_id)
        QDesktopServices.openUrl(QUrl.fromLocalFile(version["output_directory"]))

    def mark_sent(self) -> None:
        if not self.current_version_id:
            return
        dialog = MarkSentDialog(self)
        if dialog.exec() != QDialogAccepted:
            return
        if QMessageBox.question(self, "تأیید نهایی", "نسخه خروجی به‌عنوان ارسال‌شده ثبت و قفل شود؟") != QMessageBox.Yes:
            return
        try:
            self.repository.mark_output_sent(
                self.current_version_id, self.session.user_id, dialog.sent_at.text(), dialog.reason.text()
            )
            self.refresh()
        except Exception as exc:
            show_error(self, "ثبت ارسال", exc)


class HistoryPage(BasePage):
    def __init__(self, repository, session, parent=None):
        super().__init__(repository, session, parent)
        layout = QVBoxLayout(self)
        header, header_layout = page_header("تاریخچه و ممیزی", "رویدادهای حساس بدون ثبت شماره کامل موبایل.")
        refresh = QPushButton("به‌روزرسانی")
        refresh.clicked.connect(self.refresh)
        header_layout.addWidget(refresh)
        layout.addWidget(header)
        self.table = QTableWidget()
        configure_table(self.table, ["زمان", "کاربر", "عملیات", "نوع موجودیت", "شناسه", "جزئیات"])
        layout.addWidget(self.table, 1)

    def refresh(self) -> None:
        events = self.repository.list_audit_events()
        self.table.setRowCount(len(events))
        for row, event in enumerate(events):
            details = event["after_json"] or event["before_json"] or ""
            values = [
                event["created_at"], event["display_name"] or event["username"] or "سیستم",
                event["action"], event["entity_type"], event["entity_id"] or "—", details,
            ]
            for column, value in enumerate(values):
                set_item(self.table, row, column, value)
        self.table.resizeColumnsToContents()


class SettingsPage(BasePage):
    def __init__(self, repository, session, maintenance, parent=None):
        super().__init__(repository, session, parent)
        self.maintenance = maintenance
        layout = QVBoxLayout(self)
        header, header_layout = page_header("مدیریت سامانه", "تنظیمات پردازش، کاربران، نسخه پشتیبان و مسیر داده.")
        self.save_button = QPushButton("ذخیره تنظیمات")
        self.save_button.setObjectName("PrimaryButton")
        self.save_button.clicked.connect(self.save_settings)
        self.backup_button = QPushButton("ایجاد نسخه پشتیبان")
        self.backup_button.clicked.connect(self.create_backup)
        header_layout.addWidget(self.backup_button)
        header_layout.addWidget(self.save_button)
        layout.addWidget(header)
        tabs = QTabWidget()

        settings_widget = QWidget()
        form = QFormLayout(settings_widget)
        self.max_file_size = QSpinBox()
        self.max_file_size.setRange(1, 5000)
        self.default_chunk = QSpinBox()
        self.default_chunk.setRange(1, 1_000_000)
        self.default_chunk.setSingleStep(50_000)
        self.max_chunk = QSpinBox()
        self.max_chunk.setRange(1, 5_000_000)
        self.temp_retention = QSpinBox()
        self.temp_retention.setRange(1, 720)
        self.input_retention = QSpinBox()
        self.input_retention.setRange(1, 3650)
        self.data_path = QLineEdit(str(repository.paths.root))
        self.data_path.setReadOnly(True)
        form.addRow("سقف حجم فایل (MB)", self.max_file_size)
        form.addRow("اندازه پیش‌فرض چانک", self.default_chunk)
        form.addRow("حداکثر اندازه چانک", self.max_chunk)
        form.addRow("نگهداری فایل موقت (ساعت)", self.temp_retention)
        form.addRow("نگهداری ورودی (روز)", self.input_retention)
        form.addRow("مسیر داده", self.data_path)
        tabs.addTab(settings_widget, "تنظیمات")

        users_widget = QWidget()
        users_layout = QVBoxLayout(users_widget)
        user_actions = QHBoxLayout()
        self.add_user_button = QPushButton("کاربر جدید")
        self.reset_password_button = QPushButton("بازنشانی رمز")
        self.add_user_button.clicked.connect(self.add_user)
        self.reset_password_button.clicked.connect(self.reset_password)
        user_actions.addWidget(self.add_user_button)
        user_actions.addWidget(self.reset_password_button)
        user_actions.addStretch(1)
        self.users_table = QTableWidget()
        configure_table(self.users_table, ["نام کاربری", "نام نمایشی", "نقش", "فعال", "آخرین ورود"])
        users_layout.addLayout(user_actions)
        users_layout.addWidget(self.users_table)
        tabs.addTab(users_widget, "کاربران")
        layout.addWidget(tabs, 1)

        can_settings = has_permission(session, "manage_settings")
        can_users = has_permission(session, "manage_users")
        self.save_button.setEnabled(can_settings)
        self.add_user_button.setEnabled(can_users)
        self.reset_password_button.setEnabled(can_users)
        self.backup_button.setEnabled(can_settings)

    def refresh(self) -> None:
        settings = self.repository.settings()
        self.max_file_size.setValue(int(settings["max_file_size_mb"]))
        self.default_chunk.setValue(int(settings["default_chunk_size"]))
        self.max_chunk.setValue(int(settings["max_chunk_size"]))
        self.temp_retention.setValue(int(settings["temp_retention_hours"]))
        self.input_retention.setValue(int(settings["input_retention_days"]))
        users = self.repository.list_users()
        self.users_table.setRowCount(len(users))
        for row, user in enumerate(users):
            label = ROLE_LABELS_FA.get(Role(user["role"]), user["role"])
            values = [user["username"], user["display_name"], label, "بله" if user["active"] else "خیر", user["last_login_at"] or "—"]
            for column, value in enumerate(values):
                set_item(self.users_table, row, column, value, user_data=user["id"] if column == 0 else None)
        self.users_table.resizeColumnsToContents()

    def save_settings(self) -> None:
        values = {
            "max_file_size_mb": str(self.max_file_size.value()),
            "default_chunk_size": str(self.default_chunk.value()),
            "max_chunk_size": str(self.max_chunk.value()),
            "temp_retention_hours": str(self.temp_retention.value()),
            "input_retention_days": str(self.input_retention.value()),
        }
        try:
            self.repository.update_settings(values, self.session.user_id)
            QMessageBox.information(self, "تنظیمات", "تنظیمات ذخیره شد.")
        except Exception as exc:
            show_error(self, "تنظیمات", exc)

    def add_user(self) -> None:
        dialog = UserDialog(self)
        if dialog.exec() != QDialogAccepted:
            return
        try:
            self.repository.create_user(actor_id=self.session.user_id, **dialog.values())
            self.refresh()
        except Exception as exc:
            show_error(self, "کاربر جدید", exc)

    def reset_password(self) -> None:
        row = self.users_table.currentRow()
        if row < 0:
            return
        user_id = self.users_table.item(row, 0).data(Qt.UserRole)
        password, accepted = QInputDialog.getText(self, "بازنشانی رمز", "رمز جدید حداقل ۸ نویسه:", QLineEdit.Password)
        if not accepted:
            return
        try:
            self.repository.reset_password(user_id, password, self.session.user_id)
            QMessageBox.information(self, "رمز عبور", "رمز عبور تغییر کرد.")
        except Exception as exc:
            show_error(self, "رمز عبور", exc)

    def create_backup(self) -> None:
        try:
            path = self.maintenance.create_backup(self.session.user_id)
            QMessageBox.information(self, "نسخه پشتیبان", f"نسخه پشتیبان ساخته شد:\n{path}")
        except Exception as exc:
            show_error(self, "نسخه پشتیبان", exc)


# Keeps comparisons readable without importing QDialog solely for its enum in every method.
QDialogAccepted = 1

