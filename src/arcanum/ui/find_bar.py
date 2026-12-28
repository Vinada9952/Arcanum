"""Barre de recherche inline dans la page (Ctrl+F)."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget


class FindBar(QWidget):
    """Barre discrète de recherche textuelle dans la page web courante."""

    search_requested = Signal(str, bool, bool)  # (query, backward, case_sensitive)
    closed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("FindBar")
        self.setVisible(False)
        self._anim: QPropertyAnimation | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        self.input = QLineEdit(self)
        self.input.setPlaceholderText("Rechercher dans la page...")
        self.input.setMaximumWidth(320)
        self.input.textChanged.connect(lambda: self._emit_search(backward=False))
        self.input.returnPressed.connect(lambda: self._emit_search(backward=False))
        layout.addWidget(self.input)

        self.status_label = QLabel("", self)
        layout.addWidget(self.status_label)

        self.prev_btn = QPushButton("Précédent", self)
        self.prev_btn.clicked.connect(lambda: self._emit_search(backward=True))
        layout.addWidget(self.prev_btn)

        self.next_btn = QPushButton("Suivant", self)
        self.next_btn.clicked.connect(lambda: self._emit_search(backward=False))
        layout.addWidget(self.next_btn)

        self.case_checkbox = QCheckBox("Respecter la casse", self)
        self.case_checkbox.toggled.connect(lambda: self._emit_search(backward=False))
        layout.addWidget(self.case_checkbox)

        layout.addStretch(1)

        self.close_btn = QPushButton("Fermer", self)
        self.close_btn.clicked.connect(self.close_bar)
        layout.addWidget(self.close_btn)

    def _emit_search(self, *, backward: bool) -> None:
        self.search_requested.emit(self.input.text(), backward, self.case_checkbox.isChecked())

    def open_bar(self) -> None:
        """Affiche la barre avec une transition fluide et place le focus sur la recherche."""
        if self._anim is not None:
            self._anim.stop()
        target_h = max(44, self.sizeHint().height())
        self.setMaximumHeight(0)
        self.setVisible(True)
        self._anim = QPropertyAnimation(self, b"maximumHeight", self)
        self._anim.setDuration(150)
        self._anim.setStartValue(0)
        self._anim.setEndValue(target_h)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()
        self.input.setFocus()
        self.input.selectAll()

    def close_bar(self) -> None:
        """Masque la barre et demande l'effacement de la surbrillance."""
        if self._anim is not None:
            self._anim.stop()
        self.setMaximumHeight(16777215)
        self.setVisible(False)
        self.status_label.setText("")
        self.closed.emit()

    def set_match_status(self, active: int, total: int) -> None:
        """Affiche le nombre d'occurrences trouvées."""
        if not self.input.text():
            self.status_label.setText("")
        elif total == 0:
            self.status_label.setText("Aucun résultat")
        else:
            self.status_label.setText(f"{active} / {total}")

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt API)
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(event)
