"""Szybki test działania wersji przenośnej:  Adarie.exe --selftest

Sprawdza biblioteki, czcionki z polskimi znakami, OCR i obróbkę obrazu.
Wynik zapisuje do pliku adarie-selftest.txt (obok programu lub w katalogu tymczasowym)
i zwraca kod wyjścia 0 (OK) lub 1 (błąd)."""

from __future__ import annotations

import os
import sys
import tempfile
import traceback


def run_checks() -> list[tuple[str, bool, str]]:
    results = []

    def check(name, fn):
        try:
            results.append((name, True, str(fn() or "")))
        except Exception as e:  # noqa: BLE001
            results.append((name, False, f"{e}\n{traceback.format_exc()}"))

    import pymupdf

    from .core import fonts, ocr, scan, text_edit

    def font_check():
        f = fonts.get_font(fonts.FontStyle("sans"))
        assert f.has_glyph(ord("ż")), "brak polskich znaków"
        return f.name

    def pdf_check():
        doc = pymupdf.open()
        page = doc.new_page()
        text_edit.add_text(page, pymupdf.Point(72, 72), "Zażółć gęślą jaźń", text_edit.TextStyle(size=20))
        assert "Zażółć" in page.get_text()
        return pymupdf.VersionBind

    def ocr_check():
        assert ocr.available_languages(), "brak folderu tessdata"
        doc = pymupdf.open()
        page = doc.new_page()
        text_edit.add_text(page, pymupdf.Point(72, 72), "Rozpoznawanie tekstu działa", text_edit.TextStyle(size=24))
        pix = page.get_pixmap(dpi=150)
        img = pymupdf.open()
        p2 = img.new_page(width=page.rect.width, height=page.rect.height)
        p2.insert_image(p2.rect, pixmap=pix)
        txt = ocr.page_text(p2, "ocr", "pol" if "pol" in ocr.available_languages() else "eng", 200)
        assert "tekstu" in txt, f"OCR zwrócił: {txt!r}"
        return f"{ocr.find_tessdata()} {ocr.available_languages()}"

    def cv_check():
        import numpy as np
        img = np.zeros((400, 300, 3), np.uint8)
        img[50:350, 50:250] = 240
        q = scan.detect_document(img)
        out = scan.process(img, scan.ScanSettings(quad=q, filter="bw"))
        return f"quad={q is not None} out={out.shape}"

    def ai_check():
        import ssl

        from .core import ai, gemini
        ctx = ssl.create_default_context()
        certs = len(ctx.get_ca_certs())
        out = os.path.join(tempfile.gettempdir(), "adarie-selftest-ai.pdf")
        ai.html_pages_to_pdf(["<h1>Übersetzung</h1><p>Zażółć gęślą jaźń</p>"], out)
        with pymupdf.open(out) as d:
            assert "Übersetzung" in d[0].get_text()
        os.remove(out)
        assert gemini.API_ROOT.startswith("https://")
        return f"certyfikaty CA: {certs}"

    def gui_check():
        from PySide6.QtWidgets import QApplication

        from .ui.main_window import MainWindow
        app = QApplication.instance() or QApplication([])
        w = MainWindow()
        w.show()
        app.processEvents()
        w.close()
        return "ok"

    check("czcionki", font_check)
    check("pdf", pdf_check)
    check("ocr", ocr_check)
    check("opencv", cv_check)
    check("moduł AI", ai_check)
    check("interfejs", gui_check)
    return results


def main() -> int:
    results = run_checks()
    ok = all(r[1] for r in results)
    lines = [f"[{'OK' if good else 'BŁĄD'}] {name}: {msg}" for name, good, msg in results]
    report = "\n".join(lines) + f"\n\nWYNIK: {'OK' if ok else 'BŁĄD'}\n"
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
    for d in (base, tempfile.gettempdir()):
        try:
            with open(os.path.join(d, "adarie-selftest.txt"), "w", encoding="utf-8") as f:
                f.write(report)
            break
        except OSError:
            continue
    try:
        print(report)
    except Exception:  # noqa: BLE001 – brak konsoli w wersji okienkowej
        pass
    return 0 if ok else 1
