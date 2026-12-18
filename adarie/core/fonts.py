"""Dobór czcionek z polskimi znakami do wstawiania/modyfikacji tekstu.

Najpierw próbujemy dopasować czcionkę systemową (np. Arial, Times New Roman na
Windows), a gdy jej brak – używamy wbudowanych czcionek Noto/Fira."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from functools import lru_cache

import pymupdf

# rodzina -> (zwykła, pogrubiona, kursywa, pogrubiona kursywa) – nazwy plików systemowych
_SYSTEM_FONTS = {
    "arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "times": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "courier": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
    "calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "cambria": ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "verdana": ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
    "tahoma": ("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf"),
    "georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "segoe": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    # odpowiedniki na Linuksie (metrycznie zgodne)
    "liberation sans": ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf",
                        "LiberationSans-Italic.ttf", "LiberationSans-BoldItalic.ttf"),
    "liberation serif": ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf",
                         "LiberationSerif-Italic.ttf", "LiberationSerif-BoldItalic.ttf"),
}

_ALIASES = [  # fragment nazwy fontu w PDF -> rodzina
    ("timesnewroman", "times"), ("times", "times"), ("courier", "courier"), ("calibri", "calibri"),
    ("cambria", "cambria"), ("verdana", "verdana"), ("tahoma", "tahoma"), ("georgia", "georgia"),
    ("segoe", "segoe"), ("arial", "arial"), ("helvetica", "arial"), ("liberationsans", "arial"),
    ("liberationserif", "times"),
]

FAMILIES = ["Bezszeryfowa", "Szeryfowa", "Monospace"]


@dataclass(frozen=True)
class FontStyle:
    family: str = "sans"     # sans / serif / mono / albo klucz z _SYSTEM_FONTS
    bold: bool = False
    italic: bool = False


def _font_dirs() -> list[str]:
    dirs = []
    if sys.platform.startswith("win"):
        windir = os.environ.get("WINDIR", r"C:\Windows")
        dirs.append(os.path.join(windir, "Fonts"))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    elif sys.platform == "darwin":
        dirs += ["/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    else:
        dirs += ["/usr/share/fonts/truetype/liberation", "/usr/share/fonts/truetype/msttcorefonts",
                 "/usr/share/fonts/truetype", os.path.expanduser("~/.fonts")]
    return [d for d in dirs if os.path.isdir(d)]


@lru_cache(maxsize=None)
def _find_system_file(name: str) -> str | None:
    for d in _font_dirs():
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def style_from_span(font_name: str, flags: int) -> FontStyle:
    """Ustala styl czcionki na podstawie nazwy i flag z PDF."""
    n = font_name.lower().replace(" ", "").replace("-", "").replace(",", "")
    if "+" in n:  # podzbiór, np. ABCDEF+Arial
        n = n.split("+", 1)[1]
    bold = bool(flags & 16) or "bold" in n or "black" in n or "heavy" in n
    italic = bool(flags & 2) or "italic" in n or "oblique" in n
    family = None
    for key, fam in _ALIASES:
        if key in n:
            family = fam
            break
    if family is None:
        if flags & 8 or "mono" in n or "courier" in n:
            family = "mono"
        elif flags & 4 or "serif" in n.replace("sansserif", "") or "roman" in n:
            family = "serif"
        else:
            family = "sans"
    return FontStyle(family, bold, italic)


@lru_cache(maxsize=None)
def get_font(style: FontStyle) -> pymupdf.Font:
    idx = (2 if style.italic else 0) + (1 if style.bold else 0)
    fam = style.family
    # 1) czcionki systemowe
    candidates = []
    if fam in _SYSTEM_FONTS:
        candidates.append(fam)
    if fam in ("sans", "arial"):
        candidates += ["arial", "liberation sans"]
    elif fam in ("serif", "times"):
        candidates += ["times", "liberation serif"]
    elif fam in ("mono", "courier"):
        candidates += ["courier"]
    for c in candidates:
        files = _SYSTEM_FONTS.get(c)
        if not files:
            continue
        path = _find_system_file(files[idx])
        if path:
            try:
                f = pymupdf.Font(fontfile=path)
                if f.has_glyph(ord("ż")):
                    return f
            except Exception:
                pass
    # 2) czcionki wbudowane
    serif = fam in ("serif", "times", "cambria", "georgia", "liberation serif")
    mono = fam in ("mono", "courier")
    if mono:
        return pymupdf.Font("fimbo" if style.bold else "fimo")
    if serif and not style.bold and not style.italic:
        return pymupdf.Font()  # Noto Serif wbudowany w MuPDF
    name = ("notos", "notosbo", "notosit", "notosbi")[idx]
    try:
        return pymupdf.Font(name)
    except Exception:
        return pymupdf.Font()  # brak pakietu pymupdf-fonts


def family_to_style_key(label: str) -> str:
    return {"Bezszeryfowa": "sans", "Szeryfowa": "serif", "Monospace": "mono"}.get(label, "sans")


def style_key_to_family(key: str) -> str:
    if key in ("serif", "times", "cambria", "georgia", "liberation serif"):
        return "Szeryfowa"
    if key in ("mono", "courier"):
        return "Monospace"
    return "Bezszeryfowa"
