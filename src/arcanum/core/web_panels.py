"""Modèle des panneaux web coulissants (pages favorites accessibles depuis la barre gauche)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import urlparse

from arcanum.core.workspaces import sanitize_workspace_id

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def normalize_panel_url(raw: str) -> str:
    """Normalise une URL saisie par l'utilisateur (ajoute https:// si absent).

    Retourne une chaîne vide si le schéma n'est pas http(s) ou arcanum.
    """
    text = raw.strip()
    if not text:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        # « javascript: », « data: », « file: »... (deux-points non suivi d'un numéro de port)
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)", text):
            return ""
        text = f"https://{text}"
    scheme = urlparse(text).scheme.lower()
    if scheme not in ("http", "https", "arcanum"):
        return ""
    return text


@dataclass(frozen=True)
class PanelSpec:
    """Page web rapide : nom, URL, logo (texte/emoji ou image) et couleur."""

    id: str
    name: str
    url: str
    icon: str = ""
    icon_path: str = ""
    color: str = "#6366F1"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, str]) -> PanelSpec:
        name = str(raw.get("name") or "Page").strip() or "Page"
        panel_id = sanitize_workspace_id(str(raw.get("id") or name))
        color = str(raw.get("color") or "#6366F1").strip()
        if not _HEX_RE.match(color):
            color = "#6366F1"
        return cls(
            id=panel_id,
            name=name,
            url=normalize_panel_url(str(raw.get("url") or "")),
            icon=str(raw.get("icon") or "").strip()[:2],
            icon_path=str(raw.get("icon_path") or "").strip(),
            color=color,
        )
