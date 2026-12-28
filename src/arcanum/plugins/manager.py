"""Gestionnaire de découverte, chargement et cycle de vie des plugins Arcanum."""

from __future__ import annotations

import importlib.util
import inspect
import logging
from pathlib import Path

from arcanum.core.events import Event, EventBus
from arcanum.plugins.base import ArcanumPlugin, PluginCommand, PluginContext

logger = logging.getLogger(__name__)


class PluginManager:
    """Découvre, active, désactive et orchestre les plugins natifs et utilisateurs."""

    def __init__(
        self,
        *,
        user_plugins_dir: Path | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self.user_plugins_dir = user_plugins_dir
        self.event_bus = event_bus
        self._plugins: dict[str, ArcanumPlugin] = {}
        self._commands: dict[str, list[PluginCommand]] = {}
        self._context: PluginContext | None = None

    def set_context(self, context: PluginContext) -> None:
        """Associe le contexte navigateur qui sera transmis aux plugins activés."""
        self._context = context

    def register_plugin(self, plugin: ArcanumPlugin) -> None:
        """Enregistre une instance de plugin dans le gestionnaire."""
        self._plugins[plugin.metadata.id] = plugin

    def discover_builtin_plugins(self) -> None:
        """Charge les plugins livrés en standard avec Arcanum."""
        from arcanum.plugins.builtin import get_builtin_plugins

        for plugin in get_builtin_plugins():
            self.register_plugin(plugin)

    def discover_user_plugins(self) -> int:
        """Découvre les fichiers ``*.py`` dans le dossier utilisateur des plugins."""
        if self.user_plugins_dir is None:
            return 0
        self.user_plugins_dir.mkdir(parents=True, exist_ok=True)
        loaded = 0
        for path in sorted(self.user_plugins_dir.glob("*.py")):
            if path.name.startswith("_"):
                continue
            plugin = self._load_plugin_from_file(path)
            if plugin is not None:
                self.register_plugin(plugin)
                loaded += 1
        return loaded

    @staticmethod
    def _load_plugin_from_file(path: Path) -> ArcanumPlugin | None:
        """Charge dynamiquement un module Python contenant un ``ArcanumPlugin``."""
        try:
            module_name = f"arcanum_user_plugin_{path.stem}"
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                return None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            if hasattr(module, "create_plugin") and callable(module.create_plugin):
                instance = module.create_plugin()
                if isinstance(instance, ArcanumPlugin):
                    return instance

            for _, obj in inspect.getmembers(module, inspect.isclass):
                if issubclass(obj, ArcanumPlugin) and obj is not ArcanumPlugin:
                    return obj()
        except Exception:
            logger.exception("Erreur lors du chargement du plugin externe %s", path)
        return None

    def list_plugins(self) -> list[ArcanumPlugin]:
        """Retourne la liste de tous les plugins connus triés par nom."""
        return sorted(self._plugins.values(), key=lambda p: p.metadata.name.lower())

    def get_plugin(self, plugin_id: str) -> ArcanumPlugin | None:
        """Retourne un plugin par son identifiant."""
        return self._plugins.get(plugin_id)

    def enable_plugin(self, plugin_id: str) -> bool:
        """Active un plugin enregistré."""
        plugin = self._plugins.get(plugin_id)
        if plugin is None or self._context is None:
            return False
        if plugin.enabled:
            return True
        try:
            plugin.on_load(self._context)
            plugin.enabled = True
            if self.event_bus:
                self.event_bus.emit(Event.PLUGIN_TOGGLED, plugin_id=plugin_id, enabled=True)
            return True
        except Exception:
            logger.exception("Impossible d'activer le plugin '%s'", plugin_id)
            plugin.enabled = False
            return False

    def disable_plugin(self, plugin_id: str) -> bool:
        """Désactive un plugin actif."""
        plugin = self._plugins.get(plugin_id)
        if plugin is None:
            return False
        if not plugin.enabled:
            return True
        try:
            plugin.on_unload()
        except Exception:
            logger.exception("Erreur lors de la désactivation du plugin '%s'", plugin_id)
        finally:
            plugin.enabled = False
            self.unregister_commands(plugin_id)
        if self.event_bus:
            self.event_bus.emit(Event.PLUGIN_TOGGLED, plugin_id=plugin_id, enabled=False)
        return True

    def enable_configured(self, enabled_ids: list[str]) -> None:
        """Active tous les plugins présents dans ``enabled_ids``."""
        for plugin_id in enabled_ids:
            if plugin_id in self._plugins:
                self.enable_plugin(plugin_id)

    def trigger_plugin(self, plugin_id: str) -> bool:
        """Déclenche l'action principale d'un plugin actif."""
        plugin = self._plugins.get(plugin_id)
        if plugin is None or not plugin.enabled:
            return False
        try:
            plugin.on_trigger()
            return True
        except Exception:
            logger.exception("Erreur lors de l'exécution du plugin '%s'", plugin_id)
            return False

    def register_command(self, plugin_id: str, command: PluginCommand) -> None:
        """Enregistre une commande exposée par un plugin."""
        cmds = self._commands.setdefault(plugin_id, [])
        cmds[:] = [c for c in cmds if c.id != command.id]
        cmds.append(command)

    def unregister_commands(self, plugin_id: str) -> None:
        """Supprime toutes les commandes d'un plugin."""
        self._commands.pop(plugin_id, None)

    def get_all_commands(self) -> list[PluginCommand]:
        """Retourne toutes les commandes actives exposées par les plugins."""
        result: list[PluginCommand] = []
        for plugin_id, cmds in self._commands.items():
            plugin = self._plugins.get(plugin_id)
            if plugin and plugin.enabled:
                result.extend(cmds)
        return result

    # ------------------------------------------------------------------ #
    # Dispatch des hooks de navigation                                    #
    # ------------------------------------------------------------------ #
    def notify_page_loaded(self, url: str, ok: bool) -> None:
        """Notifie tous les plugins actifs qu'une page vient de charger."""
        for plugin in self._plugins.values():
            if not plugin.enabled:
                continue
            try:
                plugin.on_page_loaded(url, ok)
            except Exception:
                logger.exception("Erreur dans %s.on_page_loaded", plugin.metadata.id)

    def notify_url_changed(self, url: str) -> None:
        """Notifie tous les plugins actifs d'un changement d'URL."""
        for plugin in self._plugins.values():
            if not plugin.enabled:
                continue
            try:
                plugin.on_url_changed(url)
            except Exception:
                logger.exception("Erreur dans %s.on_url_changed", plugin.metadata.id)

    def shutdown(self) -> None:
        """Décharge proprement tous les plugins actifs."""
        for plugin_id, plugin in list(self._plugins.items()):
            if plugin.enabled:
                self.disable_plugin(plugin_id)
