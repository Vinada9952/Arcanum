"""Interface de base et contexte sécurisé pour les plugins Arcanum.

Créer un plugin consiste simplement à sous-classer ``ArcanumPlugin`` et à exposer
une classe ou une fonction ``create_plugin()`` dans un fichier Python.
"""

from __future__ import annotations

from abc import ABC
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PluginMetadata:
    """Métadonnées descriptives d'un plugin Arcanum."""

    id: str
    name: str
    version: str
    description: str
    author: str = "Arcanum"
    shortcut: str = ""
    builtin: bool = False


@dataclass(frozen=True)
class PluginCommand:
    """Commande enregistrée par un plugin dans la palette de commandes / menu."""

    id: str
    title: str
    callback: Callable[[], None]
    shortcut: str = ""
    category: str = "Plugins"


class PluginContext:
    """Façade contrôlée exposée aux plugins pour interagir avec le navigateur.

    Évite aux plugins de dépendre directement des détails internes des widgets Qt.
    """

    def __init__(
        self,
        *,
        open_tab: Callable[[str], None],
        get_current_url: Callable[[], str],
        run_javascript: Callable[[str, Callable[[Any], None] | None], None],
        show_status_message: Callable[[str, int], None],
        register_command: Callable[[PluginCommand], None],
        unregister_commands: Callable[[str], None],
        event_bus: Any,
        config_manager: Any,
        storage_manager: Any,
    ) -> None:
        self._open_tab = open_tab
        self._get_current_url = get_current_url
        self._run_javascript = run_javascript
        self._show_status_message = show_status_message
        self._register_command = register_command
        self._unregister_commands = unregister_commands
        self.event_bus = event_bus
        self.config_manager = config_manager
        self.storage_manager = storage_manager

    def open_tab(self, url: str) -> None:
        """Ouvre un nouvel onglet sur l'URL indiquée."""
        self._open_tab(url)

    def current_url(self) -> str:
        """Retourne l'URL de l'onglet actuellement actif."""
        return self._get_current_url()

    def run_js(self, script: str, callback: Callable[[Any], None] | None = None) -> None:
        """Exécute du JavaScript dans la page de l'onglet actif."""
        self._run_javascript(script, callback)

    def inject_css(self, style_id: str, css: str) -> None:
        """Injecte (ou met à jour) une balise ``<style>`` identifiée dans la page active."""
        escaped_css = css.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")
        script = f"""
        (() => {{
            let el = document.getElementById({style_id!r});
            if (!el) {{
                el = document.createElement('style');
                el.id = {style_id!r};
                (document.head || document.documentElement).appendChild(el);
            }}
            el.textContent = `{escaped_css}`;
        }})();
        """
        self.run_js(script)

    def remove_css(self, style_id: str) -> None:
        """Supprime une balise ``<style>`` précédemment injectée."""
        script = f"""
        (() => {{
            const el = document.getElementById({style_id!r});
            if (el) el.remove();
        }})();
        """
        self.run_js(script)

    def show_status(self, message: str, timeout_ms: int = 4000) -> None:
        """Affiche un message temporaire dans la barre d'état."""
        self._show_status_message(message, timeout_ms)

    def register_command(self, command: PluginCommand) -> None:
        """Ajoute une commande dans la palette de commandes (`Ctrl+K`)."""
        self._register_command(command)

    def unregister_commands(self, plugin_id: str) -> None:
        """Supprime les commandes associées à un plugin."""
        self._unregister_commands(plugin_id)


class ArcanumPlugin(ABC):
    """Classe de base dont héritent tous les plugins Arcanum."""

    metadata: PluginMetadata

    def __init__(self) -> None:
        self.context: PluginContext | None = None
        self.enabled: bool = False

    def on_load(self, context: PluginContext) -> None:
        """Appelé lorsque le plugin est activé."""
        self.context = context
        self.enabled = True

    def on_unload(self) -> None:
        """Appelé lorsque le plugin est désactivé ou à la fermeture."""
        if self.context is not None:
            self.context.unregister_commands(self.metadata.id)
        self.enabled = False

    def on_page_loaded(self, url: str, ok: bool) -> None:
        """Hook appelé dès qu'une page finit de charger."""

    def on_url_changed(self, url: str) -> None:
        """Hook appelé lorsque l'URL active change."""

    def on_trigger(self) -> None:
        """Action principale exécutée lorsque l'utilisateur déclenche le plugin."""
