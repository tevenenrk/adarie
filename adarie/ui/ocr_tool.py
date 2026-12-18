"""Narzędzie „Rozpoznawanie tekstu (OCR)”."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QComboBox, QFormLayout, QGroupBox, QLabel, QLineEdit,
                               QPlainTextEdit, QScrollArea, QSpinBox, QSplitter, QVBoxLayout,
                               QWidget)

from ..core import ocr, pdf_ops
from .common import (ANY_FILTER, FileDropMixin, PageView, ask_open_file, ask_save_file, button,
                     done_with_files, error, header, hbox, hint, run_task, suffixed, vbox)


class _ScrollDrop(FileDropMixin, QScrollArea):
    pass


class OcrTool(QWidget):
    title = "Rozpoznawanie tekstu (OCR)"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: pymupdf.Document | None = None
        self.path = ""
        self.page_no = 0

        self.lang = QComboBox()
        langs = ocr.available_languages()
        if "pol" in langs and "eng" in langs:
            self.lang.addItem("polski + angielski", "pol+eng")
        for l in langs:
            self.lang.addItem(ocr.LANGUAGE_NAMES.get(l, l), l)
        self.mode = QComboBox()
        self.mode.addItem("Automatycznie (OCR tylko dla skanów)", "auto")
        self.mode.addItem("Zawsze OCR", "ocr")
        self.mode.addItem("Tylko istniejący tekst (bez OCR)", "text")
        self.dpi = QSpinBox()
        self.dpi.setRange(150, 600)
        self.dpi.setSingleStep(50)
        self.dpi.setValue(300)
        self.dpi.setSuffix(" DPI")
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("wszystkie (lub np. 1-3, 5)")

        self.view = PageView()
        self.view.select_mode = True
        self.view.placeholder = "Przeciągnij tutaj PDF lub zdjęcie z tekstem"
        self.view.rect_selected.connect(self.ocr_region)
        self.view.set_page(None, 1)
        self.scroll = scroll = _ScrollDrop()
        scroll.setWidget(self.view)
        scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        scroll.setup_drop(lambda f: self.open(f[0]))
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.valueChanged.connect(lambda v: self.show_page(v - 1))
        self.page_lbl = QLabel("/ 0")

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Tu pojawi się rozpoznany tekst. Możesz go poprawić, skopiować lub zapisać.")

        form = QFormLayout()
        form.addRow("Język:", self.lang)
        form.addRow("Tryb:", self.mode)
        form.addRow("Rozdzielczość OCR:", self.dpi)
        form.addRow("Strony:", self.pages)
        opts = QGroupBox("Ustawienia")
        opts.setLayout(form)

        left = QWidget()
        left.setLayout(vbox(
            hbox(button("📂 Otwórz…", self.choose, primary=True), None, QLabel("Strona"), self.page_spin,
                 self.page_lbl),
            hint("Zaznacz myszą prostokąt na stronie, aby rozpoznać tylko ten fragment."),
            scroll))
        right = QWidget()
        right.setLayout(vbox(
            opts,
            hbox(button("🔤 Rozpoznaj tekst", self.recognize, primary=True),
                 button("Tylko bieżąca strona", self.recognize_current)),
            self.text,
            hbox(button("📋 Kopiuj", self.copy), button("💾 Zapisz .txt…", self.save_txt), None),
            QGroupBox("PDF z warstwą tekstu"),
        ))
        pdf_box = right.findChildren(QGroupBox)[-1]
        pdf_box.setLayout(vbox(
            hint("Tworzy kopię PDF, w której tekst ze skanów można zaznaczać, kopiować i wyszukiwać "
                 "(wygląd stron się nie zmienia)."),
            button("🔎 Utwórz przeszukiwalny PDF…", self.searchable)))
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([600, 500])

        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Odczytaj tekst ze stron PDF i zdjęć – również ze skanów."))
        if not langs:
            lay.addWidget(hint("⚠ Nie znaleziono danych OCR (folder „tessdata” obok programu). "
                               "Dostępne jest tylko odczytywanie istniejącego tekstu."))
        lay.addWidget(split, 1)

    # ------------------------------------------------------------------
    def choose(self):
        f = ask_open_file(self, "Otwórz PDF lub obraz", ANY_FILTER)
        if f:
            self.open(f)

    def open(self, path):
        try:
            self.doc = pdf_ops.open_as_pdf(path)
        except Exception as e:  # noqa: BLE001
            error(self, f"Nie można otworzyć pliku:\n{e}")
            return
        self.path = path
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(self.doc.page_count)
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_lbl.setText(f"/ {self.doc.page_count}")
        self.show_page(0)

    def show_page(self, n):
        if not self.doc:
            return
        self.page_no = max(0, min(n, self.doc.page_count - 1))
        page = self.doc[self.page_no]
        avail = max(300, self.scroll.viewport().width() - 24)
        zoom = max(0.2, min(2.0, avail / page.rect.width))
        self.view.set_page(page, zoom)

    def _lang(self):
        return self.lang.currentData() or "pol"

    def _check(self):
        if not self.doc:
            error(self, "Otwórz najpierw plik.")
            return False
        if self.mode.currentData() != "text" and not ocr.available_languages():
            error(self, "Brak danych OCR – wybierz tryb „Tylko istniejący tekst”.")
            return False
        return True

    def _run(self, pages):
        mode, lang, dpi = self.mode.currentData(), self._lang(), self.dpi.value()
        src = self.doc.tobytes()

        def work(progress):
            with pymupdf.open("pdf", src) as d:
                out = []
                for n, i in enumerate(pages):
                    t = ocr.page_text(d[i], mode, lang, dpi).strip()
                    out.append(f"===== Strona {i + 1} =====\n{t}" if len(pages) > 1 else t)
                    progress(n + 1, len(pages))
                return "\n\n".join(out)

        run_task(self, "Rozpoznawanie tekstu…", work, on_done=self.text.setPlainText)

    def recognize(self):
        if not self._check():
            return
        try:
            pages = list(range(self.doc.page_count)) if not self.pages.text().strip() else \
                [i for g in pdf_ops.parse_ranges(self.pages.text(), self.doc.page_count) for i in g]
        except ValueError as e:
            error(self, str(e))
            return
        self._run(pages)

    def recognize_current(self):
        if self._check():
            self._run([self.page_no])

    def ocr_region(self, rect: pymupdf.Rect):
        if not self._check():
            return
        page = self.doc[self.page_no]
        mode, lang, dpi = self.mode.currentData(), self._lang(), self.dpi.value()
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            if mode == "text":
                t = page.get_text("text", clip=rect, sort=True)
            else:
                # OCR tylko wycinka – szybciej niż cała strona
                pix = page.get_pixmap(dpi=dpi, clip=rect)
                tmp = pymupdf.open("pdf", pix.pdfocr_tobytes(language=lang, tessdata=ocr.ensure_ocr(lang)))
                t = tmp[0].get_text("text", sort=True)
                if mode == "auto" and ocr.page_has_text(page):
                    t = page.get_text("text", clip=rect, sort=True) or t
        except Exception as e:  # noqa: BLE001
            error(self, str(e))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.text.setPlainText(t.strip())

    def copy(self):
        QApplication.clipboard().setText(self.text.toPlainText())

    def save_txt(self):
        if not self.text.toPlainText():
            return
        name = (Path(self.path).stem if self.path else "tekst") + ".txt"
        out = ask_save_file(self, "Zapisz tekst", name, "Tekst (*.txt)")
        if out:
            with open(out, "w", encoding="utf-8") as f:
                f.write(self.text.toPlainText())
            done_with_files(self, f"Zapisano:\n{out}", out)

    def searchable(self):
        if not self.doc:
            error(self, "Otwórz najpierw plik.")
            return
        if not ocr.available_languages():
            error(self, "Brak danych OCR.")
            return
        out = ask_save_file(self, "Zapisz przeszukiwalny PDF", suffixed(self.path, "_ocr", ".pdf"),
                            "Pliki PDF (*.pdf)")
        if not out:
            return
        fd, tmp = tempfile.mkstemp(suffix=".pdf")
        os.close(fd)
        self.doc.save(tmp)
        skip = self.mode.currentData() != "ocr"
        lang, dpi = self._lang(), self.dpi.value()

        def work(progress):
            try:
                return ocr.make_searchable(tmp, out, lang=lang, dpi=dpi,
                                           skip_pages_with_text=skip, progress=progress)
            finally:
                os.remove(tmp)

        run_task(self, "Tworzenie przeszukiwalnego PDF…", work,
                 on_done=lambda r: done_with_files(
                     self, f"Zapisano: {r.out_path}\n\nRozpoznane strony: {r.ocr_pages}, "
                           f"pominięte (miały już tekst): {r.skipped_pages}, słów: {r.words}", r.out_path))
