"""Registre centralisé des raccourcis clavier d'Arcanum.

Modifier un raccourci ici met automatiquement à jour l'interface, la palette de
commandes et la vue des raccourcis dans les préférences.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShortcutSpec:
    """Description d'un raccourci clavier."""

    action_id: str
    keys: str
    label: str
    category: str


SHORTCUTS: tuple[ShortcutSpec, ...] = (
    # Onglets & fenêtres
    ShortcutSpec("tab.new", "Ctrl+T", "Nouvel onglet", "Onglets"),
    ShortcutSpec("tab.close", "Ctrl+W", "Fermer l'onglet actif", "Onglets"),
    ShortcutSpec("tab.reopen", "Ctrl+Shift+T", "Rouvrir le dernier onglet fermé", "Onglets"),
    ShortcutSpec("tab.next", "Ctrl+Tab", "Onglet suivant", "Onglets"),
    ShortcutSpec("tab.prev", "Ctrl+Shift+Tab", "Onglet précédent", "Onglets"),
    ShortcutSpec("tab.toggle_layout", "Ctrl+Shift+V", "Basculer onglets horizontaux / verticaux", "Onglets"),
    ShortcutSpec("window.new", "Ctrl+N", "Nouvelle fenêtre", "Fenêtres"),
    ShortcutSpec("window.private", "Ctrl+Shift+N", "Nouvelle fenêtre privée", "Fenêtres"),
    # Navigation
    ShortcutSpec("nav.focus_omnibox", "Ctrl+L", "Sélectionner la barre d'adresse", "Navigation"),
    ShortcutSpec("nav.back", "Alt+Left", "Page précédente", "Navigation"),
    ShortcutSpec("nav.forward", "Alt+Right", "Page suivante", "Navigation"),
    ShortcutSpec("nav.reload", "Ctrl+R", "Actualiser la page", "Navigation"),
    ShortcutSpec("nav.reload_alt", "F5", "Actualiser la page", "Navigation"),
    ShortcutSpec("nav.home", "Alt+Home", "Ouvrir la page d'accueil", "Navigation"),
    # Outils & productivité
    ShortcutSpec("tool.command_palette", "Ctrl+K", "Ouvrir la palette de commandes", "Productivité"),
    ShortcutSpec("tool.find", "Ctrl+F", "Rechercher dans la page", "Productivité"),
    ShortcutSpec("tool.bookmark", "Ctrl+D", "Ajouter / retirer des favoris", "Productivité"),
    ShortcutSpec("tool.sidebar", "Ctrl+B", "Afficher / masquer le panneau latéral", "Productivité"),
    ShortcutSpec("tool.history", "Ctrl+H", "Ouvrir l'historique", "Productivité"),
    ShortcutSpec("tool.downloads", "Ctrl+J", "Ouvrir les téléchargements", "Productivité"),
    ShortcutSpec("tool.extensions", "Ctrl+Shift+E", "Gérer les extensions", "Productivité"),
    ShortcutSpec("tool.clear_cookies", "Ctrl+Shift+Delete", "Effacer les cookies / traqueurs (Reset)", "Vie privée"),
    ShortcutSpec("tool.page_scraper", "Ctrl+Shift+S", "Ouvrir le Page Scraper", "Développeur"),
    ShortcutSpec("tool.video_downloader", "Ctrl+Shift+Y", "Télécharger une vidéo (yt-dlp)", "Productivité"),
    ShortcutSpec("tool.devtools", "F12", "Ouvrir / fermer les outils développeur", "Développeur"),
    ShortcutSpec("tool.settings", "Ctrl+,", "Ouvrir les préférences", "Application"),
    # Zoom & lecture
    ShortcutSpec("view.zoom_in", "Ctrl++", "Agrandir le zoom", "Affichage"),
    ShortcutSpec("view.zoom_out", "Ctrl+-", "Réduire le zoom", "Affichage"),
    ShortcutSpec("view.zoom_reset", "Ctrl+0", "Réinitialiser le zoom (100%)", "Affichage"),
    ShortcutSpec("view.fullscreen", "F11", "Basculer en plein écran", "Affichage"),
    # Plugins natifs
    ShortcutSpec("plugin.reader_mode", "Alt+R", "Mode Lecture sans distraction", "Plugins"),
    ShortcutSpec("plugin.dark_web", "Alt+D", "Mode Sombre Forcé sur la page", "Plugins"),
)

SHORTCUT_MAP: dict[str, str] = {spec.action_id: spec.keys for spec in SHORTCUTS}
