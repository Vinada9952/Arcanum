"""Panneau latéral rétractable d'Arcanum (Favoris, Historique, Téléchargements, Notes)."""

from __future__ import annotations

import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.storage import StorageManager


class SidebarPanel(QWidget):
    """Panneau latéral multi-outils (Ctrl+B) connecté à ``StorageManager``."""

    open_url_requested = Signal(str)

    def __init__(
        self,
        storage: StorageManager,
        *,
        get_current_url,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarPanel")
        self.storage = storage
        self._get_current_url = get_current_url
        self._current_note_id: int | None = None

        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_bookmarks_tab(), "Favoris")
        self.tabs.addTab(self._build_history_tab(), "Historique")
        self.tabs.addTab(self._build_downloads_tab(), "Fichiers")
        self.tabs.addTab(self._build_notes_tab(), "Notes")
        root.addWidget(self.tabs, 1)

    # ------------------------------------------------------------------ #
    # Favoris                                                             #
    # ------------------------------------------------------------------ #
    def _build_bookmarks_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        self.bm_search = QLineEdit(page)
        self.bm_search.setPlaceholderText("Filtrer les favoris...")
        self.bm_search.textChanged.connect(self.refresh_bookmarks)
        layout.addWidget(self.bm_search)

        self.bm_list = QListWidget(page)
        self.bm_list.itemActivated.connect(self._open_list_item_url)
        layout.addWidget(self.bm_list, 1)

        del_btn = QPushButton("Supprimer le favori sélectionné", page)
        del_btn.clicked.connect(self._delete_selected_bookmark)
        layout.addWidget(del_btn)
        return page

    def refresh_bookmarks(self) -> None:
        """Recharge la liste des favoris."""
        self.bm_list.clear()
        for bm in self.storage.get_bookmarks(query=self.bm_search.text()):
            item = QListWidgetItem(f"{bm.title}\n{bm.url}")
            item.setData(Qt.ItemDataRole.UserRole, bm.url)
            self.bm_list.addItem(item)

    def _delete_selected_bookmark(self) -> None:
        item = self.bm_list.currentItem()
        if item is not None:
            url = item.data(Qt.ItemDataRole.UserRole)
            if url:
                self.storage.remove_bookmark(str(url))
                self.refresh_bookmarks()

    # ------------------------------------------------------------------ #
    # Historique                                                          #
    # ------------------------------------------------------------------ #
    def _build_history_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        self.hist_search = QLineEdit(page)
        self.hist_search.setPlaceholderText("Rechercher dans l'historique...")
        self.hist_search.textChanged.connect(self.refresh_history)
        layout.addWidget(self.hist_search)

        self.hist_list = QListWidget(page)
        self.hist_list.itemActivated.connect(self._open_list_item_url)
        layout.addWidget(self.hist_list, 1)

        clear_btn = QPushButton("Effacer tout l'historique", page)
        clear_btn.clicked.connect(self._clear_history)
        layout.addWidget(clear_btn)
        return page

    def refresh_history(self) -> None:
        """Recharge la liste d'historique récent."""
        self.hist_list.clear()
        for entry in self.storage.get_history(limit=120, query=self.hist_search.text()):
            dt = datetime.datetime.fromtimestamp(entry.visited_at).strftime("%d/%m %H:%M")
            item = QListWidgetItem(f"{entry.title}\n{dt} · {entry.url}")
            item.setData(Qt.ItemDataRole.UserRole, entry.url)
            self.hist_list.addItem(item)

    def _clear_history(self) -> None:
        self.storage.clear_history()
        self.refresh_history()

    # ------------------------------------------------------------------ #
    # Téléchargements                                                     #
    # ------------------------------------------------------------------ #
    def _build_downloads_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        self.dl_list = QListWidget(page)
        self.dl_list.itemActivated.connect(self._open_download_file)
        layout.addWidget(self.dl_list, 1)

        row = QHBoxLayout()
        open_dir_btn = QPushButton("Ouvrir le dossier", page)
        open_dir_btn.clicked.connect(self._open_selected_download_folder)
        row.addWidget(open_dir_btn)

        clear_dl_btn = QPushButton("Vider", page)
        clear_dl_btn.clicked.connect(self._clear_downloads)
        row.addWidget(clear_dl_btn)
        layout.addLayout(row)
        return page

    def refresh_downloads(self) -> None:
        """Recharge l'historique et la progression des téléchargements."""
        self.dl_list.clear()
        for dl in self.storage.get_downloads(limit=60):
            if dl.total_bytes > 0:
                pct = int((dl.received_bytes / dl.total_bytes) * 100)
                meta = f"{dl.state} ({pct}%)"
            else:
                meta = dl.state
            item = QListWidgetItem(f"{dl.filename}\n{meta}")
            item.setData(Qt.ItemDataRole.UserRole, dl.save_path)
            self.dl_list.addItem(item)

    def _open_download_file(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path and Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_selected_download_folder(self) -> None:
        item = self.dl_list.currentItem()
        if item is not None:
            path = Path(str(item.data(Qt.ItemDataRole.UserRole)))
            if path.parent.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _clear_downloads(self) -> None:
        self.storage.clear_downloads()
        self.refresh_downloads()

    # ------------------------------------------------------------------ #
    # Bloc-notes de navigation                                            #
    # ------------------------------------------------------------------ #
    def _build_notes_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)

        self.notes_list = QListWidget(page)
        self.notes_list.setMaximumHeight(160)
        self.notes_list.currentItemChanged.connect(self._load_selected_note)
        layout.addWidget(self.notes_list)

        self.note_title = QLineEdit(page)
        self.note_title.setPlaceholderText("Titre de la note...")
        layout.addWidget(self.note_title)

        self.note_editor = QTextEdit(page)
        self.note_editor.setPlaceholderText("Prenez des notes pendant votre navigation...")
        layout.addWidget(self.note_editor, 1)

        self.note_url_label = QLabel("", page)
        self.note_url_label.setWordWrap(True)
        layout.addWidget(self.note_url_label)

        btn_row = QHBoxLayout()
        new_btn = QPushButton("Nouvelle", page)
        new_btn.clicked.connect(self._new_note)
        btn_row.addWidget(new_btn)

        save_btn = QPushButton("Enregistrer", page)
        save_btn.setProperty("accent", True)
        save_btn.clicked.connect(self._save_note)
        btn_row.addWidget(save_btn)

        del_btn = QPushButton("Suppr.", page)
        del_btn.clicked.connect(self._delete_note)
        btn_row.addWidget(del_btn)
        layout.addLayout(btn_row)
        return page

    def refresh_notes(self) -> None:
        """Recharge la liste des notes enregistrées."""
        self.notes_list.clear()
        for note in self.storage.get_notes():
            item = QListWidgetItem(note.title)
            item.setData(Qt.ItemDataRole.UserRole, note)
            self.notes_list.addItem(item)

    def _new_note(self) -> None:
        self._current_note_id = None
        self.note_title.clear()
        self.note_editor.clear()
        self.note_url_label.setText(f"Liée à : {self._get_current_url()}")
        self.note_title.setFocus()

    def _load_selected_note(self, current: QListWidgetItem | None) -> None:
        if current is None:
            return
        note = current.data(Qt.ItemDataRole.UserRole)
        if note is None:
            return
        self._current_note_id = note.id
        self.note_title.setText(note.title)
        self.note_editor.setPlainText(note.content)
        self.note_url_label.setText(f"Source : {note.page_url}" if note.page_url else "")

    def _save_note(self) -> None:
        title = self.note_title.text().strip() or "Note rapide"
        content = self.note_editor.toPlainText()
        url = self._get_current_url()
        self._current_note_id = self.storage.save_note(
            title, content, page_url=url, note_id=self._current_note_id
        )
        self.refresh_notes()

    def _delete_note(self) -> None:
        if self._current_note_id is not None:
            self.storage.delete_note(self._current_note_id)
            self._current_note_id = None
            self.note_title.clear()
            self.note_editor.clear()
            self.note_url_label.clear()
            self.refresh_notes()

    # ------------------------------------------------------------------ #
    # Utilitaires                                                         #
    # ------------------------------------------------------------------ #
    def show_tab(self, index: int) -> None:
        """Sélectionne un onglet spécifique (0=Favoris, 1=Historique, 2=Fichiers, 3=Notes)."""
        self.tabs.setCurrentIndex(index)
        self.refresh_all()

    def refresh_all(self) -> None:
        """Rafraîchit l'ensemble des sections du panneau latéral."""
        self.refresh_bookmarks()
        self.refresh_history()
        self.refresh_downloads()
        self.refresh_notes()

    def _open_list_item_url(self, item: QListWidgetItem) -> None:
        url = item.data(Qt.ItemDataRole.UserRole)
        if url:
            self.open_url_requested.emit(str(url))
