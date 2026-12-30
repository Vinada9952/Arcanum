"""Vue web Chromium personnalisée (ArcanumWebView & ArcanumWebPage)."""

from __future__ import annotations

import json
from collections.abc import Callable
from html import escape
from string import Template
from urllib.parse import parse_qs

from PySide6.QtCore import QFile, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu

from arcanum.core.crash_guard import extract_recoverable_host
from arcanum.core.password_vault import normalize_secure_origin
from arcanum.core.url_utils import INTERNAL_SCHEME


class _PasswordCaptureBridge(QObject):
    credentials_submitted = Signal(str, str, str)
    password_field_focused = Signal(str)

    def __init__(self, page: QWebEnginePage, parent: QObject) -> None:
        super().__init__(parent)
        self._page = page

    @Slot(str, str)
    def formSubmitted(self, username: str, password: str) -> None:
        origin = normalize_secure_origin(self._page.url().toString())
        if origin and username.strip() and password:
            self.credentials_submitted.emit(origin, username, password)

    @Slot()
    def passwordFieldFocused(self) -> None:
        origin = normalize_secure_origin(self._page.url().toString())
        if origin:
            self.password_field_focused.emit(origin)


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
        on_before_main_navigation: Callable[[QUrl], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(profile, parent)
        self._on_create_window = on_create_window
        self._on_internal_search = on_internal_search
        self._on_external_from_internal = on_external_from_internal
        self._on_before_main_navigation = on_before_main_navigation

    def acceptNavigationRequest(  # noqa: N802 (Qt API)
        self,
        url: QUrl,
        nav_type: QWebEnginePage.NavigationType,
        is_main_frame: bool,
    ) -> bool:
        """Gère proprement les navigations depuis ``arcanum://`` vers le web externe."""
        if is_main_frame:
            if self._on_before_main_navigation is not None:
                self._on_before_main_navigation(url)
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
    open_link_in_new_window_requested = Signal(QUrl)  # (url)
    inspect_element_requested = Signal(object)  # self (ArcanumWebView)
    internal_search_requested = Signal(str)  # query from arcanum://newtab
    toggle_site_webgl_requested = Signal(str)  # host
    renderer_crashed = Signal(object, object, int)  # (self, TerminationStatus, exit_code)
    main_navigation_starting = Signal(object, str)  # (self, target_url)
    credentials_submitted = Signal(str, str, str)  # (origin, username, password)
    password_field_focused = Signal(str)  # origin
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
        webgl_enabled: bool = True,
        webgl_policy: Callable[[str], bool] | None = None,
        password_manager_enabled: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.pinned: bool = False
        self.workspace_id: str = "personal"
        self.group_id: str = ""
        self.pending_url: str = ""
        self.pending_title: str = ""
        self._global_webgl_enabled: bool = webgl_enabled
        self._webgl_policy: Callable[[str], bool] | None = webgl_policy
        self.password_manager_enabled = password_manager_enabled
        self._last_navigated_url: str = ""
        self.in_flight_url: str = ""
        self._blocked_count: int = 0
        self._last_hovered_link: str = ""
        self._sniffed_streams: list[tuple[str, str]] = []

        page = ArcanumWebPage(
            profile,
            on_create_window=on_create_window,
            on_internal_search=self.internal_search_requested.emit,
            on_external_from_internal=self.load,
            on_before_main_navigation=self._prepare_main_frame_navigation,
            parent=self,
        )
        self.setPage(page)
        self._password_capture_bridge: _PasswordCaptureBridge | None = None
        if password_manager_enabled:
            self._install_password_capture(page)

        settings = page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, javascript_enabled)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, smooth_scrolling)
        settings.setAttribute(QWebEngineSettings.WebAttribute.DnsPrefetchEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, webgl_enabled)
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
        page.renderProcessTerminated.connect(self._on_render_process_terminated)
        self.loadStarted.connect(self._on_navigation_reset)
        self.loadFinished.connect(self._on_load_settled)

    def _install_password_capture(self, page: QWebEnginePage) -> None:
        channel = QWebChannel(page)
        bridge = _PasswordCaptureBridge(page, channel)
        bridge.credentials_submitted.connect(self.credentials_submitted)
        bridge.password_field_focused.connect(self.password_field_focused)
        channel.registerObject("passwordCapture", bridge)
        world = QWebEngineScript.ScriptWorldId.ApplicationWorld
        page.setWebChannel(channel, world)

        resource = QFile(":/qtwebchannel/qwebchannel.js")
        if not resource.open(QFile.OpenModeFlag.ReadOnly):
            raise RuntimeError("Impossible de charger la ressource Qt WebChannel.")
        qwebchannel_source = bytes(resource.readAll()).decode("utf-8")
        resource.close()
        script = QWebEngineScript()
        script.setName("arcanum_password_capture")
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(world)
        script.setRunsOnSubFrames(False)
        script.setSourceCode(
            qwebchannel_source
            + """
            new QWebChannel(qt.webChannelTransport, function(channel) {
                const bridge = channel.objects.passwordCapture;
                document.addEventListener("focusin", function(event) {
                    const input = event.target;
                    if (input instanceof HTMLInputElement
                        && input.type === "password"
                        && !input.value) {
                        bridge.passwordFieldFocused();
                    }
                }, true);
                document.addEventListener("submit", function(event) {
                    const form = event.target;
                    if (!(form instanceof HTMLFormElement)) return;
                    const password = form.querySelector('input[type="password"]');
                    if (!password || !password.value) return;
                    const username = form.querySelector(
                        'input[autocomplete="username"], input[type="email"], '
                        + 'input[type="text"], input:not([type])'
                    );
                    if (username && username.value) {
                        bridge.formSubmitted(username.value, password.value);
                    }
                }, true);
            });
            """
        )
        page.scripts().insert(script)

    def autofill_credentials(self, username: str, password: str) -> None:
        if not self.password_manager_enabled or not normalize_secure_origin(self.url().toString()):
            return
        script = Template(
            """
            (() => {
                const user = $username;
                const secret = $password;
                const passwordField = document.querySelector('input[type="password"]');
                if (!passwordField || !passwordField.form) return;
                const form = passwordField.form;
                const usernameField = form.querySelector(
                    'input[autocomplete="username"], input[type="email"], '
                    + 'input[type="text"], input:not([type])'
                );
                if (!usernameField) return;
                if (!usernameField.value) {
                    usernameField.value = user;
                    usernameField.dispatchEvent(new Event("input", { bubbles: true }));
                    usernameField.dispatchEvent(new Event("change", { bubbles: true }));
                }
                if (!passwordField.value) {
                    passwordField.value = secret;
                    passwordField.dispatchEvent(new Event("input", { bubbles: true }));
                    passwordField.dispatchEvent(new Event("change", { bubbles: true }));
                }
            })();
            """
        ).substitute(username=json.dumps(username), password=json.dumps(password))
        self.page().runJavaScript(
            script
        )

    def _on_load_settled(self, _ok: bool) -> None:
        self.in_flight_url = ""

    def _effective_webgl_for_url(self, url_str: str) -> bool:
        if not self._global_webgl_enabled:
            return False
        if self._webgl_policy is not None and url_str:
            return bool(self._webgl_policy(url_str))
        return True

    def apply_webgl_policy_for_url(self, url_str: str) -> bool:
        """Met à jour ``WebGLEnabled`` sur cette vue en fonction de ``url_str``."""
        allowed = self._effective_webgl_for_url(url_str)
        self.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.WebGLEnabled,
            allowed,
        )
        return allowed

    def is_webgl_currently_enabled(self) -> bool:
        """Indique si l'attribut ``WebGLEnabled`` est actuellement actif sur cette page."""
        return self.page().settings().testAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled)

    def last_navigated_url(self) -> str:
        """Dernière URL principale demandée (utile si le renderer crashe pendant le chargement)."""
        return self._last_navigated_url or self.url().toString()

    def _prepare_main_frame_navigation(self, qurl: QUrl) -> None:
        url_str = qurl.toString()
        if url_str:
            self._last_navigated_url = url_str
            if extract_recoverable_host(url_str):
                self.in_flight_url = url_str
        self.apply_webgl_policy_for_url(url_str)
        if url_str:
            self.main_navigation_starting.emit(self, url_str)

    def load(self, url: QUrl) -> None:  # type: ignore[override]
        self._prepare_main_frame_navigation(url)
        super().load(url)

    def setUrl(self, url: QUrl) -> None:  # noqa: N802 (Qt API)
        self._prepare_main_frame_navigation(url)
        super().setUrl(url)

    def _on_render_process_terminated(
        self,
        status: QWebEnginePage.RenderProcessTerminationStatus,
        exit_code: int,
    ) -> None:
        if status != QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            self.renderer_crashed.emit(self, status, exit_code)

    def show_crash_recovery_fallback(self, failed_url: str) -> None:
        """Affiche une page de sécurité anti-boucle si le site plante même sans WebGL."""
        safe_url = escape(failed_url or "about:blank", quote=True)
        html = f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><title>Onglet interrompu</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #0f111a; color: #e5e7eb;
         display: flex; align-items: center; justify-content: center; height: 92vh; margin: 0; }}
  .card {{ max-width: 520px; background: #181b28; border: 1px solid #2d3348;
          border-radius: 12px; padding: 24px 28px; box-shadow: 0 12px 32px rgba(0,0,0,.35); }}
  h2 {{ margin-top: 0; color: #f87171; font-size: 1.2rem; }}
  p {{ line-height: 1.5; color: #cbd5e1; font-size: 0.95rem; }}
  code {{ word-break: break-all; color: #93c5fd; }}
  a.btn {{ display: inline-block; margin-top: 12px; padding: 8px 16px; border-radius: 8px;
          background: #4f46e5; color: #fff; text-decoration: none; font-weight: 600; }}
</style></head><body><div class="card">
  <h2>Ce site s'est interrompu à plusieurs reprises</h2>
  <p>Arcanum a déjà tenté de recharger <code>{safe_url}</code> avec <b>WebGL désactivé</b>,
     mais le processus de rendu s'est de nouveau arrêté. Pour éviter une boucle de plantage,
     le rechargement automatique a été suspendu.</p>
  <a class="btn" href="{safe_url}">Réessayer manuellement</a>
</div></body></html>"""
        self.setHtml(html, QUrl("arcanum://crash-recovery"))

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

        current_host = extract_recoverable_host(self.url().toString())
        if current_host and self._global_webgl_enabled:
            webgl_label = (
                f"Désactiver WebGL pour {current_host}"
                if self.is_webgl_currently_enabled()
                else f"Réactiver WebGL pour {current_host}"
            )
            toggle_webgl_act = QAction(webgl_label, menu)
            toggle_webgl_act.triggered.connect(
                lambda _c=False, h=current_host: self.toggle_site_webgl_requested.emit(h)
            )
            menu.addAction(toggle_webgl_act)

        inspect_act = QAction("Inspecter l'élément (DevTools)", menu)
        inspect_act.triggered.connect(lambda: self.inspect_element_requested.emit(self))
        menu.addAction(inspect_act)

        menu.exec(event.globalPos())
