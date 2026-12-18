"""Narzędzie „Obrazy i formaty”: PDF → obrazy, obrazy → PDF, konwersja formatów,
wyciąganie i kompresja obrazów osadzonych w PDF."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFormLayout, QGroupBox, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QSpinBox, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..core import images, pdf_ops
from .common import (IMAGE_FILTER, PDF_FILTER, FileDropMixin, ask_dir, ask_open_file,
                     ask_open_files, ask_save_file, button, done_with_files, error, header,
                     hbox, hint, human_size, run_task, suffixed, vbox)


class FilePicker(FileDropMixin, QWidget):
    """Pole wyboru pojedynczego pliku z przyciskiem i obsługą przeciągania."""

    def __init__(self, flt=PDF_FILTER, on_change=None, placeholder="Wybierz plik PDF lub przeciągnij go tutaj"):
        super().__init__()
        self.flt = flt
        self.on_change = on_change
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        self.edit.setReadOnly(True)
        lay = hbox(self.edit, button("Wybierz…", self.choose))
        self.setLayout(lay)
        self.setup_drop(lambda files: self.set_path(files[0]))

    def choose(self):
        f = ask_open_file(self, "Wybierz plik", self.flt)
        if f:
            self.set_path(f)

    def set_path(self, path: str):
        self.edit.setText(path)
        if self.on_change:
            self.on_change(path)

    def path(self) -> str:
        return self.edit.text()


def quality_spin(value=85) -> QSpinBox:
    s = QSpinBox()
    s.setRange(10, 100)
    s.setValue(value)
    s.setSuffix(" %")
    return s


def dpi_spin(value=200, lo=36, hi=1200) -> QSpinBox:
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(25)
    s.setValue(value)
    s.setSuffix(" DPI")
    return s


class ImageList(FileDropMixin, QListWidget):
    def __init__(self, on_files):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setIconSize(QSize(48, 48))
        self.setup_drop(on_files)

    def dropEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            FileDropMixin.dropEvent(self, e)
        else:
            QListWidget.dropEvent(self, e)

    def paths(self) -> list[str]:
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]


# ---------------------------------------------------------------------------------------------

class PdfToImagesTab(QWidget):
    def __init__(self):
        super().__init__()
        self.src = FilePicker(on_change=self._loaded)
        self.info = QLabel()
        self.fmt = QComboBox()
        self.fmt.addItems(list(images.OUTPUT_FORMATS) + ["TIFF wielostronicowy"])
        self.fmt.setCurrentText("JPG")
        self.dpi = dpi_spin(200)
        self.quality = quality_spin(90)
        self.gray = QCheckBox("Odcienie szarości")
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("wszystkie (lub np. 1-3, 7)")
        form = QFormLayout()
        form.addRow("Plik PDF:", self.src)
        form.addRow("", self.info)
        form.addRow("Format:", self.fmt)
        form.addRow("Rozdzielczość:", self.dpi)
        form.addRow("Jakość (JPG/WEBP):", self.quality)
        form.addRow("Strony:", self.pages)
        form.addRow("", self.gray)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Zapisuje strony PDF jako pliki graficzne. 150 DPI – ekran, 300 DPI – druk."))
        lay.addLayout(form)
        lay.addLayout(hbox(button("🖼 Zapisz strony jako obrazy…", self.run, primary=True), None))
        lay.addStretch(1)

    def _loaded(self, path):
        try:
            with pymupdf.open(path) as d:
                self.info.setText(f"Stron: {d.page_count}")
        except Exception as e:  # noqa: BLE001
            self.info.setText(f"Nie można otworzyć: {e}")

    def run(self):
        src = self.src.path()
        if not src:
            error(self, "Wybierz plik PDF.")
            return
        try:
            with pymupdf.open(src) as d:
                count = d.page_count
            pages = None
            if self.pages.text().strip():
                pages = [i for g in pdf_ops.parse_ranges(self.pages.text(), count) for i in g]
        except Exception as e:  # noqa: BLE001
            error(self, str(e))
            return
        fmt = self.fmt.currentText()
        if fmt == "TIFF wielostronicowy":
            out = ask_save_file(self, "Zapisz TIFF", Path(src).stem + ".tif", "TIFF (*.tif *.tiff)")
            if out:
                run_task(self, "Tworzenie TIFF…", images.pages_to_multipage_tiff, src, out,
                         dpi=self.dpi.value(), gray=self.gray.isChecked(),
                         on_done=lambda p: done_with_files(self, f"Zapisano:\n{p}", p))
            return
        out_dir = ask_dir(self, "Folder na obrazy")
        if out_dir:
            run_task(self, "Zapisywanie obrazów…", images.pages_to_images, src, out_dir, fmt=fmt,
                     dpi=self.dpi.value(), quality=self.quality.value(), gray=self.gray.isChecked(),
                     pages=pages,
                     on_done=lambda r: done_with_files(self, f"Zapisano {len(r)} obrazów w:\n{out_dir}", out_dir))


class ImagesToPdfTab(QWidget):
    def __init__(self):
        super().__init__()
        self.list = ImageList(self.add)
        self.page_size = QComboBox()
        self.page_size.addItem("Dopasuj do obrazu", "fit")
        for k in images.PAGE_SIZES_PT:
            self.page_size.addItem(k, k)
        self.page_size.setCurrentIndex(1)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 50)
        self.margin.setSuffix(" mm")
        self.quality = quality_spin(85)
        self.max_dpi = dpi_spin(300, 72, 1200)
        self.conv_fmt = QComboBox()
        self.conv_fmt.addItems(list(images.OUTPUT_FORMATS))
        self.conv_quality = quality_spin(90)

        form = QFormLayout()
        form.addRow("Rozmiar strony:", self.page_size)
        form.addRow("Margines:", self.margin)
        form.addRow("Jakość JPG:", self.quality)
        form.addRow("Maks. rozdzielczość:", self.max_dpi)
        pdf_box = QGroupBox("Utwórz PDF z obrazów")
        pdf_box.setLayout(vbox(form, button("📄 Zapisz jako PDF…", self.to_pdf, primary=True)))
        conv_form = QFormLayout()
        conv_form.addRow("Format docelowy:", self.conv_fmt)
        conv_form.addRow("Jakość:", self.conv_quality)
        conv_box = QGroupBox("Zmień format plików graficznych")
        conv_box.setLayout(vbox(conv_form, button("🔁 Konwertuj obrazy…", self.convert)))
        side = QWidget()
        side.setFixedWidth(330)
        side.setLayout(vbox(pdf_box, conv_box, None))

        lay = QVBoxLayout(self)
        lay.addWidget(hint("Dodaj obrazy (lub przeciągnij je na listę), ustaw kolejność przeciągając."))
        lay.addLayout(hbox(button("➕ Dodaj obrazy…", self.choose), button("Usuń zaznaczone", self.remove),
                           button("Wyczyść", self.list.clear), None))
        lay.addLayout(hbox(self.list, side))

    def choose(self):
        files = ask_open_files(self, "Wybierz obrazy", IMAGE_FILTER)
        if files:
            self.add(files)

    def add(self, files):
        for f in files:
            if not pdf_ops.is_image(f):
                continue
            it = QListWidgetItem(os.path.basename(f))
            it.setData(Qt.UserRole, f)
            it.setToolTip(f)
            self.list.addItem(it)

    def remove(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def to_pdf(self):
        paths = self.list.paths()
        if not paths:
            error(self, "Dodaj obrazy.")
            return
        out = ask_save_file(self, "Zapisz PDF", Path(paths[0]).stem + ".pdf", "Pliki PDF (*.pdf)")
        if out:
            run_task(self, "Tworzenie PDF…", images.images_to_pdf, paths, out,
                     page_size=self.page_size.currentData(), margin_mm=self.margin.value(),
                     jpeg_quality=self.quality.value(), max_dpi=self.max_dpi.value(),
                     on_done=lambda p: done_with_files(self, f"Zapisano:\n{p}", p))

    def convert(self):
        paths = self.list.paths()
        if not paths:
            error(self, "Dodaj obrazy.")
            return
        out_dir = ask_dir(self, "Folder na przekonwertowane obrazy")
        if not out_dir:
            return
        fmt, q = self.conv_fmt.currentText(), self.conv_quality.value()

        def work(progress):
            outs = []
            for n, p in enumerate(paths):
                img = images.load_image(p)
                outs.append(images.save_pil(img, os.path.join(out_dir, Path(p).stem), fmt, q))
                progress(n + 1, len(paths))
            return outs

        run_task(self, "Konwersja…", work,
                 on_done=lambda r: done_with_files(self, f"Zapisano {len(r)} plików w:\n{out_dir}", out_dir))


class EmbeddedImagesTab(QWidget):
    def __init__(self):
        super().__init__()
        self.src = FilePicker(on_change=self.load)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Strona", "Wymiary (px)", "Format", "Rozmiar", "Kolory"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.summary = QLabel()

        self.ex_fmt = QComboBox()
        self.ex_fmt.addItems(["oryginalny"] + list(images.OUTPUT_FORMATS))
        ex_box = QGroupBox("Wyciągnij obrazy do plików")
        ex_box.setLayout(vbox(hbox(QLabel("Format:"), self.ex_fmt),
                              button("📤 Wyciągnij obrazy…", self.extract)))

        self.quality = quality_spin(70)
        self.dpi = dpi_spin(150, 0, 1200)
        self.dpi.setSpecialValueText("bez zmiany")
        self.gray = QCheckBox("Zamień obrazy na odcienie szarości")
        form = QFormLayout()
        form.addRow("Jakość JPG:", self.quality)
        form.addRow("Docelowa rozdzielczość:", self.dpi)
        form.addRow("", self.gray)
        comp_box = QGroupBox("Przekonwertuj / zmniejsz obrazy w PDF")
        comp_box.setLayout(vbox(hint("Obrazy zostaną zapisane jako JPEG w podanej jakości i rozdzielczości – "
                                     "plik zwykle jest dużo mniejszy. Obrazy z przezroczystością są pomijane."),
                                form, button("🗜 Zapisz zmniejszony PDF…", self.compress, primary=True)))
        side = QWidget()
        side.setFixedWidth(340)
        side.setLayout(vbox(ex_box, comp_box, None))
        lay = QVBoxLayout(self)
        lay.addWidget(self.src)
        lay.addLayout(hbox(vbox(self.table, self.summary), side))

    def load(self, path):
        try:
            imgs = images.list_images(path)
        except Exception as e:  # noqa: BLE001
            error(self, str(e))
            return
        self.table.setRowCount(len(imgs))
        for r, im in enumerate(imgs):
            for c, val in enumerate([str(im.page + 1), f"{im.width} × {im.height}", im.ext.upper(),
                                     human_size(im.size_bytes), im.colorspace]):
                self.table.setItem(r, c, QTableWidgetItem(val))
        total = sum(i.size_bytes for i in imgs)
        self.summary.setText(f"Obrazów: {len(imgs)}, razem {human_size(total)} "
                             f"z {human_size(os.path.getsize(path))} pliku")

    def extract(self):
        src = self.src.path()
        if not src:
            error(self, "Wybierz plik PDF.")
            return
        out_dir = ask_dir(self, "Folder na obrazy")
        if not out_dir:
            return
        fmt = None if self.ex_fmt.currentIndex() == 0 else self.ex_fmt.currentText()
        run_task(self, "Wyciąganie obrazów…", images.extract_images, src, out_dir, fmt=fmt,
                 on_done=lambda r: done_with_files(self, f"Zapisano {len(r)} obrazów w:\n{out_dir}", out_dir))

    def compress(self):
        src = self.src.path()
        if not src:
            error(self, "Wybierz plik PDF.")
            return
        out = ask_save_file(self, "Zapisz PDF", suffixed(src, "_maly"), "Pliki PDF (*.pdf)")
        if not out:
            return
        if os.path.abspath(out) == os.path.abspath(src):
            error(self, "Wybierz inną nazwę pliku niż plik źródłowy.")
            return

        def done(res: images.CompressResult):
            done_with_files(self, f"Zapisano: {res.out_path}\n\nRozmiar: {human_size(res.size_before)} → "
                                  f"{human_size(res.size_after)} ({res.ratio * 100:.0f}%)", res.out_path)

        run_task(self, "Przekodowywanie obrazów…", images.recompress_images, src, out,
                 quality=self.quality.value(), target_dpi=self.dpi.value(), to_gray=self.gray.isChecked(),
                 on_done=done)


class ImagesTool(QWidget):
    title = "Obrazy i formaty"

    def __init__(self, parent=None):
        super().__init__(parent)
        tabs = QTabWidget()
        tabs.addTab(PdfToImagesTab(), "PDF → obrazy")
        tabs.addTab(ImagesToPdfTab(), "Obrazy → PDF / zmiana formatu")
        tabs.addTab(EmbeddedImagesTab(), "Obrazy w PDF (wyciągnij / zmniejsz)")
        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Konwersja stron do JPG/PNG/WEBP/TIFF, tworzenie PDF ze zdjęć, "
                                         "zmiana formatu i kompresja obrazów w dokumencie."))
        lay.addWidget(tabs)
