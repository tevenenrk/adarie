"""Zamiana zdjęć dokumentów na „skany”: wykrycie kartki, prostowanie perspektywy,
filtry (kolor, ulepszony, odcienie szarości, czarno-biały) i korekty obrazu."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import cv2
import numpy as np
from PIL import Image

FILTERS = {
    "original": "Oryginał (kolor)",
    "enhanced": "Ulepszony kolor (usuwa cienie)",
    "gray": "Odcienie szarości",
    "bw": "Czarno-biały (dokument)",
    "bw_soft": "Czarno-biały łagodny",
}


@dataclass
class ScanSettings:
    quad: np.ndarray | None = None      # 4 narożniki w pikselach obrazu źródłowego; None = cały obraz
    crop: bool = True                   # czy prostować/przycinać według narożników
    filter: str = "enhanced"
    brightness: int = 0                 # -100..100
    contrast: int = 0                   # -100..100
    gamma: float = 1.0                  # 0.3..3.0
    sharpness: int = 0                  # 0..100
    saturation: int = 0                 # -100..100 (dla filtrów kolorowych)
    bw_threshold: int = 15              # 0..50 – stała dla progu adaptacyjnego (większa = jaśniej)
    bw_block: int = 31                  # rozmiar okna progu adaptacyjnego (nieparzysty)
    denoise: bool = False
    rotation: int = 0                   # 0/90/180/270 (zgodnie z ruchem wskazówek)
    margin_trim: int = 0                # dodatkowe przycięcie krawędzi w % (0..10)

    def copy(self, **changes) -> "ScanSettings":
        return replace(self, **changes)


# ----------------------------------------------------------------------------- konwersje

def pil_to_bgr(img: Image.Image) -> np.ndarray:
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    arr = np.asarray(img)
    if arr.ndim == 2:
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def bgr_to_pil(arr: np.ndarray) -> Image.Image:
    if arr.ndim == 2:
        return Image.fromarray(arr, "L")
    return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB), "RGB")


# ----------------------------------------------------------------------------- geometria

def order_points(pts: np.ndarray) -> np.ndarray:
    """Porządkuje 4 punkty: lewy-górny, prawy-górny, prawy-dolny, lewy-dolny."""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    out = np.zeros((4, 2), dtype=np.float32)
    out[0] = pts[np.argmin(s)]
    out[2] = pts[np.argmax(s)]
    out[1] = pts[np.argmin(d)]
    out[3] = pts[np.argmax(d)]
    if len({tuple(p) for p in out.tolist()}) < 4:  # zdegenerowany przypadek – sortuj kątowo
        c = pts.mean(axis=0)
        ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
        out = pts[np.argsort(ang)]
        start = np.argmin(out.sum(axis=1))
        out = np.roll(out, -start, axis=0)
    return out


def full_quad(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    return np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)


def detect_document(img: np.ndarray, min_area_ratio: float = 0.15) -> np.ndarray | None:
    """Szuka czworokąta kartki na zdjęciu. Zwraca 4 punkty lub None."""
    h, w = img.shape[:2]
    scale = 800.0 / max(h, w)
    small = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA) \
        if scale < 1 else img.copy()
    if scale >= 1:
        scale = 1.0
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.ndim == 3 else small
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    sh, sw = gray.shape[:2]
    min_area = min_area_ratio * sh * sw

    candidates = []
    # 1) krawędzie Canny w kilku progach
    med = float(np.median(gray))
    for lo_f, hi_f in ((0.66, 1.33), (0.33, 1.0), (0.1, 0.5)):
        edges = cv2.Canny(gray, int(max(0, lo_f * med)), int(min(255, hi_f * med + 1)))
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
        candidates += _quads_from_mask(edges, min_area)
    # 2) progowanie (jasna kartka na ciemnym tle)
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    candidates += _quads_from_mask(th, min_area, filled=True)

    if not candidates:
        return None
    # największy sensowny czworokąt, ale nie cały kadr
    candidates.sort(key=lambda q: cv2.contourArea(q), reverse=True)
    for quad in candidates:
        area = cv2.contourArea(quad)
        if area > 0.98 * sh * sw:
            continue
        return order_points(quad / scale)
    return None


def _quads_from_mask(mask: np.ndarray, min_area: float, filled: bool = False) -> list[np.ndarray]:
    mode = cv2.RETR_EXTERNAL if filled else cv2.RETR_LIST
    contours, _ = cv2.findContours(mask, mode, cv2.CHAIN_APPROX_SIMPLE)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:8]
    quads = []
    for c in contours:
        if cv2.contourArea(c) < min_area:
            continue
        hull = cv2.convexHull(c)
        peri = cv2.arcLength(hull, True)
        for eps in (0.02, 0.03, 0.05):
            approx = cv2.approxPolyDP(hull, eps * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                quads.append(approx.reshape(4, 2).astype(np.float32))
                break
        else:
            rect = cv2.minAreaRect(hull)
            box = cv2.boxPoints(rect).astype(np.float32)
            if cv2.contourArea(hull) > 0.85 * cv2.contourArea(box):
                quads.append(box)
    return quads


def warp_document(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Prostuje perspektywę według 4 narożników."""
    q = order_points(quad)
    tl, tr, br, bl = q
    width = int(round(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl))))
    height = int(round(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl))))
    width, height = max(width, 10), max(height, 10)
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype=np.float32)
    m = cv2.getPerspectiveTransform(q, dst)
    return cv2.warpPerspective(img, m, (width, height), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)


def rotate(img: np.ndarray, degrees: int) -> np.ndarray:
    degrees %= 360
    if degrees == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if degrees == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if degrees == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def trim_margin(img: np.ndarray, percent: int) -> np.ndarray:
    if percent <= 0:
        return img
    h, w = img.shape[:2]
    dy, dx = int(h * percent / 100), int(w * percent / 100)
    return img[dy:h - dy or h, dx:w - dx or w]


# ----------------------------------------------------------------------------- filtry

def remove_shadows(img: np.ndarray) -> np.ndarray:
    """Normalizacja tła: dzielenie przez rozmyte tło (usuwa cienie i nierówne oświetlenie)."""
    channels = cv2.split(img) if img.ndim == 3 else [img]
    k = max(15, (min(img.shape[:2]) // 25) | 1)
    out = []
    for ch in channels:
        bg = cv2.morphologyEx(ch, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
        bg = cv2.medianBlur(bg, k if k < 255 else 255)
        norm = cv2.divide(ch, bg, scale=255)
        out.append(norm)
    return cv2.merge(out) if len(out) > 1 else out[0]


def adjust(img: np.ndarray, brightness: int = 0, contrast: int = 0, gamma: float = 1.0) -> np.ndarray:
    out = img.astype(np.float32)
    if contrast:
        c = 1.0 + contrast / 100.0 if contrast < 0 else 1.0 + contrast / 50.0
        out = (out - 128.0) * c + 128.0
    if brightness:
        out = out + brightness * 1.5
    out = np.clip(out, 0, 255)
    if gamma and abs(gamma - 1.0) > 1e-3:
        out = 255.0 * np.power(out / 255.0, 1.0 / gamma)
    return np.clip(out, 0, 255).astype(np.uint8)


def sharpen(img: np.ndarray, amount: int) -> np.ndarray:
    if amount <= 0:
        return img
    blur = cv2.GaussianBlur(img, (0, 0), 2.0)
    a = amount / 50.0
    return cv2.addWeighted(img, 1 + a, blur, -a, 0)


def saturate(img: np.ndarray, amount: int) -> np.ndarray:
    if not amount or img.ndim != 3:
        return img
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * (1 + amount / 100.0), 0, 255)
    return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)


def apply_filter(img: np.ndarray, s: ScanSettings) -> np.ndarray:
    mode = s.filter
    if s.denoise:
        img = cv2.fastNlMeansDenoisingColored(img, None, 5, 5, 7, 21) if img.ndim == 3 \
            else cv2.fastNlMeansDenoising(img, None, 7, 7, 21)
    if mode == "original":
        out = adjust(img, s.brightness, s.contrast, s.gamma)
        out = saturate(out, s.saturation)
        return sharpen(out, s.sharpness)
    if mode == "enhanced":
        out = remove_shadows(img)
        out = adjust(out, s.brightness, s.contrast + 10, s.gamma)
        out = saturate(out, s.saturation + 15)
        return sharpen(out, s.sharpness)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    if mode == "gray":
        out = remove_shadows(gray)
        out = adjust(out, s.brightness, s.contrast, s.gamma)
        return sharpen(out, s.sharpness)
    if mode in ("bw", "bw_soft"):
        g = remove_shadows(gray)
        g = adjust(g, s.brightness, s.contrast, s.gamma)
        g = sharpen(g, s.sharpness)
        block = max(3, s.bw_block | 1)
        if mode == "bw":
            return cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY,
                                         block, s.bw_threshold)
        # łagodny: próg Otsu po normalizacji tła + lekkie wygładzenie krawędzi liter
        thr, _ = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        thr = min(255, thr + s.bw_threshold - 15)
        _, bw = cv2.threshold(g, thr, 255, cv2.THRESH_BINARY)
        return bw
    raise ValueError(f"Nieznany filtr: {mode}")


def process(img: np.ndarray, s: ScanSettings) -> np.ndarray:
    """Pełny potok: prostowanie -> obrót -> przycięcie -> filtr."""
    out = img
    if s.crop and s.quad is not None:
        out = warp_document(out, s.quad)
    out = rotate(out, s.rotation)
    out = trim_margin(out, s.margin_trim)
    return apply_filter(out, s)


def auto_settings(img: np.ndarray, base: ScanSettings | None = None) -> ScanSettings:
    s = (base or ScanSettings()).copy()
    s.quad = detect_document(img)
    return s


@dataclass
class ScanItem:
    """Pojedyncze zdjęcie w kolejce skanera."""

    path: str
    image: np.ndarray
    settings: ScanSettings = field(default_factory=ScanSettings)

    def result(self) -> np.ndarray:
        return process(self.image, self.settings)
