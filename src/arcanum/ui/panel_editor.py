"""Dialogue de création / édition d'un panneau web coulissant."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from arcanum.core.web_panels import PanelSpec, normalize_panel_url
from arcanum.core.workspaces import WORKSPACE_COLOR_PALETTE, sanitize_workspace_id


class PanelEditorDialog(QDialog):
    """Choix du nom, de l'URL, du logo (texte/emoji ou image) et de la couleur."""

    def __init__(self, *, existing: PanelSpec | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Modifier la page rapide" if existing else "Nouvelle page rapide — Arcanum")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        info = QLabel(
            "Cette page s'ouvrira dans un panneau coulissant par-dessus le navigateur, "
            "depuis un bouton de la barre de gauche.",
            self,
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        self.name_edit = QLineEdit(existing.name if existing else "", self)
        self.name_edit.setPlaceholderText("Ex: Messagerie, Musique, Notes...")
        form.addRow("Nom :", self.name_edit)

        self.url_edit = QLineEdit(existing.url if existing else "", self)
        self.url_edit.setPlaceholderText("https://exemple.com")
        form.addRow("Adresse web :", self.url_edit)

        self.icon_edit = QLineEdit(existing.icon if existing else "", self)
        self.icon_edit.setMaxLength(2)
        self.icon_edit.setPlaceholderText("1-2 caractères ou emoji")
        form.addRow("Logo (texte) :", self.icon_edit)

        path_row = QHBoxLayout()
        self.icon_path_edit = QLineEdit(existing.icon_path if existing else "", self)
        self.icon_path_edit.setPlaceholderText("Image du logo (optionnel, remplace le texte)")
        path_row.addWidget(self.icon_path_edit, 1)
        browse = QPushButton("Parcourir...", self)
        browse.clicked.connect(self._browse_icon)
        path_row.addWidget(browse)
        form.addRow("Logo (image) :", path_row)

        self.color_combo = QComboBox(self)
        for label, hex_code in WORKSPACE_COLOR_PALETTE:
            self.color_combo.addItem(f"{label} ({hex_code})", hex_code)
        if existing:
            idx = self.color_combo.findData(existing.color)
            if idx >= 0:
                self.color_combo.setCurrentIndex(idx)
        form.addRow("Couleur :", self.color_combo)
        layout.addLayout(form)

        self.error_label = QLabel("", self)
        self.error_label.setStyleSheet("color: #EF4444;")
        layout.addWidget(self.error_label)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = QPushButton("Annuler", self)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        ok = QPushButton("Enregistrer" if existing else "Ajouter", self)
        ok.setProperty("accent", True)
        ok.clicked.connect(self.accept)
        footer.addWidget(ok)
        layout.addLayout(footer)

    def _browse_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choisir un logo",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.svg *.ico *.bmp)",
        )
        if path:
            self.icon_path_edit.setText(path)

    def accept(self) -> None:  # noqa: D102
        if not normalize_panel_url(self.url_edit.text()):
            self.error_label.setText("Saisissez une adresse web valide (http:// ou https://).")
            return
        super().accept()

    def build_spec(self, existing_ids: set[str], existing_id: str | None = None) -> PanelSpec:
        name = self.name_edit.text().strip() or "Page"
        if existing_id:
            panel_id = existing_id
        else:
            base = sanitize_workspace_id(name)
            panel_id, counter = base, 2
            while panel_id in existing_ids:
                panel_id = f"{base}_{counter}"
                counter += 1
        return PanelSpec(
            id=panel_id,
            name=name,
            url=normalize_panel_url(self.url_edit.text()),
            icon=self.icon_edit.text().strip()[:2],
            icon_path=self.icon_path_edit.text().strip(),
            color=str(self.color_combo.currentData() or "#6366F1"),
        )
