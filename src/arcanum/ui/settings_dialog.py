"""Fenêtre de préférences complète et modulaire d'Arcanum (Ctrl+,)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.config import ConfigManager
from arcanum.core.crash_guard import normalize_webgl_host, sanitize_webgl_disabled_hosts
from arcanum.core.shortcuts import SHORTCUTS
from arcanum.core.storage import StorageManager
from arcanum.core.url_utils import SEARCH_ENGINES
from arcanum.plugins.manager import PluginManager
from arcanum.privacy.blocklist import TrackerBlocker
from arcanum.themes.manager import ThemeManager
from arcanum.ui.wallpapers import WALLPAPER_MODES


class SettingsDialog(QDialog):
    """Dialogue de configuration organisé en 5 onglets thématiques."""

    settings_applied = Signal()
    clear_browser_data_requested = Signal()

    def __init__(
        self,
        config_manager: ConfigManager,
        theme_manager: ThemeManager,
        storage: StorageManager,
        blocker: TrackerBlocker,
        plugin_manager: PluginManager,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Préférences — Arcanum")
        self.setMinimumSize(700, 520)

        self.config_manager = config_manager
        self.theme_manager = theme_manager
        self.storage = storage
        self.blocker = blocker
        self.plugin_manager = plugin_manager

        self._plugin_checkboxes: dict[str, QCheckBox] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_general_tab(), "Général")
        self.tabs.addTab(self._build_appearance_tab(), "Apparence")
        self.tabs.addTab(self._build_wallpaper_tab(), "Fond d'écran")
        self.tabs.addTab(self._build_privacy_tab(), "Vie privée & Shield")
        self.tabs.addTab(self._build_plugins_tab(), "Plugins")
        self.tabs.addTab(self._build_shortcuts_tab(), "Raccourcis")
        root.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        reset_btn = QPushButton("Réinitialiser par défaut", self)
        reset_btn.clicked.connect(self._reset_defaults)
        footer.addWidget(reset_btn)

        footer.addStretch(1)

        cancel_btn = QPushButton("Fermer", self)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        save_btn = QPushButton("Enregistrer", self)
        save_btn.setProperty("accent", True)
        save_btn.clicked.connect(self._save_and_close)
        footer.addWidget(save_btn)
        root.addLayout(footer)

    # ------------------------------------------------------------------ #
    # Onglet Général                                                      #
    # ------------------------------------------------------------------ #
    def _build_general_tab(self) -> QWidget:
        cfg = self.config_manager.config
        page = QWidget(self)
        form = QFormLayout(page)
        form.setSpacing(12)

        self.homepage_edit = QLineEdit(cfg.homepage, page)
        form.addRow("Page d'accueil :", self.homepage_edit)

        self.engine_combo = QComboBox(page)
        for engine_id, engine in SEARCH_ENGINES.items():
            self.engine_combo.addItem(f"{engine.name} ({engine.bang})", engine_id)
        self.engine_combo.addItem("Moteur personnalisé", "custom")
        idx = self.engine_combo.findData(cfg.search_engine)
        if idx >= 0:
            self.engine_combo.setCurrentIndex(idx)
        form.addRow("Moteur de recherche :", self.engine_combo)

        self.custom_engine_edit = QLineEdit(cfg.custom_search_url, page)
        self.custom_engine_edit.setPlaceholderText("https://exemple.com/search?q={query}")
        form.addRow("URL moteur personnalisé :", self.custom_engine_edit)

        self.zoom_spin = QDoubleSpinBox(page)
        self.zoom_spin.setRange(25.0, 300.0)
        self.zoom_spin.setSingleStep(10.0)
        self.zoom_spin.setSuffix(" %")
        self.zoom_spin.setValue(round(cfg.default_zoom * 100))
        form.addRow("Zoom par défaut :", self.zoom_spin)

        dl_row = QHBoxLayout()
        self.download_dir_edit = QLineEdit(cfg.download_dir, page)
        dl_row.addWidget(self.download_dir_edit, 1)
        browse_btn = QPushButton("Parcourir...", page)
        browse_btn.clicked.connect(self._choose_download_dir)
        dl_row.addWidget(browse_btn)
        form.addRow("Dossier téléchargements :", dl_row)

        self.restore_session_cb = QCheckBox("Restaurer les onglets de la session précédente", page)
        self.restore_session_cb.setChecked(cfg.restore_session)
        form.addRow("", self.restore_session_cb)

        self.js_cb = QCheckBox("Activer JavaScript", page)
        self.js_cb.setChecked(cfg.javascript_enabled)
        form.addRow("", self.js_cb)

        self.smooth_scroll_cb = QCheckBox("Défilement fluide", page)
        self.smooth_scroll_cb.setChecked(cfg.smooth_scrolling)
        form.addRow("", self.smooth_scroll_cb)

        return page

    def _choose_download_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Choisir le dossier de téléchargements", self.download_dir_edit.text()
        )
        if chosen:
            self.download_dir_edit.setText(chosen)

    # ------------------------------------------------------------------ #
    # Onglet Apparence                                                    #
    # ------------------------------------------------------------------ #
    def _build_appearance_tab(self) -> QWidget:
        cfg = self.config_manager.config
        page = QWidget(self)
        form = QFormLayout(page)
        form.setSpacing(12)

        self.theme_combo = QComboBox(page)
        for theme in self.theme_manager.list_themes():
            mode = "Sombre" if theme.is_dark else "Clair"
            self.theme_combo.addItem(f"{theme.name} ({mode})", theme.id)
        idx = self.theme_combo.findData(cfg.theme)
        if idx >= 0:
            self.theme_combo.setCurrentIndex(idx)
        form.addRow("Thème visuel :", self.theme_combo)

        self.tab_pos_combo = QComboBox(page)
        self.tab_pos_combo.addItem("Horizontale (en haut)", "top")
        self.tab_pos_combo.addItem("Verticale (panneau gauche)", "left")
        pos_idx = self.tab_pos_combo.findData(cfg.tab_position)
        if pos_idx >= 0:
            self.tab_pos_combo.setCurrentIndex(pos_idx)
        form.addRow("Disposition des onglets :", self.tab_pos_combo)

        self.bookmarks_bar_cb = QCheckBox("Afficher la barre de favoris", page)
        self.bookmarks_bar_cb.setChecked(cfg.show_bookmarks_bar)
        form.addRow("", self.bookmarks_bar_cb)

        self.renderer_combo = QComboBox(page)
        self.renderer_combo.addItem("OpenGL GPU (fluide 60-144 Hz — recommandé)", "opengl")
        self.renderer_combo.addItem("Direct3D 11 GPU (Windows natif)", "d3d11")
        self.renderer_combo.addItem("Logiciel CPU (mode sans échec)", "software")
        r_idx = self.renderer_combo.findData(cfg.render_backend)
        if r_idx >= 0:
            self.renderer_combo.setCurrentIndex(r_idx)
        form.addRow("Moteur graphique (redémarrage) :", self.renderer_combo)

        webgl_box = QGroupBox("Sites avec WebGL désactivé (récupération anti-crash)", page)
        wb_layout = QVBoxLayout(webgl_box)
        self.webgl_disabled_widget = QListWidget(webgl_box)
        for host in cfg.webgl_disabled_hosts:
            self.webgl_disabled_widget.addItem(QListWidgetItem(host))
        wb_layout.addWidget(self.webgl_disabled_widget)

        wb_controls = QHBoxLayout()
        self.webgl_host_input = QLineEdit(webgl_box)
        self.webgl_host_input.setPlaceholderText("Ajouter un domaine (ex: github.com)")
        wb_controls.addWidget(self.webgl_host_input, 1)
        add_webgl_btn = QPushButton("Ajouter", webgl_box)
        add_webgl_btn.clicked.connect(self._add_webgl_disabled_host)
        wb_controls.addWidget(add_webgl_btn)
        remove_webgl_btn = QPushButton("Réactiver WebGL (retirer)", webgl_box)
        remove_webgl_btn.clicked.connect(self._remove_webgl_disabled_host)
        wb_controls.addWidget(remove_webgl_btn)
        wb_layout.addLayout(wb_controls)
        form.addRow(webgl_box)

        themes_dir = self.config_manager.data_dir / "themes"
        hint = QLabel(
            f"Astuce : ajoutez vos propres thèmes JSON dans :\n{themes_dir}",
            page,
        )
        hint.setWordWrap(True)
        form.addRow("", hint)
        return page

    # ------------------------------------------------------------------ #
    # Onglet Vie privée & Arcanum Shield                                  #
    # ------------------------------------------------------------------ #
    def _build_privacy_tab(self) -> QWidget:
        cfg = self.config_manager.config
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setSpacing(10)

        shield_box = QGroupBox(
            f"Arcanum Shield ({self.blocker.rule_count} domaines de pistage chargés)", page
        )
        sb_layout = QVBoxLayout(shield_box)

        self.shield_cb = QCheckBox("Activer le blocage des publicités et pisteurs", shield_box)
        self.shield_cb.setChecked(cfg.shield_enabled)
        sb_layout.addWidget(self.shield_cb)

        self.strip_params_cb = QCheckBox(
            "Nettoyer automatiquement les paramètres de suivi d'URL (utm_*, fbclid, gclid...)",
            shield_box,
        )
        self.strip_params_cb.setChecked(cfg.strip_tracking_params)
        sb_layout.addWidget(self.strip_params_cb)

        self.dnt_cb = QCheckBox("Envoyer l'en-tête Do Not Track (DNT: 1)", shield_box)
        self.dnt_cb.setChecked(cfg.send_dnt)
        sb_layout.addWidget(self.dnt_cb)

        self.gpc_cb = QCheckBox("Envoyer l'en-tête Global Privacy Control (Sec-GPC: 1)", shield_box)
        self.gpc_cb.setChecked(cfg.send_gpc)
        sb_layout.addWidget(self.gpc_cb)
        layout.addWidget(shield_box)

        allow_box = QGroupBox("Sites en liste blanche (Shield en pause)", page)
        al_layout = QVBoxLayout(allow_box)
        self.allowlist_widget = QListWidget(allow_box)
        for host in cfg.shield_allowlist:
            self.allowlist_widget.addItem(QListWidgetItem(host))
        al_layout.addWidget(self.allowlist_widget)

        remove_allow_btn = QPushButton("Retirer le site sélectionné", allow_box)
        remove_allow_btn.clicked.connect(self._remove_allowlist_item)
        al_layout.addWidget(remove_allow_btn)
        layout.addWidget(allow_box, 1)

        clear_btn = QPushButton("Effacer l'historique, le cache et les cookies...", page)
        clear_btn.setProperty("danger", True)
        clear_btn.clicked.connect(self._clear_all_data)
        layout.addWidget(clear_btn)
        return page

    def _build_wallpaper_tab(self) -> QWidget:
        cfg = self.config_manager.config
        page = QWidget(self)
        form = QFormLayout(page)
        form.setSpacing(12)

        self.wp_mode_combo = QComboBox(page)
        for mode_id, label in WALLPAPER_MODES:
            self.wp_mode_combo.addItem(label, mode_id)
        idx = self.wp_mode_combo.findData(cfg.wallpaper_mode)
        if idx >= 0:
            self.wp_mode_combo.setCurrentIndex(idx)
        form.addRow("Type de fond d'écran :", self.wp_mode_combo)

        self._wp_colors = [cfg.wallpaper_color_a, cfg.wallpaper_color_b, cfg.wallpaper_color_c]
        self._wp_color_buttons: list[QPushButton] = []
        color_row = QHBoxLayout()
        for index in range(3):
            btn = QPushButton(page)
            btn.setFixedSize(56, 28)
            btn.clicked.connect(lambda _c=False, i=index: self._pick_wallpaper_color(i))
            self._wp_color_buttons.append(btn)
            color_row.addWidget(btn)
        color_row.addStretch(1)
        form.addRow("Couleurs dynamiques :", color_row)
        self._refresh_wallpaper_color_buttons()

        path_row = QHBoxLayout()
        self.wp_path_edit = QLineEdit(cfg.wallpaper_path, page)
        self.wp_path_edit.setPlaceholderText("Image ou vidéo (modes Image / Vidéo)")
        path_row.addWidget(self.wp_path_edit, 1)
        browse = QPushButton("Parcourir...", page)
        browse.clicked.connect(self._choose_wallpaper_file)
        path_row.addWidget(browse)
        form.addRow("Fichier :", path_row)

        self.wp_dim_slider = QSlider(Qt.Orientation.Horizontal, page)
        self.wp_dim_slider.setRange(0, 80)
        self.wp_dim_slider.setValue(cfg.wallpaper_dim)
        form.addRow("Assombrissement :", self.wp_dim_slider)

        hint = QLabel(
            "Le fond s'affiche sur la page Nouvel onglet et les pages Arcanum (historique, "
            "favoris, à propos). Ouvrez un nouvel onglet pour voir le résultat.",
            page,
        )
        hint.setWordWrap(True)
        form.addRow("", hint)
        return page

    def _refresh_wallpaper_color_buttons(self) -> None:
        for btn, color in zip(self._wp_color_buttons, self._wp_colors, strict=False):
            btn.setStyleSheet(f"background-color: {color}; border: 1px solid #888; border-radius: 6px;")
            btn.setToolTip(color)

    def _pick_wallpaper_color(self, index: int) -> None:
        chosen = QColorDialog.getColor(QColor(self._wp_colors[index]), self, "Choisir une couleur")
        if chosen.isValid():
            self._wp_colors[index] = chosen.name()
            self._refresh_wallpaper_color_buttons()

    def _choose_wallpaper_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choisir une image ou une vidéo",
            self.wp_path_edit.text() or str(Path.home()),
            "Médias (*.png *.jpg *.jpeg *.webp *.gif *.bmp *.mp4 *.webm *.mkv *.mov *.m4v *.ogv)",
        )
        if path:
            self.wp_path_edit.setText(path)

    def _remove_allowlist_item(self) -> None:
        row = self.allowlist_widget.currentRow()
        if row >= 0:
            self.allowlist_widget.takeItem(row)

    def _add_webgl_disabled_host(self) -> None:
        host = normalize_webgl_host(self.webgl_host_input.text())
        if not host:
            return
        existing = {
            self.webgl_disabled_widget.item(i).text()
            for i in range(self.webgl_disabled_widget.count())
        }
        if host not in existing:
            self.webgl_disabled_widget.addItem(QListWidgetItem(host))
        self.webgl_host_input.clear()

    def _remove_webgl_disabled_host(self) -> None:
        row = self.webgl_disabled_widget.currentRow()
        if row >= 0:
            self.webgl_disabled_widget.takeItem(row)

    def _clear_all_data(self) -> None:
        self.storage.clear_history()
        self.clear_browser_data_requested.emit()

    # ------------------------------------------------------------------ #
    # Onglet Plugins                                                      #
    # ------------------------------------------------------------------ #
    def _build_plugins_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setSpacing(8)

        plugins_dir = self.config_manager.data_dir / "plugins"
        info = QLabel(
            f"Activez ou désactivez les plugins intégrés et vos extensions Python ({plugins_dir}) :",
            page,
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        for plugin in self.plugin_manager.list_plugins():
            meta = plugin.metadata
            tag = "Intégré" if meta.builtin else "Utilisateur"
            shortcut = f" · Raccourci : {meta.shortcut}" if meta.shortcut else ""
            cb = QCheckBox(
                f"{meta.name} v{meta.version} [{tag}]{shortcut}\n{meta.description}",
                page,
            )
            cb.setChecked(plugin.enabled)
            self._plugin_checkboxes[meta.id] = cb
            layout.addWidget(cb)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------ #
    # Onglet Raccourcis                                                   #
    # ------------------------------------------------------------------ #
    def _build_shortcuts_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        table = QTableWidget(len(SHORTCUTS), 3, page)
        table.setHorizontalHeaderLabels(["Catégorie", "Action", "Raccourci"])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        for row, spec in enumerate(SHORTCUTS):
            table.setItem(row, 0, QTableWidgetItem(spec.category))
            table.setItem(row, 1, QTableWidgetItem(spec.label))
            key_item = QTableWidgetItem(spec.keys)
            key_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row, 2, key_item)

        layout.addWidget(table)
        return page

    # ------------------------------------------------------------------ #
    # Sauvegarde                                                          #
    # ------------------------------------------------------------------ #
    def _reset_defaults(self) -> None:
        self.config_manager.reset_defaults()
        self.settings_applied.emit()
        self.accept()

    def _save_and_close(self) -> None:
        allowlist = [
            self.allowlist_widget.item(i).text()
            for i in range(self.allowlist_widget.count())
        ]
        webgl_disabled_hosts = sanitize_webgl_disabled_hosts(
            [
                self.webgl_disabled_widget.item(i).text()
                for i in range(self.webgl_disabled_widget.count())
            ]
        )
        enabled_plugins = [
            pid for pid, cb in self._plugin_checkboxes.items() if cb.isChecked()
        ]

        self.config_manager.update(
            homepage=self.homepage_edit.text().strip() or "arcanum://newtab",
            search_engine=str(self.engine_combo.currentData()),
            custom_search_url=self.custom_engine_edit.text().strip(),
            default_zoom=round(self.zoom_spin.value() / 100.0, 2),
            download_dir=self.download_dir_edit.text().strip(),
            restore_session=self.restore_session_cb.isChecked(),
            javascript_enabled=self.js_cb.isChecked(),
            smooth_scrolling=self.smooth_scroll_cb.isChecked(),
            theme=str(self.theme_combo.currentData()),
            tab_position=str(self.tab_pos_combo.currentData()),
            show_bookmarks_bar=self.bookmarks_bar_cb.isChecked(),
            render_backend=str(self.renderer_combo.currentData()),
            wallpaper_mode=str(self.wp_mode_combo.currentData()),
            wallpaper_color_a=self._wp_colors[0],
            wallpaper_color_b=self._wp_colors[1],
            wallpaper_color_c=self._wp_colors[2],
            wallpaper_path=self.wp_path_edit.text().strip(),
            wallpaper_dim=self.wp_dim_slider.value(),
            shield_enabled=self.shield_cb.isChecked(),
            strip_tracking_params=self.strip_params_cb.isChecked(),
            send_dnt=self.dnt_cb.isChecked(),
            send_gpc=self.gpc_cb.isChecked(),
            shield_allowlist=allowlist,
            webgl_disabled_hosts=webgl_disabled_hosts,
            enabled_plugins=enabled_plugins,
        )
        self.settings_applied.emit()
        self.accept()
