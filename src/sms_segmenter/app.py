from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from .constants import APP_NAME_FA, APP_VERSION
from .database import Database
from .paths import AppPaths, resource_path
from .repository import Repository, utc_now
from .services import MaintenanceService
from .ui.dialogs import LoginDialog, SetupAdminDialog
from .ui.main_window import MainWindow
from .ui.theme import APP_STYLESHEET


def configure_logging(paths: AppPaths) -> None:
    handler = RotatingFileHandler(
        paths.logs / "application.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME_FA)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("Setareh Avval")
    app.setLayoutDirection(Qt.RightToLeft)
    app.setStyle("Fusion")
    app.setStyleSheet(APP_STYLESHEET)
    icon_path = resource_path("assets/app.ico")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    paths = AppPaths.resolve()
    paths.ensure()
    configure_logging(paths)
    database = Database(paths.database)
    try:
        database.initialize(utc_now())
        repository = Repository(database, paths)
        MaintenanceService(repository).cleanup_expired_temp()
    except Exception as exc:
        logging.exception("Application initialization failed")
        QMessageBox.critical(None, "خطای راه‌اندازی", f"پایگاه داده سامانه آماده نشد:\n{exc}")
        return 2

    if repository.user_count() == 0:
        setup = SetupAdminDialog(repository)
        if setup.exec() != QDialog.Accepted:
            return 0
    login = LoginDialog(repository)
    if login.exec() != QDialog.Accepted or login.session is None:
        return 0

    window = MainWindow(repository, login.session)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

