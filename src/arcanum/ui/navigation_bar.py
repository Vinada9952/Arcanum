"""Barre de navigation principale et Omnibox intelligente d'Arcanum."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from arcanum.core.url_utils import (
    extract_domain,
    format_display_url,
    is_internal_url,
    is_secure_url,
)
from arcanum.themes.manager import Theme
from arcanum.ui.icons import make_icon


class NavigationBar(QWidget):
    """Barre d'outils supérieure regroupant navigation, Omnibox, Shield et actions rapides."""

    back_requested = Signal()
    forward_requested = Signal()
    reload_or_stop_requested = Signal()
    home_requested = Signal()
    navigate_requested = Signal(str)
    bookmark_toggle_requested = Signal()
    shield_toggle_global_requested = Signal()
    shield_toggle_site_requested = Signal(str)
    sidebar_toggle_requested = Signal()
    tab_layout_toggle_requested = Signal()
    command_palette_requested = Signal()
    reader_mode_requested = Signal()
    new_tab_requested = Signal()
    new_window_requested = Signal()
    new_private_window_requested = Signal()
    history_requested = Signal()
    bookmarks_page_requested = Signal()
    downloads_requested = Signal()
    extensions_requested = Signal()
    password_manager_requested = Signal()
    clear_cookies_requested = Signal()
    page_scraper_requested = Signal()
    video_downloader_requested = Signal()
    devtools_requested = Signal()
    settings_requested = Signal()
    about_requested = Signal()

    def __init__(self, *, is_private: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("NavigationBar")
        self.is_private = is_private
        self._is_loading = False
        self._is_bookmarked = False
        self._current_url = ""
        self._shield_enabled = True
        self._site_allowed = False
        self._blocked_count = 0
        self._theme: Theme | None = None

        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        row = QHBoxLayout()
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(6)

        # Boutons de navigation
        self.back_btn = self._tool_button("Page précédente (Alt+Gauche)")
        self.back_btn.clicked.connect(self.back_requested.emit)
        row.addWidget(self.back_btn)

        self.forward_btn = self._tool_button("Page suivante (Alt+Droite)")
        self.forward_btn.clicked.connect(self.forward_requested.emit)
        row.addWidget(self.forward_btn)

        self.reload_btn = self._tool_button("Actualiser (Ctrl+R)")
        self.reload_btn.clicked.connect(self.reload_or_stop_requested.emit)
        row.addWidget(self.reload_btn)

        self.home_btn = self._tool_button("Page d'accueil (Alt+Début)")
        self.home_btn.clicked.connect(self.home_requested.emit)
        row.addWidget(self.home_btn)

        # Indicateur de sécurité HTTPS
        self.security_btn = self._tool_button("Sécurité de la connexion")
        self.security_btn.clicked.connect(self._show_security_info)
        row.addWidget(self.security_btn)

        # Omnibox
        self.omnibox = QLineEdit(self)
        self.omnibox.setObjectName("Omnibox")
        self.omnibox.setPlaceholderText(
            "Rechercher ou saisir une adresse (essayez !w, !gh, !mdn ou Ctrl+K)..."
        )
        self.omnibox.setClearButtonEnabled(True)
        self.omnibox.returnPressed.connect(self._on_omnibox_submit)
        row.addWidget(self.omnibox, 1)

        # Favori
        self.bookmark_btn = self._tool_button("Ajouter / retirer des favoris (Ctrl+D)")
        self.bookmark_btn.clicked.connect(self.bookmark_toggle_requested.emit)
        row.addWidget(self.bookmark_btn)

        # Badge Arcanum Shield
        self.shield_btn = QToolButton(self)
        self.shield_btn.setObjectName("ShieldButton")
        self.shield_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.shield_btn.setToolTip("Arcanum Shield — Protection contre les publicités et pisteurs")
        self.shield_btn.setText("0")
        self.shield_btn.clicked.connect(self._show_shield_menu)
        row.addWidget(self.shield_btn)

        # Bouton Clear Cookies / Reset traqueurs
        self.reset_cookies_btn = self._tool_button(
            "Reset — Effacer les cookies & traqueurs (Ctrl+Shift+Suppr)"
        )
        self.reset_cookies_btn.clicked.connect(self.clear_cookies_requested.emit)
        row.addWidget(self.reset_cookies_btn)

        # Actions productivité
        self.reader_btn = self._tool_button("Mode Lecture (Alt+R)")
        self.reader_btn.clicked.connect(self.reader_mode_requested.emit)
        row.addWidget(self.reader_btn)

        self.scraper_btn = self._tool_button(
            "Page Scraper — Extraire les données de la page (Ctrl+Shift+S)"
        )
        self.scraper_btn.clicked.connect(self.page_scraper_requested.emit)
        row.addWidget(self.scraper_btn)

        self.video_dl_btn = self._tool_button(
            "Téléchargeur Vidéo yt-dlp — Télécharger une vidéo ou flux (Ctrl+Shift+Y)"
        )
        self.video_dl_btn.clicked.connect(self.video_downloader_requested.emit)
        row.addWidget(self.video_dl_btn)

        self.extensions_btn = self._tool_button("Extensions (Ctrl+Shift+E)")
        self.extensions_btn.clicked.connect(self.extensions_requested.emit)
        row.addWidget(self.extensions_btn)

        self.layout_btn = self._tool_button("Basculer onglets horizontaux / verticaux (Ctrl+Shift+V)")
        self.layout_btn.clicked.connect(self.tab_layout_toggle_requested.emit)
        row.addWidget(self.layout_btn)

        self.sidebar_btn = self._tool_button("Panneau latéral (Ctrl+B)")
        self.sidebar_btn.clicked.connect(self.sidebar_toggle_requested.emit)
        row.addWidget(self.sidebar_btn)

        self.palette_btn = self._tool_button("Palette de commandes (Ctrl+K)")
        self.palette_btn.clicked.connect(self.command_palette_requested.emit)
        row.addWidget(self.palette_btn)

        if self.is_private:
            badge = QLabel("Privé", self)
            badge.setObjectName("PrivateBadge")
            row.addWidget(badge)

        # Menu principal
        self.menu_btn = self._tool_button("Menu principal d'Arcanum")
        self.menu_btn.clicked.connect(self._show_main_menu)
        row.addWidget(self.menu_btn)

        outer.addLayout(row)

        # Barre de progression fine à hauteur constante (évite tout recalcul de layout/viewport Chromium)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(2)
        outer.addWidget(self.progress_bar)

        self._progress_anim = QVariantAnimation(self)
        self._progress_anim.setDuration(140)
        self._progress_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._progress_anim.valueChanged.connect(lambda v: self.progress_bar.setValue(int(v)))

        self._progress_reset_timer = QTimer(self)
        self._progress_reset_timer.setSingleShot(True)
        self._progress_reset_timer.setInterval(180)
        self._progress_reset_timer.timeout.connect(lambda: self.progress_bar.setValue(0))

    def _tool_button(self, tooltip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def _on_omnibox_submit(self) -> None:
        self.navigate_requested.emit(self.omnibox.text())

    def focus_omnibox(self) -> None:
        """Donne le focus à la barre d'adresse et sélectionne tout son contenu."""
        self.omnibox.setFocus()
        self.omnibox.selectAll()

    def apply_theme(self, theme: Theme) -> None:
        """Met à jour toutes les icônes SVG pour correspondre au thème courant."""
        self._theme = theme
        fg = theme.color("text_primary")
        self.back_btn.setIcon(make_icon("back", fg))
        self.forward_btn.setIcon(make_icon("forward", fg))
        self.home_btn.setIcon(make_icon("home", fg))
        self.reset_cookies_btn.setIcon(make_icon("trash", fg))
        self.reader_btn.setIcon(make_icon("book", fg))
        self.scraper_btn.setIcon(make_icon("scraper", fg))
        self.video_dl_btn.setIcon(make_icon("video", fg))
        self.extensions_btn.setIcon(make_icon("puzzle", fg))
        self.layout_btn.setIcon(make_icon("layout_tabs", fg))
        self.sidebar_btn.setIcon(make_icon("sidebar", fg))
        self.palette_btn.setIcon(make_icon("command", fg))
        self.menu_btn.setIcon(make_icon("menu", fg))
        self._refresh_dynamic_icons()

    def _refresh_dynamic_icons(self) -> None:
        if self._theme is None:
            return
        fg = self._theme.color("text_primary")
        accent = self._theme.color("private_accent" if self.is_private else "accent")
        success = self._theme.color("success")
        warning = self._theme.color("warning")
        muted = self._theme.color("text_secondary")

        self.reload_btn.setIcon(make_icon("stop" if self._is_loading else "reload", fg))
        self.reload_btn.setToolTip(
            "Arrêter le chargement" if self._is_loading else "Actualiser (Ctrl+R)"
        )

        if self._is_bookmarked:
            self.bookmark_btn.setIcon(make_icon("star_filled", warning))
        else:
            self.bookmark_btn.setIcon(make_icon("star", fg))

        if is_internal_url(self._current_url):
            self.security_btn.setIcon(make_icon("globe", accent))
            self.security_btn.setToolTip("Page interne Arcanum")
        elif is_secure_url(self._current_url):
            self.security_btn.setIcon(make_icon("lock", success))
            self.security_btn.setToolTip("Connexion sécurisée (HTTPS)")
        else:
            self.security_btn.setIcon(make_icon("unlock", warning))
            self.security_btn.setToolTip("Connexion non chiffrée (HTTP)")

        shield_active = self._shield_enabled and not self._site_allowed
        shield_icon = "shield" if shield_active else "shield_off"
        shield_color = success if shield_active else muted
        self.shield_btn.setIcon(make_icon(shield_icon, shield_color, 16))
        self.shield_btn.setText(str(self._blocked_count))

    def set_url(self, url: str) -> None:
        """Synchronise l'Omnibox et l'indicateur de sécurité avec l'URL active."""
        self._current_url = url
        if not self.omnibox.hasFocus():
            self.omnibox.setText(format_display_url(url))
            self.omnibox.setCursorPosition(0)
        self._refresh_dynamic_icons()

    def set_navigation_state(self, *, can_back: bool, can_forward: bool) -> None:
        """Active ou désactive les boutons Précédent / Suivant."""
        self.back_btn.setEnabled(can_back)
        self.forward_btn.setEnabled(can_forward)

    def set_loading(self, loading: bool, progress: int = 0) -> None:
        """Met à jour l'état de chargement et anime la barre de progression sans relayout."""
        changed = loading != self._is_loading
        self._is_loading = loading
        self._progress_reset_timer.stop()
        self._progress_anim.stop()

        if loading and progress < 100:
            target = max(80, min(960, int(progress) * 10))
            cur = self.progress_bar.value()
            self._progress_anim.setStartValue(cur if cur > 0 else 0)
            self._progress_anim.setEndValue(max(cur, target) if cur < 960 else target)
            self._progress_anim.start()
        else:
            if self.progress_bar.value() > 0:
                self._progress_anim.setStartValue(self.progress_bar.value())
                self._progress_anim.setEndValue(1000)
                self._progress_anim.start()
                self._progress_reset_timer.start()
            else:
                self.progress_bar.setValue(0)

        if changed:
            self._refresh_dynamic_icons()

    def set_bookmarked(self, bookmarked: bool) -> None:
        """Met à jour l'icône étoile de favori."""
        if bookmarked == self._is_bookmarked:
            return
        self._is_bookmarked = bookmarked
        self._refresh_dynamic_icons()

    def set_shield_state(self, *, enabled: bool, site_allowed: bool, blocked_count: int) -> None:
        """Met à jour l'état visuel et le compteur d'Arcanum Shield."""
        state_changed = enabled != self._shield_enabled or site_allowed != self._site_allowed
        self._shield_enabled = enabled
        self._site_allowed = site_allowed
        self._blocked_count = blocked_count
        self.shield_btn.setText(str(blocked_count))
        if state_changed:
            self._refresh_dynamic_icons()

    def _show_security_info(self) -> None:
        menu = QMenu(self)
        domain = extract_domain(self._current_url) or self._current_url or "arcanum://newtab"
        if is_internal_url(self._current_url):
            status = "Page interne de confiance (Arcanum)"
        elif is_secure_url(self._current_url):
            status = "Connexion chiffrée HTTPS"
        else:
            status = "Attention : connexion non chiffrée"

        header = QAction(f"{domain} — {status}", menu)
        header.setEnabled(False)
        menu.addAction(header)
        menu.exec(self.security_btn.mapToGlobal(self.security_btn.rect().bottomLeft()))

    def _show_shield_menu(self) -> None:
        menu = QMenu(self)
        domain = extract_domain(self._current_url)

        summary = QAction(f"Arcanum Shield — {self._blocked_count} bloqué(s) sur cet onglet", menu)
        summary.setEnabled(False)
        menu.addAction(summary)
        menu.addSeparator()

        global_text = (
            "Désactiver Shield globalement"
            if self._shield_enabled
            else "Activer Shield globalement"
        )
        global_act = QAction(global_text, menu)
        global_act.triggered.connect(self.shield_toggle_global_requested.emit)
        menu.addAction(global_act)

        if domain:
            site_text = (
                f"Réactiver Shield sur {domain}"
                if self._site_allowed
                else f"Mettre Shield en pause sur {domain}"
            )
            site_act = QAction(site_text, menu)
            site_act.triggered.connect(lambda: self.shield_toggle_site_requested.emit(domain))
            menu.addAction(site_act)

        menu.addSeparator()
        reset_act = QAction("Effacer les cookies / traqueurs (Reset)...", menu)
        reset_act.triggered.connect(self.clear_cookies_requested.emit)
        menu.addAction(reset_act)

        settings_act = QAction("Paramètres de confidentialité...", menu)
        settings_act.triggered.connect(self.settings_requested.emit)
        menu.addAction(settings_act)

        menu.exec(self.shield_btn.mapToGlobal(self.shield_btn.rect().bottomLeft()))

    def _show_main_menu(self) -> None:
        menu = QMenu(self)

        items = [
            ("Nouvel onglet (Ctrl+T)", self.new_tab_requested),
            ("Nouvelle fenêtre (Ctrl+N)", self.new_window_requested),
            ("Nouvelle fenêtre privée (Ctrl+Shift+N)", self.new_private_window_requested),
            None,
            ("Historique (Ctrl+H)", self.history_requested),
            ("Favoris", self.bookmarks_page_requested),
            ("Téléchargements (Ctrl+J)", self.downloads_requested),
            ("Extensions (Ctrl+Shift+E)", self.extensions_requested),
            ("Clear Cookies / Reset traqueurs...", self.clear_cookies_requested),
            None,
            ("Palette de commandes (Ctrl+K)", self.command_palette_requested),
            ("Page Scraper (Ctrl+Shift+S)", self.page_scraper_requested),
            ("Télécharger une vidéo / flux yt-dlp (Ctrl+Shift+Y)", self.video_downloader_requested),
            ("Outils développeur (F12)", self.devtools_requested),
            None,
            ("Préférences (Ctrl+,)", self.settings_requested),
            ("À propos d'Arcanum", self.about_requested),
        ]
        if not self.is_private:
            items.insert(7, ("Gestionnaire de mots de passe", self.password_manager_requested))
        for entry in items:
            if entry is None:
                menu.addSeparator()
                continue
            label, signal = entry
            act = QAction(label, menu)
            act.triggered.connect(signal.emit)
            menu.addAction(act)

        menu.exec(self.menu_btn.mapToGlobal(self.menu_btn.rect().bottomLeft()))
