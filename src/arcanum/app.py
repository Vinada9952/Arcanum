"""Point d'entrée principal et gestion du cycle de vie de l'application Arcanum."""

from __future__ import annotations

import argparse
import faulthandler
import logging
import os
import re
import sys
from pathlib import Path

from arcanum.core.bootstrap import VALID_RENDERERS, configure_qt_environment

# Assure la configuration Qt/Chromium avant l'import PySide6 même si app.py est importé directement
configure_qt_environment(sys.argv[1:])

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface  # noqa: E402
from PySide6.QtWebEngineCore import QWebEngineProfile  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from arcanum import APP_NAME, APP_ORG, APP_VERSION  # noqa: E402
from arcanum.core.config import ConfigManager  # noqa: E402
from arcanum.core.crash_guard import (  # noqa: E402
    CrashJournal,
    run_supervisor_loop,
    should_supervise_process,
)
from arcanum.core.events import EventBus  # noqa: E402
from arcanum.core.password_vault import PasswordVault  # noqa: E402
from arcanum.core.paths import package_resource_path  # noqa: E402
from arcanum.core.storage import StorageManager  # noqa: E402
from arcanum.core.url_utils import INTERNAL_SCHEME, resolve_omnibox_input  # noqa: E402
from arcanum.core.workspaces import sanitize_workspace_id  # noqa: E402
from arcanum.extensions.manager import ExtensionManager  # noqa: E402
from arcanum.media.local_server import LocalMediaServer  # noqa: E402
from arcanum.privacy.blocklist import DEFAULT_BLOCKLIST_PATH, TrackerBlocker  # noqa: E402
from arcanum.privacy.cookies import CookieManager  # noqa: E402
from arcanum.privacy.cosmetic import sync_shield_scripts_on_profile  # noqa: E402
from arcanum.privacy.interceptor import ArcanumRequestInterceptor  # noqa: E402
from arcanum.themes.manager import ThemeManager  # noqa: E402
from arcanum.ui.internal_pages import ArcanumSchemeHandler, register_arcanum_url_scheme  # noqa: E402
from arcanum.ui.main_window import MainWindow  # noqa: E402
from arcanum.ui.password_manager_dialog import unlock_vault_at_startup  # noqa: E402
from arcanum.ui.smooth_scroll import sync_smooth_scroll_on_profile  # noqa: E402


def _clean_user_agent(raw_ua: str) -> str:
    """Retire le jeton ``QtWebEngine/...`` pour recevoir les bundles Chromium rapides standards."""
    return re.sub(r"\s*QtWebEngine/\S+", "", raw_ua).strip()


class ArcanumApplication:
    """Orchestrateur global gérant les profils, fenêtres et ressources partagées."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        qt_app: QApplication | None = None,
        webgl_enabled: bool = True,
        recovered_host: str = "",
    ) -> None:
        # Requis par Qt WebEngine avant la création de QApplication
        if QApplication.instance() is None:
            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
            backend = os.environ.get("QSG_RHI_BACKEND", "").lower()
            if backend == "software":
                QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
            elif backend == "opengl":
                QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)
        # Enregistrer arcanum:// avant toute instanciation de QApplication / QWebEngineProfile
        register_arcanum_url_scheme()

        self.qt_app = qt_app or QApplication.instance() or QApplication(sys.argv)
        self.qt_app.setApplicationName(APP_NAME)
        self.qt_app.setOrganizationName(APP_ORG)
        self.qt_app.setApplicationVersion(APP_VERSION)
        self.webgl_enabled = webgl_enabled
        self.recovered_host = recovered_host

        # Appliquer l'icône d'application si présente (mode source ou exécutable compilé)
        for icon_candidate in (
            package_resource_path("assets", "arcanum.ico"),
            Path(__file__).resolve().parent.parent.parent / "assets" / "arcanum.ico",
        ):
            if icon_candidate.exists():
                self.qt_app.setWindowIcon(QIcon(str(icon_candidate)))
                break

        self.event_bus = EventBus()
        self.config_manager = ConfigManager(data_dir=data_dir, event_bus=self.event_bus)
        self.crash_journal = CrashJournal(self.config_manager.data_dir)
        self.storage = StorageManager(self.config_manager.data_dir / "arcanum.db")
        self.password_vault = PasswordVault(self.config_manager.data_dir / "passwords.vault")
        self.theme_manager = ThemeManager(user_themes_dir=self.config_manager.data_dir / "themes")

        # Charger la liste intégrée + éventuelle liste utilisateur
        blocklist_files = [DEFAULT_BLOCKLIST_PATH]
        custom_blocklist = self.config_manager.data_dir / "custom_blocklist.txt"
        if custom_blocklist.exists():
            blocklist_files.append(custom_blocklist)

        cfg = self.config_manager.config
        self.blocker = TrackerBlocker(
            blocklist_files=blocklist_files,
            allowlist=cfg.shield_allowlist,
            enabled=cfg.shield_enabled,
        )
        self.extension_manager = ExtensionManager(self.config_manager.data_dir / "extensions")
        self.media_server = LocalMediaServer()

        # Listes de références actives (initialisées avant la création des profils)
        self.windows: list[MainWindow] = []
        self._workspace_profiles: dict[str, QWebEngineProfile] = {}
        self._private_profiles: list[QWebEngineProfile] = []
        self._scheme_handlers: list[ArcanumSchemeHandler] = []
        self._interceptors: list[ArcanumRequestInterceptor] = []

        # Profil standard par défaut (espace actif)
        default_ws = sanitize_workspace_id(self.config_manager.config.active_workspace_id or "personal")
        self.standard_profile = self.get_or_create_workspace_profile(default_ws)

    def get_or_create_workspace_profile(self, workspace_id: str) -> QWebEngineProfile:
        """Retourne le ``QWebEngineProfile`` isolé (cookies, cache, stockage) d'un espace."""
        ws_key = sanitize_workspace_id(workspace_id)
        existing = self._workspace_profiles.get(ws_key)
        if existing is not None:
            return existing
        profile = self._create_profile(is_private=False, workspace_id=ws_key)
        self._workspace_profiles[ws_key] = profile
        return profile

    def _create_profile(
        self,
        *,
        is_private: bool,
        workspace_id: str = "personal",
    ) -> QWebEngineProfile:
        cfg = self.config_manager.config
        if is_private:
            # Un profil sans nom de stockage est strictement en mémoire (off-the-record)
            profile = QWebEngineProfile(self.qt_app)
            profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
            )
        else:
            ws_key = sanitize_workspace_id(workspace_id)
            profile = QWebEngineProfile(f"arcanum_ws_{ws_key}", self.qt_app)
            web_dir = self.config_manager.data_dir / "webengine" / "workspaces" / ws_key
            web_dir.mkdir(parents=True, exist_ok=True)
            profile.setPersistentStoragePath(str(web_dir / "storage"))
            profile.setCachePath(str(web_dir / "cache"))
            profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
            profile.setHttpCacheMaximumSize(256 * 1024 * 1024)  # 256 Mo de cache disque
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies
            )

        profile.setHttpUserAgent(_clean_user_agent(profile.httpUserAgent()))

        handler = ArcanumSchemeHandler(
            self.config_manager,
            self.storage,
            self.theme_manager,
            self.blocker,
            is_private=is_private,
            media_server=self.media_server,
            parent=profile,
        )
        profile.installUrlSchemeHandler(INTERNAL_SCHEME.encode("ascii"), handler)
        self._scheme_handlers.append(handler)

        interceptor = ArcanumRequestInterceptor(
            self.blocker,
            strip_params=cfg.strip_tracking_params,
            send_dnt=cfg.send_dnt,
            send_gpc=cfg.send_gpc,
            parent=profile,
        )
        profile.setUrlRequestInterceptor(interceptor)
        self._interceptors.append(interceptor)
        profile._arcanum_interceptor = interceptor  # type: ignore[attr-defined]
        profile._arcanum_cookie_manager = CookieManager(profile, parent=profile)  # type: ignore[attr-defined]

        # Injecter les scripts Arcanum Shield (dont YouTube), défilement fluide et extensions actives
        sync_shield_scripts_on_profile(profile, self.blocker)
        sync_smooth_scroll_on_profile(profile, enabled=cfg.smooth_scrolling)
        self.extension_manager.sync_profile_scripts(profile)
        return profile

    def sync_all_profile_scripts(self) -> None:
        """Synchronise les scripts Shield, défilement fluide & Extensions sur tous les profils."""
        smooth = self.config_manager.config.smooth_scrolling
        all_profiles = list(self._workspace_profiles.values()) + list(self._private_profiles)
        for profile in all_profiles:
            sync_shield_scripts_on_profile(profile, self.blocker)
            sync_smooth_scroll_on_profile(profile, enabled=smooth)
            self.extension_manager.sync_profile_scripts(profile)

    def create_window(
        self,
        *,
        is_private: bool = False,
        initial_urls: list[str] | None = None,
    ) -> MainWindow:
        """Crée et enregistre une nouvelle fenêtre principale Arcanum."""
        if is_private:
            profile = self._create_profile(is_private=True, workspace_id="private")
            self._private_profiles.append(profile)
            workspace_provider = lambda _wid, p=profile: p  # noqa: E731
        else:
            default_ws = sanitize_workspace_id(
                self.config_manager.config.active_workspace_id or "personal"
            )
            profile = self.get_or_create_workspace_profile(default_ws)
            workspace_provider = self.get_or_create_workspace_profile

        interceptor: ArcanumRequestInterceptor = profile._arcanum_interceptor  # type: ignore[attr-defined]
        cookie_manager: CookieManager = profile._arcanum_cookie_manager  # type: ignore[attr-defined]
        window = MainWindow(
            profile=profile,
            config_manager=self.config_manager,
            storage=self.storage,
            theme_manager=self.theme_manager,
            blocker=self.blocker,
            interceptor=interceptor,
            cookie_manager=cookie_manager,
            extension_manager=self.extension_manager,
            event_bus=self.event_bus,
            is_private=is_private,
            on_new_window=lambda priv, urls=None: self._open_focused_window(
                is_private=priv, initial_urls=urls
            ),
            on_sync_scripts=self.sync_all_profile_scripts,
            get_workspace_profile=workspace_provider,
            initial_urls=initial_urls,
            webgl_enabled=self.webgl_enabled,
            password_vault=self.password_vault,
            crash_journal=self.crash_journal,
            recovered_host=self.recovered_host,
        )
        self.windows.append(window)
        window.destroyed.connect(
            lambda _obj=None, w=window: self.windows.remove(w) if w in self.windows else None
        )
        window.show()
        return window

    def _open_focused_window(
        self,
        *,
        is_private: bool = False,
        initial_urls: list[str] | None = None,
    ) -> MainWindow:
        win = self.create_window(is_private=is_private, initial_urls=initial_urls)
        win.raise_()
        win.activateWindow()
        return win

    def run(self, *, is_private: bool = False, initial_urls: list[str] | None = None) -> int:
        """Ouvre la première fenêtre et lance la boucle d'événements Qt."""
        self.crash_journal.mark_session_started(initial_urls)
        if not is_private:
            unlock_vault_at_startup(self.password_vault)
        self.create_window(is_private=is_private, initial_urls=initial_urls)
        exit_code = self.qt_app.exec()
        self.password_vault.lock()
        self.crash_journal.mark_clean_exit()
        self.media_server.stop()
        self.storage.close()
        return exit_code


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Analyse les arguments en ligne de commande d'Arcanum."""
    parser = argparse.ArgumentParser(
        prog="arcanum",
        description=f"{APP_NAME} — Navigateur web open-source moderne et respectueux de la vie privée.",
    )
    parser.add_argument(
        "urls",
        nargs="*",
        help="URL(s) ou requêtes à ouvrir au démarrage.",
    )
    parser.add_argument(
        "--private",
        action="store_true",
        help="Ouvrir directement en mode Navigation Privée.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Répertoire personnalisé pour la configuration, les thèmes, les plugins et le profil.",
    )
    parser.add_argument(
        "--renderer",
        choices=VALID_RENDERERS,
        default="auto",
        help="Backend graphique Qt/Chromium (défaut : opengl accéléré).",
    )
    parser.add_argument(
        "--disable-gpu",
        action="store_true",
        help="Alias pour --renderer=software.",
    )
    parser.add_argument(
        "--disable-webgl",
        action="store_true",
        help="Désactive WebGL globalement sans désactiver les autres fonctions GPU.",
    )
    parser.add_argument("--safe-gpu", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--no-supervisor",
        action="store_true",
        help="Exécute Arcanum sans superviseur de relance automatique anti-crash.",
    )
    parser.add_argument(
        "--recovered-host",
        default="",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Active les journaux détaillés dans la console.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_NAME} {APP_VERSION}",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée CLI ``arcanum`` / ``python -m arcanum``."""
    if argv is None and should_supervise_process(sys.argv[1:]):
        return run_supervisor_loop(sys.argv[1:])

    args = parse_args(argv)
    if args.debug and sys.stderr is not None:
        faulthandler.enable()
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.WARNING,
        format="%(levelname)s [%(name)s] %(message)s",
    )

    app = ArcanumApplication(
        data_dir=args.data_dir,
        webgl_enabled=not args.disable_webgl,
        recovered_host=args.recovered_host,
    )
    cfg = app.config_manager.config
    resolved_urls = [
        resolve_omnibox_input(
            raw,
            search_engine=cfg.search_engine,
            custom_search_url=cfg.custom_search_url,
        )
        for raw in args.urls
    ]
    return app.run(is_private=args.private, initial_urls=resolved_urls or None)


if __name__ == "__main__":
    raise SystemExit(main())
