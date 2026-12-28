"""Plugin natif : Mode Sombre Forcé pour les sites web trop lumineux (Alt+D)."""

from __future__ import annotations

from arcanum.plugins.base import ArcanumPlugin, PluginCommand, PluginContext, PluginMetadata

_DARK_STYLE_ID = "arcanum-dark-web-style"
_DARK_CSS = """
html {
    filter: invert(0.92) hue-rotate(180deg) !important;
    background-color: #111318 !important;
}
img, video, picture, svg, canvas, iframe {
    filter: invert(1) hue-rotate(180deg) !important;
}
"""


class DarkWebPlugin(ArcanumPlugin):
    """Applique un thème sombre intelligent à la page active (ou globalement)."""

    metadata = PluginMetadata(
        id="dark_web",
        name="Mode Sombre Forcé",
        version="1.0.0",
        description="Assombrit instantanément les sites web lumineux tout en préservant les images.",
        author="Arcanum",
        shortcut="Alt+D",
        builtin=True,
    )

    def __init__(self) -> None:
        super().__init__()
        self._active = False

    def on_load(self, context: PluginContext) -> None:
        super().on_load(context)
        context.register_command(
            PluginCommand(
                id="dark_web.toggle",
                title="Basculer le Mode Sombre Forcé",
                callback=self.on_trigger,
                shortcut="Alt+D",
                category="Plugins",
            )
        )

    def on_unload(self) -> None:
        if self.context and self._active:
            self.context.remove_css(_DARK_STYLE_ID)
        self._active = False
        super().on_unload()

    def on_trigger(self) -> None:
        if self.context is None:
            return
        self._active = not self._active
        self._apply_current_state()
        label = "activé" if self._active else "désactivé"
        self.context.show_status(f"Mode Sombre Forcé {label}.", 2500)

    def on_page_loaded(self, url: str, ok: bool) -> None:
        if ok and self._active and not url.startswith("arcanum://"):
            self._apply_current_state()

    def _apply_current_state(self) -> None:
        if self.context is None:
            return
        if self.context.current_url().startswith("arcanum://"):
            return
        if self._active:
            self.context.inject_css(_DARK_STYLE_ID, _DARK_CSS)
        else:
            self.context.remove_css(_DARK_STYLE_ID)
