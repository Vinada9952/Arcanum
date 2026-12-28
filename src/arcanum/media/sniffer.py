"""Détecteur de flux vidéo/audio (réseau + DOM) pour le téléchargeur intégré d'Arcanum."""

from __future__ import annotations

import re
from urllib.parse import urlparse

_STREAM_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\.m3u8(?:$|\?|#)", re.IGNORECASE), "Flux HLS (.m3u8)"),
    (re.compile(r"\.mpd(?:$|\?|#)", re.IGNORECASE), "Flux DASH (.mpd)"),
    (re.compile(r"\.mp4(?:$|\?|#)", re.IGNORECASE), "Vidéo MP4"),
    (re.compile(r"\.webm(?:$|\?|#)", re.IGNORECASE), "Vidéo WebM"),
    (re.compile(r"\.mkv(?:$|\?|#)", re.IGNORECASE), "Vidéo MKV"),
    (re.compile(r"\.mov(?:$|\?|#)", re.IGNORECASE), "Vidéo MOV"),
    (re.compile(r"\.m4v(?:$|\?|#)", re.IGNORECASE), "Vidéo M4V"),
    (re.compile(r"\.mp3(?:$|\?|#)", re.IGNORECASE), "Audio MP3"),
    (re.compile(r"\.m4a(?:$|\?|#)", re.IGNORECASE), "Audio M4A"),
    (re.compile(r"\.ogg(?:$|\?|#)", re.IGNORECASE), "Audio/Vidéo OGG"),
    (re.compile(r"\.opus(?:$|\?|#)", re.IGNORECASE), "Audio Opus"),
)

# Exclure les fragments minuscules ou faux positifs évidents
_IGNORE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\.(?:ts|m4s|vtt|srt|jpg|jpeg|png|webp|gif|svg|css|js|woff2?)(?:$|\?)", re.IGNORECASE),
    re.compile(r"googlevideo\.com/videoplayback", re.IGNORECASE),  # yt-dlp utilise l'URL de la page YouTube
)


def detect_media_stream(url: str) -> tuple[bool, str]:
    """Détermine si ``url`` correspond à un flux vidéo/audio téléchargeable.

    Retourne ``(True, libelle_type)`` ou ``(False, "")``.
    """
    if not url:
        return False, ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False, ""
    if any(pat.search(url) for pat in _IGNORE_PATTERNS):
        return False, ""
    for pat, label in _STREAM_PATTERNS:
        if pat.search(url):
            return True, label
    return False, ""


def build_dom_media_scan_js() -> str:
    """Retourne un script JS détectant les balises vidéo, sources, iframes et ressources flux."""
    return r"""
(() => {
    const found = [];
    const seen = new Set();
    const add = (url, label) => {
        if (!url || typeof url !== 'string') return;
        const trimmed = url.trim();
        if (!trimmed || trimmed.startsWith('blob:') || trimmed.startsWith('data:')) return;
        if (seen.has(trimmed)) return;
        seen.add(trimmed);
        found.push({ url: trimmed, label });
    };

    document.querySelectorAll('video').forEach(v => {
        if (v.currentSrc) add(v.currentSrc, 'Balise <video>');
        if (v.src) add(v.src, 'Balise <video>');
        v.querySelectorAll('source[src]').forEach(s => add(s.src, 'Source <video>'));
    });

    document.querySelectorAll('audio').forEach(a => {
        if (a.currentSrc) add(a.currentSrc, 'Balise <audio>');
        if (a.src) add(a.src, 'Balise <audio>');
        a.querySelectorAll('source[src]').forEach(s => add(s.src, 'Source <audio>'));
    });

    document.querySelectorAll('iframe[src]').forEach(f => {
        const src = f.src || '';
        if (/youtube\.com|youtu\.be|vimeo\.com|dailymotion\.com|twitch\.tv|streamable\.com|odysee\.com|rumble\.com|peertube/i.test(src)) {
            add(src, 'Lecteur intégré (iframe)');
        }
    });

    try {
        const entries = performance.getEntriesByType('resource') || [];
        for (const e of entries) {
            const name = e.name || '';
            if (/\.(?:m3u8|mpd|mp4|webm|mkv|mov|mp3|m4a)(?:$|\?|#)/i.test(name)) {
                add(name, 'Flux détecté (DOM)');
            }
        }
    } catch (_) {}

    return JSON.stringify(found.slice(0, 60));
})();
"""
