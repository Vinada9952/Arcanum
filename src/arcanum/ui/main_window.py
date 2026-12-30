"""Fenêtre principale modulaire d'Arcanum (MainWindow)."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
)
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWebEngineCore import QWebEngineFindTextResult, QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from arcanum import APP_NAME
from arcanum.core.config import ConfigManager
from arcanum.core.crash_guard import (
    CrashJournal,
    extract_recoverable_host,
    is_host_webgl_disabled,
    normalize_webgl_host,
    sanitize_webgl_disabled_hosts,
)
from arcanum.core.events import Event, EventBus
from arcanum.core.password_vault import (
    PasswordEntry,
    PasswordVault,
    PasswordVaultError,
    normalize_secure_origin,
)
from arcanum.core.shortcuts import SHORTCUT_MAP
from arcanum.core.storage import SessionTab, StorageManager
from arcanum.core.url_utils import extract_domain, resolve_omnibox_input
from arcanum.core.web_panels import PanelSpec
from arcanum.core.windows_hello import WindowsHelloVerifier
from arcanum.core.workspaces import WorkspaceSpec, default_workspaces
from arcanum.extensions.manager import ExtensionManager
from arcanum.plugins.base import PluginCommand, PluginContext
from arcanum.plugins.manager import PluginManager
from arcanum.privacy.blocklist import TrackerBlocker
from arcanum.privacy.cookies import CookieManager, domain_matches_keep_list
from arcanum.privacy.cosmetic import sync_shield_scripts_on_profile
from arcanum.privacy.interceptor import ArcanumRequestInterceptor
from arcanum.themes.manager import ThemeManager
from arcanum.ui.clear_cookies_dialog import ClearCookiesDialog
from arcanum.ui.command_palette import CommandPalette, PaletteItem
from arcanum.ui.download_manager import DownloadManager
from arcanum.ui.extensions_dialog import ExtensionsDialog
from arcanum.ui.find_bar import FindBar
from arcanum.ui.navigation_bar import NavigationBar
from arcanum.ui.page_scraper import PageScraperDialog
from arcanum.ui.password_manager_dialog import PasswordManagerDialog
from arcanum.ui.settings_dialog import SettingsDialog
from arcanum.ui.sidebar import SidebarPanel
from arcanum.ui.sliding_panel import SlidingWebPanel
from arcanum.ui.smooth_scroll import sync_smooth_scroll_on_profile
from arcanum.ui.tab_manager import TabManager
from arcanum.ui.video_downloader_dialog import VideoDownloaderDialog
from arcanum.ui.web_view import ArcanumWebView
from arcanum.ui.workspace_rail import WorkspaceRail


class MainWindow(QMainWindow):
    """Fenêtre principale assemblant tous les sous-systèmes découplés d'Arcanum."""

    def __init__(
        self,
        *,
        profile: QWebEngineProfile,
        config_manager: ConfigManager,
        storage: StorageManager,
        theme_manager: ThemeManager,
        blocker: TrackerBlocker,
        interceptor: ArcanumRequestInterceptor,
        cookie_manager: CookieManager,
        extension_manager: ExtensionManager,
        event_bus: EventBus,
        is_private: bool = False,
        on_new_window: Callable[[bool], MainWindow] | None = None,
        on_sync_scripts: Callable[[], None] | None = None,
        get_workspace_profile: Callable[[str], QWebEngineProfile] | None = None,
        initial_urls: list[str] | None = None,
        webgl_enabled: bool = True,
        password_vault: PasswordVault | None = None,
        crash_journal: CrashJournal | None = None,
        recovered_host: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._default_profile = profile
        self._default_interceptor = interceptor
        self._default_cookie_manager = cookie_manager
        self._get_workspace_profile = get_workspace_profile or (lambda _wid: profile)
        self.config_manager = config_manager
        self.storage = storage
        self.theme_manager = theme_manager
        self.blocker = blocker
        self.extension_manager = extension_manager
        self.event_bus = event_bus
        self.is_private = is_private
        self.password_vault = None if is_private else password_vault
        self._windows_hello_verifier = WindowsHelloVerifier(self)
        self._password_suggestion_pending: set[int] = set()
        self.webgl_enabled = webgl_enabled
        self._crash_journal = crash_journal
        self._recovered_host = recovered_host
        self._renderer_recovery_attempts: dict[str, int] = {}
        self._on_new_window = on_new_window
        self._on_sync_scripts = on_sync_scripts

        self._devtools_view: QWebEngineView | None = None
        self._sidebar_anim: QVariantAnimation | QPropertyAnimation | None = None
        self._sidebar_target_visible: bool = False
        self._panels: list[PanelSpec] = self._load_panels()
        self._shortcuts: list[QShortcut] = []
        self._pending_blocked_delta: int = 0
        self._pending_stripped_delta: int = 0

        # Espaces de travail isolés (façon Opera) : chaque espace a son propre TabManager et profil
        self._workspaces: list[WorkspaceSpec] = self._load_workspaces()
        self._active_workspace_id: str = self._resolve_initial_workspace_id()
        self._workspace_tab_managers: dict[str, TabManager] = {}
        self._connected_profiles: set[int] = set()
        self._connected_interceptors: list[ArcanumRequestInterceptor] = []

        # Regroupe les écritures de statistiques Shield en SQLite (évite le blocage UI)
        self._stats_flush_timer = QTimer(self)
        self._stats_flush_timer.setInterval(3000)
        self._stats_flush_timer.timeout.connect(self._flush_privacy_stats)
        self._stats_flush_timer.start()

        # Sauvegarde anticipée de session avant l'exécution WebGL des pages externes
        self._session_snapshot_timer = QTimer(self)
        self._session_snapshot_timer.setSingleShot(True)
        self._session_snapshot_timer.setInterval(120)
        self._session_snapshot_timer.timeout.connect(self._persist_session_snapshot)

        # Regroupe les rafraîchissements du badge Shield lors de rafales de blocages réseau
        self._shield_ui_timer = QTimer(self)
        self._shield_ui_timer.setSingleShot(True)
        self._shield_ui_timer.setInterval(45)
        self._shield_ui_timer.timeout.connect(self._sync_shield_ui)

        self.setWindowTitle(f"{APP_NAME} — Navigation Privée" if is_private else APP_NAME)
        self.resize(1320, 840)

        # Sous-système de téléchargements (relié à chaque profil d'espace)
        self.download_manager = DownloadManager(
            config_manager, storage, event_bus, is_private=is_private, parent=self
        )

        # Sous-système de plugins
        self.plugin_manager = PluginManager(
            user_plugins_dir=config_manager.data_dir / "plugins",
            event_bus=event_bus,
        )

        # Construction de l'interface
        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self._init_plugins()
        self.apply_theme()

        # Ouverture des onglets initiaux ou restauration de session multi-espaces
        self._open_initial_tabs(initial_urls)
        if self._recovered_host:
            self.statusBar().showMessage(
                f"Récupération automatique après crash : WebGL désactivé pour {self._recovered_host}.",
                8000,
            )

    # ------------------------------------------------------------------ #
    # Propriétés dynamiques liées à l'espace actif                        #
    # ------------------------------------------------------------------ #
    @property
    def active_workspace(self) -> WorkspaceSpec:
        for ws in self._workspaces:
            if ws.id == self._active_workspace_id:
                return ws
        return self._workspaces[0]

    @property
    def tab_manager(self) -> TabManager:
        return self._ensure_workspace_tab_manager(self._active_workspace_id)

    @property
    def profile(self) -> QWebEngineProfile:
        return self.tab_manager.profile

    @property
    def cookie_manager(self) -> CookieManager:
        cm = getattr(self.profile, "_arcanum_cookie_manager", None)
        return cm if cm is not None else self._default_cookie_manager

    @property
    def interceptor(self) -> ArcanumRequestInterceptor:
        inter = getattr(self.profile, "_arcanum_interceptor", None)
        return inter if inter is not None else self._default_interceptor

    def _load_workspaces(self) -> list[WorkspaceSpec]:
        if self.is_private:
            return [WorkspaceSpec("private", "Privé", "P", "#A855F7")]
        raw_list = self.config_manager.config.workspaces or default_workspaces()
        specs = [WorkspaceSpec.from_dict(item) for item in raw_list if isinstance(item, dict)]
        if not specs:
            specs = [WorkspaceSpec.from_dict(item) for item in default_workspaces()]
        return specs

    def _resolve_initial_workspace_id(self) -> str:
        if self.is_private:
            return "private"
        wanted = self.config_manager.config.active_workspace_id
        if any(ws.id == wanted for ws in self._workspaces):
            return wanted
        return self._workspaces[0].id

    def _wire_profile_hooks(self, profile: QWebEngineProfile) -> None:
        pid = id(profile)
        if pid in self._connected_profiles:
            return
        self._connected_profiles.add(pid)
        profile.downloadRequested.connect(self.download_manager.handle_download_requested)

        inter: ArcanumRequestInterceptor | None = getattr(profile, "_arcanum_interceptor", None)
        if inter is not None and inter not in self._connected_interceptors:
            inter.tracker_blocked.connect(
                self._on_tracker_blocked_ui, Qt.ConnectionType.QueuedConnection
            )
            inter.params_stripped.connect(
                self._on_params_stripped_ui, Qt.ConnectionType.QueuedConnection
            )
            inter.media_stream_detected.connect(
                self._on_media_stream_detected_ui, Qt.ConnectionType.QueuedConnection
            )
            self._connected_interceptors.append(inter)

    def _render_internal_page_html(self, url_str: str) -> str:
        from urllib.parse import urlparse

        from arcanum.ui.internal_pages import (
            render_about_html,
            render_bookmarks_html,
            render_history_html,
            render_newtab_html,
        )
        from arcanum.ui.wallpapers import build_wallpaper_html

        cfg = self.config_manager.config
        theme = self.theme_manager.get_theme(cfg.theme)
        wallpaper = build_wallpaper_html(
            mode=cfg.wallpaper_mode,
            colors=(cfg.wallpaper_color_a, cfg.wallpaper_color_b, cfg.wallpaper_color_c),
            media_url="",
            dim=cfg.wallpaper_dim,
        )
        host = (urlparse(url_str).netloc or "newtab").lower()
        if host == "history":
            return render_history_html(theme, self.storage, wallpaper)
        if host == "bookmarks":
            return render_bookmarks_html(theme, self.storage, wallpaper)
        if host == "about":
            return render_about_html(theme, self.config_manager, self.blocker, wallpaper)
        return render_newtab_html(
            theme,
            self.config_manager,
            self.storage,
            self.blocker,
            is_private=self.is_private,
            wallpaper_html=wallpaper,
        )

    def _ensure_workspace_tab_manager(self, workspace_id: str) -> TabManager:
        existing = self._workspace_tab_managers.get(workspace_id)
        if existing is not None:
            return existing

        cfg = self.config_manager.config
        ws_profile = (
            self._default_profile
            if self.is_private
            else self._get_workspace_profile(workspace_id)
        )
        self._wire_profile_hooks(ws_profile)

        tm = TabManager(
            ws_profile,
            workspace_id=workspace_id,
            default_zoom=cfg.default_zoom,
            javascript_enabled=cfg.javascript_enabled,
            smooth_scrolling=cfg.smooth_scrolling,
            webgl_enabled=self.webgl_enabled,
            webgl_policy=self.is_webgl_allowed_for_url,
            password_manager_enabled=self.password_vault is not None,
            tab_position=cfg.tab_position,
            on_new_tab_url=lambda: self.config_manager.config.homepage,
            internal_html_provider=self._render_internal_page_html,
            blocker=self.blocker,
            parent=self.workspace_stack,
        )
        tm.tab_created.connect(self._wire_web_view)
        tm.current_view_changed.connect(
            lambda view, wid=workspace_id: (
                self._on_current_tab_changed(view) if wid == self._active_workspace_id else None
            )
        )
        tm.all_tabs_closed.connect(
            lambda wid=workspace_id: self._on_workspace_tabs_closed(wid)
        )
        theme = self.theme_manager.get_theme(cfg.theme)
        tm.apply_theme(theme)

        self._workspace_tab_managers[workspace_id] = tm
        self.workspace_stack.addWidget(tm)
        return tm

    # ------------------------------------------------------------------ #
    # Construction de l'interface                                         #
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        cfg = self.config_manager.config

        central = QWidget(self)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Barre de navigation
        self.nav_bar = NavigationBar(is_private=self.is_private, parent=central)
        root_layout.addWidget(self.nav_bar)

        # Barre de favoris optionnelle
        self.bookmarks_bar = QWidget(central)
        self.bookmarks_bar.setObjectName("BookmarksBar")
        self.bookmarks_bar_layout = QHBoxLayout(self.bookmarks_bar)
        self.bookmarks_bar_layout.setContentsMargins(8, 3, 8, 3)
        self.bookmarks_bar_layout.setSpacing(6)
        self.bookmarks_bar.setVisible(cfg.show_bookmarks_bar)
        root_layout.addWidget(self.bookmarks_bar)
        self._refresh_bookmarks_bar()

        # Corps principal : Rail d'espaces Opera (gauche) | Panneau latéral + Zone web
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        self._central = central
        self.workspace_rail = WorkspaceRail(central)
        self.workspace_rail.set_workspaces(self._workspaces, self._active_workspace_id)
        self.workspace_rail.set_panels(self._panels)
        self.workspace_rail.setVisible(not self.is_private)
        body_row.addWidget(self.workspace_rail)

        # Splitter principal : Panneau latéral | Zone de navigation (+ DevTools)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, central)

        self.sidebar = SidebarPanel(
            self.storage,
            get_current_url=self.current_url,
            parent=self.main_splitter,
        )
        self.sidebar.setVisible(cfg.sidebar_visible)
        self.sidebar.setMinimumWidth(240)
        self.sidebar.setMaximumWidth(520)
        self.main_splitter.addWidget(self.sidebar)

        # Splitter vertical pour onglets + DevTools en bas
        self.content_splitter = QSplitter(Qt.Orientation.Vertical, self.main_splitter)

        browser_container = QWidget(self.content_splitter)
        bc_layout = QVBoxLayout(browser_container)
        bc_layout.setContentsMargins(0, 0, 0, 0)
        bc_layout.setSpacing(0)

        # Pile de TabManagers (1 TabManager + 1 profil cookies isolé par espace)
        self.workspace_stack = QStackedWidget(browser_container)
        bc_layout.addWidget(self.workspace_stack, 1)

        # Initialiser le TabManager de l'espace actif
        active_tm = self._ensure_workspace_tab_manager(self._active_workspace_id)
        self.workspace_stack.setCurrentWidget(active_tm)

        self.find_bar = FindBar(browser_container)
        bc_layout.addWidget(self.find_bar)

        self.content_splitter.addWidget(browser_container)
        self.main_splitter.addWidget(self.content_splitter)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setSizes([cfg.sidebar_width, 980])

        body_row.addWidget(self.main_splitter, 1)
        root_layout.addLayout(body_row, 1)
        self.setCentralWidget(central)

        # Panneau web coulissant (par-dessus le navigateur, à gauche)
        self.web_panel = SlidingWebPanel(
            central,
            popup_factory=lambda _wt: self.open_new_tab(""),
            panel_width=cfg.panel_width,
            webgl_enabled=self.webgl_enabled,
            webgl_policy=self.is_webgl_allowed_for_url,
            password_manager_enabled=self.password_vault is not None,
        )
        self.web_panel.view_created.connect(self._wire_password_manager)
        self._panel_escape = QShortcut(QKeySequence("Esc"), self)
        self._panel_escape.setEnabled(False)
        self._panel_escape.activated.connect(self.close_web_panel)

        # Barre d'état
        status_bar = QStatusBar(self)
        self.workspace_status_label = QLabel("", self)
        self.zoom_label = QLabel("100%", self)
        self.status_plugin_label = QLabel("", self)
        status_bar.addPermanentWidget(self.workspace_status_label)
        status_bar.addPermanentWidget(self.status_plugin_label)
        status_bar.addPermanentWidget(self.zoom_label)
        self.setStatusBar(status_bar)
        self._update_workspace_status_badge()

    def _connect_signals(self) -> None:
        # NavigationBar
        self.nav_bar.back_requested.connect(self.go_back)
        self.nav_bar.forward_requested.connect(self.go_forward)
        self.nav_bar.reload_or_stop_requested.connect(self.reload_or_stop)
        self.nav_bar.home_requested.connect(self.go_home)
        self.nav_bar.navigate_requested.connect(self.navigate_omnibox)
        self.nav_bar.bookmark_toggle_requested.connect(self.toggle_bookmark)
        self.nav_bar.shield_toggle_global_requested.connect(self.toggle_shield_global)
        self.nav_bar.shield_toggle_site_requested.connect(self.toggle_shield_for_site)
        self.nav_bar.sidebar_toggle_requested.connect(self.toggle_sidebar)
        self.nav_bar.tab_layout_toggle_requested.connect(self.toggle_tab_layout)
        self.nav_bar.command_palette_requested.connect(self.open_command_palette)
        self.nav_bar.reader_mode_requested.connect(lambda: self.trigger_plugin("reader_mode"))
        self.nav_bar.new_tab_requested.connect(lambda: self.open_new_tab())
        self.nav_bar.new_window_requested.connect(lambda: self._open_another_window(False))
        self.nav_bar.new_private_window_requested.connect(lambda: self._open_another_window(True))
        self.nav_bar.history_requested.connect(lambda: self.open_new_tab("arcanum://history"))
        self.nav_bar.bookmarks_page_requested.connect(
            lambda: self.open_new_tab("arcanum://bookmarks")
        )
        self.nav_bar.downloads_requested.connect(self.show_downloads_panel)
        self.nav_bar.extensions_requested.connect(self.open_extensions)
        self.nav_bar.password_manager_requested.connect(self.open_password_manager)
        self.nav_bar.clear_cookies_requested.connect(self.open_clear_cookies_dialog)
        self.nav_bar.page_scraper_requested.connect(self.open_page_scraper)
        self.nav_bar.video_downloader_requested.connect(self.open_video_downloader)
        self.nav_bar.devtools_requested.connect(self.toggle_devtools)
        self.nav_bar.settings_requested.connect(self.open_settings)
        self.nav_bar.about_requested.connect(lambda: self.open_new_tab("arcanum://about"))

        # WorkspaceRail (barre gauche façon Opera)
        self.workspace_rail.workspace_selected.connect(self.switch_workspace)
        self.workspace_rail.workspace_added.connect(self.add_workspace)
        self.workspace_rail.workspace_updated.connect(self.update_workspace)
        self.workspace_rail.workspace_deleted.connect(self.delete_workspace)
        self.workspace_rail.workspace_clear_cookies_requested.connect(
            self.open_clear_cookies_dialog_for_workspace
        )
        self.workspace_rail.panel_selected.connect(self.toggle_panel)
        self.workspace_rail.panel_added.connect(self.add_panel)
        self.workspace_rail.panel_updated.connect(self.update_panel)
        self.workspace_rail.panel_deleted.connect(self.delete_panel)
        self.web_panel.closed.connect(self._on_web_panel_closed)
        self.web_panel.width_changed.connect(
            lambda w: self.config_manager.set("panel_width", w)
        )
        self.web_panel.open_in_tab_requested.connect(self._open_panel_url_in_tab)
        self.workspace_rail.sidebar_requested.connect(self.toggle_sidebar)
        self.workspace_rail.extensions_requested.connect(self.open_extensions)
        self.workspace_rail.settings_requested.connect(self.open_settings)

        # FindBar
        self.find_bar.search_requested.connect(self._on_find_in_page)
        self.find_bar.closed.connect(self._on_find_closed)

        # Sidebar & Téléchargements
        self.sidebar.open_url_requested.connect(self.navigate_current)
        self.download_manager.downloads_changed.connect(self.sidebar.refresh_downloads)
        self.download_manager.status_message.connect(
            lambda msg: self.statusBar().showMessage(msg, 4000)
        )

    def _setup_shortcuts(self) -> None:
        bindings: dict[str, Callable[[], None]] = {
            "tab.new": lambda: self.open_new_tab(),
            "tab.close": self.close_current_tab,
            "tab.reopen": self.reopen_closed_tab,
            "tab.next": lambda: self.tab_manager.next_tab(),
            "tab.prev": lambda: self.tab_manager.prev_tab(),
            "tab.toggle_layout": self.toggle_tab_layout,
            "window.new": lambda: self._open_another_window(False),
            "window.private": lambda: self._open_another_window(True),
            "nav.focus_omnibox": self.nav_bar.focus_omnibox,
            "nav.back": self.go_back,
            "nav.forward": self.go_forward,
            "nav.reload": self.reload_or_stop,
            "nav.reload_alt": self.reload_or_stop,
            "nav.home": self.go_home,
            "tool.command_palette": self.open_command_palette,
            "tool.find": self.find_bar.open_bar,
            "tool.bookmark": self.toggle_bookmark,
            "tool.sidebar": self.toggle_sidebar,
            "tool.history": lambda: self.open_new_tab("arcanum://history"),
            "tool.downloads": self.show_downloads_panel,
            "tool.extensions": self.open_extensions,
            "tool.clear_cookies": self.open_clear_cookies_dialog,
            "tool.page_scraper": self.open_page_scraper,
            "tool.video_downloader": self.open_video_downloader,
            "tool.devtools": self.toggle_devtools,
            "tool.settings": self.open_settings,
            "view.zoom_in": self.zoom_in,
            "view.zoom_out": self.zoom_out,
            "view.zoom_reset": self.zoom_reset,
            "view.fullscreen": self.toggle_fullscreen,
            "plugin.reader_mode": lambda: self.trigger_plugin("reader_mode"),
            "plugin.dark_web": lambda: self.trigger_plugin("dark_web"),
        }
        for action_id, callback in bindings.items():
            key_seq = SHORTCUT_MAP.get(action_id)
            if not key_seq:
                continue
            sc = QShortcut(QKeySequence(key_seq), self)
            sc.activated.connect(callback)
            self._shortcuts.append(sc)

    def _init_plugins(self) -> None:
        ctx = PluginContext(
            open_tab=lambda url: self.open_new_tab(url),
            get_current_url=self.current_url,
            run_javascript=self.run_js_in_current_tab,
            show_status_message=lambda msg, ms: self.statusBar().showMessage(msg, ms),
            register_command=self._register_plugin_command,
            unregister_commands=self.plugin_manager.unregister_commands,
            event_bus=self.event_bus,
            config_manager=self.config_manager,
            storage_manager=self.storage,
        )
        self.plugin_manager.set_context(ctx)
        self.plugin_manager.discover_builtin_plugins()
        self.plugin_manager.discover_user_plugins()
        self.plugin_manager.enable_configured(self.config_manager.config.enabled_plugins)

    def _register_plugin_command(self, cmd: PluginCommand) -> None:
        plugin_id = cmd.id.split(".", 1)[0]
        self.plugin_manager.register_command(plugin_id, cmd)

    def _open_initial_tabs(self, initial_urls: list[str] | None) -> None:
        if initial_urls:
            for idx, url in enumerate(initial_urls):
                self.open_new_tab(url, switch=(idx == 0))
            return

        if not self.is_private and self.config_manager.config.restore_session:
            saved = self.storage.load_session()
            if saved:
                valid_ws_ids = {ws.id for ws in self._workspaces}
                active_ws_id = self._active_workspace_id
                active_view_per_ws: dict[str, ArcanumWebView] = {}

                for tab in saved:
                    ws_id = tab.workspace_id if tab.workspace_id in valid_ws_ids else self._workspaces[0].id
                    tm = self._ensure_workspace_tab_manager(ws_id)
                    gid = ""
                    if tab.group_id:
                        grp = tm.create_group(
                            tab.group_name or "Îlot",
                            tab.group_color or "#6366F1",
                            group_id=tab.group_id,
                            collapsed=tab.group_collapsed,
                        )
                        gid = grp.id
                    new_view = tm.add_tab(
                        tab.url,
                        switch=False,
                        pinned=tab.pinned,
                        lazy=not tab.is_active,
                        initial_title=tab.title,
                        group_id=gid,
                    )
                    if tab.is_active:
                        active_ws_id = ws_id
                        active_view_per_ws[ws_id] = new_view

                self._active_workspace_id = active_ws_id
                for ws_id, tm in self._workspace_tab_managers.items():
                    if tm.count() > 0:
                        active_view = active_view_per_ws.get(ws_id)
                        views = tm.views()
                        tm.set_current_index(views.index(active_view) if active_view in views else 0)
                self.switch_workspace(active_ws_id)
                return

        self.open_new_tab(self.config_manager.config.homepage, switch=True)

    # ------------------------------------------------------------------ #
    # Gestion des espaces de travail (Workspaces façon Opera)             #
    # ------------------------------------------------------------------ #
    def _update_workspace_status_badge(self) -> None:
        if self.is_private:
            self.workspace_status_label.setText("Privé (hors disque)")
            return
        ws = self.active_workspace
        self.workspace_status_label.setText(f"Espace : {ws.name} (cookies isolés)")

    def _save_workspaces_config(self) -> None:
        if self.is_private:
            return
        self.config_manager.update(
            workspaces=[ws.to_dict() for ws in self._workspaces],
            active_workspace_id=self._active_workspace_id,
        )

    # ------------------------------------------------------------------ #
    # Pages rapides : panneaux web coulissants                            #
    # ------------------------------------------------------------------ #
    def _load_panels(self) -> list[PanelSpec]:
        if self.is_private:
            return []
        raw = self.config_manager.config.web_panels
        panels = [PanelSpec.from_dict(item) for item in raw if isinstance(item, dict)]
        return [p for p in panels if p.url]

    def _save_panels(self) -> None:
        if not self.is_private:
            self.config_manager.set("web_panels", [p.to_dict() for p in self._panels])

    def _panel_profile(self) -> QWebEngineProfile:
        profile = self._get_workspace_profile("panels")
        self._wire_profile_hooks(profile)
        return profile

    def _panel_anchor(self) -> tuple[int, int, int]:
        top = self.main_splitter.mapTo(self._central, QPoint(0, 0)).y()
        left = self.workspace_rail.geometry().right() + 1 if self.workspace_rail.isVisible() else 0
        return left, top, max(120, self._central.height() - top)

    def toggle_panel(self, panel_id: str) -> None:
        """Ouvre (ou ferme) le panneau coulissant d'une page rapide."""
        spec = next((p for p in self._panels if p.id == panel_id), None)
        if spec is None:
            return
        if self.web_panel.is_open() and self.web_panel.current_panel_id() == panel_id:
            self.close_web_panel()
            return
        self.web_panel.set_panel_width(self.config_manager.config.panel_width)
        self.web_panel.open_panel(spec, self._panel_profile(), self._panel_anchor())
        self.workspace_rail.set_active_panel(panel_id)
        self._panel_escape.setEnabled(True)

    def close_web_panel(self) -> None:
        self.web_panel.close_panel()

    def _on_web_panel_closed(self) -> None:
        self.workspace_rail.set_active_panel("")
        self._panel_escape.setEnabled(False)

    def _open_panel_url_in_tab(self, url: str) -> None:
        self.close_web_panel()
        if url:
            self.open_new_tab(url)

    def _import_panel_icon(self, spec: PanelSpec) -> PanelSpec:
        """Copie le logo choisi dans le profil Arcanum pour qu'il reste disponible."""
        if not spec.icon_path:
            return spec
        source = Path(spec.icon_path)
        icons_dir = self.config_manager.data_dir / "panel_icons"
        if not source.is_file() or icons_dir in source.parents:
            return spec
        icons_dir.mkdir(parents=True, exist_ok=True)
        dest = icons_dir / f"{spec.id}{source.suffix.lower()}"
        shutil.copy2(source, dest)
        return replace(spec, icon_path=str(dest))

    def add_panel(self, spec: PanelSpec) -> None:
        spec = self._import_panel_icon(spec)
        self._panels.append(spec)
        self.workspace_rail.set_panels(self._panels, self.web_panel.current_panel_id())
        self._save_panels()
        self.toggle_panel(spec.id)

    def update_panel(self, spec: PanelSpec) -> None:
        spec = self._import_panel_icon(spec)
        self._panels = [spec if p.id == spec.id else p for p in self._panels]
        self.web_panel.update_spec(spec)
        active = self.web_panel.current_panel_id() if self.web_panel.is_open() else ""
        self.workspace_rail.set_panels(self._panels, active)
        self._save_panels()

    def delete_panel(self, panel_id: str) -> None:
        self._panels = [p for p in self._panels if p.id != panel_id]
        self.web_panel.remove_panel(panel_id)
        self.workspace_rail.set_panels(self._panels, "")
        self._save_panels()

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if hasattr(self, "nav_bar") and self.nav_bar.omnibox.hasFocus():
            self.nav_bar.omnibox.clearFocus()
        super().mousePressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        if hasattr(self, "web_panel") and self.web_panel.is_open():
            self.web_panel.set_anchor(*self._panel_anchor())

    def switch_workspace(self, workspace_id: str) -> None:
        """Bascule instantanément vers un espace et son profil de cookies isolé."""
        if not any(ws.id == workspace_id for ws in self._workspaces):
            return
        self._active_workspace_id = workspace_id
        tm = self._ensure_workspace_tab_manager(workspace_id)
        if tm.count() == 0:
            tm.add_tab(self.config_manager.config.homepage, switch=True)
        self.workspace_stack.setCurrentWidget(tm)
        self.workspace_rail.set_active_workspace(workspace_id)
        self._update_workspace_status_badge()
        if not self.is_private:
            self.config_manager.set("active_workspace_id", workspace_id)
        self._on_current_tab_changed(tm.current_view())

    def add_workspace(self, spec: WorkspaceSpec) -> None:
        """Ajoute un nouvel espace personnalisé avec son propre jeu de cookies."""
        self._workspaces.append(spec)
        self.workspace_rail.set_workspaces(self._workspaces, spec.id)
        self._save_workspaces_config()
        self.switch_workspace(spec.id)
        self.statusBar().showMessage(
            f"Espace « {spec.name} » créé avec ses propres cookies isolés.", 3500
        )

    def update_workspace(self, spec: WorkspaceSpec) -> None:
        """Met à jour le nom, l'icône ou la couleur d'un espace existant."""
        self._workspaces = [spec if w.id == spec.id else w for w in self._workspaces]
        self.workspace_rail.set_workspaces(self._workspaces, self._active_workspace_id)
        self._save_workspaces_config()
        self._update_workspace_status_badge()
        view = self.current_view()
        if view is not None:
            self._update_window_title(view.title())

    def delete_workspace(self, workspace_id: str) -> None:
        """Supprime un espace (s'il en reste au moins un autre)."""
        if len(self._workspaces) <= 1:
            return
        self._workspaces = [w for w in self._workspaces if w.id != workspace_id]
        tm = self._workspace_tab_managers.pop(workspace_id, None)
        if tm is not None:
            self.workspace_stack.removeWidget(tm)
            tm.deleteLater()
        if self._active_workspace_id == workspace_id:
            self._active_workspace_id = self._workspaces[0].id
        self.workspace_rail.set_workspaces(self._workspaces, self._active_workspace_id)
        self._save_workspaces_config()
        self.switch_workspace(self._active_workspace_id)

    def _on_workspace_tabs_closed(self, workspace_id: str) -> None:
        # Si tous les onglets de tous les espaces sont fermés -> fermer la fenêtre
        if all(tm.count() == 0 for tm in self._workspace_tab_managers.values()):
            self.close()
            return
        # Sinon, rouvrir un nouvel onglet dans l'espace actif
        if workspace_id == self._active_workspace_id:
            self.open_new_tab(self.config_manager.config.homepage, switch=True)

    # ------------------------------------------------------------------ #
    # Connexion des vues web                                              #
    # ------------------------------------------------------------------ #
    def _wire_web_view(self, view: ArcanumWebView) -> None:
        view.urlChanged.connect(lambda qurl, v=view: self._on_view_url_changed(v, qurl))
        view.titleChanged.connect(lambda title, v=view: self._on_view_title_changed(v, title))
        view.loadStarted.connect(lambda v=view: self._on_view_load_started(v))
        view.loadProgress.connect(lambda p, v=view: self._on_view_load_progress(v, p))
        view.loadFinished.connect(lambda ok, v=view: self._on_view_load_finished(v, ok))
        view.link_hovered.connect(self._on_link_hovered)
        view.blocked_count_changed.connect(
            lambda _count, v=view: (
                self._shield_ui_timer.start()
                if (v is self.current_view() and not self._shield_ui_timer.isActive())
                else None
            )
        )
        view.inspect_element_requested.connect(lambda v: self.open_devtools_for(v))
        view.internal_search_requested.connect(
            lambda query, v=view: self._navigate_view_from_query(v, query)
        )
        view.main_navigation_starting.connect(self._on_view_main_navigation_starting)
        self._wire_password_manager(view)
        view.renderer_crashed.connect(self._on_view_renderer_crashed)
        view.toggle_site_webgl_requested.connect(self.toggle_webgl_for_host)
        if hasattr(view, "open_link_in_new_window_requested"):
            view.open_link_in_new_window_requested.connect(
                lambda qurl: self._open_url_in_new_window(qurl.toString())
            )
        view.page().findTextFinished.connect(self._on_find_result)

    def _open_url_in_new_window(self, url: str) -> None:
        if self._on_new_window is not None:
            try:
                self._on_new_window(self.is_private, [url])
            except TypeError:
                win = self._on_new_window(self.is_private)
                if win is not None and hasattr(win, "navigate_current"):
                    win.navigate_current(url)

    def _wire_password_manager(self, view: ArcanumWebView) -> None:
        if self.password_vault is None:
            return
        view.credentials_submitted.connect(
            lambda origin, username, password, v=view: self._on_credentials_submitted(
                v, origin, username, password
            )
        )
        view.password_field_focused.connect(
            lambda origin, v=view: self._offer_saved_credentials(v, origin)
        )

    def _offer_saved_credentials(self, view: ArcanumWebView, origin: str) -> None:
        vault = self.password_vault
        secure_origin = normalize_secure_origin(origin)
        if (
            vault is None
            or not vault.unlocked
            or not secure_origin
            or secure_origin != normalize_secure_origin(view.url().toString())
        ):
            return
        entries = vault.entries_for_origin(secure_origin)
        if not entries:
            return
        view_id = id(view)
        if view_id in self._password_suggestion_pending:
            return
        self._password_suggestion_pending.add(view_id)
        try:
            username, accepted = QInputDialog.getItem(
                self,
                "Identifiants enregistrés",
                f"Utiliser un mot de passe enregistré pour {secure_origin} ?",
                [entry.username for entry in entries],
                0,
                False,
            )
        finally:
            self._password_suggestion_pending.discard(view_id)
        if not accepted:
            return
        selected = next((entry for entry in entries if entry.username == username), None)
        if selected is None:
            return
        self._password_suggestion_pending.add(view_id)
        self._windows_hello_verifier.request_verification(
            int(self.winId()),
            f"Confirmez votre identité pour remplir les identifiants de {secure_origin}.",
            lambda verified, message, v=view, entry=selected, org=secure_origin, key=view_id: (
                self._finish_credential_autofill(v, entry, org, key, verified, message)
            ),
        )

    def _finish_credential_autofill(
        self,
        view: ArcanumWebView,
        entry: PasswordEntry,
        origin: str,
        view_id: int,
        verified: bool,
        message: str,
    ) -> None:
        self._password_suggestion_pending.discard(view_id)
        if not verified:
            if message:
                self.statusBar().showMessage(message, 5000)
            return
        if (
            self.password_vault is None
            or not self.password_vault.unlocked
            or normalize_secure_origin(view.url().toString()) != origin
        ):
            return
        view.autofill_credentials(entry.username, entry.password)
        self.statusBar().showMessage("Identifiants remplis après vérification Windows Hello.", 3500)

    def is_webgl_allowed_for_url(self, url_str: str) -> bool:
        """Détermine si WebGL doit être activé pour ``url_str`` selon la politique par site."""
        if not self.webgl_enabled:
            return False
        return not is_host_webgl_disabled(
            url_str,
            self.config_manager.config.webgl_disabled_hosts,
        )

    def toggle_webgl_for_host(self, host: str) -> None:
        """Active ou désactive WebGL pour un domaine donné et recharge les onglets concernés."""
        norm = normalize_webgl_host(host)
        if not norm:
            return
        current = list(self.config_manager.config.webgl_disabled_hosts)
        if is_host_webgl_disabled(norm, current):
            updated = [
                h for h in current if not (norm == h or norm.endswith(f".{h}") or h == norm)
            ]
            enabled_now = True
        else:
            updated = sanitize_webgl_disabled_hosts([*current, norm])
            enabled_now = False
        self.config_manager.set("webgl_disabled_hosts", updated)
        for v in self._all_web_views():
            v_url = v.url().toString()
            v.apply_webgl_policy_for_url(v_url)
            if extract_recoverable_host(v_url) == norm:
                v.reload()
        state_txt = "réactivé" if enabled_now else "désactivé"
        self.statusBar().showMessage(f"WebGL {state_txt} pour {norm}.", 4500)

    def _all_web_views(self) -> list[ArcanumWebView]:
        views: list[ArcanumWebView] = []
        for tm in self._workspace_tab_managers.values():
            views.extend(tm.views())
        if hasattr(self, "web_panel"):
            views.extend(self.web_panel.views())
        return views

    def _on_view_main_navigation_starting(self, _view: ArcanumWebView, url_str: str) -> None:
        if not self.is_private and self._crash_journal is not None:
            self._crash_journal.record_navigation(url_str)
        if not self.is_private and extract_recoverable_host(url_str):
            self._session_snapshot_timer.start()

    def _on_view_renderer_crashed(
        self,
        view: ArcanumWebView,
        _status: object,
        _exit_code: int,
    ) -> None:
        """Récupère automatiquement un onglet dont le processus renderer Chromium a planté."""
        failed_url = view.last_navigated_url()
        host = extract_recoverable_host(failed_url)
        already_disabled = bool(
            host and is_host_webgl_disabled(host, self.config_manager.config.webgl_disabled_hosts)
        )
        attempts = self._renderer_recovery_attempts.get(host or failed_url, 0)

        if host and self.webgl_enabled and not already_disabled and attempts == 0:
            self._renderer_recovery_attempts[host] = 1
            updated = sanitize_webgl_disabled_hosts(
                [*self.config_manager.config.webgl_disabled_hosts, host]
            )
            self.config_manager.set("webgl_disabled_hosts", updated)
            view.apply_webgl_policy_for_url(failed_url)
            self.statusBar().showMessage(
                f"Crash détecté sur {host} — rechargement automatique sans WebGL.",
                6000,
            )
            QTimer.singleShot(120, lambda v=view, u=failed_url: v.load(QUrl(u)))
            return

        self._renderer_recovery_attempts[host or failed_url] = attempts + 1
        view.show_crash_recovery_fallback(failed_url)
        label = host or failed_url or "cet onglet"
        self.statusBar().showMessage(
            f"Plantages répétés sur {label} — rechargement automatique suspendu.",
            6000,
        )

    def current_view(self) -> ArcanumWebView | None:
        """Vue web active dans la fenêtre."""
        return self.tab_manager.current_view()

    def current_url(self) -> str:
        """URL de l'onglet actif."""
        view = self.current_view()
        return view.url().toString() if view else ""

    def _on_current_tab_changed(self, view: ArcanumWebView | None) -> None:
        if view is None:
            return
        url = view.url().toString()
        self.nav_bar.set_url(url)
        self.nav_bar.set_navigation_state(
            can_back=view.history().canGoBack(),
            can_forward=view.history().canGoForward(),
        )
        self.nav_bar.set_bookmarked(self.storage.is_bookmarked(url))
        self.zoom_label.setText(f"{int(round(view.zoomFactor() * 100))}%")
        self._update_window_title(view.title())
        self._sync_shield_ui()
        if self._devtools_view is not None and self._devtools_view.isVisible():
            view.page().setDevToolsPage(self._devtools_view.page())
        self.event_bus.emit(Event.TAB_CHANGED, url=url)

    def _on_view_url_changed(self, view: ArcanumWebView, qurl: QUrl) -> None:
        url = qurl.toString()
        if view is self.current_view():
            if not self.is_private and self._crash_journal is not None:
                self._crash_journal.record_navigation(url)
            if not self.is_private:
                self._session_snapshot_timer.start()
            self.nav_bar.set_url(url)
            self.nav_bar.set_navigation_state(
                can_back=view.history().canGoBack(),
                can_forward=view.history().canGoForward(),
            )
            self.nav_bar.set_bookmarked(self.storage.is_bookmarked(url))
            self._sync_shield_ui()
            self.plugin_manager.notify_url_changed(url)
            self.event_bus.emit(Event.URL_CHANGED, url=url)

    def _on_view_title_changed(self, view: ArcanumWebView, title: str) -> None:
        if view is self.current_view():
            self._update_window_title(title)
            self.event_bus.emit(Event.TITLE_CHANGED, title=title)

    def _on_view_load_started(self, view: ArcanumWebView) -> None:
        if view is self.current_view():
            self.nav_bar.set_loading(True, 10)

    def _on_view_load_progress(self, view: ArcanumWebView, progress: int) -> None:
        if view is self.current_view():
            self.nav_bar.set_loading(progress < 100, progress)

    def _on_view_load_finished(self, view: ArcanumWebView, ok: bool) -> None:
        url = view.url().toString()
        title = view.title()
        if ok and view.url().scheme() == "arcanum" and view.url().host() == "newtab":
            QTimer.singleShot(0, lambda v=view: self._focus_newtab_search(v))

        if not self.is_private and ok and url and not url.startswith("arcanum://"):
            self.storage.add_history(url, title)
            if self.sidebar.isVisible():
                self.sidebar.refresh_history()
            self.event_bus.emit(Event.HISTORY_UPDATED, url=url, title=title)

        if view is self.current_view():
            self.nav_bar.set_loading(False, 100)
            self.nav_bar.set_navigation_state(
                can_back=view.history().canGoBack(),
                can_forward=view.history().canGoForward(),
            )
            self.plugin_manager.notify_page_loaded(url, ok)
            self.event_bus.emit(Event.PAGE_LOADED, url=url, ok=ok)

    def _on_credentials_submitted(
        self,
        view: ArcanumWebView,
        origin: str,
        username: str,
        password: str,
    ) -> None:
        vault = self.password_vault
        secure_origin = normalize_secure_origin(origin)
        if (
            vault is None
            or not secure_origin
            or not username.strip()
            or not password
            or secure_origin != normalize_secure_origin(view.url().toString())
        ):
            return
        clean_username = username.strip()
        existing_entry = next(
            (
                entry
                for entry in vault.entries_for_origin(secure_origin)
                if entry.username == clean_username
            ),
            None,
        )
        if existing_entry is not None and existing_entry.password == password:
            return
        answer = QMessageBox.question(
            self,
            "Enregistrer le mot de passe ?",
            f"Enregistrer les identifiants de {clean_username} pour {secure_origin} ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if not vault.unlocked:
            dialog = PasswordManagerDialog(vault, self)
            if dialog.exec() != QDialog.DialogCode.Accepted or not vault.unlocked:
                return
        try:
            vault.save(secure_origin, username, password)
        except (PasswordVaultError, OSError) as exc:
            QMessageBox.warning(self, "Gestionnaire de mots de passe", str(exc))
            return
        self.statusBar().showMessage("Identifiants enregistrés dans le coffre chiffré.", 4500)

    def open_password_manager(self) -> None:
        if self.password_vault is None:
            return
        dialog = PasswordManagerDialog(self.password_vault, self)
        dialog.exec()

    def _focus_newtab_search(self, view: ArcanumWebView) -> None:
        if view is not self.current_view():
            return
        view.setFocus()
        view.page().runJavaScript(
            "document.querySelector('.search-box input')?.focus()",
            0,
        )

    def _on_link_hovered(self, url: str) -> None:
        if url:
            self.statusBar().showMessage(url)
        else:
            self.statusBar().clearMessage()

    def _update_window_title(self, page_title: str) -> None:
        if self.is_private:
            suffix = f"{APP_NAME} (Privé)"
        else:
            suffix = f"{APP_NAME} [{self.active_workspace.name}]"
        clean = page_title.strip()
        self.setWindowTitle(f"{clean} — {suffix}" if clean else suffix)

    # ------------------------------------------------------------------ #
    # Actions de navigation & onglets                                     #
    # ------------------------------------------------------------------ #
    def open_new_tab(self, url: str | None = None, *, switch: bool = True) -> ArcanumWebView:
        """Ouvre un nouvel onglet sur ``url`` (ou la page d'accueil configurée)."""
        target = url if url is not None else self.config_manager.config.homepage
        return self.tab_manager.add_tab(target, switch=switch)

    def close_current_tab(self) -> None:
        """Ferme l'onglet actif."""
        self.tab_manager.close_tab(self.tab_manager.current_index())

    def reopen_closed_tab(self) -> None:
        """Rouvre le dernier onglet fermé."""
        reopened = self.tab_manager.reopen_last_closed_tab()
        if reopened is None:
            self.statusBar().showMessage("Aucun onglet fermé à rouvrir.", 2500)

    def _on_all_tabs_closed(self) -> None:
        self.close()

    def _navigate_view_from_query(self, view: ArcanumWebView, raw_text: str) -> None:
        cfg = self.config_manager.config
        resolved = resolve_omnibox_input(
            raw_text,
            search_engine=cfg.search_engine,
            custom_search_url=cfg.custom_search_url,
        )
        view.load(QUrl(resolved))
        if view is self.current_view():
            self.nav_bar.set_url(resolved)
        view.setFocus()

    def navigate_omnibox(self, raw_text: str) -> None:
        """Résout une saisie Omnibox et navigue dans l'onglet actif."""
        cfg = self.config_manager.config
        resolved = resolve_omnibox_input(
            raw_text,
            search_engine=cfg.search_engine,
            custom_search_url=cfg.custom_search_url,
        )
        self.navigate_current(resolved)

    def navigate_current(self, url: str) -> None:
        """Charge ``url`` dans l'onglet actif."""
        view = self.current_view()
        if view is None:
            self.open_new_tab(url)
            return
        view.load(QUrl(url))
        self.nav_bar.set_url(url)
        view.setFocus()

    def go_back(self) -> None:
        view = self.current_view()
        if view and view.history().canGoBack():
            view.back()

    def go_forward(self) -> None:
        view = self.current_view()
        if view and view.history().canGoForward():
            view.forward()

    def reload_or_stop(self) -> None:
        view = self.current_view()
        if view is None:
            return
        if self.nav_bar._is_loading:
            view.stop()
        else:
            view.reload()

    def go_home(self) -> None:
        self.navigate_current(self.config_manager.config.homepage)

    def run_js_in_current_tab(self, script: str, callback=None) -> None:
        """Exécute un script JavaScript dans l'onglet actif (overload 3 args PySide6 6.x)."""
        view = self.current_view()
        if view is None:
            return
        if callback is not None:
            view.page().runJavaScript(script, 0, callback)
        else:
            view.page().runJavaScript(script, 0)

    # ------------------------------------------------------------------ #
    # Favoris, Shield, Recherche, Zoom, DevTools                          #
    # ------------------------------------------------------------------ #
    def toggle_bookmark(self) -> None:
        """Ajoute ou retire la page active des favoris."""
        view = self.current_view()
        if view is None:
            return
        url = view.url().toString()
        if not url or url.startswith("arcanum://"):
            self.statusBar().showMessage("Impossible d'ajouter une page interne en favori.", 2500)
            return
        if self.storage.is_bookmarked(url):
            self.storage.remove_bookmark(url)
            self.nav_bar.set_bookmarked(False)
            self.statusBar().showMessage("Retiré des favoris.", 2500)
        else:
            self.storage.add_bookmark(url, view.title() or url)
            self.nav_bar.set_bookmarked(True)
            self.statusBar().showMessage("Ajouté aux favoris !", 2500)
        self.sidebar.refresh_bookmarks()
        self._refresh_bookmarks_bar()
        self.event_bus.emit(Event.BOOKMARK_CHANGED, url=url)

    def _refresh_bookmarks_bar(self) -> None:
        while self.bookmarks_bar_layout.count():
            item = self.bookmarks_bar_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        bookmarks = self.storage.get_bookmarks()[:12]
        for bm in bookmarks:
            label = bm.title if len(bm.title) <= 22 else bm.title[:21] + "…"
            btn = QPushButton(label, self.bookmarks_bar)
            btn.setToolTip(bm.url)
            btn.clicked.connect(lambda _checked=False, u=bm.url: self.navigate_current(u))
            self.bookmarks_bar_layout.addWidget(btn)
        self.bookmarks_bar_layout.addStretch(1)

    def _flush_privacy_stats(self) -> None:
        """Écrit en lot les statistiques accumulées dans SQLite."""
        if self.is_private:
            self._pending_blocked_delta = 0
            self._pending_stripped_delta = 0
            return
        if self._pending_blocked_delta > 0:
            self.storage.increment_stat("trackers_blocked", self._pending_blocked_delta)
            self._pending_blocked_delta = 0
        if self._pending_stripped_delta > 0:
            self.storage.increment_stat("params_stripped", self._pending_stripped_delta)
            self._pending_stripped_delta = 0

    def _on_tracker_blocked_ui(self, request_url: str, first_party_url: str) -> None:
        if not self.is_private:
            self._pending_blocked_delta += 1
        fp_domain = extract_domain(first_party_url)
        matched = False
        for view in self.tab_manager.views():
            if fp_domain and extract_domain(view.url().toString()) == fp_domain:
                view.increment_blocked_count()
                matched = True
        if not matched and self.current_view() is not None:
            self.current_view().increment_blocked_count()
        self.event_bus.emit(Event.TRACKER_BLOCKED, url=request_url, site=first_party_url)

    def _on_params_stripped_ui(self, cleaned_url: str, count: int) -> None:
        if not self.is_private:
            self._pending_stripped_delta += count
        self.event_bus.emit(Event.PARAMS_STRIPPED, url=cleaned_url, count=count)

    def _on_media_stream_detected_ui(
        self, media_url: str, label: str, first_party_url: str
    ) -> None:
        fp_domain = extract_domain(first_party_url)
        matched = False
        for tm in self._workspace_tab_managers.values():
            for view in tm.views():
                if fp_domain and extract_domain(view.url().toString()) == fp_domain:
                    view.record_media_stream(media_url, label)
                    matched = True
        if not matched and self.current_view() is not None:
            self.current_view().record_media_stream(media_url, label)

    def _sync_shield_ui(self) -> None:
        view = self.current_view()
        url = view.url().toString() if view else ""
        blocked = view.blocked_count if view else 0
        self.nav_bar.set_shield_state(
            enabled=self.blocker.enabled,
            site_allowed=self.blocker.is_site_allowed(url),
            blocked_count=blocked,
        )

    def toggle_shield_global(self) -> None:
        """Active ou désactive Arcanum Shield globalement."""
        new_state = not self.blocker.enabled
        self.blocker.enabled = new_state
        self.config_manager.set("shield_enabled", new_state)
        self._sync_profile_scripts()
        self._sync_shield_ui()
        label = "activé" if new_state else "en pause"
        self.statusBar().showMessage(f"Arcanum Shield {label}.", 3000)

    def toggle_shield_for_site(self, domain: str) -> None:
        """Ajoute ou retire un domaine de la liste blanche Arcanum Shield."""
        if self.blocker.is_site_allowed(domain):
            self.blocker.disallow_site(domain)
            msg = f"Arcanum Shield réactivé sur {domain}."
        else:
            self.blocker.allow_site(domain)
            msg = f"Arcanum Shield mis en pause sur {domain}."
        self.config_manager.set("shield_allowlist", self.blocker.allowlist)
        self._sync_profile_scripts()
        self._sync_shield_ui()
        self.statusBar().showMessage(msg, 3000)
        view = self.current_view()
        if view is not None:
            view.reload()

    def _sync_profile_scripts(self) -> None:
        """Met à jour les scripts Arcanum Shield (dont YouTube), défilement fluide et extensions."""
        if self._on_sync_scripts is not None:
            self._on_sync_scripts()
        else:
            sync_shield_scripts_on_profile(self.profile, self.blocker)
            sync_smooth_scroll_on_profile(
                self.profile, enabled=self.config_manager.config.smooth_scrolling
            )
            self.extension_manager.sync_profile_scripts(self.profile)

    def _on_find_in_page(self, query: str, backward: bool, case_sensitive: bool) -> None:
        view = self.current_view()
        if view is None:
            return
        flags = QWebEnginePage.FindFlag(0)
        if backward:
            flags |= QWebEnginePage.FindFlag.FindBackward
        if case_sensitive:
            flags |= QWebEnginePage.FindFlag.FindCaseSensitively
        view.findText(query, flags)

    def _on_find_result(self, result: QWebEngineFindTextResult) -> None:
        self.find_bar.set_match_status(result.activeMatch(), result.numberOfMatches())

    def _on_find_closed(self) -> None:
        view = self.current_view()
        if view is not None:
            view.findText("")

    def zoom_in(self) -> None:
        view = self.current_view()
        if view:
            factor = view.zoom_in()
            self.zoom_label.setText(f"{int(round(factor * 100))}%")

    def zoom_out(self) -> None:
        view = self.current_view()
        if view:
            factor = view.zoom_out()
            self.zoom_label.setText(f"{int(round(factor * 100))}%")

    def zoom_reset(self) -> None:
        view = self.current_view()
        if view:
            factor = view.zoom_reset(self.config_manager.config.default_zoom)
            self.zoom_label.setText(f"{int(round(factor * 100))}%")

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def toggle_sidebar(self) -> None:
        currently_open = self.sidebar.isVisible() and (
            self._sidebar_anim is None or self._sidebar_target_visible
        )
        if self._sidebar_anim is not None:
            self._sidebar_anim.stop()
            self._sidebar_anim = None

        visible = not currently_open
        self._sidebar_target_visible = visible
        target_w = max(240, self.config_manager.config.sidebar_width)
        total_w = max(target_w + 200, sum(self.main_splitter.sizes()) or self.width())

        anim = QVariantAnimation(self)
        anim.setDuration(175)
        anim.setEasingCurve(QEasingCurve.Type.OutQuart)

        def _apply_width(val: object) -> None:
            w = int(val)
            self.sidebar.setMinimumWidth(0)
            self.sidebar.setMaximumWidth(max(0, w))
            self.main_splitter.setSizes([w, max(120, total_w - w)])

        if visible:
            start_w = self.sidebar.width() if self.sidebar.isVisible() else 0
            self.sidebar.refresh_all()
            self.sidebar.setMinimumWidth(0)
            self.sidebar.setMaximumWidth(start_w)
            self.sidebar.setVisible(True)
            anim.setStartValue(start_w)
            anim.setEndValue(target_w)
            anim.valueChanged.connect(_apply_width)

            def _finish_open() -> None:
                self.sidebar.setMinimumWidth(240)
                self.sidebar.setMaximumWidth(520)
                self.main_splitter.setSizes([target_w, max(120, total_w - target_w)])
                self._sidebar_anim = None

            anim.finished.connect(_finish_open)
        else:
            start_w = max(1, self.sidebar.width())
            anim.setStartValue(start_w)
            anim.setEndValue(0)
            anim.valueChanged.connect(_apply_width)

            def _finish_close() -> None:
                self.sidebar.setVisible(False)
                self.sidebar.setMinimumWidth(240)
                self.sidebar.setMaximumWidth(520)
                self._sidebar_anim = None

            anim.finished.connect(_finish_close)

        self._sidebar_anim = anim
        anim.start()
        self.config_manager.set("sidebar_visible", visible)

    def show_downloads_panel(self) -> None:
        self.sidebar.setVisible(True)
        self.sidebar.show_tab(2)

    def toggle_tab_layout(self) -> None:
        new_pos = self.tab_manager.toggle_tab_position()
        for tm in self._workspace_tab_managers.values():
            tm.set_tab_position(new_pos)
        self.config_manager.set("tab_position", new_pos)
        label = "verticale" if new_pos == "left" else "horizontale"
        self.statusBar().showMessage(f"Barre d'onglets basculée en mode {label}.", 2500)

    def open_devtools_for(self, view: ArcanumWebView) -> None:
        """Ouvre les outils développeur Chromium pour la vue indiquée."""
        if self._devtools_view is None:
            self._devtools_view = QWebEngineView(self.content_splitter)
            self._devtools_view.setMinimumHeight(200)
            self.content_splitter.addWidget(self._devtools_view)
        view.page().setDevToolsPage(self._devtools_view.page())
        self._devtools_view.setVisible(True)
        self.content_splitter.setSizes([520, 280])

    def toggle_devtools(self) -> None:
        """Affiche ou masque le panneau DevTools (F12)."""
        if self._devtools_view is not None and self._devtools_view.isVisible():
            self._devtools_view.setVisible(False)
            return
        view = self.current_view()
        if view is not None:
            self.open_devtools_for(view)

    def trigger_plugin(self, plugin_id: str) -> None:
        """Déclenche l'action principale d'un plugin par son identifiant."""
        if not self.plugin_manager.trigger_plugin(plugin_id):
            self.statusBar().showMessage(
                f"Le plugin '{plugin_id}' est désactivé (voir Préférences > Plugins).", 3500
            )

    # ------------------------------------------------------------------ #
    # Palette de commandes & Préférences                                  #
    # ------------------------------------------------------------------ #
    def open_command_palette(self) -> None:
        """Ouvre la palette de commandes (Ctrl+K)."""
        items: list[PaletteItem] = [
            PaletteItem("Nouvel onglet", "Onglets", "", lambda: self.open_new_tab(), "Ctrl+T"),
            PaletteItem("Fermer l'onglet actif", "Onglets", "", self.close_current_tab, "Ctrl+W"),
            PaletteItem(
                "Rouvrir l'onglet fermé", "Onglets", "", self.reopen_closed_tab, "Ctrl+Shift+T"
            ),
            PaletteItem(
                "Basculer onglets horizontaux / verticaux",
                "Interface",
                "",
                self.toggle_tab_layout,
                "Ctrl+Shift+V",
            ),
            PaletteItem(
                "Afficher / masquer le panneau latéral",
                "Interface",
                "",
                self.toggle_sidebar,
                "Ctrl+B",
            ),
            PaletteItem(
                "Nouvelle fenêtre privée",
                "Fenêtres",
                "Navigation sans historique ni cookies persistants",
                lambda: self._open_another_window(True),
                "Ctrl+Shift+N",
            ),
            PaletteItem(
                "Activer / mettre en pause Arcanum Shield",
                "Vie privée",
                "",
                self.toggle_shield_global,
            ),
            PaletteItem(
                "Clear Cookies / Reset des traqueurs",
                "Vie privée",
                "Effacer tous les cookies sauf les sites protégés",
                self.open_clear_cookies_dialog,
                "Ctrl+Shift+Delete",
            ),
            PaletteItem(
                "Page Scraper (Extraire les données de la page)",
                "Développeur",
                "HTML complet, CSS/JS, texte, liens, images, tableaux, sélecteur CSS",
                self.open_page_scraper,
                "Ctrl+Shift+S",
            ),
            PaletteItem(
                "Téléchargeur Vidéo intégré (yt-dlp)",
                "Médias",
                "Télécharger la vidéo ou n'importe quel flux (.m3u8, .mpd, .mp4) de la page",
                self.open_video_downloader,
                "Ctrl+Shift+Y",
            ),
            PaletteItem(
                "Ajouter / retirer des favoris", "Favoris", "", self.toggle_bookmark, "Ctrl+D"
            ),
            PaletteItem(
                "Rechercher dans la page", "Navigation", "", self.find_bar.open_bar, "Ctrl+F"
            ),
            PaletteItem("Outils développeur", "Développeur", "", self.toggle_devtools, "F12"),
            PaletteItem(
                "Gérer les extensions",
                "Extensions",
                "Installer WebExtensions (.zip / dossier), Userscripts (.user.js) ou plugins",
                self.open_extensions,
                "Ctrl+Shift+E",
            ),
            PaletteItem("Ouvrir les préférences", "Application", "", self.open_settings, "Ctrl+,"),
            PaletteItem(
                "Ouvrir l'historique",
                "Pages internes",
                "arcanum://history",
                lambda: self.open_new_tab("arcanum://history"),
                "Ctrl+H",
            ),
            PaletteItem(
                "Ouvrir les favoris",
                "Pages internes",
                "arcanum://bookmarks",
                lambda: self.open_new_tab("arcanum://bookmarks"),
            ),
            PaletteItem(
                "À propos d'Arcanum",
                "Pages internes",
                "arcanum://about",
                lambda: self.open_new_tab("arcanum://about"),
            ),
        ]

        # Changement rapide de thème
        for theme in self.theme_manager.list_themes():
            items.append(
                PaletteItem(
                    f"Thème : {theme.name}",
                    "Apparence",
                    "Sombre" if theme.is_dark else "Clair",
                    lambda tid=theme.id: self._switch_theme(tid),
                )
            )

        # Commandes des plugins actifs
        for cmd in self.plugin_manager.get_all_commands():
            items.append(
                PaletteItem(cmd.title, cmd.category, "", cmd.callback, cmd.shortcut)
            )

        # Onglets ouverts
        for idx, view in enumerate(self.tab_manager.views()):
            items.append(
                PaletteItem(
                    view.title() or "Nouvel onglet",
                    "Onglet ouvert",
                    view.url().toString(),
                    lambda i=idx: self.tab_manager.set_current_index(i),
                )
            )

        # Favoris
        for bm in self.storage.get_bookmarks()[:30]:
            items.append(
                PaletteItem(
                    bm.title,
                    "Favori",
                    bm.url,
                    lambda u=bm.url: self.navigate_current(u),
                )
            )

        dialog = CommandPalette(items, parent=self)
        dialog.exec()

    def _switch_theme(self, theme_id: str) -> None:
        self.config_manager.set("theme", theme_id)
        self.apply_theme()
        self.event_bus.emit(Event.THEME_CHANGED, theme_id=theme_id)

    def open_clear_cookies_dialog(self) -> None:
        """Affiche le pop-up de nettoyage des cookies pour l'espace actif."""
        self.open_clear_cookies_dialog_for_workspace(self._active_workspace_id)

    def open_clear_cookies_dialog_for_workspace(self, workspace_id: str) -> None:
        """Affiche le pop-up de sélection des sites à conserver pour un espace précis."""
        tm = self._ensure_workspace_tab_manager(workspace_id)
        ws_profile = tm.profile
        ws_cookie_mgr: CookieManager = getattr(
            ws_profile, "_arcanum_cookie_manager", self._default_cookie_manager
        )
        ws_name = next((w.name for w in self._workspaces if w.id == workspace_id), workspace_id)

        extra_sites: list[str] = []
        for view in tm.views():
            dom = extract_domain(view.url().toString())
            if dom:
                extra_sites.append(dom)
        for entry in self.storage.get_history(limit=40):
            dom = extract_domain(entry.url)
            if dom:
                extra_sites.append(dom)

        dialog = ClearCookiesDialog(
            domain_cookie_counts=ws_cookie_mgr.domain_counts(),
            remembered_keep_sites=self.config_manager.config.cookie_keep_sites,
            extra_sites=extra_sites,
            parent=self,
        )
        dialog.setWindowTitle(f"Clear Cookies & Traqueurs ({ws_name}) — Arcanum")
        if dialog.exec() != ClearCookiesDialog.DialogCode.Accepted:
            return

        keep_sites = dialog.selected_keep_sites()
        self.config_manager.set("cookie_keep_sites", keep_sites)

        removed, kept = ws_cookie_mgr.clear_except(
            keep_sites,
            clear_http_cache=dialog.should_clear_cache(),
        )

        if dialog.should_clear_dom_storage():
            clear_js = "try { localStorage.clear(); sessionStorage.clear(); } catch (_) {}"
            for view in tm.views():
                url = view.url().toString()
                dom = extract_domain(url)
                if dom and not domain_matches_keep_list(dom, keep_sites):
                    view.page().runJavaScript(clear_js, 0)

        self.statusBar().showMessage(
            f"Reset [{ws_name}] : {removed} cookie(s)/traqueur(s) effacé(s), "
            f"{kept} conservé(s) ({len(keep_sites)} site(s) protégé(s)).",
            5000,
        )

    def open_page_scraper(self) -> None:
        """Ouvre le Page Scraper sur l'onglet actif (Ctrl+Shift+S)."""
        dialog = PageScraperDialog(
            run_js=self.run_js_in_current_tab,
            page_url=self.current_url(),
            parent=self,
        )
        dialog.exec()

    def open_video_downloader(self) -> None:
        """Ouvre le téléchargeur vidéo intégré yt-dlp + flux détectés (Ctrl+Shift+Y)."""
        view = self.current_view()
        sniffed = view.sniffed_streams() if view is not None else []
        dialog = VideoDownloaderDialog(
            page_url=self.current_url(),
            sniffed_streams=sniffed,
            default_output_dir=self.config_manager.config.download_dir,
            user_agent=self.profile.httpUserAgent(),
            run_js=self.run_js_in_current_tab,
            export_cookies_netscape=self.cookie_manager.export_netscape_cookies,
            parent=self,
        )
        dialog.exec()

    def open_extensions(self) -> None:
        """Ouvre le Gestionnaire d'Extensions (Ctrl+Shift+E)."""
        dialog = ExtensionsDialog(
            self.extension_manager,
            self.plugin_manager,
            self.config_manager,
            parent=self,
        )
        dialog.extensions_changed.connect(self._on_extensions_changed)
        dialog.exec()

    def _on_extensions_changed(self) -> None:
        self._sync_profile_scripts()
        self.statusBar().showMessage(
            "Extensions mises à jour. Actualisez la page pour appliquer les nouveaux scripts.",
            3500,
        )

    def open_settings(self) -> None:
        """Ouvre le dialogue de préférences."""
        dialog = SettingsDialog(
            self.config_manager,
            self.theme_manager,
            self.storage,
            self.blocker,
            self.plugin_manager,
            parent=self,
        )
        dialog.settings_applied.connect(self._apply_live_config)
        dialog.clear_browser_data_requested.connect(self._clear_profile_data)
        dialog.exec()

    def _clear_profile_data(self) -> None:
        self.profile.clearHttpCache()
        self.profile.cookieStore().deleteAllCookies()
        self.sidebar.refresh_history()
        self.statusBar().showMessage("Historique, cache et cookies effacés.", 3500)

    def _apply_live_config(self) -> None:
        """Applique immédiatement les préférences modifiées sans redémarrer."""
        cfg = self.config_manager.config
        self.blocker.enabled = cfg.shield_enabled
        self.blocker.set_allowlist(cfg.shield_allowlist)
        for inter in self._connected_interceptors:
            inter.strip_params = cfg.strip_tracking_params
            inter.send_dnt = cfg.send_dnt
            inter.send_gpc = cfg.send_gpc

        for tm in self._workspace_tab_managers.values():
            tm.set_tab_position(cfg.tab_position)
        self.bookmarks_bar.setVisible(cfg.show_bookmarks_bar)
        self._refresh_bookmarks_bar()

        # Synchroniser les plugins activés / désactivés
        wanted = set(cfg.enabled_plugins)
        for plugin in self.plugin_manager.list_plugins():
            pid = plugin.metadata.id
            if pid in wanted and not plugin.enabled:
                self.plugin_manager.enable_plugin(pid)
            elif pid not in wanted and plugin.enabled:
                self.plugin_manager.disable_plugin(pid)

        self.apply_theme()
        self._sync_profile_scripts()
        self._sync_shield_ui()
        for v in self._all_web_views():
            v.apply_webgl_policy_for_url(v.url().toString())
        # Rafra\u00eechir les pages Arcanum ouvertes (nouveau fond d'\u00e9cran, etc.)
        for tm in self._workspace_tab_managers.values():
            for page_view in tm.views():
                if page_view.url().scheme() == "arcanum" and not page_view.pending_url:
                    page_view.reload()

    def apply_theme(self) -> None:
        """Compile et applique le thème actif à toute la fenêtre."""
        theme = self.theme_manager.get_theme(self.config_manager.config.theme)
        self.setStyleSheet(self.theme_manager.build_qss(theme, is_private=self.is_private))
        self.nav_bar.apply_theme(theme)
        self.workspace_rail.apply_theme(theme)
        self.web_panel.apply_theme(theme)
        for tm in self._workspace_tab_managers.values():
            tm.apply_theme(theme)

    def _open_another_window(self, private: bool) -> None:
        if self._on_new_window is not None:
            self._on_new_window(private)

    def _persist_session_snapshot(self) -> None:
        """Enregistre immédiatement l'état des onglets/espaces pour survivre à un crash natif."""
        if self.is_private or not self.config_manager.config.restore_session:
            return
        all_tabs: list[SessionTab] = []
        for ws in self._workspaces:
            tm = self._workspace_tab_managers.get(ws.id)
            if tm is not None:
                all_tabs.extend(
                    tm.export_session(
                        start_position=len(all_tabs),
                        is_active_workspace=(ws.id == self._active_workspace_id),
                    )
                )
        self.storage.save_session(all_tabs)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt API)
        """Confirme si plusieurs fenêtres sont ouvertes, sauvegarde la session et décharge les plugins."""
        import os

        from PySide6.QtWidgets import QApplication

        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            other_windows = [
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, MainWindow) and w is not self and w.isVisible()
            ]
            if other_windows:
                reply = QMessageBox.question(
                    self,
                    "Fermer la fenêtre",
                    "Plusieurs fenêtres sont ouvertes en même temps.\n"
                    "Voulez-vous vraiment fermer cette fenêtre ?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return

        self._session_snapshot_timer.stop()
        self._stats_flush_timer.stop()
        self._flush_privacy_stats()
        for inter in self._connected_interceptors:
            try:
                inter.tracker_blocked.disconnect(self._on_tracker_blocked_ui)
                inter.params_stripped.disconnect(self._on_params_stripped_ui)
                inter.media_stream_detected.disconnect(self._on_media_stream_detected_ui)
            except (RuntimeError, TypeError):
                pass
        self._persist_session_snapshot()
        self.plugin_manager.shutdown()
        super().closeEvent(event)
