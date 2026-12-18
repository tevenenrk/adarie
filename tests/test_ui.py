"""Testy dymne interfejsu (bez wyświetlacza – platforma offscreen)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # brak bibliotek systemowych Qt
    pytest.skip(f"PySide6 niedostępne: {exc}", allow_module_level=True)

from adarie.core import pdf_ops  # noqa: E402
from adarie.ui import ocr_tool, pages_tool, scanner_tool, text_tool  # noqa: E402
from adarie.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app):
    w = MainWindow()
    w.show()
    yield w
    w.tool(text_tool.TextTool).dirty = False
    w.close()


def test_pages_tool(win, text_pdf, photo, tmp_path):
    pt = win.tool(pages_tool.PagesTool)
    pt.add_files([text_pdf, photo[0]])
    assert pt.list.count() == 6
    pt.list.item(0).setSelected(True)
    pt.rotate(90)
    pt.delete_selected()
    pt.reverse()
    refs = pt.refs()
    assert len(refs) == 5 and refs[0].source.endswith(".jpg")
    out = str(tmp_path / "wynik.pdf")
    pdf_ops.build_pdf(refs, out)
    assert pdf_ops.open_as_pdf(out).page_count == 5


def test_scanner_tool(win, photo):
    st = win.tool(scanner_tool.ScannerTool)
    st.add_files([photo[0]])
    assert len(st.entries) == 1
    e = st.entries[0]
    assert e.item.settings.quad is not None
    st.filter.setCurrentIndex(st.filter.findData("bw"))
    st._update_preview()
    assert e.item.settings.filter == "bw"
    st.rotate(90)
    assert e.item.settings.rotation == 90
    assert e.item.result().ndim == 2


def test_text_tool(win, text_pdf):
    tt = win.tool(text_tool.TextTool)
    tt.open(text_pdf)
    assert tt.doc.page_count == 5 and tt._lines
    tt.find.setText("Żółć")
    tt.repl.setText("Łąka")
    tt.replace_all()
    assert "Łąka" in tt.doc[0].get_text()
    tt.undo()
    assert "Żółć" in tt.doc[0].get_text()
    tt.redo()
    assert "Łąka" in tt.doc[3].get_text()


def test_ocr_tool_open(win, photo):
    ot = win.tool(ocr_tool.OcrTool)
    ot.open(photo[0])
    assert ot.doc.page_count == 1


def test_ai_tool_with_fake_gemini(win, text_pdf, monkeypatch):
    import json

    from adarie.core import ai, gemini
    from adarie.ui import ai_tool

    t = win.tool(ai_tool.AiTool)
    # bez klucza: client() zwraca None (komunikat błędu pomijamy)
    t.conn.key.setText("")
    monkeypatch.setattr(ai_tool, "error", lambda *a, **k: None)
    assert t.conn.client() is None

    # poprawianie strony poleceniem
    ed = t.edit
    ed.open(text_pdf)
    page = ed.doc[0]
    pl = ai.page_lines(page)
    idx = next(i for i, l in enumerate(pl.lines) if l.text.startswith("Faktura"))
    reply = {"candidates": [{"content": {"parts": [{"text": json.dumps(
        {"edits": [{"id": idx, "new_text": "Faktura dla firmy Nowak"}], "comment": "Zmieniono nazwę"})}]}}]}
    fake = gemini.GeminiClient("K", transport=lambda *a: (200, json.dumps(reply).encode()))
    edits, comment = ai.propose_edits(fake, page, pl, "zmień firmę na Nowak")
    ed._show_edits((pl, edits, comment))
    assert ed.table.rowCount() == 1 and ed.table.item(0, 2).text() == "Faktura dla firmy Nowak"
    ed.table.item(0, 2).setText("Faktura dla firmy Kowalski")  # ręczna poprawka propozycji
    ed.apply()
    assert "Faktura dla firmy Kowalski" in ed.doc[0].get_text()
    ed.undo()
    assert "Żółć" in ed.doc[0].get_text()

    # tłumacz – wyświetlenie i zapis
    t.translate._show_fragments(["<h1>Titel</h1><p>Text äöü</p>"])
    frags = t.translate._current_fragments()
    assert frags == ["<h1>Titel</h1><p>Text äöü</p>"]
