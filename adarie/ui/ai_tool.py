"""Miejsce na przyszły moduł AI (etap 2)."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .common import header


class AiTool(QWidget):
    title = "Asystent AI (wkrótce)"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Ten moduł powstanie w kolejnym etapie."))
        txt = QLabel(
            "<p>Planowane funkcje (po podłączeniu modelu AI przez klucz API):</p>"
            "<ul>"
            "<li>„Popraw tę stronę”: opisujesz zmianę słowami, a AI przygotowuje nową treść strony,</li>"
            "<li>streszczenie i tłumaczenie dokumentu,</li>"
            "<li>wyciąganie danych z faktur i formularzy do tabeli (CSV/Excel),</li>"
            "<li>poprawianie błędów OCR w rozpoznanym tekście,</li>"
            "<li>wypełnianie formularzy PDF na podstawie opisu.</li>"
            "</ul>"
            "<p>Dokumenty byłyby wysyłane do wybranego dostawcy AI tylko po Twoim kliknięciu.</p>")
        txt.setWordWrap(True)
        lay.addWidget(txt)
        lay.addStretch(1)
