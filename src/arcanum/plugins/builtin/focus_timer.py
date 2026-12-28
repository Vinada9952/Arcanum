"""Plugin natif : Minuteur Focus (Pomodoro 25 min) intégré à la palette de commandes."""

from __future__ import annotations

from PySide6.QtCore import QTimer

from arcanum.plugins.base import ArcanumPlugin, PluginCommand, PluginContext, PluginMetadata


class FocusTimerPlugin(ArcanumPlugin):
    """Minuteur de concentration 25 minutes discret sans quitter le navigateur."""

    metadata = PluginMetadata(
        id="focus_timer",
        name="Minuteur Focus (Pomodoro)",
        version="1.0.0",
        description="Lance une session de concentration de 25 minutes avec notifications discrètes.",
        author="Arcanum",
        builtin=True,
    )

    def __init__(self, duration_seconds: int = 25 * 60) -> None:
        super().__init__()
        self.default_duration = duration_seconds
        self._remaining = 0
        self._timer: QTimer | None = None

    def on_load(self, context: PluginContext) -> None:
        super().on_load(context)
        context.register_command(
            PluginCommand(
                id="focus_timer.start",
                title="Focus : Démarrer un minuteur de 25 min",
                callback=self.start_session,
                category="Plugins",
            )
        )
        context.register_command(
            PluginCommand(
                id="focus_timer.stop",
                title="Focus : Arrêter le minuteur en cours",
                callback=self.stop_session,
                category="Plugins",
            )
        )

    def on_unload(self) -> None:
        self.stop_session(silent=True)
        super().on_unload()

    def on_trigger(self) -> None:
        if self._timer is not None and self._timer.isActive():
            self.stop_session()
        else:
            self.start_session()

    def start_session(self) -> None:
        """Démarre ou redémarre le compte à rebours."""
        self.stop_session(silent=True)
        self._remaining = self.default_duration
        self._timer = QTimer()
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        if self.context:
            mins = self._remaining // 60
            self.context.show_status(f"Session Focus démarrée ({mins} min).", 4000)

    def stop_session(self, *, silent: bool = False) -> None:
        """Interrompt le compte à rebours actif."""
        if self._timer is not None:
            self._timer.stop()
            self._timer.deleteLater()
            self._timer = None
        self._remaining = 0
        if not silent and self.context:
            self.context.show_status("Minuteur Focus arrêté.", 2500)

    def _tick(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self.stop_session(silent=True)
            if self.context:
                self.context.show_status("Session Focus terminée ! Prenez une pause.", 8000)
        elif self._remaining % 300 == 0 and self.context:
            mins = self._remaining // 60
            self.context.show_status(f"Focus : encore {mins} min.", 3000)
