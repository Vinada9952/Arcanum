"""Palette de commandes rapide d'Arcanum (Ctrl+K).

Permet de lancer n'importe quelle commande, basculer vers un onglet ouvert,
ouvrir un favori ou une page de l'historique sans quitter le clavier.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout


@dataclass(frozen=True)
class PaletteItem:
    """Entrée exécutable affichée dans la palette de commandes."""

    title: str
    category: str
    subtitle: str
    action: Callable[[], None]
    shortcut: str = ""


class CommandPalette(QDialog):
    """Dialogue modal ultra-rapide inspiré de VS Code et Arc."""

    def __init__(self, items: list[PaletteItem], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Palette de commandes — Arcanum")
        self.setModal(True)
        self.setMinimumSize(580, 420)
        self._all_items = items
        self._filtered: list[PaletteItem] = []

        self._build_ui()
        self._filter_items("")

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText(
            "Tapez une commande, un onglet ouvert, un favori ou une URL..."
        )
        self.search_input.textChanged.connect(self._filter_items)
        self.search_input.returnPressed.connect(self._execute_selected)
        layout.addWidget(self.search_input)

        self.results_list = QListWidget(self)
        self.results_list.itemActivated.connect(lambda _item: self._execute_selected())
        layout.addWidget(self.results_list, 1)

        self.search_input.setFocus()

    def _filter_items(self, query: str) -> None:
        q = query.strip().lower()
        terms = q.split()
        self.results_list.clear()
        self._filtered = []

        for entry in self._all_items:
            haystack = f"{entry.category} {entry.title} {entry.subtitle} {entry.shortcut}".lower()
            if all(term in haystack for term in terms):
                self._filtered.append(entry)
                suffix = f"   [{entry.shortcut}]" if entry.shortcut else ""
                sub = f" — {entry.subtitle}" if entry.subtitle else ""
                text = f"[{entry.category}]  {entry.title}{sub}{suffix}"
                item = QListWidgetItem(text)
                self.results_list.addItem(item)
                if len(self._filtered) >= 80:
                    break

        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def _execute_selected(self) -> None:
        row = self.results_list.currentRow()
        if 0 <= row < len(self._filtered):
            action = self._filtered[row].action
            self.accept()
            action()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        key = event.key()
        if key == Qt.Key.Key_Down:
            row = self.results_list.currentRow()
            if row + 1 < self.results_list.count():
                self.results_list.setCurrentRow(row + 1)
            return
        if key == Qt.Key.Key_Up:
            row = self.results_list.currentRow()
            if row > 0:
                self.results_list.setCurrentRow(row - 1)
            return
        if key == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)
