"""Utilitaires de résolution d'URL, moteurs de recherche et raccourcis bang (!)."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import quote_plus, urlparse

INTERNAL_SCHEME = "arcanum"
INTERNAL_PAGES = frozenset({"newtab", "history", "bookmarks", "about", "downloads"})


@dataclass(frozen=True)
class SearchEngine:
    """Définition d'un moteur de recherche configurable."""

    id: str
    name: str
    url_template: str
    bang: str


SEARCH_ENGINES: dict[str, SearchEngine] = {
    "duckduckgo": SearchEngine(
        id="duckduckgo",
        name="DuckDuckGo",
        url_template="https://duckduckgo.com/?q={query}",
        bang="!ddg",
    ),
    "startpage": SearchEngine(
        id="startpage",
        name="Startpage",
        url_template="https://www.startpage.com/sp/search?query={query}",
        bang="!sp",
    ),
    "brave": SearchEngine(
        id="brave",
        name="Brave Search",
        url_template="https://search.brave.com/search?q={query}",
        bang="!br",
    ),
    "ecosia": SearchEngine(
        id="ecosia",
        name="Ecosia",
        url_template="https://www.ecosia.org/search?q={query}",
        bang="!eco",
    ),
    "google": SearchEngine(
        id="google",
        name="Google",
        url_template="https://www.google.com/search?q={query}",
        bang="!g",
    ),
    "bing": SearchEngine(
        id="bing",
        name="Bing",
        url_template="https://www.bing.com/search?q={query}",
        bang="!b",
    ),
    "wikipedia": SearchEngine(
        id="wikipedia",
        name="Wikipédia (FR)",
        url_template="https://fr.wikipedia.org/w/index.php?search={query}",
        bang="!w",
    ),
    "github": SearchEngine(
        id="github",
        name="GitHub",
        url_template="https://github.com/search?q={query}",
        bang="!gh",
    ),
    "mdn": SearchEngine(
        id="mdn",
        name="MDN Web Docs",
        url_template="https://developer.mozilla.org/fr/search?q={query}",
        bang="!mdn",
    ),
}

_BANG_INDEX: dict[str, SearchEngine] = {engine.bang: engine for engine in SEARCH_ENGINES.values()}

# Motif simple pour détecter un nom de domaine valide (ex: python.org, sub.site.co.uk:8080/path)
_DOMAIN_RE = re.compile(
    r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
    r"[a-zA-Z]{2,24}(?::\d{1,5})?(?:/.*)?$"
)
_LOCALHOST_RE = re.compile(r"^localhost(?::\d{1,5})?(?:/.*)?$", re.IGNORECASE)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


def _looks_like_ipv4(text: str) -> bool:
    """Vérifie si la chaîne débute par une adresse IPv4 valide (avec port/chemin optionnel)."""
    host_part = text.split("/", 1)[0].split(":", 1)[0]
    try:
        ipaddress.IPv4Address(host_part)
        return True
    except ValueError:
        return False


def build_search_url(
    query: str,
    engine_id: str = "duckduckgo",
    custom_search_url: str = "",
) -> str:
    """Construit l'URL de recherche pour une requête textuelle donnée."""
    encoded = quote_plus(query.strip())
    if engine_id == "custom" and "{query}" in custom_search_url:
        return custom_search_url.replace("{query}", encoded)
    engine = SEARCH_ENGINES.get(engine_id, SEARCH_ENGINES["duckduckgo"])
    return engine.url_template.replace("{query}", encoded)


def resolve_omnibox_input(
    raw_text: str,
    search_engine: str = "duckduckgo",
    custom_search_url: str = "",
) -> str:
    """Interprète une saisie dans la barre d'adresse (Omnibox).

    Gère dans l'ordre :
    1. Chaîne vide -> ``arcanum://newtab``
    2. Raccourcis bang (ex: ``!w python``, ``!gh pyside6``)
    3. URL explicites avec schéma (``https://``, ``http://``, ``arcanum://``, ``file://``)
    4. ``about:...`` ou ``view-source:...``
    5. ``localhost`` ou adresse IPv4 -> ``http://...``
    6. Nom de domaine nu sans espace (ex: ``python.org``) -> ``https://...``
    7. Tout le reste -> recherche via le moteur configuré.
    """
    text = raw_text.strip()
    if not text:
        return f"{INTERNAL_SCHEME}://newtab"

    # Raccourcis bang (!g, !w, !gh, !mdn, etc.)
    if text.startswith("!"):
        parts = text.split(None, 1)
        bang = parts[0].lower()
        if bang in _BANG_INDEX and len(parts) == 2 and parts[1].strip():
            return _BANG_INDEX[bang].url_template.replace("{query}", quote_plus(parts[1].strip()))

    # URL avec schéma explicite
    if _SCHEME_RE.match(text):
        return text

    if text.lower().startswith(("about:", "data:", "view-source:")):
        return text

    # Si aucun espace, vérifier localhost / IPv4 / domaine
    if " " not in text:
        if _LOCALHOST_RE.match(text) or _looks_like_ipv4(text):
            return f"http://{text}"
        if _DOMAIN_RE.match(text):
            return f"https://{text}"

    return build_search_url(text, engine_id=search_engine, custom_search_url=custom_search_url)


def extract_domain(url: str) -> str:
    """Extrait le nom d'hôte en minuscules d'une URL (sans port)."""
    try:
        parsed = urlparse(url)
        return (parsed.hostname or "").lower()
    except ValueError:
        return ""


def is_internal_url(url: str) -> bool:
    """Retourne True si l'URL correspond à une page interne ``arcanum://``."""
    return url.lower().startswith(f"{INTERNAL_SCHEME}://")


def is_secure_url(url: str) -> bool:
    """Retourne True si l'URL utilise HTTPS ou est une page interne de confiance."""
    lower = url.lower()
    return lower.startswith(("https://", f"{INTERNAL_SCHEME}://", "file://"))


def format_display_url(url: str) -> str:
    """Formate une URL pour l'affichage dans la barre d'adresse."""
    if url.lower() == f"{INTERNAL_SCHEME}://newtab":
        return ""
    return url
