"""Moteur de filtrage de domaines et de nettoyage des paramètres de suivi (Arcanum Shield)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from arcanum.core.paths import package_resource_path

DEFAULT_BLOCKLIST_PATH = package_resource_path("privacy", "default_blocklist.txt")

# Motifs d'URL publicitaires first-party (notamment YouTube) à bloquer au niveau réseau
AD_URL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^https?://(?:[^/]+\.)?youtube\.com/pagead/", re.IGNORECASE),
    re.compile(r"^https?://(?:[^/]+\.)?youtube\.com/api/stats/ads\b", re.IGNORECASE),
    re.compile(r"^https?://(?:[^/]+\.)?youtube\.com/ptracking\b", re.IGNORECASE),
    re.compile(r"^https?://(?:[^/]+\.)?youtube\.com/get_midroll_info\b", re.IGNORECASE),
    re.compile(r"^https?://(?:[^/]+\.)?youtube\.com/youtubei/v1/player/ad_break\b", re.IGNORECASE),
    re.compile(r"^https?://(?:[^/]+\.)?youtube\.com/youtubei/v1/log_event\b", re.IGNORECASE),
    re.compile(
        r"^https?://[^/]*\.googlevideo\.com/videoplayback\?.*(?:&|\?)(?:adformat|oad)=",
        re.IGNORECASE,
    ),
)

# Paramètres de requête de pistage couramment ajoutés par les régies et réseaux sociaux
TRACKING_QUERY_PARAMS: frozenset[str] = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "gbraid",
        "wbraid",
        "msclkid",
        "yclid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "igsh",
        "twclid",
        "ttclid",
        "li_fat_id",
        "mkt_tok",
        "_hsenc",
        "_hsmi",
        "hsa_acc",
        "hsa_cam",
        "hsa_grp",
        "hsa_ad",
        "hsa_src",
        "hsa_tgt",
        "hsa_kw",
        "hsa_mt",
        "hsa_net",
        "hsa_ver",
        "ref_src",
        "ref_url",
        "oly_anon_id",
        "oly_enc_id",
        "vero_id",
        "wickedid",
        "s_cid",
        "spm",
    }
)

TRACKING_QUERY_PREFIXES: tuple[str, ...] = ("utm_", "ga_", "pk_", "mtm_")


def _normalize_host(host: str) -> str:
    """Normalise un nom d'hôte en minuscules sans point final."""
    return host.strip().lower().rstrip(".")


def _extract_host(url_or_host: str) -> str:
    """Extrait le nom d'hôte depuis une URL complète ou un nom de domaine brut."""
    if "://" in url_or_host:
        parsed = urlparse(url_or_host)
        return _normalize_host(parsed.hostname or "")
    return _normalize_host(url_or_host.split("/", 1)[0].split(":", 1)[0])


def _is_tracking_param(name: str) -> bool:
    """Retourne True si un nom de paramètre d'URL est un identifiant de pistage."""
    lower = name.lower()
    if lower in TRACKING_QUERY_PARAMS:
        return True
    return lower.startswith(TRACKING_QUERY_PREFIXES)


def strip_tracking_parameters(url: str) -> tuple[str, int]:
    """Supprime les paramètres de pistage d'une URL HTTP(S).

    Retourne un tuple ``(url_nettoyee, nombre_parametres_supprimes)``.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.query:
        return url, 0

    original_params = parse_qsl(parsed.query, keep_blank_values=True)
    cleaned_params = [(k, v) for (k, v) in original_params if not _is_tracking_param(k)]
    removed = len(original_params) - len(cleaned_params)
    if removed == 0:
        return url, 0

    new_query = urlencode(cleaned_params, doseq=True)
    cleaned_url = urlunparse(parsed._replace(query=new_query))
    return cleaned_url, removed


class TrackerBlocker:
    """Filtre rapide de domaines publicitaires et de pistage avec liste blanche par site."""

    def __init__(
        self,
        blocklist_files: Iterable[Path] | None = None,
        allowlist: Iterable[str] | None = None,
        enabled: bool = True,
    ) -> None:
        self.enabled: bool = enabled
        self._blocked_domains: set[str] = set()
        self._allowlist: set[str] = {_normalize_host(d) for d in (allowlist or ()) if d.strip()}
        self._host_block_cache: dict[str, bool] = {}
        self._host_allow_cache: dict[str, bool] = {}

        files = list(blocklist_files) if blocklist_files is not None else [DEFAULT_BLOCKLIST_PATH]
        for path in files:
            self.load_file(path)

    @property
    def rule_count(self) -> int:
        """Nombre de domaines actuellement chargés dans la liste de blocage."""
        return len(self._blocked_domains)

    @property
    def allowlist(self) -> list[str]:
        """Liste triée des sites autorisés (bouclier désactivé pour ces sites)."""
        return sorted(self._allowlist)

    def load_file(self, path: Path) -> int:
        """Charge un fichier texte de domaines (un domaine par ligne, '#' = commentaire)."""
        if not path.exists():
            return 0
        added = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            cleaned = line.split("#", 1)[0].strip().lower()
            if not cleaned:
                continue
            # Support basique des formats hosts ("0.0.0.0 domain.com")
            parts = cleaned.split()
            domain = _normalize_host(parts[-1])
            if domain and "." in domain:
                if domain not in self._blocked_domains:
                    self._blocked_domains.add(domain)
                    added += 1
        if added:
            self._host_block_cache.clear()
        return added

    def add_blocked_domain(self, domain: str) -> None:
        """Ajoute dynamiquement un domaine à bloquer."""
        host = _extract_host(domain)
        if host:
            self._blocked_domains.add(host)
            self._host_block_cache.clear()

    def allow_site(self, site_url_or_host: str) -> str:
        """Ajoute un site à la liste blanche (désactive Shield sur ce site)."""
        host = _extract_host(site_url_or_host)
        if host:
            self._allowlist.add(host)
            self._host_allow_cache.clear()
        return host

    def disallow_site(self, site_url_or_host: str) -> str:
        """Retire un site de la liste blanche (réactive Shield sur ce site)."""
        host = _extract_host(site_url_or_host)
        self._allowlist.discard(host)
        self._host_allow_cache.clear()
        return host

    def is_site_allowed(self, first_party_url_or_host: str) -> bool:
        """Vérifie si un site figure dans la liste blanche."""
        if not self._allowlist:
            return False
        host = _extract_host(first_party_url_or_host)
        if not host:
            return False
        cached = self._host_allow_cache.get(host)
        if cached is not None:
            return cached
        matched = self._matches_domain_set(host, self._allowlist)
        if len(self._host_allow_cache) < 2048:
            self._host_allow_cache[host] = matched
        return matched

    def set_allowlist(self, hosts: Iterable[str]) -> None:
        """Remplace intégralement la liste blanche."""
        self._allowlist = {_normalize_host(h) for h in hosts if h.strip()}
        self._host_allow_cache.clear()

    @staticmethod
    def _matches_domain_set(host: str, domain_set: set[str]) -> bool:
        """Vérifie si ``host`` ou l'un de ses domaines parents appartient à ``domain_set``."""
        if not host or not domain_set:
            return False
        if host in domain_set:
            return True
        parts = host.split(".")
        for i in range(1, len(parts) - 1):
            candidate = ".".join(parts[i:])
            if candidate in domain_set:
                return True
        return False

    def _is_blocked_host(self, request_host: str) -> bool:
        """Vérification O(1) avec cache mémoire des domaines bloqués."""
        cached = self._host_block_cache.get(request_host)
        if cached is not None:
            return cached
        matched = self._matches_domain_set(request_host, self._blocked_domains)
        if len(self._host_block_cache) < 4096:
            self._host_block_cache[request_host] = matched
        return matched

    def should_block_host(
        self,
        request_host: str,
        request_url: str = "",
        first_party_host: str = "",
    ) -> bool:
        """Chemin rapide sans ``urlparse`` utilisé par l'intercepteur réseau Qt WebEngine."""
        if not self.enabled or not request_host:
            return False

        if first_party_host and self._allowlist and self.is_site_allowed(first_party_host):
            return False

        if self._is_blocked_host(request_host):
            return True

        # Ne tester les motifs YouTube/googlevideo que sur les domaines concernés
        if request_url and (
            request_host == "youtube.com"
            or request_host.endswith(".youtube.com")
            or request_host.endswith(".googlevideo.com")
        ):
            return any(pattern.search(request_url) for pattern in AD_URL_PATTERNS)

        return False

    def should_block(self, request_url: str, first_party_url: str = "") -> bool:
        """Détermine si une requête réseau doit être bloquée par Arcanum Shield."""
        if not self.enabled:
            return False

        parsed = urlparse(request_url)
        if parsed.scheme not in ("http", "https"):
            return False

        request_host = _normalize_host(parsed.hostname or "")
        first_party_host = _extract_host(first_party_url) if first_party_url else ""
        return self.should_block_host(request_host, request_url, first_party_host)
