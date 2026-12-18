"""Narzędzie „Skaner”: zdjęcia dokumentów → czyste skany (PDF lub obrazy)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFormLayout, QGroupBox,
                               QLabel, QListWidget, QListWidgetItem, QScrollArea, QSizePolicy,
                               QSlider, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from ..core import images, ocr, scan
from .common import (IMAGE_FILTER, FileDropMixin, ask_dir, ask_open_files, ask_save_file,
                     bgr_to_qpixmap, button, debounce, done_with_files, error, header, hbox,
                     hint, run_task, vbox)

PREVIEW_MAX = 1400


class CornerCanvas(QWidget):
    """Wyświetla zdjęcie z czterema przeciągalnymi narożnikami kartki."""

    quad_changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._pix: QPixmap | None = None
        self._img_size = (1, 1)
        self.quad: np.ndarray | None = None  # w pikselach obrazu
        self.show_quad = True
        self._drag = -1
        self._hover = -1

    def set_image(self, arr: np.ndarray | None, quad: np.ndarray | None):
        if arr is None:
            self._pix = None
        else:
            self._pix = bgr_to_qpixmap(arr)
            self._img_size = (arr.shape[1], arr.shape[0])
        self.quad = None if quad is None else np.array(quad, dtype=np.float32)
        self.update()

    def _geometry(self):
        w, h = self._img_size
        s = min((self.width() - 20) / w, (self.height() - 20) / h)
        ox = (self.width() - w * s) / 2
        oy = (self.height() - h * s) / 2
        return s, ox, oy

    def _to_widget(self, p):
        s, ox, oy = self._geometry()
        return QPointF(ox + p[0] * s, oy + p[1] * s)

    def _to_image(self, pt: QPointF):
        s, ox, oy = self._geometry()
        w, h = self._img_size
        x = min(max((pt.x() - ox) / s, 0), w - 1)
        y = min(max((pt.y() - oy) / s, 0), h - 1)
        return x, y

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#1f2937"))
        if self._pix is None:
            p.setPen(QColor("#d1d5db"))
            p.drawText(self.rect(), Qt.AlignCenter, "Dodaj zdjęcia dokumentów\n(lub przeciągnij je tutaj)")
            return
        s, ox, oy = self._geometry()
        w, h = self._img_size
        p.drawPixmap(QRectF(ox, oy, w * s, h * s), self._pix, QRectF(0, 0, self._pix.width(), self._pix.height()))
        if self.quad is None or not self.show_quad:
            return
        pts = [self._to_widget(q) for q in self.quad]
        # przyciemnienie obszaru poza kartką
        outer = QPainterPath()
        outer.addRect(QRectF(ox, oy, w * s, h * s))
        inner = QPainterPath()
        inner.moveTo(pts[0])
        for q in pts[1:]:
            inner.lineTo(q)
        inner.closeSubpath()
        p.fillPath(outer.subtracted(inner), QColor(0, 0, 0, 110))
        p.setPen(QPen(QColor("#22c55e"), 2))
        p.drawPath(inner)
        for i, q in enumerate(pts):
            r = 11 if i in (self._drag, self._hover) else 8
            p.setBrush(QColor("#22c55e") if i != self._drag else QColor("#facc15"))
            p.setPen(QPen(QColor("white"), 2))
            p.drawEllipse(q, r, r)

    def _hit(self, pos: QPointF) -> int:
        if self.quad is None:
            return -1
        best, best_d = -1, 22.0
        for i, q in enumerate(self.quad):
            wp = self._to_widget(q)
            d = ((wp.x() - pos.x()) ** 2 + (wp.y() - pos.y()) ** 2) ** 0.5
            if d < best_d:
                best, best_d = i, d
        return best

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = self._hit(e.position())

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag >= 0 and self.quad is not None:
            self.quad[self._drag] = self._to_image(e.position())
            self.update()
            self.quad_changed.emit(self.quad.copy())
        else:
            h = self._hit(e.position())
            if h != self._hover:
                self._hover = h
                self.setCursor(Qt.SizeAllCursor if h >= 0 else Qt.ArrowCursor)
                self.update()

    def mouseReleaseEvent(self, _e):  # noqa: N802
        if self._drag >= 0:
            self._drag = -1
            self.update()
            if self.quad is not None:
                self.quad_changed.emit(self.quad.copy())


class ResultView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._pix: QPixmap | None = None

    def set_array(self, arr: np.ndarray | None):
        self._pix = None if arr is None else bgr_to_qpixmap(arr)
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#e5e7eb"))
        if self._pix is None:
            return
        w, h = self._pix.width(), self._pix.height()
        s = min((self.width() - 20) / w, (self.height() - 20) / h)
        rect = QRectF((self.width() - w * s) / 2, (self.height() - h * s) / 2, w * s, h * s)
        p.fillRect(rect.adjusted(3, 3, 3, 3), QColor(0, 0, 0, 60))
        p.drawPixmap(rect, self._pix, QRectF(0, 0, w, h))


class _Entry:
    def __init__(self, path: str, image: np.ndarray):
        self.item = scan.ScanItem(path, image)
        h, w = image.shape[:2]
        self.scale = min(1.0, PREVIEW_MAX / max(h, w))
        if self.scale < 1:
            import cv2
            self.preview = cv2.resize(image, (int(w * self.scale), int(h * self.scale)), interpolation=cv2.INTER_AREA)
        else:
            self.preview = image


class PhotoList(FileDropMixin, QListWidget):
    def __init__(self, on_files):
        super().__init__()
        self.setIconSize(QSize(72, 72))
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setup_drop(on_files)

    def dropEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            FileDropMixin.dropEvent(self, e)
        else:
            QListWidget.dropEvent(self, e)


def slider(lo, hi, val, on_change) -> QSlider:
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(val)
    s.valueChanged.connect(on_change)
    return s


class ScannerTool(QWidget):
    title = "Skaner zdjęć dokumentów"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loading = False
        self.photos = PhotoList(self.add_files)
        self.photos.setFixedWidth(190)
        self.photos.currentRowChanged.connect(self._select)
        self.canvas = CornerCanvas()
        self.canvas.quad_changed.connect(self._quad_changed)
        self.result = ResultView()
        self._schedule = debounce(self, 180, self._update_preview)

        # ---- ustawienia
        self.filter = QComboBox()
        for k, v in scan.FILTERS.items():
            self.filter.addItem(v, k)
        self.filter.currentIndexChanged.connect(self._settings_changed)
        self.crop = QCheckBox("Prostuj i przytnij do kartki")
        self.crop.setChecked(True)
        self.crop.toggled.connect(self._settings_changed)
        self.brightness = slider(-100, 100, 0, self._settings_changed)
        self.contrast = slider(-100, 100, 0, self._settings_changed)
        self.gamma = slider(30, 300, 100, self._settings_changed)
        self.sharp = slider(0, 100, 0, self._settings_changed)
        self.sat = slider(-100, 100, 0, self._settings_changed)
        self.threshold = slider(0, 50, 15, self._settings_changed)
        self.trim = slider(0, 10, 0, self._settings_changed)
        self.denoise = QCheckBox("Odszumianie (wolniejsze)")
        self.denoise.toggled.connect(self._settings_changed)

        form = QFormLayout()
        form.addRow("Tryb:", self.filter)
        form.addRow("Jasność:", self.brightness)
        form.addRow("Kontrast:", self.contrast)
        form.addRow("Gamma:", self.gamma)
        form.addRow("Ostrość:", self.sharp)
        form.addRow("Nasycenie:", self.sat)
        form.addRow("Próg cz.-b.:", self.threshold)
        form.addRow("Przytnij brzegi:", self.trim)
        form.addRow("", self.denoise)

        geo_box = QGroupBox("Kadrowanie")
        geo_box.setLayout(vbox(
            self.crop,
            hbox(button("🔍 Wykryj kartkę", self.auto_detect), button("▢ Cały obraz", self.full_image)),
            hbox(button("⟲ 90°", lambda: self.rotate(-90)), button("⟳ 90°", lambda: self.rotate(90))),
            hint("Przeciągaj zielone narożniki na zdjęciu, aby poprawić kadr."),
        ))
        look_box = QGroupBox("Wygląd skanu")
        look_box.setLayout(vbox(form, hbox(button("Resetuj", self.reset_look),
                                            button("Zastosuj do wszystkich", self.apply_to_all))))

        self.page_size = QComboBox()
        self.page_size.addItem("A4 (dopasuj)", "A4")
        self.page_size.addItem("A5 (dopasuj)", "A5")
        self.page_size.addItem("Letter (dopasuj)", "Letter")
        self.page_size.addItem("Rozmiar obrazu", "fit")
        self.quality = QSpinBox()
        self.quality.setRange(30, 100)
        self.quality.setValue(85)
        self.quality.setSuffix(" %")
        self.dpi = QSpinBox()
        self.dpi.setRange(100, 600)
        self.dpi.setSingleStep(50)
        self.dpi.setValue(300)
        self.dpi.setSuffix(" DPI")
        self.ocr = QCheckBox("Rozpoznaj tekst (OCR) – PDF z możliwością wyszukiwania")
        self.ocr_lang = QComboBox()
        langs = ocr.available_languages()
        for l in langs:
            self.ocr_lang.addItem(f"{l} – {ocr.LANGUAGE_NAMES.get(l, l)}", l)
        if "pol" in langs and "eng" in langs:
            self.ocr_lang.insertItem(0, "pol+eng – polski i angielski", "pol+eng")
        self.ocr_lang.setCurrentIndex(0)
        if not langs:
            self.ocr.setEnabled(False)
            self.ocr.setToolTip("Brak danych OCR (folder tessdata)")
        exp_form = QFormLayout()
        exp_form.addRow("Strona:", self.page_size)
        exp_form.addRow("Jakość JPG:", self.quality)
        exp_form.addRow("Maks. rozdzielczość:", self.dpi)
        export_box = QGroupBox("Zapis")
        export_box.setLayout(vbox(exp_form, self.ocr, self.ocr_lang,
                                  button("📄 Zapisz wszystkie jako PDF…", self.save_pdf, primary=True),
                                  button("🖼 Zapisz jako obrazy…", self.save_images)))

        side = QWidget()
        side.setLayout(vbox(geo_box, look_box, export_box, None))
        side_scroll = QScrollArea()
        side_scroll.setWidget(side)
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side_scroll.setFixedWidth(390)

        left = QWidget()
        left.setLayout(vbox(
            hbox(button("➕ Dodaj…", self.choose), button("🗑", self.remove_current, "Usuń zdjęcie")),
            self.photos))
        views = QSplitter()
        views.addWidget(self._titled("Zdjęcie", self.canvas))
        views.addWidget(self._titled("Podgląd skanu", self.result))
        views.setSizes([500, 400])

        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Zrób zdjęcie kartki telefonem, dodaj je tutaj – program wykryje "
                                         "kartkę, wyprostuje ją i zamieni na czytelny skan."))
        lay.addLayout(hbox(left, views, side_scroll))
        self.entries: list[_Entry] = []
        self._enable(False)

    @staticmethod
    def _titled(title, w):
        box = QWidget()
        lbl = QLabel(title)
        lbl.setProperty("h2", True)
        box.setLayout(vbox(lbl, w))
        return box

    # ------------------------------------------------------------------ zdjęcia
    def choose(self):
        files = ask_open_files(self, "Wybierz zdjęcia dokumentów", IMAGE_FILTER, key="scan")
        if files:
            self.add_files(files)

    def add_files(self, files):
        bad = []
        first_new = len(self.entries)
        for f in files:
            try:
                img = scan.pil_to_bgr(images.load_image(f))
            except Exception:  # noqa: BLE001
                bad.append(os.path.basename(f))
                continue
            entry = _Entry(f, img)
            base = self.entries[-1].item.settings if self.entries else scan.ScanSettings()
            quad = scan.detect_document(entry.preview)
            entry.item.settings = base.copy(quad=None if quad is None else quad / entry.scale, rotation=0)
            self.entries.append(entry)
            it = QListWidgetItem(Path(f).name)
            it.setData(Qt.UserRole, entry)
            self.photos.addItem(it)
            self._refresh_thumb(it)
        if bad:
            error(self, "Nie udało się wczytać:\n" + "\n".join(bad))
        if len(self.entries) > first_new:
            self.photos.setCurrentRow(first_new)
        self._enable(bool(self.entries))

    def _ordered_entries(self) -> list[_Entry]:
        return [self.photos.item(i).data(Qt.UserRole) for i in range(self.photos.count())]

    def current(self) -> _Entry | None:
        it = self.photos.currentItem()
        return it.data(Qt.UserRole) if it else None

    def remove_current(self):
        row = self.photos.currentRow()
        if row < 0:
            return
        it = self.photos.takeItem(row)
        self.entries.remove(it.data(Qt.UserRole))
        if not self.entries:
            self.canvas.set_image(None, None)
            self.result.set_array(None)
        self._enable(bool(self.entries))

    def _enable(self, on: bool):
        for w in self.findChildren(QGroupBox):
            w.setEnabled(on)

    def _select(self, _row):
        e = self.current()
        if not e:
            return
        self._loading = True
        s = e.item.settings
        self.filter.setCurrentIndex(max(0, self.filter.findData(s.filter)))
        self.crop.setChecked(s.crop)
        self.brightness.setValue(s.brightness)
        self.contrast.setValue(s.contrast)
        self.gamma.setValue(int(s.gamma * 100))
        self.sharp.setValue(s.sharpness)
        self.sat.setValue(s.saturation)
        self.threshold.setValue(s.bw_threshold)
        self.trim.setValue(s.margin_trim)
        self.denoise.setChecked(s.denoise)
        self._loading = False
        self._show_canvas(e)
        self._update_preview()

    def _show_canvas(self, e: _Entry):
        s = e.item.settings
        quad = None if s.quad is None else s.quad * e.scale
        if quad is None:
            quad = scan.full_quad(e.preview)
        self.canvas.show_quad = s.crop
        self.canvas.set_image(e.preview, quad)

    # ------------------------------------------------------------------ ustawienia
    def _read_settings(self, base: scan.ScanSettings) -> scan.ScanSettings:
        return base.copy(filter=self.filter.currentData(), crop=self.crop.isChecked(),
                         brightness=self.brightness.value(), contrast=self.contrast.value(),
                         gamma=self.gamma.value() / 100.0, sharpness=self.sharp.value(),
                         saturation=self.sat.value(), bw_threshold=self.threshold.value(),
                         margin_trim=self.trim.value(), denoise=self.denoise.isChecked())

    def _settings_changed(self, *_):
        if self._loading:
            return
        e = self.current()
        if not e:
            return
        e.item.settings = self._read_settings(e.item.settings)
        self.threshold.setEnabled(e.item.settings.filter in ("bw", "bw_soft"))
        self.sat.setEnabled(e.item.settings.filter in ("original", "enhanced"))
        if self.canvas.show_quad != e.item.settings.crop:
            self.canvas.show_quad = e.item.settings.crop
            self.canvas.update()
        self._schedule()

    def _quad_changed(self, quad_preview):
        e = self.current()
        if e:
            e.item.settings = e.item.settings.copy(quad=np.asarray(quad_preview) / e.scale)
            self._schedule()

    def auto_detect(self):
        e = self.current()
        if not e:
            return
        q = scan.detect_document(e.preview)
        if q is None:
            error(self, "Nie udało się automatycznie wykryć kartki – ustaw narożniki ręcznie.")
            q = scan.full_quad(e.preview)
        e.item.settings = e.item.settings.copy(quad=q / e.scale, crop=True)
        self.crop.setChecked(True)
        self._show_canvas(e)
        self._update_preview()

    def full_image(self):
        e = self.current()
        if e:
            e.item.settings = e.item.settings.copy(quad=scan.full_quad(e.item.image))
            self._show_canvas(e)
            self._update_preview()

    def rotate(self, deg):
        e = self.current()
        if e:
            e.item.settings = e.item.settings.copy(rotation=(e.item.settings.rotation + deg) % 360)
            self._update_preview()

    def reset_look(self):
        e = self.current()
        if e:
            d = scan.ScanSettings()
            e.item.settings = e.item.settings.copy(filter=d.filter, brightness=0, contrast=0, gamma=1.0,
                                                   sharpness=0, saturation=0, bw_threshold=d.bw_threshold,
                                                   margin_trim=0, denoise=False)
            self._select(self.photos.currentRow())

    def apply_to_all(self):
        e = self.current()
        if not e:
            return
        s = e.item.settings
        for other in self.entries:
            if other is not e:
                other.item.settings = other.item.settings.copy(
                    filter=s.filter, brightness=s.brightness, contrast=s.contrast, gamma=s.gamma,
                    sharpness=s.sharpness, saturation=s.saturation, bw_threshold=s.bw_threshold,
                    margin_trim=s.margin_trim, denoise=s.denoise, crop=s.crop)
        for i in range(self.photos.count()):
            self._refresh_thumb(self.photos.item(i))

    # ------------------------------------------------------------------ podgląd
    def _preview_array(self, e: _Entry) -> np.ndarray:
        s = e.item.settings
        ps = s.copy(quad=None if s.quad is None else s.quad * e.scale)
        return scan.process(e.preview, ps)

    def _update_preview(self):
        e = self.current()
        if not e:
            return
        try:
            arr = self._preview_array(e)
        except Exception as ex:  # noqa: BLE001
            error(self, f"Błąd przetwarzania: {ex}")
            return
        self.result.set_array(arr)
        self._refresh_thumb(self.photos.currentItem(), arr)

    def _refresh_thumb(self, it: QListWidgetItem, arr: np.ndarray | None = None):
        if it is None:
            return
        e: _Entry = it.data(Qt.UserRole)
        if arr is None:
            import cv2
            small = cv2.resize(e.preview, None, fx=0.3, fy=0.3, interpolation=cv2.INTER_AREA)
            s = e.item.settings
            ps = s.copy(quad=None if s.quad is None else s.quad * e.scale * 0.3, denoise=False)
            try:
                arr = scan.process(small, ps)
            except Exception:  # noqa: BLE001
                arr = small
        it.setIcon(bgr_to_qpixmap(arr).scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    # ------------------------------------------------------------------ zapis
    @staticmethod
    def _results(entries, progress, factor=1):
        out = []
        for n, e in enumerate(entries):
            out.append(scan.bgr_to_pil(e.item.result()))
            progress(n + 1, len(entries) * factor)
        return out

    def save_pdf(self):
        if not self.entries:
            return
        first = self._ordered_entries()[0].item.path
        out = ask_save_file(self, "Zapisz skan jako PDF", Path(first).stem + "_skan.pdf", "Pliki PDF (*.pdf)",
                            key="scan")
        if not out:
            return
        page_size, quality, dpi = self.page_size.currentData(), self.quality.value(), self.dpi.value()
        use_ocr, lang = self.ocr.isChecked(), self.ocr_lang.currentData()
        entries = self._ordered_entries()

        def work(progress):
            imgs = self._results(entries, progress, 2 if use_ocr else 1)
            n = len(imgs)
            target = out
            if use_ocr:
                fd, target = tempfile.mkstemp(suffix=".pdf")
                os.close(fd)
            images.pil_images_to_pdf(imgs, target, page_size=page_size, jpeg_quality=quality,
                                     max_dpi=dpi, assumed_dpi=dpi)
            if use_ocr:
                try:
                    ocr.make_searchable(target, out, lang=lang, skip_pages_with_text=False,
                                        progress=lambda c, t: progress(n + c, n * 2))
                finally:
                    os.remove(target)
            return out

        run_task(self, "Tworzenie skanu PDF…", work,
                 on_done=lambda p: done_with_files(self, f"Zapisano skan:\n{p}", p))

    def save_images(self):
        if not self.entries:
            return
        out_dir = ask_dir(self, "Folder na skany", key="scan")
        if not out_dir:
            return
        fmt_quality = self.quality.value()
        entries = self._ordered_entries()

        def work(progress):
            outs = []
            for n, e in enumerate(entries):
                img = scan.bgr_to_pil(e.item.result())
                fmt = "PNG" if img.mode == "L" and e.item.settings.filter.startswith("bw") else "JPG"
                outs.append(images.save_pil(img, os.path.join(out_dir, Path(e.item.path).stem + "_skan"),
                                            fmt, fmt_quality))
                progress(n + 1, len(entries))
            return outs

        run_task(self, "Zapisywanie skanów…", work,
                 on_done=lambda r: done_with_files(self, f"Zapisano {len(r)} plików w:\n{out_dir}", out_dir))
