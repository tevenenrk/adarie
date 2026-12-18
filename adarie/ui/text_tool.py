"""Narzędzie „Edycja tekstu”: poprawianie linii tekstu, wyszukaj i zamień, dodawanie
tekstu, usuwanie i zamalowywanie fragmentów."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGroupBox, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from ..core import text_edit
from ..core.fonts import FAMILIES, FontStyle, family_to_style_key, style_key_to_family
from .common import (PDF_FILTER, FileDropMixin, PageView, ask_open_file, ask_save_file, button,
                     error, header, hbox, hint, info, suffixed, vbox)

ZOOMS = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0]
MAX_UNDO = 30


class TextDialog(QDialog):
    """Okno edycji tekstu z ustawieniami stylu."""

    def __init__(self, parent, title: str, text: str, style: text_edit.TextStyle, show_fit: bool):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 320)
        self.edit = QPlainTextEdit(text)
        self.size = QDoubleSpinBox()
        self.size.setRange(3, 200)
        self.size.setDecimals(1)
        self.size.setValue(style.size)
        self.family = QComboBox()
        self.family.addItems(FAMILIES)
        self.family.setCurrentText(style_key_to_family(style.font.family))
        self._family_key = style.font.family
        self.bold = QCheckBox("Pogrubienie")
        self.bold.setChecked(style.font.bold)
        self.italic = QCheckBox("Kursywa")
        self.italic.setChecked(style.font.italic)
        self.color = QColor.fromRgbF(*style.color)
        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self._pick_color)
        self._paint_color()
        self.fit = QCheckBox("Zmniejsz czcionkę, jeśli tekst jest dłuższy od oryginału")
        self.fit.setVisible(show_fit)
        form = QFormLayout()
        form.addRow("Rozmiar:", self.size)
        form.addRow("Czcionka:", self.family)
        form.addRow("", hbox(self.bold, self.italic, None))
        form.addRow("Kolor:", self.color_btn)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Zastosuj")
        btns.button(QDialogButtonBox.Cancel).setText("Anuluj")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.edit)
        lay.addLayout(form)
        lay.addWidget(self.fit)
        lay.addWidget(btns)
        self.edit.setFocus()
        self.edit.selectAll()

    def _paint_color(self):
        self.color_btn.setText(self.color.name())
        self.color_btn.setStyleSheet(f"background:{self.color.name()}; color:"
                                     f"{'white' if self.color.lightness() < 128 else 'black'}")

    def _pick_color(self):
        c = QColorDialog.getColor(self.color, self, "Kolor tekstu")
        if c.isValid():
            self.color = c
            self._paint_color()

    def result_style(self) -> text_edit.TextStyle:
        fam_label = self.family.currentText()
        key = self._family_key if style_key_to_family(self._family_key) == fam_label else family_to_style_key(fam_label)
        return text_edit.TextStyle(size=self.size.value(),
                                   color=(self.color.redF(), self.color.greenF(), self.color.blueF()),
                                   font=FontStyle(key, self.bold.isChecked(), self.italic.isChecked()))

    def text(self) -> str:
        return self.edit.toPlainText()


class _ScrollDrop(FileDropMixin, QScrollArea):
    pass


class TextTool(QWidget):
    title = "Edycja tekstu w PDF"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: pymupdf.Document | None = None
        self.path: str = ""
        self.page_no = 0
        self.zoom = 1.25
        self.undo_stack: list[bytes] = []
        self.redo_stack: list[bytes] = []
        self.dirty = False
        self._lines: list[text_edit.TextLine] = []

        self.view = PageView()
        self.view.clicked.connect(self._clicked)
        self.view.hovered.connect(self._hovered)
        self.view.rect_selected.connect(self._rect_selected)
        self.scroll = _ScrollDrop()
        self.scroll.setWidget(self.view)
        self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setup_drop(lambda files: self.open(files[0]))

        # pasek narzędzi
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.valueChanged.connect(lambda v: self.show_page(v - 1))
        self.page_count = QLabel("/ 0")
        self.zoom_box = QComboBox()
        for z in ZOOMS:
            self.zoom_box.addItem(f"{int(z * 100)} %", z)
        self.zoom_box.setCurrentIndex(ZOOMS.index(1.25))
        self.zoom_box.currentIndexChanged.connect(lambda _i: self._set_zoom(self.zoom_box.currentData()))
        self.undo_btn = button("↶ Cofnij", self.undo)
        self.redo_btn = button("↷ Ponów", self.redo)
        top = hbox(button("📂 Otwórz…", self.choose, primary=True), button("💾 Zapisz", self.save),
                   button("Zapisz jako…", self.save_as), 12, self.undo_btn, self.redo_btn, None,
                   button("◀", lambda: self.page_spin.setValue(self.page_spin.value() - 1)),
                   QLabel("Strona"), self.page_spin, self.page_count,
                   button("▶", lambda: self.page_spin.setValue(self.page_spin.value() + 1)), 12,
                   QLabel("Powiększenie:"), self.zoom_box)

        # tryby
        self.mode_group = QButtonGroup(self)
        modes = [("edit", "✏ Edytuj linię", "Kliknij linię tekstu, aby ją zmienić"),
                 ("add", "➕ Dodaj tekst", "Kliknij w miejscu, gdzie ma pojawić się nowy tekst"),
                 ("erase", "⌫ Usuń tekst z obszaru", "Zaznacz myszą prostokąt – tekst w nim zostanie usunięty"),
                 ("white", "▮ Zamaluj obszar", "Zaznacz prostokąt – zostanie zamalowany na biało")]
        mode_lay = QVBoxLayout()
        for i, (key, label, tip) in enumerate(modes):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setProperty("mode", key)
            self.mode_group.addButton(b, i)
            mode_lay.addWidget(b)
        self.mode_group.button(0).setChecked(True)
        self.mode_group.idToggled.connect(self._mode_changed)
        self.mode_hint = hint(modes[0][2])
        mode_lay.addWidget(self.mode_hint)
        mode_box = QGroupBox("Narzędzie")
        mode_box.setLayout(mode_lay)

        # wyszukaj i zamień
        self.find = QLineEdit()
        self.find.setPlaceholderText("Szukany tekst")
        self.find.textChanged.connect(self._highlight_find)
        self.repl = QLineEdit()
        self.repl.setPlaceholderText("Zamień na")
        self.case = QCheckBox("Wielkość liter")
        self.word = QCheckBox("Całe słowa")
        self.all_pages = QCheckBox("Wszystkie strony")
        self.all_pages.setChecked(True)
        self.find_info = QLabel()
        fr_box = QGroupBox("Wyszukaj i zamień")
        fr_box.setLayout(vbox(self.find, self.repl, hbox(self.case, self.word), self.all_pages,
                              hbox(button("Policz", self.count), button("Zamień wszystkie", self.replace_all,
                                                                         primary=True)),
                              self.find_info))
        side = QWidget()
        side.setFixedWidth(300)
        side.setLayout(vbox(mode_box, fr_box, hint(
            "Jak to działa: zmieniony tekst jest usuwany z PDF i wpisywany ponownie w tym samym miejscu, "
            "tym samym rozmiarem i kolorem. Czcionka jest dobierana jak najbliżej oryginału.\n\n"
            "Skany (strony-obrazy) nie mają tekstu – najpierw użyj „Rozpoznawanie tekstu (OCR)”, "
            "albo zamaluj fragment i dodaj nowy tekst."), None))

        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Popraw tekst bezpośrednio w dokumencie PDF."))
        lay.addLayout(top)
        lay.addLayout(hbox(self.scroll, side))
        self.view.set_page(None, 1)
        self._update_buttons()

    # ------------------------------------------------------------------ plik
    def choose(self):
        if not self._confirm_discard():
            return
        f = ask_open_file(self, "Otwórz PDF", PDF_FILTER)
        if f:
            self.open(f)

    def open(self, path: str):
        try:
            doc = pymupdf.open(path)
            if not doc.is_pdf:
                doc = pymupdf.open("pdf", doc.convert_to_pdf())
            if doc.needs_pass:
                error(self, "Plik jest zabezpieczony hasłem.")
                return
        except Exception as e:  # noqa: BLE001
            error(self, f"Nie można otworzyć pliku:\n{e}")
            return
        # pracujemy na kopii w pamięci – oryginał zmienia się dopiero po zapisie
        self.doc = pymupdf.open("pdf", doc.tobytes())
        doc.close()
        self.path = path
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.dirty = False
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(self.doc.page_count)
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_count.setText(f"/ {self.doc.page_count}")
        self.show_page(0)
        self._update_buttons()

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        r = QMessageBox.question(self, "Niezapisane zmiany", "Dokument ma niezapisane zmiany. Zapisać je?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def save(self) -> bool:
        if not self.doc:
            return False
        return self._save_to(self.path)

    def save_as(self) -> bool:
        if not self.doc:
            return False
        out = ask_save_file(self, "Zapisz PDF jako", suffixed(self.path, "_edytowany", ".pdf"), "Pliki PDF (*.pdf)")
        return self._save_to(out) if out else False

    def _save_to(self, out: str) -> bool:
        try:
            data = self.doc.tobytes(garbage=3, deflate=True)
            tmp = out + ".adarie-tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, out)
        except Exception as e:  # noqa: BLE001
            error(self, f"Nie udało się zapisać:\n{e}\n\nJeśli plik jest otwarty w innym programie, zamknij go "
                        f"lub użyj „Zapisz jako…”.")
            return False
        self.path = out
        self.dirty = False
        self._update_buttons()
        info(self, f"Zapisano:\n{out}")
        return True

    # ------------------------------------------------------------------ widok
    def _set_zoom(self, z):
        self.zoom = z
        self.show_page(self.page_no)

    def show_page(self, n: int):
        if not self.doc:
            return
        self.page_no = max(0, min(n, self.doc.page_count - 1))
        page = self.doc[self.page_no]
        self._lines = text_edit.get_lines(page)
        self.view.overlay_rects = [l.bbox for l in self._lines] if self._mode() == "edit" else []
        self.view.hover_rect = None
        self.view.set_page(page, self.zoom)
        self._highlight_find()

    def _mode(self) -> str:
        b = self.mode_group.checkedButton()
        return b.property("mode") if b else "edit"

    def _mode_changed(self, _id, checked):
        if not checked:
            return
        mode = self._mode()
        self.view.select_mode = mode in ("erase", "white")
        self.mode_hint.setText(self.mode_group.checkedButton().toolTip())
        self.view.setCursor(Qt.IBeamCursor if mode == "add" else
                            Qt.CrossCursor if self.view.select_mode else Qt.PointingHandCursor)
        self.show_page(self.page_no)

    def _hovered(self, pt):
        if not self.doc or self._mode() != "edit":
            return
        rect = None
        if pt is not None:
            for ln in self._lines:
                if ln.bbox.contains(pt):
                    rect = ln.bbox
                    break
        if rect != self.view.hover_rect:
            self.view.hover_rect = rect
            self.view.update()

    def _highlight_find(self):
        if not self.doc:
            return
        q = self.find.text()
        self.view.highlight = self.doc[self.page_no].search_for(q) if q else []
        self.view.update()

    # ------------------------------------------------------------------ edycja
    def _snapshot(self):
        self.undo_stack.append(self.doc.tobytes())
        if len(self.undo_stack) > MAX_UNDO:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def _changed(self):
        self.dirty = True
        self.show_page(self.page_no)
        self._update_buttons()

    def _restore(self, data: bytes):
        self.doc = pymupdf.open("pdf", data)
        self._changed()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.doc.tobytes())
            self._restore(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.doc.tobytes())
            self._restore(self.redo_stack.pop())

    def _update_buttons(self):
        self.undo_btn.setEnabled(bool(self.undo_stack))
        self.redo_btn.setEnabled(bool(self.redo_stack))
        name = Path(self.path).name if self.path else ""
        win = self.window()
        if win and hasattr(win, "set_doc_title"):
            win.set_doc_title(f"{name}{' *' if self.dirty else ''}")

    def _clicked(self, pt: pymupdf.Point):
        if not self.doc:
            return
        mode = self._mode()
        page = self.doc[self.page_no]
        if mode == "edit":
            line = next((l for l in self._lines if l.bbox.contains(pt)), None) or text_edit.line_at(page, pt)
            if line is None:
                return
            if not line.horizontal:
                error(self, "Edycja tekstu obróconego/pionowego nie jest obsługiwana.")
                return
            dlg = TextDialog(self, "Edytuj linię tekstu", line.text, line.style, show_fit=True)
            if dlg.exec() != QDialog.Accepted or dlg.text() == line.text and dlg.result_style() == line.style:
                return
            self._snapshot()
            try:
                text_edit.replace_line(page, line, dlg.text(), dlg.result_style(), fit_width=dlg.fit.isChecked())
            except Exception as e:  # noqa: BLE001
                self.undo_stack.pop()
                error(self, f"Nie udało się zmienić tekstu:\n{e}")
                return
            self._changed()
        elif mode == "add":
            style = self._lines[0].style if self._lines else text_edit.TextStyle()
            dlg = TextDialog(self, "Dodaj tekst", "", text_edit.TextStyle(size=style.size, font=style.font),
                             show_fit=False)
            if dlg.exec() != QDialog.Accepted or not dlg.text().strip():
                return
            self._snapshot()
            text_edit.add_text(page, pt, dlg.text(), dlg.result_style())
            self._changed()

    def _rect_selected(self, rect: pymupdf.Rect):
        if not self.doc:
            return
        page = self.doc[self.page_no]
        self._snapshot()
        if self._mode() == "erase":
            text_edit.erase_areas(page, [rect])
        else:
            text_edit.whiteout(page, rect)
        self._changed()

    def _pages(self):
        return None if self.all_pages.isChecked() else [self.page_no]

    def count(self):
        if not self.doc:
            return
        n = text_edit.count_matches(self.doc, self.find.text(), self.case.isChecked(), self.word.isChecked(),
                                    self._pages())
        self.find_info.setText(f"Znaleziono: {n}")

    def replace_all(self):
        if not self.doc or not self.find.text():
            return
        self._snapshot()
        n = text_edit.find_replace(self.doc, self.find.text(), self.repl.text(), self.case.isChecked(),
                                   self.word.isChecked(), self._pages())
        if n == 0:
            self.undo_stack.pop()
            self.find_info.setText("Nie znaleziono tekstu.")
            return
        self.find_info.setText(f"Zamieniono: {n}")
        self._changed()

    def confirm_close(self) -> bool:
        """Wywoływane przez okno główne przy zamykaniu programu."""
        return self._confirm_discard()
