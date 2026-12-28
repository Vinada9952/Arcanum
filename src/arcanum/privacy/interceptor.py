"""Intercepteur réseau Qt WebEngine pour Arcanum Shield."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QUrl, Signal
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor

from arcanum.media.sniffer import detect_media_stream
from arcanum.privacy.blocklist import TrackerBlocker, strip_tracking_parameters

logger = logging.getLogger(__name__)


class ArcanumRequestInterceptor(QWebEngineUrlRequestInterceptor):
    """Intercepte les requêtes HTTP(S) de Chromium pour protéger la vie privée.

    Fonctionnalités :
    - Blocage temps réel des domaines publicitaires et pisteurs (``TrackerBlocker``)
    - Nettoyage des paramètres de suivi (``utm_*``, ``fbclid``, ``gclid``, ...)
    - Envoi optionnel des en-têtes ``DNT: 1`` et ``Sec-GPC: 1``
    """

    tracker_blocked = Signal(str, str)
    params_stripped = Signal(str, int)
    media_stream_detected = Signal(str, str, str)  # (media_url, label, first_party_url)

    def __init__(
        self,
        blocker: TrackerBlocker,
        *,
        strip_params: bool = True,
        send_dnt: bool = True,
        send_gpc: bool = True,
        on_blocked: Callable[[str, str], None] | None = None,
        on_params_stripped: Callable[[str, int], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.blocker = blocker
        self.strip_params = strip_params
        self.send_dnt = send_dnt
        self.send_gpc = send_gpc
        self.on_blocked = on_blocked
        self.on_params_stripped = on_params_stripped

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:  # noqa: N802 (Qt API)
        """Hook Qt appelé avant chaque requête réseau du moteur Chromium (chemin optimisé)."""
        try:
            self._handle_request(info)
        except Exception:
            logger.debug("Erreur ignorée dans interceptRequest", exc_info=True)

    def _handle_request(self, info: QWebEngineUrlRequestInfo) -> None:
        qurl = info.requestUrl()
        scheme = qurl.scheme().lower()
        if scheme not in ("http", "https"):
            return

        # 1. En-têtes de confidentialité standardisés
        if self.send_dnt:
            info.setHttpHeader(b"DNT", b"1")
        if self.send_gpc:
            info.setHttpHeader(b"Sec-GPC", b"1")

        if not self.blocker.enabled:
            return

        # 2. Blocage des pisteurs et publicités (utilise QUrl.host() C++ sans urlparse)
        resource_type = info.resourceType()
        is_main_frame = resource_type == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        request_host = qurl.host().lower()

        if not is_main_frame:
            first_party_host = info.firstPartyUrl().host().lower()
            # Ne sérialiser l'URL complète que pour YouTube/googlevideo ou si bloqué
            needs_full_url = (
                request_host == "youtube.com"
                or request_host.endswith(".youtube.com")
                or request_host.endswith(".googlevideo.com")
            )
            request_url = qurl.toString() if needs_full_url else ""
            if self.blocker.should_block_host(request_host, request_url, first_party_host):
                info.block(True)
                blocked_url = request_url or qurl.toString()
                fp_url = info.firstPartyUrl().toString()
                self.tracker_blocked.emit(blocked_url, fp_url)
                if self.on_blocked is not None:
                    self.on_blocked(blocked_url, fp_url)
                return

            # Détection passive de flux vidéo/audio (.m3u8, .mpd, .mp4, .webm, etc.)
            full_url = request_url or qurl.toString()
            is_media, media_label = detect_media_stream(full_url)
            if is_media:
                self.media_stream_detected.emit(
                    full_url, media_label, info.firstPartyUrl().toString()
                )
            return

        # 3. Nettoyage des paramètres de pistage uniquement s'il y a une query string
        if self.strip_params and qurl.hasQuery() and not self.blocker.is_site_allowed(request_host):
            request_url = qurl.toString()
            cleaned_url, removed = strip_tracking_parameters(request_url)
            if removed > 0:
                info.redirect(QUrl(cleaned_url))
                self.params_stripped.emit(cleaned_url, removed)
                if self.on_params_stripped is not None:
                    self.on_params_stripped(cleaned_url, removed)
