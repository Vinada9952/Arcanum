"""Adaptateur natif Microsoft WebView2 (Edge Chromium) embarqué dans PySide6.

Permet à Arcanum de conserver 100 % de son interface PySide6 et de ses modules
Python tout en profitant du moteur Chromium isolé multi-processus de Microsoft
Edge WebView2 :
- Composition GPU native D3D11 / DirectComposition (60-144+ Hz réels)
- WebGL 2 matériel complet (GitHub, Onshape, etc.) sans crash Qt WebEngine
- Isolation complète des cookies/stockage par espace via ``userDataFolder``
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Callable
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from PySide6.QtCore import QEvent, QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWidgets import QWidget

from arcanum.core.crash_guard import extract_recoverable_host
from arcanum.core.paths import package_resource_path
from arcanum.core.url_utils import INTERNAL_SCHEME
from arcanum.privacy.blocklist import TrackerBlocker
from arcanum.privacy.cosmetic import YOUTUBE_ADBLOCK_JS

logger = logging.getLogger(__name__)

_WV2_PASSWORD_JS = r"""
(() => {
    if (window.__arcanumWv2PwdInstalled) return;
    window.__arcanumWv2PwdInstalled = true;
    const post = (payload) => {
        try {
            if (window.chrome && window.chrome.webview) {
                window.chrome.webview.postMessage(JSON.stringify(payload));
            }
        } catch (_) {}
    };
    document.addEventListener('focusin', (e) => {
        const el = e.target;
        if (el && el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'password') {
            if (el.value && el.value.length > 0) return;
            if (el.dataset && el.dataset.arcanumFilled === '1') return;
            post({ type: 'arcanum_password_focus', origin: location.origin });
        }
    }, true);
    document.addEventListener('submit', (e) => {
        const form = e.target;
        if (!form || !form.querySelector) return;
        const pwd = form.querySelector('input[type="password"]');
        if (!pwd || !pwd.value) return;
        const user = form.querySelector('input[type="email"], input[type="text"], input[name*="user" i], input[name*="mail" i], input[name*="login" i]');
        post({
            type: 'arcanum_credentials_submit',
            origin: location.origin,
            username: (user && user.value) ? user.value : '',
            password: pwd.value,
        });
    }, true);
})();
"""

_WV2_INITIALIZED = False
_WV2_AVAILABLE: bool | None = None
_WV2_ENV_CACHE: dict[str, Any] = {}
_WV2_ENV_PENDING: dict[str, list[Callable[[Any], None]]] = {}
_CLR_MODULES: dict[str, Any] = {}


def _vendor_dir() -> Path:
    return package_resource_path("vendor", "webview2")


def is_webview2_available() -> bool:
    """Vérifie si ``pythonnet``, les DLL WebView2 et le runtime Edge sont prêts."""
    global _WV2_AVAILABLE, _WV2_INITIALIZED
    if _WV2_AVAILABLE is not None:
        return _WV2_AVAILABLE
    if sys.platform != "win32":
        _WV2_AVAILABLE = False
        return False
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        _WV2_AVAILABLE = False
        return False

    try:
        dll_dir = _vendor_dir()
        core_dll = dll_dir / "Microsoft.Web.WebView2.Core.dll"
        loader_dll = dll_dir / "WebView2Loader.dll"
        if not core_dll.is_file() or not loader_dll.is_file():
            logger.warning("DLL WebView2 introuvables dans %s", dll_dir)
            _WV2_AVAILABLE = False
            return False

        if not _WV2_INITIALIZED:
            os.add_dll_directory(str(dll_dir))
            dll_dir_str = str(dll_dir)
            if dll_dir_str not in sys.path:
                sys.path.insert(0, dll_dir_str)
            import clr  # type: ignore[import-untyped]

            clr.AddReference("Microsoft.Web.WebView2.Core")
            clr.AddReference("System.Drawing")
            import System  # type: ignore[import-untyped]
            from Microsoft.Web.WebView2.Core import (  # type: ignore[import-untyped]
                CoreWebView2Environment,
                CoreWebView2EnvironmentOptions,
                CoreWebView2WebResourceContext,
            )
            from System.Drawing import Color, Rectangle  # type: ignore[import-untyped]

            _CLR_MODULES["System"] = System
            _CLR_MODULES["Color"] = Color
            _CLR_MODULES["Rectangle"] = Rectangle
            _CLR_MODULES["CoreWebView2Environment"] = CoreWebView2Environment
            _CLR_MODULES["CoreWebView2EnvironmentOptions"] = CoreWebView2EnvironmentOptions
            _CLR_MODULES["CoreWebView2WebResourceContext"] = CoreWebView2WebResourceContext
            from Microsoft.Web.WebView2.Core import (  # type: ignore[import-untyped]
                CoreWebView2KeyEventKind,
            )

            _CLR_MODULES["CoreWebView2KeyEventKind"] = CoreWebView2KeyEventKind
            _WV2_INITIALIZED = True

        version = _CLR_MODULES["CoreWebView2Environment"].GetAvailableBrowserVersionString()
        _WV2_AVAILABLE = bool(version)
        if _WV2_AVAILABLE:
            logger.info("WebView2 Runtime détecté : %s", version)
    except Exception:
        logger.exception("WebView2 indisponible, repli possible sur Qt WebEngine.")
        _WV2_AVAILABLE = False
    return bool(_WV2_AVAILABLE)


def _get_or_create_environment(
    user_data_folder: Path,
    callback: Callable[[Any], None],
) -> None:
    """Crée (ou réutilise) un ``CoreWebView2Environment`` isolé par espace."""
    key = str(user_data_folder.resolve())
    cached = _WV2_ENV_CACHE.get(key)
    if cached is not None:
        callback(cached)
        return

    waiters = _WV2_ENV_PENDING.get(key)
    if waiters is not None:
        waiters.append(callback)
        return

    _WV2_ENV_PENDING[key] = [callback]
    user_data_folder.mkdir(parents=True, exist_ok=True)

    env_cls = _CLR_MODULES["CoreWebView2Environment"]
    opts_cls = _CLR_MODULES["CoreWebView2EnvironmentOptions"]
    options = opts_cls()
    options.AdditionalBrowserArguments = (
        "--enable-smooth-scrolling --enable-quic --enable-parallel-downloading"
    )
    task = env_cls.CreateAsync(None, key, options)
    awaiter = task.GetAwaiter()

    def _poll() -> None:
        if not awaiter.IsCompleted:
            QTimer.singleShot(15, _poll)
            return
        try:
            env = awaiter.GetResult()
        except Exception:
            logger.exception("Échec de création de l'environnement WebView2 (%s)", key)
            pending = _WV2_ENV_PENDING.pop(key, [])
            for cb in pending:
                cb(None)
            return
        _WV2_ENV_CACHE[key] = env
        pending = _WV2_ENV_PENDING.pop(key, [])
        for cb in pending:
            cb(env)

    QTimer.singleShot(0, _poll)


class _WebView2HistoryShim:
    """Compatibilité minimale avec ``QWebEngineHistory``."""

    def __init__(self, view: ArcanumWebView2) -> None:
        self._view = view

    def canGoBack(self) -> bool:  # noqa: N802 (Qt API)
        return self._view._can_go_back

    def canGoForward(self) -> bool:  # noqa: N802 (Qt API)
        return self._view._can_go_forward


class _WebView2SettingsShim:
    """Compatibilité minimale avec ``QWebEngineSettings``."""

    def __init__(self) -> None:
        self._attrs: dict[Any, bool] = {}

    def setAttribute(self, attr: Any, on: bool) -> None:  # noqa: N802 (Qt API)
        self._attrs[attr] = bool(on)

    def testAttribute(self, attr: Any) -> bool:  # noqa: N802 (Qt API)
        return self._attrs.get(attr, True)


class _WebView2PageShim(QObject):
    """Compatibilité minimale avec ``QWebEnginePage``."""

    findTextFinished = Signal(object)

    def __init__(self, view: ArcanumWebView2) -> None:
        super().__init__(view)
        self._view = view
        self._settings = _WebView2SettingsShim()

    def settings(self) -> _WebView2SettingsShim:
        return self._settings

    def isAudioMuted(self) -> bool:  # noqa: N802 (Qt API)
        return self._view.is_muted()

    def setAudioMuted(self, muted: bool) -> None:  # noqa: N802 (Qt API)
        self._view._set_muted(muted)

    def setDevToolsPage(self, _page: Any) -> None:  # noqa: N802 (Qt API)
        self._view.open_devtools()

    def runJavaScript(  # noqa: N802 (Qt API)
        self,
        script: str,
        world_id: int = 0,
        callback: Callable[[Any], None] | None = None,
    ) -> None:
        self._view._exec_js(script, callback)


class ArcanumWebView2(QWidget):
    """Vue web Chromium accélérée matériellement via Microsoft WebView2."""

    loadStarted = Signal()
    loadProgress = Signal(int)
    loadFinished = Signal(bool)
    urlChanged = Signal(QUrl)
    titleChanged = Signal(str)
    iconChanged = Signal(QIcon)

    open_link_in_new_tab_requested = Signal(QUrl, bool)  # (url, switch_to_tab)
    open_link_in_new_window_requested = Signal(QUrl)  # (url)
    inspect_element_requested = Signal(object)  # self
    internal_search_requested = Signal(str)  # query from arcanum://newtab
    toggle_site_webgl_requested = Signal(str)  # host
    renderer_crashed = Signal(object, object, int)  # (self, status, exit_code)
    main_navigation_starting = Signal(object, str)  # (self, target_url)
    credentials_submitted = Signal(str, str, str)  # (origin, user, password)
    password_field_focused = Signal(str)  # origin
    link_hovered = Signal(str)
    blocked_count_changed = Signal(int)

    def __init__(
        self,
        profile: QWebEngineProfile,
        *,
        user_data_folder: Path | None = None,
        internal_html_provider: Callable[[str], str] | None = None,
        blocker: TrackerBlocker | None = None,
        on_create_window: Callable[[QWebEnginePage.WebWindowType], Any | None] | None = None,
        default_zoom: float = 1.0,
        javascript_enabled: bool = True,
        smooth_scrolling: bool = True,
        webgl_enabled: bool = True,
        webgl_policy: Callable[[str], bool] | None = None,
        password_manager_enabled: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True) if False else None  # noqa: F821
        from PySide6.QtCore import Qt as _Qt

        self.setAttribute(_Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setFocusPolicy(_Qt.FocusPolicy.StrongFocus)

        self.pinned: bool = False
        self.workspace_id: str = "personal"
        self.group_id: str = ""
        self.pending_url: str = ""
        self.pending_title: str = ""
        self.in_flight_url: str = ""
        self._global_webgl_enabled: bool = webgl_enabled
        self._webgl_policy = webgl_policy
        self._last_navigated_url: str = ""
        self._blocked_count: int = 0
        self._sniffed_streams: list[tuple[str, str]] = []
        self._internal_html_provider = internal_html_provider
        self._blocker = blocker
        self._on_create_window = on_create_window
        self._profile = profile
        self._password_manager_enabled = password_manager_enabled
        self._default_zoom = default_zoom
        self._zoom_factor = default_zoom
        self._javascript_enabled = javascript_enabled
        self._smooth_scrolling = smooth_scrolling

        self._url = QUrl("about:blank")
        self._title = ""
        self._icon = QIcon()
        self._can_go_back = False
        self._can_go_forward = False
        self._muted = False

        self._history_shim = _WebView2HistoryShim(self)
        self._page_shim = _WebView2PageShim(self)

        self._controller: Any = None
        self._webview: Any = None
        self._pending_action: Callable[[], None] | None = None
        self._destroying = False
        self._newtab_loading = False
        self._typeahead_buffer: list[str] = []
        self._typeahead_submit = False

        if user_data_folder is None:
            storage_path = profile.persistentStoragePath()
            if storage_path:
                user_data_folder = Path(storage_path).parent / "webview2"
            else:
                import tempfile

                user_data_folder = Path(tempfile.mkdtemp(prefix="arcanum_wv2_priv_"))
        self._user_data_folder = user_data_folder

        self._init_controller()

    def _init_controller(self) -> None:
        if not is_webview2_available():
            return
        hwnd_int = int(self.winId())

        def _on_env(env: Any) -> None:
            if env is None or self._destroying:
                return
            int_ptr = _CLR_MODULES["System"].IntPtr(hwnd_int)
            task = env.CreateCoreWebView2ControllerAsync(int_ptr)
            awaiter = task.GetAwaiter()

            def _poll_ctrl() -> None:
                if self._destroying:
                    return
                if not awaiter.IsCompleted:
                    QTimer.singleShot(15, _poll_ctrl)
                    return
                try:
                    controller = awaiter.GetResult()
                except Exception:
                    logger.exception("Échec de création du contrôleur WebView2.")
                    return
                self._attach_controller(controller)

            QTimer.singleShot(0, _poll_ctrl)

        _get_or_create_environment(self._user_data_folder, _on_env)

    def _attach_controller(self, controller: Any) -> None:
        self._controller = controller
        self._webview = controller.CoreWebView2
        self._env = self._webview.Environment

        # Fond sombre natif pour éviter tout flash blanc au chargement
        color_cls = _CLR_MODULES["Color"]
        controller.DefaultBackgroundColor = color_cls.FromArgb(255, 11, 13, 23)
        controller.ZoomFactor = float(self._zoom_factor)

        wv = self._webview
        s = wv.Settings
        s.IsScriptEnabled = bool(self._javascript_enabled)
        s.AreDefaultContextMenusEnabled = True
        s.AreDevToolsEnabled = True
        s.IsStatusBarEnabled = False
        s.IsZoomControlEnabled = True

        # Connexion des événements WebView2 -> signaux Qt sur le thread UI
        wv.NavigationStarting += self._on_nav_starting
        wv.NavigationCompleted += self._on_nav_completed
        wv.SourceChanged += self._on_source_changed
        wv.DocumentTitleChanged += self._on_title_changed
        wv.HistoryChanged += self._on_history_changed
        wv.NewWindowRequested += self._on_new_window_requested
        wv.WebMessageReceived += self._on_web_message_received
        controller.AcceleratorKeyPressed += self._on_accelerator_key_pressed
        try:
            controller.GotFocus += self._on_controller_got_focus
        except Exception:
            pass
        try:
            wv.FaviconChanged += self._on_favicon_changed
        except Exception:
            pass
        try:
            wv.ContextMenuRequested += self._on_context_menu_requested
        except Exception:
            pass

        # Arcanum Shield : blocage réseau + script anti-pub YouTube pré-exécution
        if self._blocker is not None and self._blocker.enabled:
            try:
                ctx_all = _CLR_MODULES["CoreWebView2WebResourceContext"].All
                wv.AddWebResourceRequestedFilter("*", ctx_all)
                wv.WebResourceRequested += self._on_web_resource_requested
            except Exception:
                logger.exception("Impossible d'activer le filtre réseau WebView2.")
        try:
            wv.AddScriptToExecuteOnDocumentCreatedAsync(YOUTUBE_ADBLOCK_JS)
        except Exception:
            logger.exception("Impossible d'injecter le script anti-pub YouTube dans WebView2.")

        # Détection automatique des champs de mot de passe & soumission de formulaires
        if self._password_manager_enabled:
            try:
                wv.AddScriptToExecuteOnDocumentCreatedAsync(_WV2_PASSWORD_JS)
            except Exception:
                logger.exception("Impossible d'injecter le pont mots de passe dans WebView2.")

        self._sync_bounds()
        controller.IsVisible = self.isVisible()

        if self._pending_action is not None:
            action = self._pending_action
            self._pending_action = None
            action()

    def _sync_bounds(self) -> None:
        if self._controller is None or self._destroying:
            return
        dpr = self.devicePixelRatioF()
        w = max(1, int(round(self.width() * dpr)))
        h = max(1, int(round(self.height() * dpr)))
        rect_cls = _CLR_MODULES["Rectangle"]
        self._controller.Bounds = rect_cls(0, 0, w, h)

    def _on_nav_starting(self, _sender: Any, args: Any) -> None:
        uri = str(args.Uri or "")
        if uri.startswith(f"{INTERNAL_SCHEME}://search"):
            args.Cancel = True
            qurl = QUrl(uri)
            query = parse_qs(qurl.query()).get("q", [""])[0]
            QTimer.singleShot(0, lambda q=query: self.internal_search_requested.emit(q))
            return
        if uri.startswith(f"{INTERNAL_SCHEME}://"):
            args.Cancel = True
            QTimer.singleShot(0, lambda u=uri: self._load_internal_page(u))
            return
        if extract_recoverable_host(uri):
            self.in_flight_url = uri
        self._last_navigated_url = uri
        QTimer.singleShot(
            0,
            lambda u=uri: (
                self.main_navigation_starting.emit(self, u),
                self.loadStarted.emit(),
                self.loadProgress.emit(25),
            ),
        )

    def _on_nav_completed(self, _sender: Any, args: Any) -> None:
        ok = bool(args.IsSuccess)
        self.in_flight_url = ""
        QTimer.singleShot(
            0,
            lambda success=ok: (
                self.loadProgress.emit(100),
                self.loadFinished.emit(success),
            ),
        )

    def _on_source_changed(self, _sender: Any, _args: Any) -> None:
        if self._webview is None:
            return
        src = str(self._webview.Source or "")
        if src.startswith("data:text/html") and self._url.scheme() == INTERNAL_SCHEME:
            return
        qurl = QUrl(src)
        self._url = qurl
        QTimer.singleShot(0, lambda u=qurl: self.urlChanged.emit(u))

    def _on_title_changed(self, _sender: Any, _args: Any) -> None:
        if self._webview is None:
            return
        t = str(self._webview.DocumentTitle or "")
        self._title = t
        QTimer.singleShot(0, lambda title=t: self.titleChanged.emit(title))

    def _on_history_changed(self, _sender: Any, _args: Any) -> None:
        if self._webview is None:
            return
        self._can_go_back = bool(self._webview.CanGoBack)
        self._can_go_forward = bool(self._webview.CanGoForward)

    def _on_new_window_requested(self, _sender: Any, args: Any) -> None:
        uri = str(args.Uri or "")
        if uri:
            args.Handled = True
            QTimer.singleShot(
                0,
                lambda u=uri: self.open_link_in_new_tab_requested.emit(QUrl(u), False),
            )

    def _on_context_menu_requested(self, _sender: Any, args: Any) -> None:
        """Ajoute « Ouvrir dans un nouvel onglet » et « Ouvrir dans une nouvelle fenêtre » sur les liens."""
        try:
            target = args.ContextMenuTarget
            if not target.HasLinkUri:
                return
            link_uri = str(target.LinkUri or "")
            if not link_uri:
                return
            env = self._env
            if env is None:
                return
            from Microsoft.Web.WebView2.Core import (  # type: ignore[import-untyped]
                CoreWebView2ContextMenuItemKind,
            )

            menu_items = args.MenuItems
            new_tab_item = env.CreateContextMenuItem(
                "Ouvrir dans un nouvel onglet",
                None,
                CoreWebView2ContextMenuItemKind.Command,
            )
            new_tab_item.CustomItemSelected += lambda _s, _a, u=link_uri: QTimer.singleShot(
                0,
                lambda url=u: self.open_link_in_new_tab_requested.emit(QUrl(url), False),
            )
            new_win_item = env.CreateContextMenuItem(
                "Ouvrir dans une nouvelle fenêtre",
                None,
                CoreWebView2ContextMenuItemKind.Command,
            )
            new_win_item.CustomItemSelected += lambda _s, _a, u=link_uri: QTimer.singleShot(
                0,
                lambda url=u: self.open_link_in_new_window_requested.emit(QUrl(url)),
            )
            sep_item = env.CreateContextMenuItem(
                "",
                None,
                CoreWebView2ContextMenuItemKind.Separator,
            )
            menu_items.Insert(0, sep_item)
            menu_items.Insert(0, new_win_item)
            menu_items.Insert(0, new_tab_item)
        except Exception:
            pass

    def _on_controller_got_focus(self, _sender: Any, _args: Any) -> None:
        win = self.window()
        if win is not None and hasattr(win, "nav_bar"):
            omnibox = win.nav_bar.omnibox
            if omnibox.hasFocus():
                QTimer.singleShot(0, omnibox.clearFocus)

    def _on_web_resource_requested(self, _sender: Any, args: Any) -> None:
        if self._blocker is None or not self._blocker.enabled or self._env is None:
            return
        try:
            req_url = str(args.Request.Uri or "")
            page_url = self._url.toString()
            if req_url and self._blocker.should_block(req_url, page_url):
                args.Response = self._env.CreateWebResourceResponse(None, 403, "Blocked", "")
                QTimer.singleShot(0, self.increment_blocked_count)
        except Exception:
            pass

    def _on_web_message_received(self, _sender: Any, args: Any) -> None:
        try:
            raw = str(args.TryGetWebMessageAsString() or "")
            if not raw:
                return
            data = json.loads(raw)
            if not isinstance(data, dict):
                return
            kind = data.get("type")
            origin = str(data.get("origin") or "")
            if kind == "arcanum_password_focus" and origin:
                QTimer.singleShot(0, lambda o=origin: self.password_field_focused.emit(o))
            elif kind == "arcanum_credentials_submit" and origin:
                user = str(data.get("username") or "")
                pwd = str(data.get("password") or "")
                if pwd:
                    QTimer.singleShot(
                        0,
                        lambda o=origin, u=user, p=pwd: self.credentials_submitted.emit(o, u, p),
                    )
        except Exception:
            pass

    def _on_favicon_changed(self, _sender: Any, _args: Any) -> None:
        if self._webview is None:
            return
        try:
            fav_uri = str(self._webview.FaviconUri or "")
            if not fav_uri:
                return
            import urllib.request

            from PySide6.QtGui import QImage

            def _fetch() -> None:
                try:
                    with urllib.request.urlopen(fav_uri, timeout=4) as resp:
                        raw = resp.read()
                    img = QImage.fromData(raw)
                    if not img.isNull():
                        from PySide6.QtGui import QPixmap

                        self._icon = QIcon(QPixmap.fromImage(img))
                        self.iconChanged.emit(self._icon)
                except Exception:
                    pass

            import threading

            threading.Thread(target=_fetch, daemon=True).start()
        except Exception:
            pass

    def _on_accelerator_key_pressed(self, _sender: Any, args: Any) -> None:
        """Transfère les raccourcis clavier navigateur (Ctrl+T, Ctrl+W, etc.) à Qt."""
        try:
            kind = args.KeyEventKind
            kind_cls = _CLR_MODULES.get("CoreWebView2KeyEventKind")
            if kind_cls is not None and kind not in (
                kind_cls.KeyDown,
                kind_cls.SystemKeyDown,
            ):
                return
            vk = int(args.VirtualKey)
            import ctypes

            user32 = ctypes.windll.user32
            ctrl = bool(user32.GetKeyState(0x11) & 0x8000)
            shift = bool(user32.GetKeyState(0x10) & 0x8000)
            if not ctrl:
                return
            win = self.window()
            if win is None:
                return
            # T = 0x54, W = 0x57, R = 0x52, L = 0x4C, K = 0x4B, F = 0x46, N = 0x4E
            if vk == 0x54 and not shift and hasattr(win, "open_new_tab"):
                args.Handled = True
                QTimer.singleShot(0, win.open_new_tab)
            elif vk == 0x54 and shift and hasattr(win, "reopen_closed_tab"):
                args.Handled = True
                QTimer.singleShot(0, win.reopen_closed_tab)
            elif vk == 0x57 and not shift and hasattr(win, "close_current_tab"):
                args.Handled = True
                QTimer.singleShot(0, win.close_current_tab)
            elif vk == 0x4C and hasattr(win, "nav_bar"):
                args.Handled = True
                QTimer.singleShot(0, win.nav_bar.focus_omnibox)
            elif vk == 0x52 and hasattr(win, "reload_or_stop"):
                args.Handled = True
                QTimer.singleShot(0, win.reload_or_stop)
            elif vk == 0x4B and hasattr(win, "open_command_palette"):
                args.Handled = True
                QTimer.singleShot(0, win.open_command_palette)
        except Exception:
            pass

    def _load_internal_page(self, url_str: str) -> None:
        qurl = QUrl(url_str)
        self._url = qurl
        self._last_navigated_url = url_str
        html_content = ""
        if self._internal_html_provider is not None:
            html_content = self._internal_html_provider(url_str)
        else:
            html_content = f"<html><body><h1>Arcanum</h1><p>{escape(url_str)}</p></body></html>"
        if self._webview is None:
            self._pending_action = lambda: self._webview.NavigateToString(html_content)
        else:
            self._webview.NavigateToString(html_content)
        self.urlChanged.emit(qurl)
        if url_str.startswith(f"{INTERNAL_SCHEME}://newtab"):
            self._newtab_loading = True
            self._typeahead_buffer.clear()
            self._typeahead_submit = False
            self.setFocus()
            QTimer.singleShot(80, self._focus_webview_programmatically)

    def _focus_webview_programmatically(self) -> None:
        if self._controller is None or self._destroying:
            return
        self._newtab_loading = False
        buffered = "".join(self._typeahead_buffer)
        should_submit = self._typeahead_submit
        self._typeahead_buffer.clear()
        self._typeahead_submit = False
        try:
            self.setFocus()
            from Microsoft.Web.WebView2.Core import (  # type: ignore[import-untyped]
                CoreWebView2MoveFocusReason,
            )

            self._controller.MoveFocus(CoreWebView2MoveFocusReason.Programmatic)
        except Exception:
            pass
        if buffered or should_submit:
            val_js = json.dumps(buffered)
            submit_js = "if (inp.form) inp.form.requestSubmit();" if should_submit else ""
            self._exec_js(
                f"(() => {{ const inp = document.querySelector('.search-box input'); "
                f"if (!inp) return; inp.focus(); inp.value = {val_js}; "
                f"inp.dispatchEvent(new Event('input', {{ bubbles: true }})); "
                f"inp.setSelectionRange(inp.value.length, inp.value.length); "
                f"{submit_js} }})();"
            )
        else:
            self._exec_js(
                "(() => { const inp = document.querySelector('.search-box input'); if (inp) inp.focus(); })();"
            )

    def _exec_js(self, script: str, callback: Callable[[Any], None] | None = None) -> None:
        if self._webview is None:
            if callback is not None:
                QTimer.singleShot(0, lambda: callback(""))
            return
        task = self._webview.ExecuteScriptAsync(script)
        if callback is None:
            return
        awaiter = task.GetAwaiter()

        def _poll() -> None:
            if self._destroying:
                return
            if not awaiter.IsCompleted:
                QTimer.singleShot(10, _poll)
                return
            try:
                raw = str(awaiter.GetResult() or "")
                try:
                    val = json.loads(raw) if raw else ""
                except Exception:
                    val = raw
            except Exception:
                val = ""
            callback(val)

        QTimer.singleShot(0, _poll)

    # ------------------------------------------------------------------ #
    # API compatible avec ArcanumWebView                                  #
    # ------------------------------------------------------------------ #
    def page(self) -> _WebView2PageShim:
        return self._page_shim

    def history(self) -> _WebView2HistoryShim:
        return self._history_shim

    def url(self) -> QUrl:
        return self._url

    def title(self) -> str:
        return self._title

    def icon(self) -> QIcon:
        return self._icon

    def load(self, url: QUrl) -> None:
        url_str = url.toString()
        self._url = QUrl(url)
        self._last_navigated_url = url_str
        if url_str.startswith(f"{INTERNAL_SCHEME}://"):
            self._load_internal_page(url_str)
            return
        if self._webview is None:
            self._pending_action = lambda u=url_str: self._webview.Navigate(u)
        else:
            self._webview.Navigate(url_str)

    def setUrl(self, url: QUrl) -> None:  # noqa: N802 (Qt API)
        self.load(url)

    def setHtml(self, html_str: str, _base_url: QUrl | None = None) -> None:  # noqa: N802
        if self._webview is None:
            self._pending_action = lambda h=html_str: self._webview.NavigateToString(h)
        else:
            self._webview.NavigateToString(html_str)

    def reload(self) -> None:
        if self._url.scheme() == INTERNAL_SCHEME:
            self._load_internal_page(self._url.toString())
        elif self._webview is not None:
            self._webview.Reload()

    def stop(self) -> None:
        if self._webview is not None:
            self._webview.Stop()

    def back(self) -> None:
        if self._webview is not None and self._webview.CanGoBack:
            self._webview.GoBack()

    def forward(self) -> None:
        if self._webview is not None and self._webview.CanGoForward:
            self._webview.GoForward()

    def findText(self, _text: str, _flags: Any = None) -> None:  # noqa: N802
        pass

    def open_devtools(self) -> None:
        if self._webview is not None:
            self._webview.OpenDevToolsWindow()

    def zoomFactor(self) -> float:  # noqa: N802 (Qt API)
        return self._zoom_factor

    def setZoomFactor(self, factor: float) -> None:  # noqa: N802 (Qt API)
        self._zoom_factor = max(0.25, min(5.0, float(factor)))
        if self._controller is not None:
            self._controller.ZoomFactor = self._zoom_factor

    def zoom_in(self) -> float:
        return self._set_zoom(min(5.0, round(self._zoom_factor + 0.1, 2)))

    def zoom_out(self) -> float:
        return self._set_zoom(max(0.25, round(self._zoom_factor - 0.1, 2)))

    def zoom_reset(self, default_zoom: float = 1.0) -> float:
        return self._set_zoom(default_zoom)

    def _set_zoom(self, factor: float) -> float:
        self.setZoomFactor(factor)
        return self._zoom_factor

    def toggle_mute(self) -> bool:
        self._set_muted(not self._muted)
        return self._muted

    def _set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if self._webview is not None:
            self._webview.IsMuted = self._muted

    def is_muted(self) -> bool:
        return self._muted

    @property
    def blocked_count(self) -> int:
        return self._blocked_count

    def increment_blocked_count(self) -> None:
        self._blocked_count += 1
        self.blocked_count_changed.emit(self._blocked_count)

    def reset_blocked_count(self) -> None:
        if self._blocked_count != 0:
            self._blocked_count = 0
            self.blocked_count_changed.emit(0)

    def record_media_stream(self, url: str, label: str) -> None:
        if any(existing_url == url for existing_url, _ in self._sniffed_streams):
            return
        self._sniffed_streams.append((url, label))
        if len(self._sniffed_streams) > 40:
            self._sniffed_streams.pop(0)

    def sniffed_streams(self) -> list[tuple[str, str]]:
        return list(self._sniffed_streams)

    def apply_webgl_policy_for_url(self, _url_str: str) -> bool:
        return self._global_webgl_enabled

    def is_webgl_currently_enabled(self) -> bool:
        return self._global_webgl_enabled

    def last_navigated_url(self) -> str:
        return self._last_navigated_url or self._url.toString()

    def autofill_credentials(self, username: str, password: str) -> None:
        u_js = json.dumps(username)
        p_js = json.dumps(password)
        script = f"""(() => {{
            const pwd = document.querySelector('input[type="password"]');
            if (!pwd) return;
            const form = pwd.form || document;
            const user = form.querySelector('input[type="email"], input[type="text"], input[name*="user" i], input[name*="mail" i], input[name*="login" i]');
            const setVal = (el, val) => {{
                if (!el) return;
                const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
                if (setter) setter.call(el, val); else el.value = val;
                el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                el.dispatchEvent(new Event('change', {{ bubbles: true }}));
            }};
            setVal(user, {u_js});
            setVal(pwd, {p_js});
            if (pwd.dataset) pwd.dataset.arcanumFilled = '1';
        }})();"""
        self._exec_js(script)

    def show_crash_recovery_fallback(self, failed_url: str) -> None:
        safe_url = escape(failed_url or "about:blank", quote=True)
        self.setHtml(
            f"<html><body style='background:#0f111a;color:#e5e7eb;font-family:sans-serif;padding:40px'>"
            f"<h2>Page interrompue</h2><p>{safe_url}</p>"
            f"<a href='{safe_url}' style='color:#818cf8'>Réessayer</a></body></html>"
        )

    # ------------------------------------------------------------------ #
    # Cycle de vie Qt / HWND                                              #
    # ------------------------------------------------------------------ #
    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._sync_bounds()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().showEvent(event)
        if self._controller is not None:
            self._controller.IsVisible = True
            self._sync_bounds()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().hideEvent(event)
        if self._controller is not None:
            self._controller.IsVisible = False

    def changeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().changeEvent(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._sync_bounds()

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if self._newtab_loading:
            from PySide6.QtCore import Qt as _Qt

            key = event.key()
            mods = event.modifiers()
            if key == _Qt.Key.Key_Backspace:
                if self._typeahead_buffer:
                    self._typeahead_buffer.pop()
                event.accept()
                return
            if key in (_Qt.Key.Key_Return, _Qt.Key.Key_Enter):
                self._typeahead_submit = True
                event.accept()
                return
            if not (mods & (_Qt.KeyboardModifier.ControlModifier | _Qt.KeyboardModifier.AltModifier)):
                text = event.text()
                if text and text.isprintable():
                    self._typeahead_buffer.append(text)
                    event.accept()
                    return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        self._destroying = True
        if self._controller is not None:
            try:
                self._controller.Close()
            except Exception:
                pass
            self._controller = None
            self._webview = None
        super().closeEvent(event)
