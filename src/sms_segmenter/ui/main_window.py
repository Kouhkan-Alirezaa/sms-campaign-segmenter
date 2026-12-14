from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..constants import APP_NAME_FA, APP_VERSION, ROLE_LABELS_FA, ProcessMode, Role
from ..models import ProcessingRequest
from ..processing import ProcessingEngine
from ..security import has_permission
from ..services import MaintenanceService
from .dialogs import show_error
from .pages import DashboardPage, HistoryPage, OutputsPage, PlansPage, RunsPage, SettingsPage


class ProcessingWorker(QObject):
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(object)

    def __init__(self, engine: ProcessingEngine, request: ProcessingRequest, cancel_event: threading.Event):
        super().__init__()
        self.engine = engine
        self.request = request
        self.cancel_event = cancel_event

    @Slot()
    def execute(self) -> None:
        try:
            result = self.engine.run(
                self.request,
                progress_callback=self.progress.emit,
                cancel_check=self.cancel_event.is_set,
            )
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(exc)


class MainWindow(QMainWindow):
    def __init__(self, repository, session, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.session = session
        self.engine = ProcessingEngine(repository)
        self.maintenance = MaintenanceService(repository)
        self._thread: QThread | None = None
        self._worker: ProcessingWorker | None = None
        self._cancel_event: threading.Event | None = None
        self._nav_buttons: list[QPushButton] = []

        self.setWindowTitle(f"{APP_NAME_FA} | {APP_VERSION}")
        self.resize(1420, 860)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = self._build_sidebar()
        self.stack = QStackedWidget()
        content_frame = QFrame()
        content_layout = QVBoxLayout(content_frame)
        content_layout.setContentsMargins(24, 20, 24, 20)
        content_layout.addWidget(self.stack)
        root.addWidget(self.sidebar)
        root.addWidget(content_frame, 1)
        self.setCentralWidget(central)

        self.dashboard_page = DashboardPage(repository, session)
        self.plans_page = PlansPage(repository, session)
        self.runs_page = RunsPage(repository, session)
        self.outputs_page = OutputsPage(repository, session)
        self.history_page = HistoryPage(repository, session)
        self.settings_page = SettingsPage(repository, session, self.maintenance)
        pages = [
            ("داشبورد", self.dashboard_page, "view"),
            ("برنامه‌ها", self.plans_page, "view"),
            ("پردازش‌ها", self.runs_page, "view"),
            ("خروجی‌ها", self.outputs_page, "view"),
            ("تاریخچه و ممیزی", self.history_page, "audit"),
            ("مدیریت سامانه", self.settings_page, "manage_settings"),
        ]
        for title, page, permission in pages:
            index = self.stack.addWidget(page)
            if permission == "view" or has_permission(session, permission):
                self._add_nav_button(title, index)

        self.dashboard_page.create_plan_requested.connect(lambda: self._navigate_to(self.plans_page, create=True))
        self.plans_page.process_requested.connect(self.start_processing)
        self.runs_page.retry_requested.connect(self.retry_processing)
        self.runs_page.cancel_requested.connect(self.cancel_processing)
        self.stack.currentChanged.connect(self._refresh_current)
        if self._nav_buttons:
            self._nav_buttons[0].click()
        self.statusBar().showMessage(f"کاربر: {session.display_name} | نقش: {ROLE_LABELS_FA.get(Role(session.role), session.role)}")

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 22, 14, 18)
        title = QLabel("سگمنت پیامک")
        title.setStyleSheet("font-size:17pt;font-weight:700;color:white")
        subtitle = QLabel("ستاره اول")
        subtitle.setStyleSheet("color:#f8b77e;font-weight:600")
        separator = QFrame()
        separator.setFixedHeight(1)
        separator.setStyleSheet("background:#304665")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(10)
        layout.addWidget(separator)
        layout.addSpacing(10)
        self.nav_layout = QVBoxLayout()
        layout.addLayout(self.nav_layout)
        layout.addStretch(1)
        user = QLabel(f"{self.session.display_name}\n{ROLE_LABELS_FA.get(Role(self.session.role), self.session.role)}")
        user.setWordWrap(True)
        user.setStyleSheet("color:#dce5f2")
        version = QLabel(f"نسخه {APP_VERSION}")
        version.setStyleSheet("color:#91a2b8")
        layout.addWidget(user)
        layout.addWidget(version)
        return sidebar

    def _add_nav_button(self, title: str, index: int) -> None:
        button = QPushButton(title)
        button.setObjectName("NavButton")
        button.setCheckable(True)
        button.setAutoExclusive(True)
        button.setProperty("page_index", index)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        button.clicked.connect(lambda checked=False, page_index=index: self.stack.setCurrentIndex(page_index))
        self.nav_layout.addWidget(button)
        self._nav_buttons.append(button)

    def _navigate_to(self, page: QWidget, *, create: bool = False) -> None:
        index = self.stack.indexOf(page)
        if index < 0:
            return
        self.stack.setCurrentIndex(index)
        for button in self._nav_buttons:
            button.setChecked(button.property("page_index") == index)
        if create and isinstance(page, PlansPage):
            page.create_plan()

    @Slot(int)
    def _refresh_current(self, _index: int) -> None:
        page = self.stack.currentWidget()
        if hasattr(page, "refresh"):
            try:
                page.refresh()
            except Exception as exc:
                show_error(self, "به‌روزرسانی صفحه", exc)

    @Slot(str, str, object)
    def start_processing(self, plan_id: str, mode: str, retry_of_run_id=None) -> None:
        if self._thread is not None and self._thread.isRunning():
            QMessageBox.information(self, "پردازش فعال", "در این برنامه یک پردازش فعال است؛ ابتدا منتظر پایان آن بمانید.")
            return
        request = ProcessingRequest(
            plan_id=plan_id,
            actor_id=self.session.user_id,
            mode=mode,
            retry_of_run_id=retry_of_run_id,
        )
        self._cancel_event = threading.Event()
        self._thread = QThread(self)
        self._worker = ProcessingWorker(self.engine, request, self._cancel_event)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.execute)
        self._worker.progress.connect(self.runs_page.update_progress)
        self._worker.finished.connect(self._processing_finished)
        self._worker.failed.connect(self._processing_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._thread_finished)
        self._thread.start()
        self.statusBar().showMessage("پردازش آغاز شد؛ جزئیات در صفحه پردازش‌ها قابل مشاهده است.")
        self._navigate_to(self.runs_page)

    @Slot(str, str)
    def retry_processing(self, plan_id: str, run_id: str) -> None:
        self.start_processing(plan_id, ProcessMode.FULL, run_id)

    @Slot(str)
    def cancel_processing(self, _run_id: str) -> None:
        if self._cancel_event is None:
            QMessageBox.information(self, "توقف", "پردازش فعالی در این نشست وجود ندارد.")
            return
        if QMessageBox.question(self, "توقف کنترل‌شده", "درخواست توقف در نزدیک‌ترین Checkpoint امن ثبت شود؟") == QMessageBox.Yes:
            self._cancel_event.set()
            self.statusBar().showMessage("درخواست توقف ثبت شد؛ تا رسیدن به Checkpoint امن منتظر بمانید.")

    @Slot(object)
    def _processing_finished(self, result) -> None:
        QMessageBox.information(
            self,
            "پردازش موفق",
            f"نسخه خروجی v{result.version_no:02d} با موفقیت تولید شد.\n"
            f"پوشه خروجی: {result.output_directory}",
        )
        self._refresh_all()

    @Slot(object)
    def _processing_failed(self, error: Exception) -> None:
        show_error(self, "پردازش ناموفق", error)
        self._refresh_all()

    @Slot()
    def _thread_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.deleteLater()
        self._worker = None
        self._thread = None
        self._cancel_event = None
        self.statusBar().showMessage(f"کاربر: {self.session.display_name}")

    def _refresh_all(self) -> None:
        for page in (
            self.dashboard_page, self.plans_page, self.runs_page,
            self.outputs_page, self.history_page, self.settings_page,
        ):
            try:
                page.refresh()
            except Exception:
                pass

    def closeEvent(self, event) -> None:
        if self._thread is not None and self._thread.isRunning():
            QMessageBox.warning(
                self,
                "پردازش فعال",
                "برای جلوگیری از ناقص‌شدن داده، ابتدا توقف کنترل‌شده را درخواست کنید و تا پایان Run منتظر بمانید.",
            )
            event.ignore()
            return
        event.accept()
