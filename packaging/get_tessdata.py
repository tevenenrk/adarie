"""Pobiera dane językowe OCR (Tesseract) do folderu ./tessdata.

Użycie:  python packaging/get_tessdata.py [pol eng deu ...]
"""
import os
import sys
import urllib.request

BASE = "https://raw.githubusercontent.com/tesseract-ocr/tessdata/main/{}.traineddata"
DEFAULT = ["pol", "eng", "deu"]


def main(langs):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(root, "tessdata")
    os.makedirs(out_dir, exist_ok=True)
    for lang in langs:
        dest = os.path.join(out_dir, f"{lang}.traineddata")
        if os.path.isfile(dest) and os.path.getsize(dest) > 0:
            print(f"{lang}: już jest")
            continue
        print(f"{lang}: pobieranie…", flush=True)
        tmp = dest + ".part"
        urllib.request.urlretrieve(BASE.format(lang), tmp)
        os.replace(tmp, dest)
        print(f"{lang}: {os.path.getsize(dest) / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1:] or DEFAULT)
