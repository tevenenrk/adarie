"""Wspólne elementy interfejsu: zadania w tle, konwersje obrazów, podgląd strony."""

from __future__ import annotations

import os
import traceback
from typing import Any, Callable

import numpy as np
import pymupdf
from PySide6.QtCore import (QObject, QPointF, QRectF, QSettings, QThread, QTimer, QUrl, Qt,
                            Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QImage, QMouseEvent, QPainter, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
                               QProgressDialog, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

PDF_FILTER = "Pliki PDF (*.pdf)"
IMAGE_FILTER = "Obrazy (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.gif)"
ANY_FILTER = "PDF i obrazy (*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.gif)"


# ------------------------------------------------------------------ ustawienia / ścieżki

def settings() -> QSettings:
    return QSettings("Adarie", "Adarie")


def last_dir(key: str = "dir") -> str:
    d = settings().value(f"last/{key}", "")
    return d if d and os.path.isdir(d) else os.path.expanduser("~")


def remember_dir(path: str, key: str = "dir") -> None:
    if path:
        d = path if os.path.isdir(path) else os.path.dirname(path)
        settings().setValue(f"last/{key}", d)


def ask_open_files(parent, title: str, flt: str, key: str = "dir") -> list[str]:
    files, _ = QFileDialog.getOpenFileNames(parent, title, last_dir(key), f"{flt};;Wszystkie pliki (*)")
    if files:
        remember_dir(files[0], key)
    return files


def ask_open_file(parent, title: str, flt: str, key: str = "dir") -> str:
    f, _ = QFileDialog.getOpenFileName(parent, title, last_dir(key), f"{flt};;Wszystkie pliki (*)")
    if f:
        remember_dir(f, key)
    return f


def ask_save_file(parent, title: str, suggested: str, flt: str, key: str = "dir") -> str:
    start = suggested if os.path.isabs(suggested) else os.path.join(last_dir(key), suggested)
    f, _ = QFileDialog.getSaveFileName(parent, title, start, flt)
    if f:
        remember_dir(f, key)
        if flt.startswith("Pliki PDF") and not f.lower().endswith(".pdf"):
            f += ".pdf"
    return f


def ask_dir(parent, title: str, key: str = "dir") -> str:
    d = QFileDialog.getExistingDirectory(parent, title, last_dir(key))
    if d:
        remember_dir(d, key)
    return d


def open_in_explorer(path: str) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def suffixed(path: str, suffix: str, ext: str | None = None) -> str:
    base, e = os.path.splitext(path)
    return f"{base}{suffix}{ext or e}"


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def info(parent, text: str, title: str = "Adarie") -> None:
    QMessageBox.information(parent, title, text)


def error(parent, text: str, title: str = "Błąd") -> None:
    QMessageBox.critical(parent, title, text)


def done_with_files(parent, text: str, folder_or_file: str) -> None:
    box = QMessageBox(parent)
    box.setWindowTitle("Gotowe")
    box.setIcon(QMessageBox.Information)
    box.setText(text)
    open_btn = box.addButton("Otwórz", QMessageBox.ActionRole)
    folder_btn = box.addButton("Pokaż folder", QMessageBox.ActionRole)
    box.addButton("Zamknij", QMessageBox.RejectRole)
    box.exec()
    target = folder_or_file
    if box.clickedButton() is open_btn:
        open_in_explorer(target)
    elif box.clickedButton() is folder_btn:
        open_in_explorer(target if os.path.isdir(target) else os.path.dirname(target))


# ------------------------------------------------------------------ zadania w tle

class _Worker(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable, args, kwargs):
        super().__init__()
        self.with_progress = kwargs.pop("_with_progress", True)
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.cancelled = False

    def run(self):
        def cb(cur, total):
            if self.cancelled:
                raise InterruptedError("Przerwano")
            self.progress.emit(cur, total)
        try:
            if self.with_progress:
                res = self.fn(*self.args, progress=cb, **self.kwargs)
            else:
                res = self.fn(*self.args, **self.kwargs)
            self.finished.emit(res)
        except InterruptedError:
            self.failed.emit("")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.failed.emit(str(e) or e.__class__.__name__)


_running: list[tuple[QThread, _Worker]] = []


def run_task(parent: QWidget, label: str, fn: Callable, *args,
             on_done: Callable[[Any], None] | None = None, with_progress: bool = True, **kwargs) -> None:
    """Uruchamia funkcję w tle z oknem postępu. fn musi przyjmować argument progress."""
    dlg = QProgressDialog(label, "Anuluj", 0, 0, parent)
    dlg.setWindowTitle("Adarie – przetwarzanie")
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(300)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    thread = QThread()
    kwargs["_with_progress"] = with_progress
    worker = _Worker(fn, args, kwargs)
    worker.moveToThread(thread)
    entry = (thread, worker)
    _running.append(entry)

    def on_progress(cur, total):
        dlg.setMaximum(total)
        dlg.setValue(cur)
        dlg.setLabelText(f"{label}\n{cur} / {total}")

    def cleanup():
        dlg.close()
        thread.quit()
        thread.wait()
        if entry in _running:
            _running.remove(entry)

    def finished(res):
        cleanup()
        if on_done:
            on_done(res)

    def failed(msg):
        cleanup()
        if msg:
            error(parent, msg)

    worker.progress.connect(on_progress)
    worker.finished.connect(finished)
    worker.failed.connect(failed)
    dlg.canceled.connect(lambda: setattr(worker, "cancelled", True))
    thread.started.connect(worker.run)
    thread.start()


# ------------------------------------------------------------------ obrazy

def pixmap_from_fitz(pix: pymupdf.Pixmap) -> QPixmap:
    if pix.alpha:
        fmt = QImage.Format_RGBA8888
    elif pix.n == 1:
        fmt = QImage.Format_Grayscale8
    else:
        if pix.n != 3:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        fmt = QImage.Format_RGB888
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt)
    return QPixmap.fromImage(img.copy())


def page_pixmap(page: pymupdf.Page, zoom: float = 1.0) -> QPixmap:
    return pixmap_from_fitz(page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False))


def thumbnail(page: pymupdf.Page, max_side: int = 160) -> QPixmap:
    r = page.rect
    zoom = max_side / max(r.width, r.height)
    pix = page_pixmap(page, zoom)
    p = QPainter(pix)
    p.setPen(QPen(QColor("#94a3b8"), 2))
    p.drawRect(1, 1, pix.width() - 2, pix.height() - 2)
    p.end()
    return pix


def bgr_to_qpixmap(arr: np.ndarray) -> QPixmap:
    arr = np.ascontiguousarray(arr)
    if arr.ndim == 2:
        h, w = arr.shape
        img = QImage(arr.data, w, h, arr.strides[0], QImage.Format_Grayscale8)
    else:
        h, w, _ = arr.shape
        img = QImage(arr.data, w, h, arr.strides[0], QImage.Format_BGR888)
    return QPixmap.fromImage(img.copy())


# ------------------------------------------------------------------ widżety

def hbox(*widgets, stretch_end=False, margins=0) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(margins, margins, margins, margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    if stretch_end:
        lay.addStretch(1)
    return lay


def vbox(*widgets, stretch_end=False, margins=0) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setContentsMargins(margins, margins, margins, margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    if stretch_end:
        lay.addStretch(1)
    return lay


def button(text: str, slot: Callable | None = None, tip: str = "", primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    if primary:
        b.setProperty("primary", True)
    return b


def tool_button(text: str, slot: Callable | None = None, tip: str = "") -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolButtonStyle(Qt.ToolButtonTextOnly)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    return b


def hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setProperty("hint", True)
    return lbl


def header(text: str, sub: str = "") -> QWidget:
    w = QWidget()
    w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 6)
    t = QLabel(text)
    t.setProperty("h1", True)
    lay.addWidget(t)
    if sub:
        lay.addWidget(hint(sub))
    return w


class FileDropMixin:
    """Dodaje obsługę przeciągania plików z eksploratora."""

    files_dropped: Callable[[list[str]], None]

    def setup_drop(self, handler: Callable[[list[str]], None]):
        self.setAcceptDrops(True)
        self._drop_handler = handler

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            if files:
                self._drop_handler(files)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class PageView(QWidget):
    """Wyświetla wyrenderowaną stronę i obsługuje kliknięcia / zaznaczanie obszaru.

    Współrzędne w sygnałach są we współrzędnych strony PDF (nieobróconej), tak jak
    zwraca je PyMuPDF w get_text().
    """

    clicked = Signal(object)        # pymupdf.Point
    rect_selected = Signal(object)  # pymupdf.Rect
    hovered = Signal(object)        # pymupdf.Point | None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._pix: QPixmap | None = None
        self._to_px = pymupdf.Matrix(1, 1)
        self._from_px = pymupdf.Matrix(1, 1)
        self.overlay_rects: list[pymupdf.Rect] = []
        self.highlight: list[pymupdf.Rect] = []
        self.hover_rect: pymupdf.Rect | None = None
        self.select_mode = False
        self._drag_start: QPointF | None = None
        self._drag_now: QPointF | None = None
        self.placeholder = "Przeciągnij tutaj plik PDF lub użyj przycisku „Otwórz”"

    def set_page(self, page: pymupdf.Page | None, zoom: float) -> None:
        if page is None:
            self._pix = None
            self.setFixedSize(400, 300)
            self.update()
            return
        self._pix = page_pixmap(page, zoom)
        self._to_px = page.rotation_matrix * pymupdf.Matrix(zoom, zoom)
        self._from_px = ~self._to_px
        self.setFixedSize(self._pix.size())
        self.update()

    def to_pdf(self, p: QPointF) -> pymupdf.Point:
        return pymupdf.Point(p.x(), p.y()) * self._from_px

    def to_px_rect(self, r: pymupdf.Rect) -> QRectF:
        rr = pymupdf.Rect(r) * self._to_px
        return QRectF(rr.x0, rr.y0, rr.width, rr.height)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        if self._pix is None:
            p.fillRect(self.rect(), QColor("#f3f4f6"))
            p.setPen(QColor("#6b7280"))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.placeholder)
            return
        p.drawPixmap(0, 0, self._pix)
        if self.overlay_rects:
            p.setPen(QPen(QColor(37, 99, 235, 70), 1))
            for r in self.overlay_rects:
                p.drawRect(self.to_px_rect(r))
        if self.highlight:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(250, 204, 21, 110))
            for r in self.highlight:
                p.drawRect(self.to_px_rect(r))
        if self.hover_rect is not None:
            p.setPen(QPen(QColor(37, 99, 235), 2))
            p.setBrush(QColor(37, 99, 235, 40))
            p.drawRect(self.to_px_rect(self.hover_rect).adjusted(-2, -2, 2, 2))
        if self._drag_start is not None and self._drag_now is not None:
            p.setPen(QPen(QColor(220, 38, 38), 1, Qt.DashLine))
            p.setBrush(QColor(220, 38, 38, 40))
            p.drawRect(QRectF(self._drag_start, self._drag_now).normalized())

    def mousePressEvent(self, e: QMouseEvent):  # noqa: N802
        if self._pix is None or e.button() != Qt.LeftButton:
            return
        if self.select_mode:
            self._drag_start = self._drag_now = e.position()
        else:
            self.clicked.emit(self.to_pdf(e.position()))

    def mouseMoveEvent(self, e: QMouseEvent):  # noqa: N802
        if self._pix is None:
            return
        if self._drag_start is not None:
            self._drag_now = e.position()
            self.update()
        else:
            self.hovered.emit(self.to_pdf(e.position()))

    def mouseReleaseEvent(self, e: QMouseEvent):  # noqa: N802
        if self._drag_start is None:
            return
        a, b = self.to_pdf(self._drag_start), self.to_pdf(e.position())
        self._drag_start = self._drag_now = None
        self.update()
        r = pymupdf.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))
        if r.width > 2 and r.height > 2:
            self.rect_selected.emit(r)

    def leaveEvent(self, _e):  # noqa: N802
        self.hovered.emit(None)


def ocr_language_combo() -> QComboBox:
    """Lista wyboru języka OCR (z kombinacjami, np. polski + niemiecki); pamięta ostatni wybór."""
    from ..core import ocr
    box = QComboBox()
    for label, code in ocr.language_options():
        box.addItem(label, code)
    last = settings().value("ocr/lang", "")
    idx = box.findData(last) if last else -1
    box.setCurrentIndex(idx if idx >= 0 else 0)
    box.currentIndexChanged.connect(lambda _i: settings().setValue("ocr/lang", box.currentData()))
    return box


def debounce(widget: QWidget, ms: int, fn: Callable[[], None]) -> Callable[[], None]:
    timer = QTimer(widget)
    timer.setSingleShot(True)
    timer.setInterval(ms)
    timer.timeout.connect(fn)
    return timer.start


def process_events():
    QApplication.processEvents()
