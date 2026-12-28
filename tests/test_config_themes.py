"""Tests unitaires pour ConfigManager, EventBus et ThemeManager."""

from __future__ import annotations

import json
from pathlib import Path

from arcanum.core.config import ConfigManager
from arcanum.core.events import Event, EventBus
from arcanum.core.paths import package_resource_path
from arcanum.themes.manager import ThemeManager


def test_config_persistence_events_and_sanitization(tmp_path: Path) -> None:
    bus = EventBus()
    received: list[tuple[str, object]] = []
    bus.subscribe(Event.CONFIG_CHANGED, lambda key, value, **_: received.append((key, value)))

    cm = ConfigManager(data_dir=tmp_path, event_bus=bus)
    assert cm.config_path.exists()
    assert cm.config.theme == "midnight"

    cm.set("theme", "nord")
    cm.set("default_zoom", 99.0)  # doit être borné à 5.0
    cm.set("tab_position", "invalid")  # doit retomber sur "top"

    assert cm.config.default_zoom == 5.0
    assert cm.config.tab_position == "top"
    assert ("theme", "nord") in received

    # Rechargement depuis le disque
    cm2 = ConfigManager(data_dir=tmp_path)
    assert cm2.config.theme == "nord"
    assert cm2.config.default_zoom == 5.0


def test_config_recovers_from_corrupt_json(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text("{json invalide", encoding="utf-8")
    cm = ConfigManager(data_dir=tmp_path)
    assert cm.config.search_engine == "duckduckgo"


def test_theme_manager_presets_custom_theme_and_qss(tmp_path: Path) -> None:
    user_themes = tmp_path / "themes"
    user_themes.mkdir()

    custom_theme = {
        "id": "sunset",
        "name": "Sunset Dev",
        "author": "Test",
        "is_dark": True,
        "colors": {
            "bg_primary": "#1A1016",
            "bg_secondary": "#241620",
            "bg_elevated": "#2E1C29",
            "bg_hover": "#3A2334",
            "border": "#492C41",
            "text_primary": "#FDF2F8",
            "text_secondary": "#D1A3BE",
            "accent": "#F43F5E",
            "accent_hover": "#FB7185",
            "accent_text": "#FFFFFF",
            "success": "#10B981",
            "warning": "#F59E0B",
            "danger": "#EF4444",
            "private_accent": "#A855F7",
        },
    }
    (user_themes / "sunset.json").write_text(json.dumps(custom_theme), encoding="utf-8")

    tm = ThemeManager(user_themes_dir=user_themes)
    ids = {t.id for t in tm.list_themes()}
    assert {"midnight", "parchment", "nord", "emerald_dark", "sunset"}.issubset(ids)

    sunset = tm.get_theme("sunset")
    qss_normal = tm.build_qss(sunset, is_private=False)
    qss_private = tm.build_qss(sunset, is_private=True)
    assert "#F43F5E" in qss_normal
    assert "#A855F7" in qss_private

    # Repli sur midnight si inconnu
    assert tm.get_theme("inexistant").id == "midnight"


def test_package_resource_path_resolves_bundled_files() -> None:
    assert package_resource_path("privacy", "default_blocklist.txt").is_file()
    assert package_resource_path("themes", "presets", "midnight.json").is_file()
