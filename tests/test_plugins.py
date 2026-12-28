"""Tests unitaires du système de plugins et des plugins natifs."""

from __future__ import annotations

from pathlib import Path

from arcanum.core.events import Event, EventBus
from arcanum.plugins.base import ArcanumPlugin, PluginContext, PluginMetadata
from arcanum.plugins.manager import PluginManager


def _make_dummy_context(
    manager: PluginManager,
    *,
    js_log: list[str],
    status_log: list[str],
) -> PluginContext:
    return PluginContext(
        open_tab=lambda _u: None,
        get_current_url=lambda: "https://example.org/article",
        run_javascript=lambda script, cb=None: (js_log.append(script), cb(True) if cb else None),
        show_status_message=lambda msg, _ms: status_log.append(msg),
        register_command=lambda cmd: manager.register_command(cmd.id.split(".", 1)[0], cmd),
        unregister_commands=manager.unregister_commands,
        event_bus=EventBus(),
        config_manager=None,
        storage_manager=None,
    )


def test_builtin_plugins_lifecycle_and_commands() -> None:
    bus = EventBus()
    toggled: list[tuple[str, bool]] = []
    bus.subscribe(Event.PLUGIN_TOGGLED, lambda plugin_id, enabled: toggled.append((plugin_id, enabled)))

    pm = PluginManager(event_bus=bus)
    js_log: list[str] = []
    status_log: list[str] = []
    pm.set_context(_make_dummy_context(pm, js_log=js_log, status_log=status_log))
    pm.discover_builtin_plugins()

    ids = {p.metadata.id for p in pm.list_plugins()}
    assert {"reader_mode", "dark_web", "focus_timer"}.issubset(ids)

    assert pm.enable_plugin("reader_mode") is True
    assert pm.enable_plugin("dark_web") is True
    assert any(c.id == "reader_mode.toggle" for c in pm.get_all_commands())

    assert pm.trigger_plugin("reader_mode") is True
    assert pm.trigger_plugin("dark_web") is True
    assert len(js_log) >= 2
    assert any("Mode Lecture" in msg for msg in status_log)
    assert any("Mode Sombre" in msg for msg in status_log)

    assert pm.disable_plugin("dark_web") is True
    assert not any(c.id == "dark_web.toggle" for c in pm.get_all_commands())
    assert ("dark_web", False) in toggled


def test_user_plugin_dynamic_discovery_and_error_isolation(tmp_path: Path) -> None:
    plugin_file = tmp_path / "hello_ext.py"
    plugin_file.write_text(
        """
from arcanum.plugins.base import ArcanumPlugin, PluginCommand, PluginContext, PluginMetadata

class HelloPlugin(ArcanumPlugin):
    metadata = PluginMetadata(
        id="hello_ext",
        name="Hello Extension",
        version="0.1.0",
        description="Plugin utilisateur de test.",
    )

    def on_load(self, context: PluginContext) -> None:
        super().on_load(context)
        context.register_command(
            PluginCommand(id="hello_ext.say", title="Dire bonjour", callback=self.on_trigger)
        )

    def on_trigger(self) -> None:
        if self.context:
            self.context.show_status("Bonjour depuis hello_ext !", 1000)
""",
        encoding="utf-8",
    )

    pm = PluginManager(user_plugins_dir=tmp_path)
    status_log: list[str] = []
    pm.set_context(_make_dummy_context(pm, js_log=[], status_log=status_log))

    loaded_count = pm.discover_user_plugins()
    assert loaded_count == 1
    assert pm.enable_plugin("hello_ext") is True
    assert pm.trigger_plugin("hello_ext") is True
    assert "Bonjour depuis hello_ext !" in status_log

    # Vérifier l'isolation d'erreur sur un plugin défectueux
    class BrokenPlugin(ArcanumPlugin):
        metadata = PluginMetadata(
            id="broken", name="Broken", version="0.1", description="Lève une exception"
        )

        def on_page_loaded(self, url: str, ok: bool) -> None:
            raise RuntimeError("Boom")

    pm.register_plugin(BrokenPlugin())
    pm.enable_plugin("broken")
    pm.notify_page_loaded("https://example.com", True)  # Ne doit pas propager l'exception
