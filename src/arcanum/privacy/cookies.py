"""Gestionnaire de cookies et traqueurs sélectif pour Arcanum.

Maintient l'inventaire temps réel des cookies présents dans le profil Qt WebEngine
et permet d'effacer tous les cookies/traqueurs tout en préservant les sites
protégés choisis par l'utilisateur.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWebEngineCore import QWebEngineProfile


def normalize_site_domain(raw: str) -> str:
    """Normalise un domaine de cookie ou une URL en domaine lisible (sans point initial ni www.)."""
    text = raw.strip().lower()
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].split(":", 1)[0]
    text = text.lstrip(".")
    if text.startswith("www."):
        text = text[4:]
    return text


def domain_matches_keep_list(cookie_domain: str, keep_sites: Iterable[str]) -> bool:
    """Retourne True si ``cookie_domain`` appartient à un site protégé (ou un de ses sous-domaines)."""
    clean_cookie = normalize_site_domain(cookie_domain)
    if not clean_cookie:
        return False
    for raw_keep in keep_sites:
        keep = normalize_site_domain(raw_keep)
        if not keep:
            continue
        if clean_cookie == keep or clean_cookie.endswith("." + keep):
            return True
    return False


def _cookie_key(cookie: QNetworkCookie) -> tuple[str, str, str]:
    return (
        cookie.domain().lower(),
        cookie.path(),
        bytes(cookie.name()).decode("utf-8", errors="replace"),
    )


class CookieManager(QObject):
    """Suit les cookies d'un ``QWebEngineProfile`` et effectue un nettoyage sélectif."""

    def __init__(self, profile: QWebEngineProfile, parent=None) -> None:
        super().__init__(parent)
        self.profile = profile
        self._store = profile.cookieStore()
        self._cookies: dict[tuple[str, str, str], QNetworkCookie] = {}

        self._store.cookieAdded.connect(self._on_cookie_added)
        self._store.cookieRemoved.connect(self._on_cookie_removed)
        self._store.loadAllCookies()

    def _on_cookie_added(self, cookie: QNetworkCookie) -> None:
        self._cookies[_cookie_key(cookie)] = QNetworkCookie(cookie)

    def _on_cookie_removed(self, cookie: QNetworkCookie) -> None:
        self._cookies.pop(_cookie_key(cookie), None)

    def domain_counts(self) -> dict[str, int]:
        """Retourne ``{domaine_normalise: nombre_de_cookies}`` trié par nom."""
        counts: dict[str, int] = defaultdict(int)
        for cookie in self._cookies.values():
            dom = normalize_site_domain(cookie.domain())
            if dom:
                counts[dom] += 1
        return dict(sorted(counts.items()))

    def total_cookies(self) -> int:
        """Nombre total de cookies actuellement suivis."""
        return len(self._cookies)

    def clear_except(
        self,
        keep_sites: Iterable[str],
        *,
        clear_http_cache: bool = True,
    ) -> tuple[int, int]:
        """Supprime tous les cookies sauf ceux des sites présents dans ``keep_sites``.

        Retourne ``(cookies_supprimes, cookies_conserves)``.
        """
        keep_normalized = [normalize_site_domain(s) for s in keep_sites if s.strip()]
        removed = 0
        kept = 0

        for key, cookie in list(self._cookies.items()):
            if domain_matches_keep_list(cookie.domain(), keep_normalized):
                kept += 1
                continue
            self._store.deleteCookie(cookie)
            self._cookies.pop(key, None)
            removed += 1

        if clear_http_cache:
            self.profile.clearHttpCache()

        return removed, kept

    def export_netscape_cookies(self) -> str:
        """Exporte les cookies de ce profil au format Netscape (compatible ``yt-dlp``)."""
        lines = ["# Netscape HTTP Cookie File", ""]
        for cookie in self._cookies.values():
            domain = cookie.domain()
            if not domain:
                continue
            include_sub = "TRUE" if domain.startswith(".") else "FALSE"
            path = cookie.path() or "/"
            secure = "TRUE" if cookie.isSecure() else "FALSE"
            exp_dt = cookie.expirationDate()
            expiry = int(exp_dt.toSecsSinceEpoch()) if exp_dt.isValid() else 0
            name = bytes(cookie.name()).decode("utf-8", errors="replace")
            val = bytes(cookie.value()).decode("utf-8", errors="replace")
            lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{expiry}\t{name}\t{val}")
        return "\n".join(lines) + "\n"
