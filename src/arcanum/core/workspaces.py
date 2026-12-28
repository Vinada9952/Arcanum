"""Modèle de données des espaces de travail (Workspaces) isolés à la manière d'Opera."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

WORKSPACE_COLOR_PALETTE: tuple[tuple[str, str], ...] = (
    ("Indigo", "#6366F1"),
    ("Émeraude", "#10B981"),
    ("Ambre", "#F59E0B"),
    ("Rose", "#EC4899"),
    ("Cyan", "#06B6D4"),
    ("Violet", "#8B5CF6"),
    ("Rouge", "#EF4444"),
    ("Bleu", "#3B82F6"),
)


@dataclass(frozen=True)
class WorkspaceSpec:
    """Définition d'un espace de travail dans la barre latérale gauche.

    Chaque espace possède son propre ``QWebEngineProfile`` (cookies, stockage
    local, cache et sessions complètement séparés des autres espaces).
    """

    id: str
    name: str
    icon: str
    color: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, str]) -> WorkspaceSpec:
        ws_id = sanitize_workspace_id(str(raw.get("id") or raw.get("name") or "default"))
        name = str(raw.get("name") or ws_id.title()).strip() or "Espace"
        icon = str(raw.get("icon") or name[:1].upper()).strip()[:2] or "E"
        color = str(raw.get("color") or "#6366F1").strip()
        if not re.match(r"^#[0-9a-fA-F]{6}$", color):
            color = "#6366F1"
        return cls(id=ws_id, name=name, icon=icon, color=color)


def sanitize_workspace_id(raw: str) -> str:
    """Produit un identifiant sûr pour les dossiers de profil sur disque."""
    slug = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_")
    return slug or "workspace"


def default_workspaces() -> list[dict[str, str]]:
    """Espaces par défaut créés au premier lancement."""
    return [
        WorkspaceSpec("personal", "Personnel", "P", "#6366F1").to_dict(),
        WorkspaceSpec("work", "Travail", "T", "#10B981").to_dict(),
        WorkspaceSpec("media", "Médias", "M", "#F59E0B").to_dict(),
    ]
