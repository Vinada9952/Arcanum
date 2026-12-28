"""Gestionnaire de configuration typée et persistante pour Arcanum.

Toutes les préférences utilisateur sont centralisées dans la dataclass
``BrowserConfig`` et sérialisées en JSON lisible dans le dossier de profil.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from arcanum.core.events import Event, EventBus
from arcanum.core.workspaces import default_workspaces

logger = logging.getLogger(__name__)


def default_speed_dial() -> list[dict[str, str]]:
    """Retourne les raccourcis par défaut affichés sur la page Nouvel Onglet."""
    return [
        {"title": "DuckDuckGo", "url": "https://duckduckgo.com", "icon": "D"},
        {"title": "Wikipédia", "url": "https://fr.wikipedia.org", "icon": "W"},
        {"title": "GitHub", "url": "https://github.com", "icon": "G"},
        {"title": "MDN Web Docs", "url": "https://developer.mozilla.org", "icon": "M"},
        {"title": "Python Docs", "url": "https://docs.python.org/3/", "icon": "P"},
        {"title": "OpenStreetMap", "url": "https://www.openstreetmap.org", "icon": "O"},
    ]


def default_app_data_dir() -> Path:
    """Retourne le répertoire standard de données utilisateur selon l'OS."""
    env_override = os.environ.get("ARCANUM_DATA_DIR")
    if env_override:
        return Path(env_override).expanduser().resolve()

    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "Arcanum"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Arcanum"
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else (Path.home() / ".config")
    return base / "arcanum"


def default_downloads_dir() -> str:
    """Retourne le dossier de téléchargements par défaut de l'utilisateur."""
    downloads = Path.home() / "Downloads"
    return str(downloads)


@dataclass
class BrowserConfig:
    """Structure complète des préférences d'Arcanum."""

    homepage: str = "arcanum://newtab"
    search_engine: str = "duckduckgo"
    custom_search_url: str = ""
    theme: str = "midnight"
    tab_position: str = "top"  # "top" (horizontal) ou "left" (vertical)
    restore_session: bool = True

    # Vie privée & Arcanum Shield
    shield_enabled: bool = True
    strip_tracking_params: bool = True
    send_dnt: bool = True
    send_gpc: bool = True
    shield_allowlist: list[str] = field(default_factory=list)
    cookie_keep_sites: list[str] = field(default_factory=list)
    webgl_disabled_hosts: list[str] = field(default_factory=list)

    # Interface & ergonomie
    sidebar_visible: bool = False
    sidebar_width: int = 310
    show_bookmarks_bar: bool = False
    default_zoom: float = 1.0
    smooth_scrolling: bool = True
    render_backend: str = "opengl"  # "opengl" (fluide), "d3d11", ou "software" (sans échec)
    javascript_enabled: bool = True
    download_dir: str = field(default_factory=default_downloads_dir)

    # Plugins actifs par identifiant
    enabled_plugins: list[str] = field(
        default_factory=lambda: ["reader_mode", "dark_web", "focus_timer"]
    )

    # Raccourcis de la page d'accueil
    speed_dial: list[dict[str, str]] = field(default_factory=default_speed_dial)

    # Espaces de travail isolés (barre gauche façon Opera)
    workspaces: list[dict[str, str]] = field(default_factory=default_workspaces)
    active_workspace_id: str = "personal"

    # Pages rapides (panneaux web coulissants depuis la barre gauche)
    web_panels: list[dict[str, str]] = field(default_factory=list)
    panel_width: int = 440

    # Fond d'écran des pages internes : none, aurora, galaxy, gradient, image, video
    wallpaper_mode: str = "aurora"
    wallpaper_color_a: str = "#6366F1"
    wallpaper_color_b: str = "#EC4899"
    wallpaper_color_c: str = "#06B6D4"
    wallpaper_path: str = ""
    wallpaper_dim: int = 25


class ConfigManager:
    """Charge, valide, modifie et sauvegarde la configuration JSON d'Arcanum."""

    def __init__(
        self,
        data_dir: Path | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self.data_dir: Path = (data_dir or default_app_data_dir()).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path: Path = self.data_dir / "config.json"
        self.event_bus = event_bus
        self.config: BrowserConfig = BrowserConfig()
        self.load()

    def load(self) -> BrowserConfig:
        """Charge ``config.json`` depuis le disque (ou crée les valeurs par défaut)."""
        if not self.config_path.exists():
            self.config = BrowserConfig()
            self.save()
            return self.config

        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Le fichier de configuration doit contenir un objet JSON.")
            valid_fields = BrowserConfig.__dataclass_fields__
            filtered = {k: v for k, v in raw.items() if k in valid_fields}
            self.config = BrowserConfig(**filtered)
            self._sanitize()
        except Exception:
            logger.exception(
                "Impossible de lire %s ; utilisation de la configuration par défaut.",
                self.config_path,
            )
            self.config = BrowserConfig()
        return self.config

    def _sanitize(self) -> None:
        """Garantit la cohérence des valeurs chargées."""
        if self.config.tab_position not in ("top", "left"):
            self.config.tab_position = "top"
        if self.config.render_backend not in ("opengl", "d3d11", "software"):
            self.config.render_backend = "opengl"
        if self.config.wallpaper_mode not in ("none", "aurora", "galaxy", "gradient", "image", "video"):
            self.config.wallpaper_mode = "aurora"
        for key, default in (
            ("wallpaper_color_a", "#6366F1"),
            ("wallpaper_color_b", "#EC4899"),
            ("wallpaper_color_c", "#06B6D4"),
        ):
            if not re.match(r"^#[0-9a-fA-F]{6}$", str(getattr(self.config, key))):
                setattr(self.config, key, default)
        self.config.wallpaper_dim = max(0, min(80, int(self.config.wallpaper_dim)))
        self.config.panel_width = max(320, min(900, int(self.config.panel_width)))
        self.config.default_zoom = max(0.25, min(5.0, float(self.config.default_zoom)))
        self.config.sidebar_width = max(220, min(600, int(self.config.sidebar_width)))
        self.config.webgl_disabled_hosts = sorted(
            {
                h.strip().lower().removeprefix("www.")
                for h in (self.config.webgl_disabled_hosts or [])
                if isinstance(h, str) and h.strip()
            }
        )
        if not self.config.download_dir:
            self.config.download_dir = default_downloads_dir()

    def save(self) -> None:
        """Enregistre la configuration courante dans ``config.json``."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(asdict(self.config), indent=2, ensure_ascii=False)
        self.config_path.write_text(payload + "\n", encoding="utf-8")

    def get(self, key: str, default: Any = None) -> Any:
        """Récupère une clé de configuration."""
        return getattr(self.config, key, default)

    def set(self, key: str, value: Any, *, save: bool = True) -> None:
        """Met à jour une préférence, sauvegarde et notifie le bus d'événements."""
        if not hasattr(self.config, key):
            raise KeyError(f"Clé de configuration inconnue : {key}")
        old_value = getattr(self.config, key)
        setattr(self.config, key, value)
        self._sanitize()
        if save:
            self.save()
        if self.event_bus and old_value != getattr(self.config, key):
            self.event_bus.emit(
                Event.CONFIG_CHANGED,
                key=key,
                value=getattr(self.config, key),
                old_value=old_value,
            )

    def update(self, **kwargs: Any) -> None:
        """Met à jour plusieurs préférences en une seule sauvegarde."""
        changed: dict[str, tuple[Any, Any]] = {}
        for key, value in kwargs.items():
            if not hasattr(self.config, key):
                raise KeyError(f"Clé de configuration inconnue : {key}")
            old = getattr(self.config, key)
            setattr(self.config, key, value)
            if old != value:
                changed[key] = (old, value)
        self._sanitize()
        self.save()
        if self.event_bus:
            for key, (old, new) in changed.items():
                self.event_bus.emit(Event.CONFIG_CHANGED, key=key, value=new, old_value=old)

    def reset_defaults(self) -> BrowserConfig:
        """Réinitialise toutes les préférences aux valeurs par défaut."""
        self.config = BrowserConfig()
        self.save()
        if self.event_bus:
            self.event_bus.emit(Event.CONFIG_CHANGED, key="*", value=None, old_value=None)
        return self.config
