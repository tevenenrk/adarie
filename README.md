# Adarie – narzędzia PDF bez instalacji

Przenośny program na Windows (folder z `Adarie.exe`, bez instalatora) do codziennej
pracy z plikami PDF i zdjęciami dokumentów. Działa w całości lokalnie, bez internetu.

## Funkcje

| Narzędzie | Co robi |
|---|---|
| **Strony: rozdziel i złącz** | Łączenie wielu PDF-ów i zdjęć w jeden plik, zmiana kolejności stron (przeciąganie miniatur), obracanie, usuwanie, zapis zaznaczonych stron; podział na pojedyncze strony, według zakresów (`1-3, 5, 8-`) lub co N stron. |
| **Obrazy i formaty** | Strony PDF → JPG / PNG / WEBP / TIFF / BMP (także wielostronicowy TIFF), zdjęcia → PDF (A4/A5/A3/Letter lub rozmiar obrazu), zmiana formatu plików graficznych, wyciąganie obrazów z PDF, przekodowanie i zmniejszanie obrazów w PDF (jakość, DPI, odcienie szarości). |
| **Skaner zdjęć** | Zdjęcie kartki z telefonu → wyprostowany skan: automatyczne wykrycie kartki, ręczna korekta narożników, tryby *kolor ulepszony* (usuwa cienie), *szarość*, *czarno-biały*; jasność, kontrast, gamma, ostrość, nasycenie, próg, odszumianie, obrót, przycięcie brzegów; zapis do PDF (opcjonalnie z OCR) lub obrazów. |
| **Edycja tekstu w PDF** | Kliknięcie w linię tekstu → zmiana treści, rozmiaru, koloru, czcionki; wyszukaj i zamień w całym dokumencie; dodawanie nowego tekstu; usuwanie tekstu z zaznaczonego obszaru; zamalowanie obszaru; cofnij/ponów. |
| **Rozpoznawanie tekstu (OCR)** | Odczyt tekstu ze stron i zdjęć (polski, angielski, niemiecki i ich kombinacje; inne języki po dodaniu danych), OCR zaznaczonego fragmentu, zapis do `.txt`, tworzenie PDF z niewidoczną warstwą tekstu (można wyszukiwać i kopiować). |
| **Asystent AI (Gemini)** | **Tłumacz** – całe dokumenty/skany lub wklejony tekst na wybrany język (polski, niemiecki, angielski…), zapis tłumaczenia do PDF lub .txt. **Popraw stronę poleceniem** – opisujesz zmianę słowami („zmień datę na…”), AI proponuje zmiany linii, Ty je zatwierdzasz/poprawiasz, program nanosi je na stronę (także na skanach). **Zapytaj / wyciągnij dane** – streszczenie, dane z faktury do CSV (Excel), przepisanie tekstu przez AI (również pismo ręczne), poprawa błędów, własne pytania. |

## Pobranie gotowego programu

Każdy push buduje wersję Windows w GitHub Actions (workflow *Build Windows (portable)*):
**Actions → ostatnie uruchomienie → Artifacts → `Adarie-portable-win64`**.
Po utworzeniu tagu `v*` (np. `v0.1.0`) plik `Adarie-portable-win64.zip` trafia do zakładki *Releases*.

Rozpakuj ZIP w dowolnym miejscu (także na pendrive) i uruchom `Adarie.exe`.

## Budowanie samodzielnie (Windows)

Wymagany Python 3.10+ (python.org). Następnie dwuklik na `build_windows.bat` –
skrypt utworzy środowisko `.venv`, pobierze zależności i dane OCR, a wynik zapisze
w `dist\Adarie\`.

Uruchomienie bez budowania: `run_dev.bat` (albo `python run_adarie.py`).

## Rozwój

```bash
pip install -r requirements-dev.txt
python packaging/get_tessdata.py         # dane OCR: pol, eng, deu → ./tessdata
QT_QPA_PLATFORM=offscreen TESSDATA_PREFIX=$PWD/tessdata python -m pytest
python -m adarie                          # uruchomienie
python -m adarie --selftest               # autotest (używany też w CI na zbudowanym exe)
```

Struktura:

```
adarie/core/      logika bez interfejsu (testowana): pdf_ops, images, scan, text_edit, ocr, fonts, gemini, ai
adarie/ui/        interfejs PySide6 – po jednym pliku na narzędzie
packaging/        PyInstaller (.spec), pobieranie tessdata, ikona, plik CZYTAJ_MNIE
tests/            testy pytest (logika + testy dymne interfejsu)
```

Biblioteki: [PyMuPDF](https://pymupdf.readthedocs.io) (PDF, wbudowany Tesseract OCR),
PySide6 (Qt), OpenCV (skaner), Pillow.

### Ograniczenia edycji tekstu

PDF nie przechowuje akapitów jak edytor tekstu. Zmieniona linia jest usuwana i wpisywana
ponownie w tym samym miejscu, z tym samym rozmiarem i kolorem; czcionka jest dobierana
możliwie najbliżej oryginału (czcionki systemowe Windows, a w razie braku – wbudowane Noto).
Dłuższy tekst nie przesuwa kolejnych linii (można włączyć zmniejszanie czcionki).
Skany nie mają tekstu – najpierw OCR albo „zamaluj obszar” + „dodaj tekst”.

### Licencje

Program jest przeznaczony do użytku własnego. PyMuPDF jest na licencji AGPL-3.0 – przy ewentualnym
przekazywaniu programu innym osobom trzeba by spełnić jej warunki albo kupić licencję komercyjną.

## Moduł AI – konfiguracja

1. Utwórz klucz API na <https://aistudio.google.com/apikey>.
2. W programie: **Asystent AI (Gemini)** → wklej klucz w pole „Klucz API”
   (zapamiętywany w ustawieniach użytkownika Windows; można też ustawić zmienną `GEMINI_API_KEY`).
3. Model: domyślnie `gemini-flash-latest`; przycisk „Pobierz listę modeli” pokazuje modele dostępne
   dla Twojego klucza, „Sprawdź połączenie” wysyła próbne zapytanie.

Dane do Gemini są wysyłane wyłącznie po kliknięciu przycisku w module AI (obraz i tekst wybranych stron).
Pozostałe narzędzia działają w pełni lokalnie.
