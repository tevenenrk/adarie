"""Narzędzie „Strony”: rozdzielanie, łączenie, kolejność, obracanie, usuwanie."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QGroupBox, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QScrollArea, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core import pdf_ops
from .common import (ANY_FILTER, FileDropMixin, ask_dir, ask_open_files, ask_save_file, button,
                     done_with_files, error, header, hbox, hint, page_pixmap, process_events,
                     run_task, thumbnail, vbox)

ROLE_REF = Qt.UserRole + 1
ROLE_PIX = Qt.UserRole + 2


class PageList(FileDropMixin, QListWidget):
    def __init__(self, on_files):
        super().__init__()
        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Snap)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSpacing(8)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setup_drop(on_files)

    def dropEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            FileDropMixin.dropEvent(self, e)
        else:
            QListWidget.dropEvent(self, e)


class PagesTool(QWidget):
    title = "Strony: rozdziel i złącz"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = pdf_ops.SourceCache()
        self.thumb_size = 150

        self.list = PageList(self.add_files)
        self.list.itemDoubleClicked.connect(self.preview)
        self.list.itemSelectionChanged.connect(self._update_status)
        self.list.model().rowsMoved.connect(self._update_status)

        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(90, 320)
        self.zoom.setValue(self.thumb_size)
        self.zoom.setFixedWidth(140)
        self.zoom.valueChanged.connect(self._resize_icons)
        self.status = QLabel()

        top = hbox(
            button("➕ Dodaj pliki…", self.choose_files, "PDF lub obrazy (JPG, PNG…)", primary=True),
            button("⟲ Obróć w lewo", lambda: self.rotate(-90)),
            button("⟳ Obróć w prawo", lambda: self.rotate(90)),
            button("🗑 Usuń zaznaczone", self.delete_selected),
            button("⇅ Odwróć kolejność", self.reverse),
            button("Wyczyść", self.clear),
            None, QLabel("Miniatury:"), self.zoom)

        # ---- panel akcji
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText("np. 1-3, 4, 5-")
        self.every_n = QSpinBox()
        self.every_n.setRange(1, 9999)
        self.every_n.setValue(2)
        self.every_n.setSuffix(" str.")

        merge_box = QGroupBox("Złącz / zapisz")
        merge_box.setLayout(vbox(
            hint("Zapisuje strony w kolejności z listy (przeciągnij miniatury, aby zmienić kolejność)."),
            button("💾 Zapisz wszystkie strony jako jeden PDF", self.save_all, primary=True),
            button("Zapisz tylko zaznaczone strony…", self.save_selected),
        ))
        split_box = QGroupBox("Rozdziel")
        split_box.setLayout(vbox(
            button("✂ Każda strona jako osobny PDF…", self.split_each),
            hint("Według zakresów – każda grupa po przecinku to osobny plik:"),
            hbox(self.ranges, button("Rozdziel", self.split_ranges)),
            hint("Na części po określonej liczbie stron:"),
            hbox(self.every_n, button("Rozdziel", self.split_n)),
        ))
        side = QWidget()
        side.setFixedWidth(330)
        side.setLayout(vbox(merge_box, split_box, hint(
            "Wskazówki:\n• Przeciągnij pliki PDF i zdjęcia prosto na listę.\n"
            "• Ctrl/Shift + klik zaznacza wiele stron.\n• Dwuklik – podgląd strony.\n"
            "• Klawisz Delete usuwa zaznaczone strony."), self.status, None))

        lay = QVBoxLayout(self)
        lay.addWidget(header(self.title, "Dodaj jeden lub kilka plików PDF / obrazów, ułóż strony, "
                                         "a potem złącz je w jeden plik albo rozdziel na części."))
        lay.addLayout(top)
        lay.addLayout(hbox(self.list, side))
        self._resize_icons(self.thumb_size)
        self._update_status()

    # ------------------------------------------------------------------ lista
    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_Delete:
            self.delete_selected()
        else:
            super().keyPressEvent(e)

    def choose_files(self):
        files = ask_open_files(self, "Wybierz pliki PDF lub obrazy", ANY_FILTER)
        if files:
            self.add_files(files)

    def add_files(self, files: list[str]):
        bad = []
        for f in files:
            if os.path.isdir(f) or Path(f).suffix.lower() not in pdf_ops.SUPPORTED_EXTENSIONS:
                bad.append(os.path.basename(f))
                continue
            try:
                doc = self.cache.get(f)
                if doc.needs_pass:
                    bad.append(f"{os.path.basename(f)} (zabezpieczony hasłem)")
                    continue
                for ref in pdf_ops.page_refs_for(f, self.cache):
                    self._add_item(ref)
                    if self.list.count() % 10 == 0:
                        process_events()
            except Exception as e:  # noqa: BLE001
                bad.append(f"{os.path.basename(f)} ({e})")
        if bad:
            error(self, "Nie udało się dodać:\n" + "\n".join(bad))
        self._update_status()

    def _add_item(self, ref: pdf_ops.PageRef):
        page = self.cache.get(ref.source)[ref.index]
        pix = thumbnail(page, 320)
        item = QListWidgetItem(self._label(ref))
        item.setData(ROLE_REF, ref)
        item.setData(ROLE_PIX, pix)
        item.setToolTip(ref.label())
        item.setFlags(item.flags() | Qt.ItemIsDragEnabled)
        item.setFlags(item.flags() & ~Qt.ItemIsDropEnabled)
        self._refresh_icon(item)
        self.list.addItem(item)

    def _label(self, ref: pdf_ops.PageRef) -> str:
        name = Path(ref.source).stem
        if len(name) > 18:
            name = name[:16] + "…"
        return f"{name}\nstr. {ref.index + 1}"

    def _refresh_icon(self, item: QListWidgetItem):
        ref: pdf_ops.PageRef = item.data(ROLE_REF)
        pix: QPixmap = item.data(ROLE_PIX)
        if ref.rotation % 360:
            pix = pix.transformed(QTransform().rotate(ref.rotation), Qt.SmoothTransformation)
        item.setIcon(pix)

    def _resize_icons(self, size: int):
        self.thumb_size = size
        self.list.setIconSize(QSize(size, size))
        self.list.setGridSize(QSize(size + 30, size + 52))

    def refs(self, selected_only=False) -> list[pdf_ops.PageRef]:
        items = [self.list.item(i) for i in range(self.list.count())]
        if selected_only:
            items = [it for it in items if it.isSelected()]
        return [it.data(ROLE_REF) for it in items]

    def rotate(self, deg: int):
        items = self.list.selectedItems() or [self.list.item(i) for i in range(self.list.count())]
        for it in items:
            ref: pdf_ops.PageRef = it.data(ROLE_REF)
            ref.rotation = (ref.rotation + deg) % 360
            it.setData(ROLE_REF, ref)
            self._refresh_icon(it)

    def delete_selected(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))
        self._update_status()

    def reverse(self):
        items = [self.list.takeItem(0) for _ in range(self.list.count())]
        for it in reversed(items):
            self.list.addItem(it)

    def clear(self):
        self.list.clear()
        self.cache.close()
        self._update_status()

    def _update_status(self, *_):
        n = self.list.count()
        sel = len(self.list.selectedItems())
        sources = {r.source for r in self.refs()}
        self.status.setText(f"Stron: {n}   |   zaznaczonych: {sel}   |   plików: {len(sources)}")

    def preview(self, item: QListWidgetItem):
        ref: pdf_ops.PageRef = item.data(ROLE_REF)
        page = self.cache.get(ref.source)[ref.index]
        pix = page_pixmap(page, 1.6)
        if ref.rotation:
            pix = pix.transformed(QTransform().rotate(ref.rotation), Qt.SmoothTransformation)
        dlg = QDialog(self)
        dlg.setWindowTitle(ref.label())
        lbl = QLabel()
        lbl.setPixmap(pix)
        area = QScrollArea()
        area.setWidget(lbl)
        lay = QVBoxLayout(dlg)
        lay.addWidget(area)
        dlg.resize(min(pix.width() + 40, 1000), min(pix.height() + 40, 900))
        dlg.exec()

    # ------------------------------------------------------------------ akcje
    def _need_pages(self, refs) -> bool:
        if not refs:
            error(self, "Brak stron. Dodaj najpierw pliki PDF lub obrazy.")
            return False
        return True

    def _default_name(self, suffix: str) -> str:
        refs = self.refs()
        stem = Path(refs[0].source).stem if refs else "dokument"
        return f"{stem}{suffix}.pdf"

    def save_all(self):
        refs = self.refs()
        if self._need_pages(refs):
            self._save(refs, self._default_name("_polaczony"))

    def save_selected(self):
        refs = self.refs(selected_only=True)
        if not refs:
            error(self, "Zaznacz strony do zapisania (Ctrl + klik).")
            return
        self._save(refs, self._default_name("_wybrane"))

    def _save(self, refs, name):
        out = ask_save_file(self, "Zapisz PDF", name, "Pliki PDF (*.pdf)")
        if not out:
            return
        refs = [pdf_ops.PageRef(r.source, r.index, r.rotation) for r in refs]
        run_task(self, "Zapisywanie PDF…", pdf_ops.build_pdf, refs, out,
                 on_done=lambda p: done_with_files(self, f"Zapisano {len(refs)} stron:\n{p}", p))

    def _split(self, groups: list[list[int]]):
        refs = self.refs()
        out_dir = ask_dir(self, "Wybierz folder na wynikowe pliki")
        if not out_dir:
            return
        stem = Path(refs[0].source).stem
        digits = max(2, len(str(len(refs))))
        jobs = []
        for g in groups:
            a, b = g[0] + 1, g[-1] + 1
            suffix = f"{a:0{digits}d}" if len(g) == 1 else f"{a:0{digits}d}-{b:0{digits}d}"
            path = os.path.join(out_dir, f"{stem}_str{suffix}.pdf")
            jobs.append(([pdf_ops.PageRef(refs[i].source, refs[i].index, refs[i].rotation) for i in g], path))

        def work(progress):
            with pdf_ops.SourceCache() as cache:
                for n, (rr, path) in enumerate(jobs):
                    pdf_ops.build_pdf(rr, path, cache=cache)
                    progress(n + 1, len(jobs))
            return out_dir

        run_task(self, "Rozdzielanie…", work,
                 on_done=lambda d: done_with_files(self, f"Utworzono {len(jobs)} plików w folderze:\n{d}", d))

    def split_each(self):
        refs = self.refs()
        if self._need_pages(refs):
            self._split([[i] for i in range(len(refs))])

    def split_ranges(self):
        refs = self.refs()
        if not self._need_pages(refs):
            return
        try:
            groups = pdf_ops.parse_ranges(self.ranges.text(), len(refs))
        except ValueError as e:
            error(self, str(e))
            return
        self._split(groups)

    def split_n(self):
        refs = self.refs()
        if not self._need_pages(refs):
            return
        n = self.every_n.value()
        idx = list(range(len(refs)))
        self._split([idx[i:i + n] for i in range(0, len(idx), n)])
