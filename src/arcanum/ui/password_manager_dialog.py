"""Dialogue de déverrouillage et de gestion du coffre de mots de passe."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.password_vault import (
    PasswordVault,
    PasswordVaultError,
)


class PasswordManagerDialog(QDialog):
    """Gestionnaire local : création, déverrouillage, ajout, modification et suppression."""

    def __init__(self, vault: PasswordVault, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.vault = vault
        self.setWindowTitle("Gestionnaire de mots de passe")
        self.setMinimumSize(680, 460)
        self._root = QVBoxLayout(self)
        self._show_current_page()

    def _clear_page(self) -> None:
        while self._root.count():
            item = self._root.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _show_current_page(self) -> None:
        self._clear_page()
        if self.vault.unlocked:
            self._build_manager()
        else:
            self._build_unlock_page()

    def _build_unlock_page(self) -> None:
        create = not self.vault.initialized
        title = QLabel(
            "Créez un mot de passe principal pour chiffrer le coffre."
            if create
            else "Entrez le mot de passe principal pour déverrouiller le coffre.",
            self,
        )
        title.setWordWrap(True)
        self._root.addWidget(title)

        form = QFormLayout()
        self._master_password = QLineEdit(self)
        self._master_password.setEchoMode(QLineEdit.EchoMode.Password)
        self._master_password.setPlaceholderText("8 caractères minimum" if create else "")
        self._master_password.returnPressed.connect(self._unlock_or_create)
        form.addRow("Mot de passe principal :", self._master_password)

        self._confirm_password: QLineEdit | None = None
        if create:
            self._confirm_password = QLineEdit(self)
            self._confirm_password.setEchoMode(QLineEdit.EchoMode.Password)
            self._confirm_password.returnPressed.connect(self._unlock_or_create)
            form.addRow("Confirmer :", self._confirm_password)
        self._root.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Annuler", self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        submit = QPushButton("Créer le coffre" if create else "Déverrouiller", self)
        submit.setProperty("accent", True)
        submit.clicked.connect(self._unlock_or_create)
        buttons.addWidget(submit)
        self._root.addLayout(buttons)
        self._root.addStretch(1)
        self._master_password.setFocus()

    def _unlock_or_create(self) -> None:
        password = self._master_password.text()
        try:
            if self.vault.initialized:
                self.vault.unlock(password)
            else:
                if self._confirm_password is None or password != self._confirm_password.text():
                    raise PasswordVaultError("Les mots de passe principaux ne correspondent pas.")
                self.vault.create(password)
        except (PasswordVaultError, OSError) as exc:
            QMessageBox.warning(self, "Coffre de mots de passe", str(exc))
            return
        if self.vault.supports_auto_unlock:
            try:
                self.vault.enable_windows_auto_unlock()
            except PasswordVaultError as exc:
                QMessageBox.warning(
                    self,
                    "Déverrouillage automatique",
                    f"Le coffre est déverrouillé, mais la mémorisation Windows a échoué : {exc}",
                )
        self._show_current_page()

    def _build_manager(self) -> None:
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(["Site HTTPS", "Nom d'utilisateur"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._load_selected_entry)
        self._root.addWidget(self.table, 1)

        form = QFormLayout()
        self.origin_edit = QLineEdit(self)
        self.origin_edit.setPlaceholderText("https://exemple.com")
        self.username_edit = QLineEdit(self)
        password_row = QWidget(self)
        password_layout = QHBoxLayout(password_row)
        password_layout.setContentsMargins(0, 0, 0, 0)
        self.password_edit = QLineEdit(password_row)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        password_layout.addWidget(self.password_edit, 1)
        self.reveal_password_button = QPushButton("Afficher", password_row)
        self.reveal_password_button.setCheckable(True)
        self.reveal_password_button.toggled.connect(self._toggle_password_visibility)
        password_layout.addWidget(self.reveal_password_button)
        form.addRow("Site :", self.origin_edit)
        form.addRow("Nom d'utilisateur :", self.username_edit)
        form.addRow("Mot de passe :", password_row)
        self._root.addLayout(form)

        buttons = QHBoxLayout()
        save = QPushButton("Enregistrer", self)
        save.setProperty("accent", True)
        save.clicked.connect(self._save_entry)
        buttons.addWidget(save)
        delete = QPushButton("Supprimer", self)
        delete.clicked.connect(self._delete_entry)
        buttons.addWidget(delete)
        lock = QPushButton("Verrouiller", self)
        lock.clicked.connect(self._lock_vault)
        buttons.addWidget(lock)
        buttons.addStretch(1)
        close = QPushButton("Fermer", self)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        self._root.addLayout(buttons)
        self._refresh_entries()

    def _toggle_password_visibility(self, visible: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        )
        self.reveal_password_button.setText("Masquer" if visible else "Afficher")

    def _refresh_entries(self) -> None:
        self.table.setRowCount(0)
        for entry in self.vault.entries():
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(entry.origin))
            self.table.setItem(row, 1, QTableWidgetItem(entry.username))

    def _load_selected_entry(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        entry = self.vault.entries_for_origin(self.table.item(row, 0).text())
        username = self.table.item(row, 1).text()
        selected = next((item for item in entry if item.username == username), None)
        if selected is not None:
            self.reveal_password_button.setChecked(False)
            self.origin_edit.setText(selected.origin)
            self.username_edit.setText(selected.username)
            self.password_edit.setText(selected.password)

    def _save_entry(self) -> None:
        try:
            self.vault.save(
                self.origin_edit.text(),
                self.username_edit.text(),
                self.password_edit.text(),
            )
        except (PasswordVaultError, OSError) as exc:
            QMessageBox.warning(self, "Gestionnaire de mots de passe", str(exc))
            return
        self._refresh_entries()
        self.password_edit.clear()

    def _delete_entry(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        origin = self.table.item(row, 0).text()
        username = self.table.item(row, 1).text()
        answer = QMessageBox.question(
            self,
            "Supprimer l'identifiant",
            f"Supprimer l'identifiant de {username} sur {origin} ?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.vault.delete(origin, username)
        except (PasswordVaultError, OSError) as exc:
            QMessageBox.warning(self, "Gestionnaire de mots de passe", str(exc))
            return
        self._refresh_entries()
        self.origin_edit.clear()
        self.username_edit.clear()
        self.password_edit.clear()

    def _lock_vault(self) -> None:
        self.vault.lock()
        self._show_current_page()


def unlock_vault_at_startup(vault: PasswordVault, parent: QWidget | None = None) -> bool:
    """Utilise DPAPI si configuré, sinon demande le mot de passe principal."""
    if not vault.initialized:
        return False
    if vault.auto_unlock_enabled:
        try:
            if vault.unlock_with_windows_account():
                return True
        except PasswordVaultError as exc:
            QMessageBox.warning(
                parent,
                "Déverrouillage automatique",
                f"Le déverrouillage automatique a échoué. Entrez votre mot de passe principal.\n\n{exc}",
            )
    dialog = PasswordManagerDialog(vault, parent)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return vault.unlocked
    return False
