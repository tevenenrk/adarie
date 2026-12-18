"""Testy modułu AI z symulowanym serwerem Gemini (bez połączenia z internetem)."""

import base64
import json

import pymupdf
import pytest

from adarie.core import ai, gemini, ocr


class FakeGemini:
    def __init__(self, replies):
        self.replies = list(replies)  # (status, dict) lub callable(payload)->(status, dict)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        payload = json.loads(body) if body else None
        self.calls.append((method, url, headers, payload))
        r = self.replies.pop(0)
        status, data = r(payload) if callable(r) else r
        return status, json.dumps(data).encode()


def text_reply(text):
    return 200, {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


def client(fake):
    return gemini.GeminiClient(api_key="TEST", model="gemini-test", transport=fake, retries=1)


def test_generate_request_format():
    fake = FakeGemini([text_reply("Cześć")])
    img = gemini.Image(b"\xff\xd8abc", "image/jpeg")
    out = client(fake).generate("Pytanie", images=[img], system="System")
    assert out == "Cześć"
    method, url, headers, payload = fake.calls[0]
    assert method == "POST" and url.endswith("/models/gemini-test:generateContent")
    assert headers["x-goog-api-key"] == "TEST"
    parts = payload["contents"][0]["parts"]
    assert base64.b64decode(parts[0]["inline_data"]["data"]) == b"\xff\xd8abc"
    assert parts[-1]["text"] == "Pytanie"
    assert payload["system_instruction"]["parts"][0]["text"] == "System"


def test_thought_parts_skipped_and_json():
    data = {"candidates": [{"content": {"parts": [{"text": "myślę…", "thought": True},
                                                  {"text": '```json\n{"a": 1}\n```'}]}}]}
    fake = FakeGemini([(200, data)])
    assert client(fake).generate_json("x", {"type": "OBJECT"}) == {"a": 1}
    assert fake.calls[0][3]["generationConfig"]["responseMimeType"] == "application/json"


def test_errors_and_retry(monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    fake = FakeGemini([(503, {"error": {"message": "overloaded"}}), text_reply("OK")])
    assert client(fake).generate("x") == "OK"
    fake = FakeGemini([(400, {"error": {"message": "API key not valid. Please pass a valid API key."}})])
    with pytest.raises(gemini.GeminiError, match="klucz"):
        client(fake).generate("x")
    fake = FakeGemini([(200, {"promptFeedback": {"blockReason": "SAFETY"}})])
    with pytest.raises(gemini.GeminiError, match="SAFETY"):
        client(fake).generate("x")
    with pytest.raises(gemini.GeminiError, match="klucza"):
        gemini.GeminiClient(api_key="").generate("x")


def test_list_models():
    fake = FakeGemini([(200, {"models": [
        {"name": "models/gemini-a", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}], "nextPageToken": "t"}),
        (200, {"models": [{"name": "models/gemini-b", "supportedGenerationMethods": ["generateContent"]}]})])
    assert client(fake).list_models() == ["gemini-a", "gemini-b"]
    assert "pageToken=t" in fake.calls[1][1]


def test_translate_to_pdf(text_pdf, tmp_path):
    fake = FakeGemini([text_reply("```html\n<h1>Seite 1</h1><p>Rechnung für Firma Żółć – äöüß</p>"
                                  "<table><tr><th>A</th></tr><tr><td>1</td></tr></table>\n```"),
                       text_reply("Zweite Seite\n\nAbsatz")])
    with pymupdf.open(text_pdf) as d:
        frags = ai.translate_pages(client(fake), d, [0, 1], "niemiecki")
    assert "German" in fake.calls[0][3]["contents"][0]["parts"][-1]["text"]
    assert "Faktura" in fake.calls[0][3]["contents"][0]["parts"][-1]["text"]  # dołączona warstwa tekstu
    assert frags[0].startswith("<h1>") and frags[1].startswith("<p>Zweite Seite")
    out = ai.html_pages_to_pdf(frags, str(tmp_path / "de.pdf"))
    with pymupdf.open(out) as d:
        assert d.page_count == 2
        assert "Rechnung für Firma Żółć – äöüß" in d[0].get_text()
        assert "Absatz" in d[1].get_text()
    assert ai.html_to_text(frags[1]) == "Zweite Seite\n\nAbsatz"


def _edit_reply(edits, comment="Zmieniono"):
    return text_reply(json.dumps({"edits": edits, "comment": comment}))


def test_propose_and_apply_edits(text_pdf):
    doc = pymupdf.open(text_pdf)
    page = doc[0]
    pl = ai.page_lines(page)
    assert not pl.scanned
    idx = next(i for i, l in enumerate(pl.lines) if l.text.startswith("Faktura"))
    fake = FakeGemini([_edit_reply([{"id": idx, "new_text": "Rachunek dla firmy Łoś"},
                                    {"id": 999, "new_text": "zły id"},
                                    {"id": 0, "new_text": pl.lines[0].text}])])  # bez zmian -> pomijane
    edits, comment = ai.propose_edits(client(fake), page, pl, "zmień nazwę")
    assert [e.line_id for e in edits] == [idx] and comment == "Zmieniono"
    req = fake.calls[0][3]
    assert req["generationConfig"]["responseSchema"]["required"] == ["edits", "comment"]
    assert f"{idx}: Faktura" in req["contents"][0]["parts"][-1]["text"]
    assert ai.apply_edits(page, pl, edits) == 1
    t = page.get_text()
    assert "Rachunek dla firmy Łoś" in t and "Faktura" not in t and "Druga linia" in t


@pytest.mark.skipif("pol" not in ocr.available_languages(), reason="brak danych OCR")
def test_apply_edits_on_scan(text_pdf):
    src = pymupdf.open(text_pdf)
    scan = pymupdf.open()
    p = scan.new_page(width=src[0].rect.width, height=src[0].rect.height)
    p.insert_image(p.rect, pixmap=src[0].get_pixmap(dpi=200))
    pl = ai.page_lines(p, "pol")
    assert pl.scanned and any("Faktura" in l.text for l in pl.lines)
    idx = next(i for i, l in enumerate(pl.lines) if "Faktura" in l.text)
    ai.apply_edits(p, pl, [ai.ProposedEdit(idx, pl.lines[idx].text, "Nowa treść linii")])
    assert "Nowa treść linii" in p.get_text()


def test_ask_document(text_pdf):
    fake = FakeGemini([text_reply("Dokument to faktura.")])
    with pymupdf.open(text_pdf) as d:
        ans = ai.ask_document(client(fake), d, [0, 1], "Co to za dokument?")
    assert ans == "Dokument to faktura."
    parts = fake.calls[0][3]["contents"][0]["parts"]
    assert len(parts) == 3  # 2 obrazy + tekst
    assert "--- strona 2 ---" in parts[-1]["text"]


@pytest.mark.skipif("deu" not in ocr.available_languages(), reason="brak danych OCR (deu)")
def test_german_ocr(tmp_path):
    from adarie.core.fonts import FontStyle, get_font
    doc = pymupdf.open()
    page = doc.new_page()
    tw = pymupdf.TextWriter(page.rect)
    tw.append((72, 100), "Größe Straße Übermäßig schön", font=get_font(FontStyle("sans")), fontsize=18)
    tw.write_text(page)
    scan = pymupdf.open()
    p = scan.new_page()
    p.insert_image(p.rect, pixmap=page.get_pixmap(dpi=200))
    assert "Straße" in ocr.page_text(p, "ocr", "deu")
    assert ("polski + niemiecki", "pol+deu") in ocr.language_options()
