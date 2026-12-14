from __future__ import annotations


APP_STYLESHEET = """
QWidget {
    font-family: "Segoe UI", "Tahoma";
    font-size: 10pt;
    color: #172033;
    background: #f6f8fb;
}
QMainWindow, QDialog { background: #f6f8fb; }
QFrame#Sidebar { background: #162238; border: none; }
QFrame#Sidebar QLabel { color: white; background: transparent; }
QPushButton#NavButton {
    background: transparent; color: #dfe7f4; border: none;
    padding: 11px 16px; text-align: right; border-radius: 7px;
}
QPushButton#NavButton:hover { background: #243653; }
QPushButton#NavButton:checked { background: #f58220; color: white; font-weight: 600; }
QFrame#Card, QGroupBox {
    background: white; border: 1px solid #dce3ed; border-radius: 9px;
}
QGroupBox { margin-top: 12px; padding: 14px 10px 10px 10px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; right: 12px; padding: 0 6px; color: #24436b; }
QLabel#PageTitle { font-size: 18pt; font-weight: 700; color: #183657; background: transparent; }
QLabel#PageSubtitle { color: #64748b; background: transparent; }
QLabel#MetricValue { font-size: 22pt; font-weight: 700; color: #183657; background: transparent; }
QLabel#MetricTitle { color: #64748b; background: transparent; }
QPushButton {
    background: #ffffff; border: 1px solid #cbd5e1; border-radius: 7px;
    padding: 7px 13px; min-height: 20px;
}
QPushButton:hover { border-color: #f58220; color: #b84d00; }
QPushButton:disabled { color: #9aa7b6; background: #eef2f6; border-color: #e0e6ed; }
QPushButton#PrimaryButton { background: #f58220; color: white; border-color: #f58220; font-weight: 600; }
QPushButton#PrimaryButton:hover { background: #dd6c0a; }
QPushButton#DangerButton { color: #b42318; border-color: #f2b8b5; }
QLineEdit, QComboBox, QSpinBox, QDateTimeEdit, QTextEdit {
    background: white; border: 1px solid #cbd5e1; border-radius: 6px;
    padding: 6px; selection-background-color: #f58220;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus { border-color: #f58220; }
QTableWidget, QTableView {
    background: white; alternate-background-color: #f8fafc; border: 1px solid #dce3ed;
    border-radius: 8px; gridline-color: #e7edf4; selection-background-color: #fff0e3;
    selection-color: #172033;
}
QHeaderView::section {
    background: #edf2f7; color: #24436b; padding: 8px; border: none;
    border-bottom: 1px solid #d6dee8; font-weight: 600;
}
QProgressBar { border: 1px solid #d5dee9; border-radius: 6px; text-align: center; background: white; }
QProgressBar::chunk { background: #f58220; border-radius: 5px; }
QTabWidget::pane { border: 1px solid #dce3ed; background: white; border-radius: 7px; }
QTabBar::tab { background: #edf2f7; padding: 8px 16px; margin-left: 2px; }
QTabBar::tab:selected { background: white; color: #d85f00; font-weight: 600; }
QToolTip { background: #172033; color: white; border: none; padding: 5px; }
"""

