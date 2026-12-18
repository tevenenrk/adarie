import os
import sys

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from adarie.core.fonts import FontStyle, get_font  # noqa: E402


def _write(page, pos, text, size=14):
    tw = pymupdf.TextWriter(page.rect)
    tw.append(pos, text, font=get_font(FontStyle("sans")), fontsize=size)
    tw.write_text(page)


@pytest.fixture
def text_pdf(tmp_path):
    """PDF z 5 stronami tekstu „Strona N”."""
    path = tmp_path / "tekst.pdf"
    doc = pymupdf.open()
    for i in range(5):
        page = doc.new_page()
        _write(page, (72, 100), f"Strona {i + 1}")
        _write(page, (72, 130), "Faktura dla firmy Żółć sp. z o.o.", 12)
        _write(page, (72, 146), "Druga linia tuż poniżej", 12)
    doc.save(path)
    doc.close()
    return str(path)


def make_document_photo(path, size=(1600, 1200), text="DOKUMENT TESTOWY"):
    """Syntetyczne „zdjęcie” kartki A4 na ciemnym blacie, pod kątem."""
    w, h = size
    page_w, page_h = 600, 850
    paper = np.full((page_h, page_w, 3), 245, np.uint8)
    for i in range(12):
        cv2.putText(paper, f"{text} {i}", (40, 80 + i * 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 2)
    src = np.float32([[0, 0], [page_w, 0], [page_w, page_h], [0, page_h]])
    dst = np.float32([[w * 0.30, h * 0.08], [w * 0.72, h * 0.12], [w * 0.78, h * 0.92], [w * 0.24, h * 0.88]])
    m = cv2.getPerspectiveTransform(src, dst)
    bg = np.full((h, w, 3), (60, 45, 35), np.uint8)
    bg = cv2.add(bg, np.random.default_rng(0).integers(0, 20, (h, w, 3), dtype=np.uint8))
    warped = cv2.warpPerspective(paper, m, (w, h))
    mask = cv2.warpPerspective(np.full((page_h, page_w), 255, np.uint8), m, (w, h))
    bg[mask > 0] = warped[mask > 0]
    # nierówne oświetlenie (cień)
    grad = np.tile(np.linspace(0.65, 1.0, w, dtype=np.float32), (h, 1))[..., None]
    img = (bg.astype(np.float32) * grad).astype(np.uint8)
    Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).save(path, quality=92)
    return dst


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "zdjecie.jpg"
    corners = make_document_photo(str(path))
    return str(path), corners


@pytest.fixture
def image_pdf(tmp_path):
    """PDF z dużym obrazem JPEG (do testów kompresji i wyciągania obrazów)."""
    rng = np.random.default_rng(1)
    arr = (rng.random((1600, 1200, 3)) * 255).astype(np.uint8)
    arr = cv2.GaussianBlur(arr, (0, 0), 3)
    img_path = tmp_path / "foto.png"
    Image.fromarray(arr).save(img_path)
    path = tmp_path / "obrazy.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(50, 50, 545, 710), filename=str(img_path))
    doc.save(path)
    doc.close()
    return str(path)
