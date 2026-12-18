# -*- mode: python ; coding: utf-8 -*-
# Budowanie wersji przenośnej:  pyinstaller packaging/adarie.spec --noconfirm
# Wynik: dist/Adarie/  (folder z Adarie.exe – nie wymaga instalacji)

import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [(os.path.join(ROOT, "adarie", "assets"), os.path.join("adarie", "assets"))]
datas += collect_data_files("pymupdf_fonts")
tess = os.path.join(ROOT, "tessdata")
if os.path.isdir(tess):
    datas.append((tess, "tessdata"))
binaries = collect_dynamic_libs("pymupdf")

# Moduły Qt, których program nie używa – mniejszy rozmiar
EXCLUDES = [
    "tkinter", "matplotlib", "scipy", "pandas", "IPython", "pytest",
    "pymupdf4llm", "pymupdf.layout", "pymupdf_layout", "onnxruntime",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQml", "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtBluetooth", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSvgWidgets",
    "PySide6.QtNetworkAuth", "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech", "PySide6.QtUiTools", "PySide6.QtXml", "PySide6.QtHttpServer",
]

a = Analysis(
    [os.path.join(ROOT, "run_adarie.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=["pymupdf_fonts"],
    excludes=EXCLUDES,
    noarchive=False,
)

# Usuwamy zbędne, duże pliki (nieużywane moduły Qt, nagłówki MuPDF, ffmpeg z OpenCV itp.)
DROP = (
    "pymupdf/layout", "pymupdf/mupdf-devel", "pymupdf4llm", "opencv_videoio_ffmpeg", "opengl32sw",
    "Qt6Qml", "Qt6Quick", "Qt6VirtualKeyboard", "Qt6Pdf", "Qt6WebEngine", "Qt6Multimedia",
    "plugins/virtualkeyboard", "plugins/qmltooling", "plugins/multimedia", "Qt/qml/",
    "plugins/platforminputcontexts",
)
KEEP_TRANSLATIONS = ("qtbase_pl", "qt_pl", "qtbase_en", "qt_en")


def _keep(entry):
    dest = entry[0].replace("\\", "/")
    if any(d in dest for d in DROP):
        return False
    if "/translations/" in dest and dest.endswith(".qm"):
        return any(k in dest for k in KEEP_TRANSLATIONS)
    return True


a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Adarie",
    icon=os.path.join(ROOT, "adarie", "assets", "adarie.ico"),
    console=False,
    upx=False,
    version=os.path.join(SPECPATH, "version_info.txt") if os.name == "nt" else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Adarie", upx=False)
