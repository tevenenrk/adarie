import os

import numpy as np
import pymupdf
import pytest

from adarie.core import images, ocr, pdf_ops, scan, text_edit


# ------------------------------------------------------------------ strony

def test_parse_ranges():
    assert pdf_ops.parse_ranges("1-3, 5; 7-", 8) == [[0, 1, 2], [4], [6, 7]]
    assert pdf_ops.parse_ranges("-2", 5) == [[0, 1]]
    assert pdf_ops.parse_ranges("3-1", 5) == [[2, 1, 0]]
    with pytest.raises(ValueError):
        pdf_ops.parse_ranges("9", 5)
    with pytest.raises(ValueError):
        pdf_ops.parse_ranges("abc", 5)


def test_split_every_page(text_pdf, tmp_path):
    outs = pdf_ops.split_every_page(text_pdf, str(tmp_path / "out"))
    assert len(outs) == 5
    with pymupdf.open(outs[2]) as d:
        assert d.page_count == 1
        assert "Strona 3" in d[0].get_text()


def test_split_ranges_and_n(text_pdf, tmp_path):
    outs = pdf_ops.split_by_ranges(text_pdf, "1-2,4-5", str(tmp_path / "r"))
    assert [pymupdf.open(o).page_count for o in outs] == [2, 2]
    outs = pdf_ops.split_every_n(text_pdf, 2, str(tmp_path / "n"))
    assert [pymupdf.open(o).page_count for o in outs] == [2, 2, 1]


def test_merge_with_image_and_rotation(text_pdf, photo, tmp_path):
    out = str(tmp_path / "merged.pdf")
    pdf_ops.merge_files([text_pdf, photo[0], text_pdf], out)
    with pymupdf.open(out) as d:
        assert d.page_count == 11
    refs = pdf_ops.page_refs_for(text_pdf)
    refs = [refs[4], refs[0]]
    refs[0].rotation = 90
    out2 = str(tmp_path / "reorder.pdf")
    pdf_ops.build_pdf(refs, out2)
    with pymupdf.open(out2) as d:
        assert "Strona 5" in d[0].get_text()
        assert d[0].rotation == 90
        assert "Strona 1" in d[1].get_text()


# ------------------------------------------------------------------ obrazy

def test_pages_to_images(text_pdf, tmp_path):
    for fmt in ("PNG", "JPG", "WEBP", "TIFF"):
        outs = images.pages_to_images(text_pdf, str(tmp_path / fmt), fmt=fmt, dpi=72, pages=[0, 1])
        assert len(outs) == 2 and all(os.path.getsize(o) > 0 for o in outs)
        assert outs[0].endswith(images.OUTPUT_FORMATS[fmt][0])


def test_images_to_pdf(photo, tmp_path):
    out = str(tmp_path / "img.pdf")
    images.images_to_pdf([photo[0], photo[0]], out, page_size="A4", margin_mm=10)
    with pymupdf.open(out) as d:
        assert d.page_count == 2
        assert round(d[0].rect.width) == 842  # poziome zdjęcie -> pozioma A4


def test_extract_and_recompress(image_pdf, tmp_path):
    lst = images.list_images(image_pdf)
    assert len(lst) == 1 and lst[0].width == 1200
    outs = images.extract_images(image_pdf, str(tmp_path / "ex"), fmt="JPG")
    assert len(outs) == 1 and outs[0].endswith(".jpg")
    outs = images.extract_images(image_pdf, str(tmp_path / "ex2"))
    assert len(outs) == 1
    res = images.recompress_images(image_pdf, str(tmp_path / "small.pdf"), quality=50, target_dpi=96)
    assert res.size_after < res.size_before
    lst2 = images.list_images(res.out_path)
    assert lst2[0].width < 1200


# ------------------------------------------------------------------ skaner

def test_detect_and_warp(photo):
    path, true_corners = photo
    img = scan.pil_to_bgr(images.load_image(path))
    quad = scan.detect_document(img)
    assert quad is not None
    err = np.abs(scan.order_points(true_corners) - quad).max()
    assert err < 25, f"narożniki za daleko: {err}"
    s = scan.ScanSettings(quad=quad, filter="bw")
    out = scan.process(img, s)
    assert out.ndim == 2
    h, w = out.shape
    assert h > w  # kartka w pionie
    assert set(np.unique(out)).issubset({0, 255})


@pytest.mark.parametrize("flt", list(scan.FILTERS))
def test_filters(photo, flt):
    img = scan.pil_to_bgr(images.load_image(photo[0]))
    s = scan.ScanSettings(filter=flt, brightness=10, contrast=10, sharpness=30, rotation=90)
    out = scan.process(img, s)
    assert out.shape[0] == img.shape[1]  # obrót o 90°


def test_scans_to_pdf(photo, tmp_path):
    img = scan.pil_to_bgr(images.load_image(photo[0]))
    res = scan.process(img, scan.auto_settings(img))
    out = str(tmp_path / "skan.pdf")
    images.pil_images_to_pdf([scan.bgr_to_pil(res)], out, page_size="A4")
    with pymupdf.open(out) as d:
        assert d.page_count == 1 and round(d[0].rect.width) == 595


# ------------------------------------------------------------------ tekst

def test_replace_line_keeps_neighbours(text_pdf):
    doc = pymupdf.open(text_pdf)
    page = doc[0]
    line = next(l for l in text_edit.get_lines(page) if l.text.startswith("Faktura"))
    text_edit.replace_line(page, line, "Rachunek dla firmy Łoś")
    txt = page.get_text()
    assert "Rachunek dla firmy Łoś" in txt
    assert "Faktura" not in txt
    assert "Druga linia tuż poniżej" in txt
    assert "Strona 1" in txt


def test_find_replace(text_pdf, tmp_path):
    doc = pymupdf.open(text_pdf)
    assert text_edit.count_matches(doc, "żółć") == 5
    n = text_edit.find_replace(doc, "Żółć", "Ćma")
    assert n == 5
    out = str(tmp_path / "zm.pdf")
    doc.save(out)
    with pymupdf.open(out) as d:
        for p in d:
            t = p.get_text()
            assert "Ćma sp. z o.o." in t and "Żółć" not in t
            assert "Druga linia" in t


def test_add_text(text_pdf):
    doc = pymupdf.open(text_pdf)
    text_edit.add_text(doc[0], pymupdf.Point(72, 300), "Nowy tekst ąę\nDruga", text_edit.TextStyle(size=10))
    t = doc[0].get_text()
    assert "Nowy tekst ąę" in t and "Druga\n" in t


# ------------------------------------------------------------------ OCR

needs_ocr = pytest.mark.skipif(not ocr.find_tessdata() or "pol" not in ocr.available_languages(),
                               reason="brak danych tesseract (pol)")


@needs_ocr
def test_ocr_on_scanned_page(text_pdf, tmp_path):
    # strona tylko jako obraz (bez warstwy tekstu)
    src = pymupdf.open(text_pdf)
    pix = src[0].get_pixmap(dpi=200)
    img_doc = pymupdf.open()
    p = img_doc.new_page(width=src[0].rect.width, height=src[0].rect.height)
    p.insert_image(p.rect, pixmap=pix)
    scanned = str(tmp_path / "skan.pdf")
    img_doc.save(scanned)
    assert ocr.extract_text(scanned, mode="text")[0].strip() == ""
    txt = ocr.extract_text(scanned, mode="auto", lang="pol")[0]
    assert "Strona 1" in txt and "Faktura" in txt
    res = ocr.make_searchable(scanned, str(tmp_path / "ocr.pdf"), lang="pol")
    assert res.ocr_pages == 1 and res.words > 5
    with pymupdf.open(res.out_path) as d:
        assert d[0].search_for("Faktura")
