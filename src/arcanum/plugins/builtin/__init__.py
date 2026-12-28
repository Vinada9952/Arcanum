"""Plugins natifs livrés en standard avec Arcanum."""

from __future__ import annotations

from arcanum.plugins.base import ArcanumPlugin
from arcanum.plugins.builtin.dark_web import DarkWebPlugin
from arcanum.plugins.builtin.focus_timer import FocusTimerPlugin
from arcanum.plugins.builtin.reader_mode import ReaderModePlugin


def get_builtin_plugins() -> list[ArcanumPlugin]:
    """Instancie et retourne tous les plugins natifs d'Arcanum."""
    return [
        ReaderModePlugin(),
        DarkWebPlugin(),
        FocusTimerPlugin(),
    ]
