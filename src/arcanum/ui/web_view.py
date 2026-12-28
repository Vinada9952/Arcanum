"""Vue web Chromium personnalisée (ArcanumWebView & ArcanumWebPage)."""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import parse_qs

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu

from arcanum.core.url_utils import INTERNAL_SCHEME


class ArcanumWebPage(QWebEnginePage):
    """Page web rattachée à un profil Arcanum (standard ou navigation privée)."""

    def __init__(
        self,
        profile: QWebEngineProfile,
        *,
        on_create_window: Callable[[QWebEnginePage.WebWindowType], ArcanumWebView | None]
        | None = None,
        on_internal_search: Callable[[str], None] | None = None,
        on_external_from_internal: Callable[[QUrl], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(profile, parent)
        self._on_create_window = on_create_window
        self._on_internal_search = on_internal_search
        self._on_external_from_internal = on_external_from_internal

    def acceptNavigationRequest(  # noqa: N802 (Qt API)
        self,
        url: QUrl,
        nav_type: QWebEnginePage.NavigationType,
        is_main_frame: bool,
    ) -> bool:
        """Gère proprement les navigations depuis ``arcanum://`` vers le web externe."""
        if is_main_frame:
            target_scheme = url.scheme().lower()
            if (
                target_scheme == INTERNAL_SCHEME
                and url.host().lower() == "search"
                and self._on_internal_search is not None
            ):
                query = parse_qs(url.query()).get("q", [""])[0]
                QTimer.singleShot(0, lambda q=query: self._on_internal_search(q))
                return False

            # Évite une transition cross-scheme côté renderer entre arcanum:// et https://
            if (
                self.url().scheme().lower() == INTERNAL_SCHEME
                and target_scheme in ("http", "https")
                and nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
                and self._on_external_from_internal is not None
            ):
                target_url = QUrl(url)
                QTimer.singleShot(0, lambda u=target_url: self._on_external_from_internal(u))
                return False

        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(  # noqa: N802 (Qt API)
        self, window_type: QWebEnginePage.WebWindowType
    ) -> QWebEnginePage | None:
        """Ouvre les liens ``target=_blank`` et popups dans un nouvel onglet Arcanum."""
        if self._on_create_window is not None:
            new_view = self._on_create_window(window_type)
            if new_view is not None:
                return new_view.page()
        return super().createWindow(window_type)


class ArcanumWebView(QWebEngineView):
    """Composant d'affichage web enrichi : zoom, menu contextuel, DevTools et compteurs Shield."""

    open_link_in_new_tab_requested = Signal(QUrl, bool)  # (url, switch_to_tab)
    inspect_element_requested = Signal(object)  # self (ArcanumWebView)
    internal_search_requested = Signal(str)  # query from arcanum://newtab
    link_hovered = Signal(str)
    blocked_count_changed = Signal(int)

    def __init__(
        self,
        profile: QWebEngineProfile,
        *,
        on_create_window: Callable[[QWebEnginePage.WebWindowType], ArcanumWebView | None]
        | None = None,
        default_zoom: float = 1.0,
        javascript_enabled: bool = True,
        smooth_scrolling: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.pinned: bool = False
        self.workspace_id: str = "personal"
        self.group_id: str = ""
        self.pending_url: str = ""
        self.pending_title: str = ""
        self._blocked_count: int = 0
        self._last_hovered_link: str = ""
        self._sniffed_streams: list[tuple[str, str]] = []

        page = ArcanumWebPage(
            profile,
            on_create_window=on_create_window,
            on_internal_search=self.internal_search_requested.emit,
            on_external_from_internal=self.load,
            parent=self,
        )
        self.setPage(page)

        settings = page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, javascript_enabled)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, smooth_scrolling)
        settings.setAttribute(QWebEngineSettings.WebAttribute.DnsPrefetchEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.HyperlinkAuditingEnabled, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PdfViewerEnabled, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
        )

        self.setZoomFactor(default_zoom)
        page.linkHovered.connect(self._handle_link_hovered)
        self.loadStarted.connect(self._on_navigation_reset)

    def _on_navigation_reset(self) -> None:
        self.reset_blocked_count()
        self._sniffed_streams.clear()

    def record_media_stream(self, url: str, label: str) -> None:
        """Enregistre un flux vidéo/audio détecté sur cet onglet."""
        if any(existing_url == url for existing_url, _ in self._sniffed_streams):
            return
        self._sniffed_streams.append((url, label))
        if len(self._sniffed_streams) > 40:
            self._sniffed_streams.pop(0)

    def sniffed_streams(self) -> list[tuple[str, str]]:
        """Retourne les flux multimédias détectés sur cet onglet."""
        return list(self._sniffed_streams)

    @property
    def blocked_count(self) -> int:
        """Nombre de pisteurs bloqués sur la page courante de cet onglet."""
        return self._blocked_count

    def increment_blocked_count(self) -> None:
        """Incrémente le compteur de pisteurs bloqués pour cet onglet."""
        self._blocked_count += 1
        self.blocked_count_changed.emit(self._blocked_count)

    def reset_blocked_count(self) -> None:
        """Réinitialise le compteur de pisteurs à chaque nouvelle navigation."""
        if self._blocked_count != 0:
            self._blocked_count = 0
            self.blocked_count_changed.emit(0)

    def _handle_link_hovered(self, url: str) -> None:
        self._last_hovered_link = url
        self.link_hovered.emit(url)

    def zoom_in(self) -> float:
        """Augmente le facteur de zoom de 10%."""
        new_factor = min(5.0, round(self.zoomFactor() + 0.1, 2))
        self.setZoomFactor(new_factor)
        return new_factor

    def zoom_out(self) -> float:
        """Réduit le facteur de zoom de 10%."""
        new_factor = max(0.25, round(self.zoomFactor() - 0.1, 2))
        self.setZoomFactor(new_factor)
        return new_factor

    def zoom_reset(self, default_zoom: float = 1.0) -> float:
        """Réinitialise le facteur de zoom."""
        self.setZoomFactor(default_zoom)
        return default_zoom

    def toggle_mute(self) -> bool:
        """Coupe ou rétablit le son de cet onglet."""
        muted = not self.page().isAudioMuted()
        self.page().setAudioMuted(muted)
        return muted

    def is_muted(self) -> bool:
        """Retourne True si l'audio de cet onglet est coupé."""
        return self.page().isAudioMuted()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 (Qt API)
        """Construit un menu contextuel propre et orienté productivité."""
        menu = QMenu(self)

        hovered = self._last_hovered_link
        if hovered:
            open_tab_act = QAction("Ouvrir le lien dans un nouvel onglet", menu)
            open_tab_act.triggered.connect(
                lambda: self.open_link_in_new_tab_requested.emit(QUrl(hovered), True)
            )
            menu.addAction(open_tab_act)

            open_bg_act = QAction("Ouvrir le lien en arrière-plan", menu)
            open_bg_act.triggered.connect(
                lambda: self.open_link_in_new_tab_requested.emit(QUrl(hovered), False)
            )
            menu.addAction(open_bg_act)

            copy_link_act = QAction("Copier l'adresse du lien", menu)
            copy_link_act.triggered.connect(
                lambda: QApplication.clipboard().setText(hovered)
            )
            menu.addAction(copy_link_act)
            menu.addSeparator()

        back_act = self.pageAction(QWebEnginePage.WebAction.Back)
        back_act.setText("Précédent")
        menu.addAction(back_act)

        fwd_act = self.pageAction(QWebEnginePage.WebAction.Forward)
        fwd_act.setText("Suivant")
        menu.addAction(fwd_act)

        reload_act = self.pageAction(QWebEnginePage.WebAction.Reload)
        reload_act.setText("Actualiser")
        menu.addAction(reload_act)

        menu.addSeparator()

        copy_act = self.pageAction(QWebEnginePage.WebAction.Copy)
        copy_act.setText("Copier")
        menu.addAction(copy_act)

        paste_act = self.pageAction(QWebEnginePage.WebAction.Paste)
        paste_act.setText("Coller")
        menu.addAction(paste_act)

        select_all_act = self.pageAction(QWebEnginePage.WebAction.SelectAll)
        select_all_act.setText("Tout sélectionner")
        menu.addAction(select_all_act)

        menu.addSeparator()

        inspect_act = QAction("Inspecter l'élément (DevTools)", menu)
        inspect_act.triggered.connect(lambda: self.inspect_element_requested.emit(self))
        menu.addAction(inspect_act)

        menu.exec(event.globalPos())
