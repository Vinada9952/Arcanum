"""Bus d'événements découplé (publish / subscribe) pour Arcanum.

Permet aux différents modules (UI, plugins, vie privée, stockage) de communiquer
sans créer de dépendances circulaires ni de couplage fort.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)


class Event:
    """Constantes des noms d'événements standards émis par Arcanum."""

    TAB_CREATED = "tab.created"
    TAB_CLOSED = "tab.closed"
    TAB_CHANGED = "tab.changed"
    URL_CHANGED = "page.url_changed"
    TITLE_CHANGED = "page.title_changed"
    PAGE_LOADED = "page.loaded"
    TRACKER_BLOCKED = "privacy.tracker_blocked"
    PARAMS_STRIPPED = "privacy.params_stripped"
    BOOKMARK_CHANGED = "storage.bookmark_changed"
    HISTORY_UPDATED = "storage.history_updated"
    NOTES_UPDATED = "storage.notes_updated"
    DOWNLOAD_STARTED = "download.started"
    DOWNLOAD_UPDATED = "download.updated"
    CONFIG_CHANGED = "config.changed"
    THEME_CHANGED = "theme.changed"
    PLUGIN_TOGGLED = "plugin.toggled"


EventHandler = Callable[..., None]


class EventBus:
    """Bus d'événements synchrone léger avec isolation des erreurs."""

    def __init__(self) -> None:
        self._listeners: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: EventHandler) -> None:
        """Abonne une fonction de rappel à un événement donné."""
        if handler not in self._listeners[event_name]:
            self._listeners[event_name].append(handler)

    def unsubscribe(self, event_name: str, handler: EventHandler) -> None:
        """Désabonne une fonction de rappel d'un événement donné."""
        listeners = self._listeners.get(event_name)
        if listeners and handler in listeners:
            listeners.remove(handler)

    def emit(self, event_name: str, **payload: Any) -> None:
        """Émet un événement vers tous les abonnés enregistrés.

        Une exception levée par un abonné est journalisée mais n'interrompt pas
        la notification des autres abonnés.
        """
        for handler in list(self._listeners.get(event_name, ())):
            try:
                handler(**payload)
            except Exception:
                logger.exception("Erreur dans un gestionnaire pour l'événement '%s'", event_name)

    def clear(self) -> None:
        """Supprime tous les abonnements enregistrés."""
        self._listeners.clear()
