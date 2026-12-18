"""Uruchomienie aplikacji Adarie."""

from __future__ import annotations

import os
import sys

STYLE = """
QWidget { font-size: 10pt; }
#sidebar { background: #0f172a; }
#logo { color: white; padding: 4px 6px; }
#nav { background: transparent; border: none; color: #cbd5e1; outline: 0; }
#nav::item { padding: 10px 8px; border-radius: 8px; margin: 2px 0; }
#nav::item:hover { background: #1e293b; }
#nav::item:selected { background: #2563eb; color: white; }
QLabel[h1="true"] { font-size: 17pt; font-weight: 600; color: #0f172a; }
QLabel[h2="true"] { font-weight: 600; color: #334155; }
QLabel[hint="true"] { color: #64748b; }
QPushButton { padding: 6px 12px; border: 1px solid #cbd5e1; border-radius: 6px; background: white; }
QPushButton:hover { background: #f1f5f9; border-color: #94a3b8; }
QPushButton:pressed, QPushButton:checked { background: #dbeafe; border-color: #2563eb; }
QPushButton:disabled { color: #94a3b8; background: #f8fafc; }
QPushButton[primary="true"] { background: #2563eb; color: white; border-color: #1d4ed8; font-weight: 600; }
QPushButton[primary="true"]:hover { background: #1d4ed8; }
QPushButton[primary="true"]:disabled { background: #93c5fd; }
QGroupBox { font-weight: 600; border: 1px solid #e2e8f0; border-radius: 8px; margin-top: 12px;
            padding: 10px 8px 8px 8px; background: #ffffff; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #1e293b; }
QStackedWidget > QWidget { background: #f8fafc; }
QListWidget, QTableWidget, QPlainTextEdit, QLineEdit, QScrollArea { border: 1px solid #e2e8f0;
            border-radius: 6px; background: white; }
QListWidget::item:selected { background: #dbeafe; color: #0f172a; border-radius: 6px; }
QTabWidget::pane { border: 1px solid #e2e8f0; border-radius: 6px; background: white; top: -1px; }
QTabBar::tab { padding: 7px 14px; border: 1px solid #e2e8f0; border-bottom: none; background: #f1f5f9;
               border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
QTabBar::tab:selected { background: white; font-weight: 600; }
"""


def _setup_paths() -> None:
    """W wersji przenośnej ustawia ścieżkę do danych OCR obok programu."""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
        for cand in (os.path.join(base, "tessdata"),
                     os.path.join(getattr(sys, "_MEIPASS", base), "tessdata")):
            if os.path.isdir(cand):
                os.environ.setdefault("TESSDATA_PREFIX", cand)
                break


def main(argv: list[str] | None = None) -> int:
    _setup_paths()
    argv = sys.argv if argv is None else argv
    if "--selftest" in argv:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from .selftest import main as selftest
        return selftest()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    from . import APP_NAME
    from .ui.main_window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    if sys.platform.startswith("win"):
        app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(STYLE)
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "adarie.png")
    if os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    win = MainWindow()
    win.show()
    files = [a for a in argv[1:] if os.path.isfile(a)]
    win.open_files(files)
    return app.exec()
