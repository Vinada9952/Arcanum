"""Moteur de correspondance d'URL pour WebExtensions (@match / matches) et Userscripts."""

from __future__ import annotations

import re
from collections.abc import Iterable


def pattern_to_regex_source(pattern: str) -> str:
    """Convertit un motif Chrome Match Pattern ou Userscript en expression régulière JS/Python.

    Exemples supportés :
    - ``<all_urls>``
    - ``*://*.youtube.com/*``
    - ``https://github.com/*``
    - ``http*://example.org/app/*``
    """
    pat = pattern.strip()
    if not pat:
        return r"^$"
    if pat in ("<all_urls>", "*://*/*", "*"):
        return r"^https?://.*$"

    # Format standard <scheme>://<host><path>
    if "://" in pat:
        scheme, rest = pat.split("://", 1)
        scheme_re = r"https?" if scheme == "*" else re.escape(scheme).replace(r"\*", ".*")

        if "/" in rest:
            host, path = rest.split("/", 1)
            path_re = "/" + re.escape(path).replace(r"\*", ".*")
        else:
            host = rest
            path_re = "(?:/.*)?"

        if host == "*":
            host_re = r"[^/]+"
        elif host.startswith("*."):
            base = re.escape(host[2:])
            host_re = rf"(?:[^/]+\.)?{base}"
        else:
            host_re = re.escape(host).replace(r"\*", "[^/]*")

        return rf"^{scheme_re}://{host_re}{path_re}$"

    # Motif wildcard générique (ex: @include *example.com*)
    escaped = re.escape(pat).replace(r"\*", ".*")
    return rf"^{escaped}$"


def matches_pattern(pattern: str, url: str) -> bool:
    """Retourne True si ``url`` correspond au motif WebExtension / Userscript."""
    if not url or url.startswith("arcanum://"):
        return False
    regex = pattern_to_regex_source(pattern)
    return re.match(regex, url, flags=re.IGNORECASE) is not None


def url_matches_rules(
    url: str,
    includes: Iterable[str],
    excludes: Iterable[str] = (),
) -> bool:
    """Vérifie qu'une URL correspond à au moins un motif d'inclusion et aucun d'exclusion."""
    if not url or url.startswith("arcanum://"):
        return False
    inc_list = list(includes)
    if not inc_list:
        return False
    if not any(matches_pattern(p, url) for p in inc_list):
        return False
    if any(matches_pattern(p, url) for p in excludes):
        return False
    return True
