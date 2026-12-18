"""Okno główne aplikacji."""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from .ai_tool import AiTool
from .common import settings
from .images_tool import ImagesTool
from .ocr_tool import OcrTool
from .pages_tool import PagesTool
from .scanner_tool import ScannerTool
from .text_tool import TextTool

TOOLS = [
    ("📑", PagesTool),
    ("🖼", ImagesTool),
    ("📷", ScannerTool),
    ("✏", TextTool),
    ("🔤", OcrTool),
    ("✨", AiTool),
]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1360, 860)
        self.setMinimumSize(1000, 640)

        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(230)
        self.nav.setIconSize(QSize(20, 20))
        self.stack = QStackedWidget()
        self.tools: list[QWidget] = []
        for icon, cls in TOOLS:
            tool = cls()
            self.tools.append(tool)
            self.stack.addWidget(tool)
            QListWidgetItem(f"{icon}   {cls.title}", self.nav)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)

        logo = QLabel(f"<span style='font-size:22px;font-weight:700'>{APP_NAME.lower()}</span>"
                      f"<br><span style='color:#94a3b8'>narzędzia PDF · v{__version__}</span>")
        logo.setObjectName("logo")
        side = QWidget()
        side.setObjectName("sidebar")
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(12, 16, 12, 12)
        side_lay.addWidget(logo)
        side_lay.addSpacing(12)
        side_lay.addWidget(self.nav)

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(side)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        st = settings()
        geo = st.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.nav.setCurrentRow(int(st.value("window/tool", 0) or 0))

    def tool(self, cls):
        return next(t for t in self.tools if isinstance(t, cls))

    def set_doc_title(self, name: str):
        self.setWindowTitle(f"{APP_NAME} {__version__}" + (f" – {name}" if name else ""))

    def closeEvent(self, e):  # noqa: N802
        text_tool = self.tool(TextTool)
        if not text_tool.confirm_close():
            e.ignore()
            return
        st = settings()
        st.setValue("window/geometry", self.saveGeometry())
        st.setValue("window/tool", self.nav.currentRow())
        e.accept()

    def open_files(self, files: list[str]):
        """Pliki przekazane z linii poleceń / „Otwórz za pomocą”."""
        if files:
            self.tool(PagesTool).add_files(files)
            self.nav.setCurrentRow(0)
