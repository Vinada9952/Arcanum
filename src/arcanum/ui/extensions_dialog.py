"""Gestionnaire graphique d'Extensions d'Arcanum (WebExtensions, Userscripts & Plugins)."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.config import ConfigManager
from arcanum.extensions.manager import ExtensionManager, ExtensionRecord
from arcanum.plugins.manager import PluginManager


class _NewUserscriptDialog(QDialog):
    """Mini éditeur intégré pour créer un Userscript personnalisé en quelques secondes."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Créer un Userscript — Arcanum")
        self.setMinimumSize(560, 420)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("Ex: Améliorer GitHub")
        form.addRow("Nom :", self.name_edit)

        self.match_edit = QLineEdit("<all_urls>", self)
        self.match_edit.setPlaceholderText("Ex: *://*.youtube.com/* ou <all_urls>")
        form.addRow("Sites cibles (@match) :", self.match_edit)

        self.desc_edit = QLineEdit(self)
        self.desc_edit.setPlaceholderText("Description courte de votre script")
        form.addRow("Description :", self.desc_edit)

        layout.addLayout(form)

        self.code_edit = QPlainTextEdit(self)
        self.code_edit.setPlainText(
            "// Code JavaScript exécuté sur les sites correspondants\n"
            "console.log('Userscript Arcanum actif sur', location.href);\n"
        )
        layout.addWidget(self.code_edit, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("Annuler", self)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)

        create_btn = QPushButton("Créer et activer", self)
        create_btn.setProperty("accent", True)
        create_btn.clicked.connect(self.accept)
        buttons.addWidget(create_btn)
        layout.addLayout(buttons)


class ExtensionsDialog(QDialog):
    """Fenêtre de gestion des extensions WebExtensions (.zip / dossier), Userscripts et Plugins."""

    extensions_changed = Signal()

    def __init__(
        self,
        extension_manager: ExtensionManager,
        plugin_manager: PluginManager,
        config_manager: ConfigManager,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Gestionnaire d'Extensions — Arcanum")
        self.setMinimumSize(760, 560)

        self.extension_manager = extension_manager
        self.plugin_manager = plugin_manager
        self.config_manager = config_manager

        self._build_ui()
        self._refresh_list()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        intro = QLabel(
            "Installez et gérez vos extensions : WebExtensions Chromium (dossier avec manifest.json "
            "ou archive .zip), Userscripts (.user.js façon Tampermonkey) et plugins Python (.py).",
            self,
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        # Barre d'actions d'installation
        actions = QHBoxLayout()
        actions.setSpacing(8)

        install_file_btn = QPushButton("Installer (.zip / .user.js / .py)...", self)
        install_file_btn.setProperty("accent", True)
        install_file_btn.clicked.connect(self._install_file)
        actions.addWidget(install_file_btn)

        install_folder_btn = QPushButton("Charger dossier décompressé...", self)
        install_folder_btn.clicked.connect(self._install_folder)
        actions.addWidget(install_folder_btn)

        new_script_btn = QPushButton("+ Nouveau Userscript", self)
        new_script_btn.clicked.connect(self._create_userscript)
        actions.addWidget(new_script_btn)

        open_dir_btn = QPushButton("Ouvrir le dossier", self)
        open_dir_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.extension_manager.extensions_dir))
            )
        )
        actions.addWidget(open_dir_btn)

        actions.addStretch(1)
        root.addLayout(actions)

        # Zone scrollable listant toutes les extensions & plugins
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.list_container = QWidget(self.scroll)
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(2, 2, 2, 2)
        self.list_layout.setSpacing(10)
        self.scroll.setWidget(self.list_container)
        root.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        self.count_label = QLabel("", self)
        footer.addWidget(self.count_label)
        footer.addStretch(1)

        close_btn = QPushButton("Fermer", self)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _clear_layout(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _refresh_list(self) -> None:
        self._clear_layout()

        web_exts = self.extension_manager.list_extensions()
        py_plugins = self.plugin_manager.list_plugins()

        if not web_exts:
            empty = QLabel(
                "Aucune extension Web ou Userscript installé pour le moment.\n"
                "Cliquez sur « Installer (.zip / .user.js / .py) » ou « + Nouveau Userscript » pour commencer !",
                self.list_container,
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setContentsMargins(12, 20, 12, 20)
            self.list_layout.addWidget(empty)
        else:
            for ext in web_exts:
                self.list_layout.addWidget(self._make_webext_card(ext))

        # Section Plugins Python Arcanum
        sep_label = QLabel("Plugins Python Arcanum", self.list_container)
        sep_label.setStyleSheet("font-weight: 700; margin-top: 8px;")
        self.list_layout.addWidget(sep_label)

        for plugin in py_plugins:
            self.list_layout.addWidget(self._make_plugin_card(plugin))

        self.list_layout.addStretch(1)
        self.count_label.setText(
            f"{len(web_exts)} extension(s) Web / Userscript(s) · {len(py_plugins)} plugin(s) Python"
        )

    def _make_webext_card(self, ext: ExtensionRecord) -> QFrame:
        card = QFrame(self.list_container)
        card.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)

        info_col = QVBoxLayout()
        badge = "WebExtension" if ext.kind == "webext" else "Userscript"
        title = QLabel(f"<b>{ext.name}</b> v{ext.version}  [{badge}]", card)
        info_col.addWidget(title)

        desc = QLabel(ext.description, card)
        desc.setWordWrap(True)
        info_col.addWidget(desc)

        if ext.matches_summary:
            sites = ", ".join(ext.matches_summary[:4])
            if len(ext.matches_summary) > 4:
                sites += f" (+{len(ext.matches_summary) - 4})"
            meta = QLabel(f"Sites : {sites} · Auteur : {ext.author}", card)
            meta.setWordWrap(True)
            info_col.addWidget(meta)

        layout.addLayout(info_col, 1)

        controls = QVBoxLayout()
        toggle = QCheckBox("Activée", card)
        toggle.setChecked(ext.enabled)
        toggle.toggled.connect(lambda checked, eid=ext.id: self._toggle_webext(eid, checked))
        controls.addWidget(toggle)

        remove_btn = QPushButton("Supprimer", card)
        remove_btn.setProperty("danger", True)
        remove_btn.clicked.connect(lambda _checked=False, eid=ext.id: self._remove_webext(eid))
        controls.addWidget(remove_btn)

        layout.addLayout(controls)
        return card

    def _make_plugin_card(self, plugin) -> QFrame:
        meta = plugin.metadata
        card = QFrame(self.list_container)
        card.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)

        info_col = QVBoxLayout()
        tag = "Plugin intégré" if meta.builtin else "Plugin Python utilisateur"
        shortcut = f" · {meta.shortcut}" if meta.shortcut else ""
        title = QLabel(f"<b>{meta.name}</b> v{meta.version}  [{tag}{shortcut}]", card)
        info_col.addWidget(title)

        desc = QLabel(meta.description, card)
        desc.setWordWrap(True)
        info_col.addWidget(desc)
        layout.addLayout(info_col, 1)

        toggle = QCheckBox("Activé", card)
        toggle.setChecked(plugin.enabled)
        toggle.toggled.connect(lambda checked, pid=meta.id: self._toggle_plugin(pid, checked))
        layout.addWidget(toggle)
        return card

    # ------------------------------------------------------------------ #
    # Actions                                                             #
    # ------------------------------------------------------------------ #
    def _toggle_webext(self, ext_id: str, enabled: bool) -> None:
        self.extension_manager.set_enabled(ext_id, enabled)
        self.extensions_changed.emit()

    def _remove_webext(self, ext_id: str) -> None:
        self.extension_manager.uninstall(ext_id)
        self._refresh_list()
        self.extensions_changed.emit()

    def _toggle_plugin(self, plugin_id: str, enabled: bool) -> None:
        if enabled:
            self.plugin_manager.enable_plugin(plugin_id)
        else:
            self.plugin_manager.disable_plugin(plugin_id)

        current = set(self.config_manager.config.enabled_plugins)
        if enabled:
            current.add(plugin_id)
        else:
            current.discard(plugin_id)
        self.config_manager.set("enabled_plugins", sorted(current))
        self.extensions_changed.emit()

    def _install_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Installer une extension Arcanum",
            str(Path.home()),
            "Extensions (*.zip *.user.js *.js *.py);;Tous les fichiers (*)",
        )
        if not path_str:
            return
        path = Path(path_str)
        try:
            if path.suffix.lower() == ".zip":
                record = self.extension_manager.install_from_zip(path)
                msg = f"WebExtension « {record.name} » installée et activée !"
            elif path.name.lower().endswith(".user.js") or path.suffix.lower() == ".js":
                record = self.extension_manager.install_userscript_file(path)
                msg = f"Userscript « {record.name} » installé et activé !"
            elif path.suffix.lower() == ".py":
                plugins_dir = self.config_manager.data_dir / "plugins"
                plugins_dir.mkdir(parents=True, exist_ok=True)
                dest = plugins_dir / path.name
                shutil.copy2(path, dest)
                self.plugin_manager.discover_user_plugins()
                # Activer les nouveaux plugins découverts
                enabled_set = set(self.config_manager.config.enabled_plugins)
                for p in self.plugin_manager.list_plugins():
                    if not p.metadata.builtin and not p.enabled:
                        self.plugin_manager.enable_plugin(p.metadata.id)
                        enabled_set.add(p.metadata.id)
                self.config_manager.set("enabled_plugins", sorted(enabled_set))
                msg = f"Plugin Python « {path.name} » installé et activé !"
            else:
                raise ValueError("Format non supporté. Utilisez .zip, .user.js ou .py.")

            self._refresh_list()
            self.extensions_changed.emit()
            QMessageBox.information(self, "Extension installée", msg)
        except Exception as exc:
            QMessageBox.warning(self, "Erreur d'installation", str(exc))

    def _install_folder(self) -> None:
        folder_str = QFileDialog.getExistingDirectory(
            self,
            "Sélectionner le dossier de l'extension (contenant manifest.json)",
            str(Path.home()),
        )
        if not folder_str:
            return
        try:
            record = self.extension_manager.install_unpacked_folder(Path(folder_str))
            self._refresh_list()
            self.extensions_changed.emit()
            QMessageBox.information(
                self,
                "Extension installée",
                f"WebExtension « {record.name} » chargée et activée !",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Erreur d'installation", str(exc))

    def _create_userscript(self) -> None:
        dlg = _NewUserscriptDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = dlg.name_edit.text().strip() or "Mon Userscript"
        match_pat = dlg.match_edit.text().strip() or "<all_urls>"
        desc = dlg.desc_edit.text().strip() or "Userscript personnalisé"
        code = dlg.code_edit.toPlainText()
        self.extension_manager.create_userscript(
            name=name,
            match_pattern=match_pat,
            code=code,
            description=desc,
        )
        self._refresh_list()
        self.extensions_changed.emit()
