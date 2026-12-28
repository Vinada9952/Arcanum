"""Gestionnaire de thèmes déclaratifs JSON et générateur de feuilles de style QSS."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from arcanum.core.paths import package_resource_path

logger = logging.getLogger(__name__)

PRESETS_DIR = package_resource_path("themes", "presets")

REQUIRED_COLOR_KEYS: tuple[str, ...] = (
    "bg_primary",
    "bg_secondary",
    "bg_elevated",
    "bg_hover",
    "border",
    "text_primary",
    "text_secondary",
    "accent",
    "accent_hover",
    "accent_text",
    "success",
    "warning",
    "danger",
    "private_accent",
)


@dataclass(frozen=True)
class Theme:
    """Représentation d'un thème complet Arcanum."""

    id: str
    name: str
    author: str
    is_dark: bool
    colors: dict[str, str]

    def color(self, key: str, fallback: str = "#888888") -> str:
        """Retourne une couleur hexadécimale du thème."""
        return self.colors.get(key, fallback)


class ThemeManager:
    """Découvre les thèmes intégrés + personnalisés et compile les styles QSS."""

    def __init__(self, user_themes_dir: Path | None = None) -> None:
        self.user_themes_dir = user_themes_dir
        self._themes: dict[str, Theme] = {}
        self.reload()

    def reload(self) -> None:
        """Recharge tous les thèmes depuis ``presets/`` et le dossier utilisateur."""
        self._themes.clear()
        self._load_directory(PRESETS_DIR)
        if self.user_themes_dir is not None:
            self.user_themes_dir.mkdir(parents=True, exist_ok=True)
            self._load_directory(self.user_themes_dir)

    def _load_directory(self, directory: Path) -> None:
        if not directory.exists():
            return
        for path in sorted(directory.glob("*.json")):
            theme = self._load_theme_file(path)
            if theme is not None:
                self._themes[theme.id] = theme

    @staticmethod
    def _load_theme_file(path: Path) -> Theme | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            colors = data.get("colors", {})
            if not isinstance(colors, dict):
                raise ValueError("La clé 'colors' doit être un dictionnaire.")
            missing = [k for k in REQUIRED_COLOR_KEYS if k not in colors]
            if missing:
                raise ValueError(f"Couleurs manquantes : {', '.join(missing)}")
            return Theme(
                id=str(data.get("id") or path.stem),
                name=str(data.get("name") or path.stem.title()),
                author=str(data.get("author") or "Inconnu"),
                is_dark=bool(data.get("is_dark", True)),
                colors={k: str(v) for k, v in colors.items()},
            )
        except Exception:
            logger.exception("Impossible de charger le thème %s", path)
            return None

    def list_themes(self) -> list[Theme]:
        """Retourne tous les thèmes disponibles triés par nom."""
        return sorted(self._themes.values(), key=lambda t: t.name.lower())

    def get_theme(self, theme_id: str) -> Theme:
        """Retourne un thème par son identifiant (repli sur ``midnight``)."""
        if theme_id in self._themes:
            return self._themes[theme_id]
        if "midnight" in self._themes:
            return self._themes["midnight"]
        return next(iter(self._themes.values()))

    def build_qss(self, theme: Theme, *, is_private: bool = False) -> str:
        """Génère la feuille de style Qt complète correspondant au thème donné."""
        c = dict(theme.colors)
        accent = c["private_accent"] if is_private else c["accent"]
        accent_hover = c["private_accent"] if is_private else c["accent_hover"]

        return f"""
        QMainWindow, QDialog {{
            background-color: {c['bg_primary']};
            color: {c['text_primary']};
            font-family: "Segoe UI", "Inter", "Ubuntu", sans-serif;
            font-size: 13px;
        }}

        QWidget {{
            color: {c['text_primary']};
        }}

        /* Barre de navigation */
        QWidget#NavigationBar {{
            background-color: {c['bg_secondary']};
            border-bottom: 1px solid {c['border']};
        }}

        /* Omnibox (barre d'adresse) */
        QLineEdit#Omnibox {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1.5px solid {c['border']};
            border-radius: 16px;
            padding: 6px 14px;
            font-size: 13px;
            selection-background-color: {accent};
            selection-color: {c['accent_text']};
        }}
        QLineEdit#Omnibox:focus {{
            border-color: {accent};
            background-color: {c['bg_primary']};
        }}

        /* Champs de saisie génériques */
        QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {c['border']};
            border-radius: 8px;
            padding: 5px 10px;
            selection-background-color: {accent};
            selection-color: {c['accent_text']};
        }}
        QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
            border-color: {accent};
        }}
        QComboBox QAbstractItemView {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {c['border']};
            selection-background-color: {accent};
            selection-color: {c['accent_text']};
        }}

        /* Boutons d'outils & badges */
        QToolButton {{
            background-color: transparent;
            color: {c['text_primary']};
            border: none;
            border-radius: 8px;
            padding: 6px;
        }}
        QToolButton:hover {{
            background-color: {c['bg_hover']};
        }}
        QToolButton:pressed {{
            background-color: {c['border']};
        }}
        QToolButton:disabled {{
            color: {c['text_secondary']};
        }}
        QToolButton#ShieldButton {{
            background-color: {c['bg_elevated']};
            border: 1px solid {c['border']};
            border-radius: 12px;
            padding: 4px 10px;
            font-weight: 600;
            font-size: 12px;
        }}
        QToolButton#ShieldButton:hover {{
            border-color: {accent};
        }}
        QLabel#PrivateBadge {{
            background-color: {c['private_accent']};
            color: #FFFFFF;
            border-radius: 10px;
            padding: 3px 10px;
            font-weight: 700;
            font-size: 11px;
        }}

        /* Boutons standards */
        QPushButton {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {c['border']};
            border-radius: 8px;
            padding: 6px 14px;
            font-weight: 500;
        }}
        QPushButton:hover {{
            background-color: {c['bg_hover']};
            border-color: {accent};
        }}
        QPushButton[accent="true"] {{
            background-color: {accent};
            color: {c['accent_text']};
            border: 1px solid {accent};
            font-weight: 600;
        }}
        QPushButton[accent="true"]:hover {{
            background-color: {accent_hover};
        }}
        QPushButton[danger="true"] {{
            background-color: {c['danger']};
            color: #FFFFFF;
            border: none;
        }}

        /* Barre d'onglets */
        QTabWidget::pane {{
            border: none;
            background-color: {c['bg_primary']};
        }}
        QTabBar {{
            background-color: {c['bg_primary']};
            qproperty-drawBase: 0;
        }}
        QTabBar::tab {{
            background-color: {c['bg_secondary']};
            color: {c['text_secondary']};
            border: 1px solid transparent;
            border-radius: 8px;
            padding: 6px 28px 6px 12px;
            margin: 3px 2px;
            min-width: 120px;
            max-width: 230px;
        }}
        QTabBar::tab:hover {{
            background-color: {c['bg_hover']};
            color: {c['text_primary']};
        }}
        QTabBar::tab:selected {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {accent};
            font-weight: 600;
        }}
        QToolButton#TabCloseButton {{
            background-color: transparent;
            border: none;
            border-radius: 5px;
            padding: 0px;
            margin: 0px;
        }}
        QToolButton#TabCloseButton:hover {{
            background-color: {c['bg_hover']};
        }}
        QToolButton#NewTabButton {{
            background-color: transparent;
            border: none;
            border-radius: 8px;
            padding: 4px;
            margin: 2px 0px;
        }}
        QToolButton#NewTabButton:hover {{
            background-color: {c['bg_hover']};
        }}

        /* Liste d'onglets verticaux */
        QWidget#VerticalTabStrip {{
            background-color: {c['bg_secondary']};
            border-right: 1px solid {c['border']};
        }}
        QListWidget#VerticalTabList {{
            background-color: transparent;
            border: none;
            outline: none;
            padding: 4px;
        }}
        QListWidget#VerticalTabList::item {{
            background-color: transparent;
            color: {c['text_secondary']};
            border-radius: 8px;
            padding: 8px 10px;
            margin: 2px 0px;
        }}
        QListWidget#VerticalTabList::item:hover {{
            background-color: {c['bg_hover']};
            color: {c['text_primary']};
        }}
        QListWidget#VerticalTabList::item:selected {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border-left: 3px solid {accent};
            font-weight: 600;
        }}

        /* Panneau latéral & Rail d'espaces Opera */
        QWidget#WorkspaceRail {{
            background-color: {c['bg_primary']};
            border-right: 1px solid {c['border']};
        }}
        QFrame#SlidingWebPanel {{
            background-color: {c['bg_primary']};
            border-right: 2px solid {accent};
        }}
        QWidget#PanelHeader {{
            background-color: {c['bg_secondary']};
            border-bottom: 1px solid {c['border']};
        }}
        QWidget#IslandsBar {{
            background-color: {c['bg_primary']};
            border-bottom: 1px solid {c['border']};
        }}
        QWidget#SidebarPanel {{
            background-color: {c['bg_secondary']};
            border-right: 1px solid {c['border']};
        }}
        QListWidget {{
            background-color: {c['bg_primary']};
            border: 1px solid {c['border']};
            border-radius: 8px;
            padding: 4px;
            outline: none;
        }}
        QListWidget::item {{
            padding: 7px 8px;
            border-radius: 6px;
        }}
        QListWidget::item:hover {{
            background-color: {c['bg_hover']};
        }}
        QListWidget::item:selected {{
            background-color: {accent};
            color: {c['accent_text']};
        }}

        /* Barre de recherche dans la page */
        QWidget#FindBar {{
            background-color: {c['bg_secondary']};
            border-top: 1px solid {c['border']};
            padding: 4px 10px;
        }}

        /* Barre de favoris */
        QWidget#BookmarksBar {{
            background-color: {c['bg_secondary']};
            border-bottom: 1px solid {c['border']};
            padding: 2px 8px;
        }}

        /* Barre de statut */
        QStatusBar {{
            background-color: {c['bg_secondary']};
            color: {c['text_secondary']};
            border-top: 1px solid {c['border']};
            font-size: 12px;
        }}

        /* Menus déroulants */
        QMenu {{
            background-color: {c['bg_elevated']};
            color: {c['text_primary']};
            border: 1px solid {c['border']};
            border-radius: 10px;
            padding: 6px;
        }}
        QMenu::item {{
            padding: 7px 24px 7px 14px;
            border-radius: 6px;
        }}
        QMenu::item:selected {{
            background-color: {accent};
            color: {c['accent_text']};
        }}
        QMenu::separator {{
            height: 1px;
            background-color: {c['border']};
            margin: 5px 8px;
        }}

        /* Barre de progression */
        QProgressBar {{
            background-color: transparent;
            border: none;
            max-height: 3px;
        }}
        QProgressBar::chunk {{
            background-color: {accent};
        }}

        /* Séparateurs & barres de défilement */
        QSplitter::handle {{
            background-color: {c['border']};
            width: 1px;
            height: 1px;
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 0px;
        }}
        QScrollBar::handle:vertical {{
            background: {c['border']};
            border-radius: 4px;
            min-height: 24px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {c['text_secondary']};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}

        QCheckBox {{
            spacing: 8px;
        }}
        QGroupBox {{
            border: 1px solid {c['border']};
            border-radius: 10px;
            margin-top: 12px;
            padding: 12px;
            font-weight: 600;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 6px;
            color: {accent};
        }}
        """
