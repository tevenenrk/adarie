"""Narzędzie „Asystent AI (Gemini)”: tłumacz, poprawianie stron poleceniem, pytania do dokumentu."""

from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFormLayout,
                               QGroupBox, QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
                               QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget)

from ..core import ai, gemini, pdf_ops
from .common import (ANY_FILTER, FileDropMixin, PageView, ask_open_file, ask_save_file, button,
                     done_with_files, error, header, hbox, hint, info, ocr_language_combo, run_task,
                     settings, suffixed, vbox)
from .images_tool import FilePicker

MAX_PAGES_WARN = 30


def _parse_pages(text: str, count: int) -> list[int]:
    if not text.strip():
        return list(range(count))
    return [i for g in pdf_ops.parse_ranges(text, count) for i in g]


def _page_count(path: str) -> int:
    with pdf_ops.open_as_pdf(path) as d:
        return d.page_count


class AiSettings(QGroupBox):
    """Klucz API i model – zapisywane w ustawieniach użytkownika."""

    def __init__(self):
        super().__init__("Połączenie z Gemini")
        st = settings()
        self.key = QLineEdit(st.value("ai/api_key", "") or gemini.env_api_key())
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Wklej klucz API Gemini")
        self.key.editingFinished.connect(self._save)
        show = QCheckBox("pokaż")
        show.toggled.connect(lambda on: self.key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(gemini.SUGGESTED_MODELS)
        self.model.setCurrentText(st.value("ai/model", gemini.DEFAULT_MODEL) or gemini.DEFAULT_MODEL)
        self.model.currentTextChanged.connect(lambda _t: self._save())
        self.model.setMinimumWidth(220)
        link = QLabel('<a href="https://aistudio.google.com/apikey">Skąd wziąć klucz?</a>')
        link.setOpenExternalLinks(True)
        lay = hbox(QLabel("Klucz API:"), self.key, show, 12, QLabel("Model:"), self.model,
                   button("Pobierz listę modeli", self.fetch_models),
                   button("Sprawdź połączenie", self.test), link)
        self.setLayout(lay)

    def _save(self):
        st = settings()
        st.setValue("ai/api_key", self.key.text().strip())
        st.setValue("ai/model", self.model.currentText().strip())

    def client(self) -> gemini.GeminiClient | None:
        self._save()
        key = self.key.text().strip()
        if not key:
            error(self, "Wpisz klucz API Gemini (pole „Klucz API” u góry).\n\n"
                        "Klucz utworzysz bezpłatnie na stronie aistudio.google.com/apikey.")
            self.key.setFocus()
            return None
        return gemini.GeminiClient(api_key=key, model=self.model.currentText().strip() or gemini.DEFAULT_MODEL)

    def fetch_models(self):
        c = self.client()
        if not c:
            return

        def done(names):
            current = self.model.currentText()
            self.model.blockSignals(True)
            self.model.clear()
            self.model.addItems([n for n in names if "gemini" in n] or names)
            self.model.setCurrentText(current)
            self.model.blockSignals(False)
            info(self, f"Pobrano {len(names)} modeli.")

        run_task(self, "Pobieranie listy modeli…", c.list_models, with_progress=False, on_done=done)

    def test(self):
        c = self.client()
        if c:
            run_task(self, "Sprawdzanie połączenia…", c.generate, "Odpowiedz jednym słowem: OK",
                     with_progress=False,
                     on_done=lambda r: info(self, f"Połączenie działa.\nModel {c.model} odpowiedział: {r.strip()[:80]}"))


# ---------------------------------------------------------------------------------------------

class TranslateTab(QWidget):
    def __init__(self, conn: AiSettings):
        super().__init__()
        self.conn = conn
        self.fragments: list[str] = []
        self.src_mode = QComboBox()
        self.src_mode.addItems(["Plik PDF / zdjęcie", "Wklejony tekst"])
        self.file = FilePicker(ANY_FILTER, placeholder="Wybierz PDF lub zdjęcie albo przeciągnij tutaj")
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("wszystkie (lub np. 1-3)")
        self.with_image = QCheckBox("Wysyłaj obraz strony (lepsze dla skanów i tabel)")
        self.with_image.setChecked(True)
        file_w = QWidget()
        file_w.setLayout(vbox(self.file, hbox(QLabel("Strony:"), self.pages), self.with_image))
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Wklej tekst do przetłumaczenia")
        stack = QStackedWidget()
        stack.addWidget(file_w)
        stack.addWidget(self.input)
        self.src_mode.currentIndexChanged.connect(stack.setCurrentIndex)
        self.target = QComboBox()
        self.target.addItems(list(ai.LANGUAGES))
        self.target.setCurrentText(settings().value("ai/target", "polski") or "polski")
        self.target.currentTextChanged.connect(lambda t: settings().setValue("ai/target", t))

        self.output = QTextEdit()
        self.output.setPlaceholderText("Tu pojawi się tłumaczenie (można je poprawić przed zapisem).")
        left = QWidget()
        left.setLayout(vbox(hbox(QLabel("Źródło:"), self.src_mode, None), stack,
                            hbox(QLabel("Tłumacz na:"), self.target,
                                 button("🌐 Tłumacz", self.translate, primary=True), None)))
        right = QWidget()
        right.setLayout(vbox(self.output, hbox(button("📄 Zapisz jako PDF…", self.save_pdf),
                                               button("💾 Zapisz .txt…", self.save_txt),
                                               button("📋 Kopiuj", self.copy), None)))
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([420, 700])
        lay = QVBoxLayout(self)
        lay.addWidget(split)

    def translate(self):
        client = self.conn.client()
        if not client:
            return
        target = self.target.currentText()
        if self.src_mode.currentIndex() == 1:
            text = self.input.toPlainText().strip()
            if not text:
                error(self, "Wklej tekst do przetłumaczenia.")
                return
            run_task(self, "Tłumaczenie…", ai.translate_text, client, text, target, with_progress=False,
                     on_done=self._show_text)
            return
        path = self.file.path()
        if not path:
            error(self, "Wybierz plik.")
            return
        try:
            pages = _parse_pages(self.pages.text(), _page_count(path))
        except Exception as e:  # noqa: BLE001
            error(self, str(e))
            return
        with_image = self.with_image.isChecked()

        def work(progress):
            with pdf_ops.open_as_pdf(path) as d:
                return ai.translate_pages(client, d, pages, target, with_image, progress)

        run_task(self, f"Tłumaczenie {len(pages)} stron…", work, on_done=self._show_fragments)

    def _show_text(self, text: str):
        self.fragments = []
        self.output.setPlainText(text)

    def _show_fragments(self, frags: list[str]):
        self.fragments = frags
        sep = '<hr style="margin:14px 0">'
        self.output.setHtml(sep.join(f or "<p><i>(pusta strona)</i></p>" for f in frags))

    def _current_fragments(self) -> list[str]:
        # jeśli użytkownik poprawił tekst w oknie, zapisujemy to, co widać
        html_now = self.output.toHtml()
        if self.fragments and not self.output.document().isModified():
            return self.fragments
        body = html_now.split("<body", 1)[-1].split(">", 1)[-1].rsplit("</body>", 1)[0]
        return [body]

    def save_pdf(self):
        if not self.output.toPlainText().strip():
            return
        base = self.file.path() or "tlumaczenie"
        out = ask_save_file(self, "Zapisz tłumaczenie jako PDF",
                            suffixed(base, f"_{self.target.currentText()}", ".pdf"), "Pliki PDF (*.pdf)")
        if out:
            try:
                ai.html_pages_to_pdf(self._current_fragments(), out)
            except Exception as e:  # noqa: BLE001
                error(self, str(e))
                return
            done_with_files(self, f"Zapisano:\n{out}", out)

    def save_txt(self):
        text = self.output.toPlainText()
        if not text.strip():
            return
        base = self.file.path() or "tlumaczenie"
        out = ask_save_file(self, "Zapisz tłumaczenie", suffixed(base, f"_{self.target.currentText()}", ".txt"),
                            "Tekst (*.txt)")
        if out:
            with open(out, "w", encoding="utf-8") as f:
                f.write(text)
            done_with_files(self, f"Zapisano:\n{out}", out)

    def copy(self):
        QApplication.clipboard().setText(self.output.toPlainText())


# ---------------------------------------------------------------------------------------------

class _ScrollDrop(FileDropMixin, QScrollArea):
    pass


class EditTab(QWidget):
    """Poprawianie strony poleceniem: AI proponuje zmiany linii, użytkownik je zatwierdza."""

    def __init__(self, conn: AiSettings):
        super().__init__()
        self.conn = conn
        self.doc: pymupdf.Document | None = None
        self.path = ""
        self.page_no = 0
        self.lines: ai.PageLines | None = None
        self.edits: list[ai.ProposedEdit] = []
        self.undo_stack: list[bytes] = []

        self.view = PageView()
        self.view.placeholder = "Otwórz PDF lub zdjęcie dokumentu"
        self.view.set_page(None, 1)
        self.scroll = _ScrollDrop()
        self.scroll.setWidget(self.view)
        self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setup_drop(lambda f: self.open(f[0]))
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.valueChanged.connect(lambda v: self.show_page(v - 1))
        self.page_lbl = QLabel("/ 0")

        self.instruction = QPlainTextEdit()
        self.instruction.setPlaceholderText(
            "Opisz zmianę, np.:\n• Zmień datę umowy na 15 stycznia 2027 r.\n"
            "• Zamień nazwę firmy na „ABC sp. z o.o.”\n• Popraw literówki na tej stronie")
        self.instruction.setMaximumHeight(110)
        self.ocr_lang = ocr_language_combo()
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["", "Obecnie", "Po zmianie (możesz poprawić)"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setWordWrap(True)
        self.table.verticalHeader().hide()
        self.comment = hint("")

        left = QWidget()
        left.setLayout(vbox(hbox(button("📂 Otwórz…", self.choose, primary=True), None, QLabel("Strona"),
                                 self.page_spin, self.page_lbl), self.scroll))
        form = QFormLayout()
        form.addRow("Język OCR (dla skanów):", self.ocr_lang)
        right = QWidget()
        right.setLayout(vbox(
            QLabel("Polecenie dla AI (dotyczy bieżącej strony):"), self.instruction, form,
            hbox(button("✨ Zaproponuj zmiany", self.propose, primary=True), None),
            self.comment, self.table,
            hbox(button("✔ Zastosuj zaznaczone", self.apply), button("↶ Cofnij", self.undo), None,
                 button("💾 Zapisz jako…", self.save_as)),
            hint("Na skanach zmieniona linia jest zamalowywana kolorem tła i wpisywana od nowa.")))
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([560, 560])
        lay = QVBoxLayout(self)
        lay.addWidget(split)

    def choose(self):
        f = ask_open_file(self, "Otwórz PDF lub zdjęcie", ANY_FILTER)
        if f:
            self.open(f)

    def open(self, path):
        try:
            with pdf_ops.open_as_pdf(path) as d:
                self.doc = pymupdf.open("pdf", d.tobytes())
        except Exception as e:  # noqa: BLE001
            error(self, f"Nie można otworzyć pliku:\n{e}")
            return
        self.path = path
        self.undo_stack.clear()
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(self.doc.page_count)
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_lbl.setText(f"/ {self.doc.page_count}")
        self.show_page(0)

    def show_page(self, n):
        if not self.doc:
            return
        if n != self.page_no:
            self._clear_edits()
        self.page_no = max(0, min(n, self.doc.page_count - 1))
        page = self.doc[self.page_no]
        avail = max(300, self.scroll.viewport().width() - 24)
        self.view.set_page(page, max(0.2, min(2.0, avail / page.rect.width)))

    def _clear_edits(self):
        self.edits, self.lines = [], None
        self.table.setRowCount(0)
        self.comment.setText("")
        self.view.highlight = []
        self.view.update()

    def propose(self):
        if not self.doc:
            error(self, "Otwórz najpierw dokument.")
            return
        instr = self.instruction.toPlainText().strip()
        if not instr:
            error(self, "Wpisz polecenie.")
            return
        client = self.conn.client()
        if not client:
            return
        data, pno, lang = self.doc.tobytes(), self.page_no, self.ocr_lang.currentData() or "pol"

        def work():
            with pymupdf.open("pdf", data) as d:
                page = d[pno]
                pl = ai.page_lines(page, lang)
                edits, comment = ai.propose_edits(client, page, pl, instr)
                return pl, edits, comment

        run_task(self, "AI analizuje stronę…", work, with_progress=False, on_done=self._show_edits)

    def _show_edits(self, res):
        pl, edits, comment = res
        self.lines, self.edits = pl, edits
        self.comment.setText(("Strona zeskanowana – tekst odczytany przez OCR. " if pl.scanned else "")
                             + (comment or ""))
        self.table.setRowCount(len(edits))
        for r, e in enumerate(edits):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked)
            old = QTableWidgetItem(e.old)
            old.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, chk)
            self.table.setItem(r, 1, old)
            self.table.setItem(r, 2, QTableWidgetItem(e.new))
        self.table.resizeRowsToContents()
        self.view.highlight = [pl.lines[e.line_id].bbox for e in edits]
        self.view.update()
        if not edits:
            info(self, "AI nie zaproponowało żadnych zmian.\n\n" + (comment or ""))

    def apply(self):
        if not self.doc or not self.edits or self.lines is None:
            return
        chosen = []
        for r, e in enumerate(self.edits):
            if self.table.item(r, 0).checkState() == Qt.Checked:
                chosen.append(ai.ProposedEdit(e.line_id, e.old, self.table.item(r, 2).text()))
        if not chosen:
            return
        self.undo_stack.append(self.doc.tobytes())
        try:
            ai.apply_edits(self.doc[self.page_no], self.lines, chosen)
        except Exception as e:  # noqa: BLE001
            self.doc = pymupdf.open("pdf", self.undo_stack.pop())
            error(self, f"Nie udało się wprowadzić zmian:\n{e}")
            return
        self._clear_edits()
        self.show_page(self.page_no)

    def undo(self):
        if self.undo_stack:
            self.doc = pymupdf.open("pdf", self.undo_stack.pop())
            self._clear_edits()
            self.show_page(self.page_no)

    def save_as(self):
        if not self.doc:
            return
        out = ask_save_file(self, "Zapisz PDF", suffixed(self.path, "_ai", ".pdf"), "Pliki PDF (*.pdf)")
        if out:
            try:
                self.doc.save(out, garbage=3, deflate=True)
            except Exception as e:  # noqa: BLE001
                error(self, f"Nie udało się zapisać:\n{e}")
                return
            done_with_files(self, f"Zapisano:\n{out}", out)


# ---------------------------------------------------------------------------------------------

class AskTab(QWidget):
    def __init__(self, conn: AiSettings):
        super().__init__()
        self.conn = conn
        self.file = FilePicker(ANY_FILTER, placeholder="Wybierz PDF lub zdjęcie albo przeciągnij tutaj")
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("wszystkie (lub np. 1-3)")
        self.preset = QComboBox()
        self.preset.addItems(list(ai.PRESETS))
        self.preset.currentTextChanged.connect(self._preset)
        self.question = QPlainTextEdit()
        self.question.setMaximumHeight(120)
        self.with_images = QCheckBox("Wysyłaj obrazy stron (potrzebne dla skanów i pisma ręcznego)")
        self.with_images.setChecked(True)
        self.answer = QPlainTextEdit()
        self.answer.setPlaceholderText("Tu pojawi się odpowiedź.")
        form = QFormLayout()
        form.addRow("Dokument:", self.file)
        form.addRow("Strony:", self.pages)
        form.addRow("Zadanie:", self.preset)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.question)
        lay.addLayout(hbox(self.with_images, None, button("✨ Wyślij do AI", self.ask, primary=True)))
        lay.addWidget(self.answer, 1)
        lay.addLayout(hbox(button("📋 Kopiuj", lambda: QApplication.clipboard().setText(self.answer.toPlainText())),
                           button("💾 Zapisz…", self.save), None))
        self._preset(self.preset.currentText())

    def _preset(self, name):
        self.question.setPlainText(ai.PRESETS.get(name, ""))
        if name == "Własne pytanie":
            self.question.setPlaceholderText("Np. Do kiedy trzeba zapłacić i jaka jest kwota brutto?")
            self.question.setFocus()

    def ask(self):
        path = self.file.path()
        if not path:
            error(self, "Wybierz dokument.")
            return
        try:
            pages = _parse_pages(self.pages.text(), _page_count(path))
        except Exception as e:  # noqa: BLE001
            error(self, str(e))
            return
        if len(pages) > MAX_PAGES_WARN:
            error(self, f"Wybrano {len(pages)} stron – maksymalnie {MAX_PAGES_WARN} naraz. Podaj zakres stron.")
            return
        client = self.conn.client()
        if not client:
            return
        question, with_images = self.question.toPlainText(), self.with_images.isChecked()

        def work(progress):
            with pdf_ops.open_as_pdf(path) as d:
                return ai.ask_document(client, d, pages, question, with_images, progress)

        run_task(self, "AI czyta dokument…", work, on_done=self.answer.setPlainText)

    def save(self):
        text = self.answer.toPlainText()
        if not text.strip():
            return
        csv = self.preset.currentText().startswith("Wyciągnij")
        base = self.file.path() or "odpowiedz"
        out = ask_save_file(self, "Zapisz odpowiedź", suffixed(base, "_ai", ".csv" if csv else ".txt"),
                            "CSV (*.csv)" if csv else "Tekst (*.txt)")
        if out:
            # CSV z BOM – poprawnie otwiera się w Excelu (polskie znaki)
            with open(out, "w", encoding="utf-8-sig" if csv else "utf-8", newline="") as f:
                f.write(text if text.endswith("\n") else text + "\n")
            done_with_files(self, f"Zapisano:\n{out}", out)


class AiTool(QWidget):
    title = "Asystent AI (Gemini)"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.conn = AiSettings()
        self.tabs = QTabWidget()
        self.translate = TranslateTab(self.conn)
        self.edit = EditTab(self.conn)
        self.ask = AskTab(self.conn)
        self.tabs.addTab(self.translate, "🌐 Tłumacz")
        self.tabs.addTab(self.edit, "✏ Popraw stronę poleceniem")
        self.tabs.addTab(self.ask, "❓ Zapytaj / wyciągnij dane")
        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Tłumaczenie dokumentów, zmiany treści stron opisane słowami, "
                                         "streszczenia i wyciąganie danych – przez Google Gemini API."))
        lay.addWidget(self.conn)
        lay.addWidget(hint("🔒 " + ai.PRIVACY_NOTE))
        lay.addWidget(self.tabs, 1)
