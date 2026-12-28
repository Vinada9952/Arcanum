"""Bouclier cosmétique et anti-publicités avancé pour YouTube (QWebEngineScript).

YouTube diffuse ses publicités vidéo en first-party (depuis ``youtube.com`` et
``googlevideo.com``). Ce module complète le blocage réseau d'Arcanum Shield par :
1. Nettoyage pré-exécution des réponses API YouTube (``adPlacements``, ``playerAds``, ``adSlots``)
   via interception de ``ytInitialPlayerResponse``, ``ytInitialData``, ``fetch`` et ``JSON.parse``.
2. Masquage CSS des bannières, encarts sponsorisés et dialogues anti-adblock.
3. Fallback en direct qui coupe le son et saute immédiatement toute pub vidéo résiduelle.
"""

from __future__ import annotations

import json

from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineScript

from arcanum.privacy.blocklist import TrackerBlocker

SHIELD_SCRIPT_PREFIX = "arcanum_shield_"

YOUTUBE_ADBLOCK_JS = r"""
(() => {
    const host = (location.hostname || '').toLowerCase();
    const isYouTube =
        host === 'youtube.com' ||
        host.endsWith('.youtube.com') ||
        host === 'youtu.be';
    if (!isYouTube) return;

    if (window.__arcanumYtShieldInstalled) return;
    window.__arcanumYtShieldInstalled = true;

    const AD_KEYS = [
        'adPlacements',
        'playerAds',
        'adSlots',
        'adBreakHeartbeatParams',
        'adBreakParams',
    ];

    const AD_RENDERER_KEYS = new Set([
        'adSlotRenderer',
        'promotedSparklesWebRenderer',
        'promotedSparklesTextSearchRenderer',
        'displayAdRenderer',
        'bannerPromoRenderer',
        'inFeedAdLayoutRenderer',
        'actionCompanionAdRenderer',
        'statementBannerRenderer',
        'compactPromotedVideoRenderer',
        'promotedVideoRenderer',
        'enforcementMessageViewModel',
    ]);

    function stripAdsDeep(obj, depth = 0) {
        if (!obj || typeof obj !== 'object' || depth > 14) return obj;
        if (Array.isArray(obj)) {
            for (let i = obj.length - 1; i >= 0; i--) {
                const item = obj[i];
                if (item && typeof item === 'object') {
                    let isAdItem = false;
                    for (const k of Object.keys(item)) {
                        if (AD_RENDERER_KEYS.has(k)) {
                            isAdItem = true;
                            break;
                        }
                    }
                    if (isAdItem) {
                        obj.splice(i, 1);
                        continue;
                    }
                    stripAdsDeep(item, depth + 1);
                }
            }
            return obj;
        }
        for (const key of AD_KEYS) {
            if (key in obj) {
                delete obj[key];
            }
        }
        for (const key of Object.keys(obj)) {
            if (AD_RENDERER_KEYS.has(key)) {
                delete obj[key];
                continue;
            }
            const val = obj[key];
            if (val && typeof val === 'object') {
                stripAdsDeep(val, depth + 1);
            }
        }
        return obj;
    }

    // 1. Intercepter ytInitialPlayerResponse et ytInitialData avant lecture par YouTube
    function trapGlobal(name) {
        let internalVal = window[name];
        if (internalVal && typeof internalVal === 'object') {
            stripAdsDeep(internalVal);
        }
        try {
            Object.defineProperty(window, name, {
                configurable: true,
                enumerable: true,
                get() {
                    return internalVal;
                },
                set(v) {
                    internalVal = (v && typeof v === 'object') ? stripAdsDeep(v) : v;
                },
            });
        } catch (_) {}
    }
    trapGlobal('ytInitialPlayerResponse');
    trapGlobal('ytInitialData');

    // 2. Intercepter JSON.parse (fast-path sur les chaînes courtes sans mots-clés pub)
    const origJsonParse = JSON.parse;
    JSON.parse = function (text, reviver) {
        const parsed = origJsonParse.apply(this, arguments);
        if (
            typeof text === 'string' &&
            text.length > 400 &&
            (text.includes('adPlacements') || text.includes('playerAds') || text.includes('adSlots')) &&
            parsed &&
            typeof parsed === 'object'
        ) {
            stripAdsDeep(parsed);
        }
        return parsed;
    };

    // 3. Intercepter fetch() sur les endpoints API YouTube (/youtubei/v1/...)
    const origFetch = window.fetch;
    if (typeof origFetch === 'function') {
        window.fetch = async function (input, init) {
            const url = typeof input === 'string' ? input : (input && input.url) || '';
            const response = await origFetch.apply(this, arguments);
            if (
                url.includes('/youtubei/v1/player') ||
                url.includes('/youtubei/v1/next') ||
                url.includes('/youtubei/v1/browse') ||
                url.includes('/youtubei/v1/search')
            ) {
                try {
                    const cloned = response.clone();
                    const text = await cloned.text();
                    const data = origJsonParse(text);
                    stripAdsDeep(data);
                    const headers = new Headers(response.headers);
                    headers.delete('content-length');
                    return new Response(JSON.stringify(data), {
                        status: response.status,
                        statusText: response.statusText,
                        headers,
                    });
                } catch (_) {
                    return response;
                }
            }
            return response;
        };
    }

    // 4. Masquage CSS des emplacements publicitaires YouTube
    const YT_CSS = `
        ytd-ad-slot-renderer,
        ytd-in-feed-ad-layout-renderer,
        ytd-display-ad-renderer,
        ytd-promoted-sparkles-web-renderer,
        ytd-promoted-sparkles-text-search-renderer,
        ytd-banner-promo-renderer,
        ytd-action-companion-ad-renderer,
        ytd-companion-slot-renderer,
        ytd-merch-shelf-renderer,
        ytd-statement-banner-renderer,
        ytd-player-legacy-desktop-watch-ads-renderer,
        ytm-promoted-sparkles-web-renderer,
        #masthead-ad,
        #player-ads,
        .ytd-mealbar-promo-renderer,
        .ytp-ad-overlay-container,
        .ytp-ad-message-container,
        .ytp-ad-image-overlay,
        .ytp-ad-text-overlay,
        .ytp-suggested-action,
        tp-yt-paper-dialog:has(ytd-enforcement-message-view-model) {
            display: none !important;
        }
    `;

    function injectCss() {
        if (document.getElementById('arcanum-yt-shield-css')) return;
        const parent = document.head || document.documentElement;
        if (!parent) return;
        const style = document.createElement('style');
        style.id = 'arcanum-yt-shield-css';
        style.textContent = YT_CSS;
        parent.appendChild(style);
    }

    // 5. Fallback en direct : saute immédiatement toute pub vidéo résiduelle
    let savedMuted = null;
    let savedRate = null;

    function handleActiveAd() {
        injectCss();

        const player = document.querySelector('#movie_player, .html5-video-player');
        if (!player) return;

        const isAdPlaying =
            player.classList.contains('ad-showing') ||
            player.classList.contains('ad-interrupting') ||
            !!player.querySelector('.ytp-ad-player-overlay, .ytp-ad-player-overlay-layout');

        const video = player.querySelector('video.html5-main-video, video');

        if (isAdPlaying) {
            if (video) {
                if (savedMuted === null) savedMuted = video.muted;
                if (savedRate === null) savedRate = video.playbackRate || 1;
                video.muted = true;
                if (Number.isFinite(video.duration) && video.duration > 0) {
                    video.currentTime = video.duration;
                } else {
                    try { video.playbackRate = 16; } catch (_) {}
                }
            }
            const skipSelectors = [
                '.ytp-skip-ad-button',
                '.ytp-ad-skip-button',
                '.ytp-ad-skip-button-modern',
                'button[class*="skip-ad"]',
            ];
            for (const sel of skipSelectors) {
                const btn = document.querySelector(sel);
                if (btn) {
                    btn.click();
                    break;
                }
            }
        } else if (video && (savedMuted !== null || savedRate !== null)) {
            if (savedMuted !== null) {
                video.muted = savedMuted;
                savedMuted = null;
            }
            if (savedRate !== null) {
                try { video.playbackRate = savedRate; } catch (_) {}
                savedRate = null;
            }
        }

        // Fermer d'éventuelles popups anti-adblock et relancer la vidéo
        const enforcement = document.querySelector('ytd-enforcement-message-view-model');
        if (enforcement) {
            const dialog = enforcement.closest('tp-yt-paper-dialog');
            if (dialog) dialog.remove();
            const backdrop = document.querySelector('tp-yt-iron-overlay-backdrop');
            if (backdrop) backdrop.remove();
            if (video && video.paused) {
                video.play().catch(() => {});
            }
        }
    }

    let observedPlayer = null;
    const playerObserver = new MutationObserver(() => handleActiveAd());

    function attachObserver() {
        injectCss();
        const player = document.querySelector('#movie_player, .html5-video-player');
        if (player && player !== observedPlayer) {
            playerObserver.disconnect();
            observedPlayer = player;
            playerObserver.observe(player, {
                attributes: true,
                attributeFilter: ['class'],
            });
            handleActiveAd();
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', attachObserver, { once: true });
    } else {
        attachObserver();
    }

    // Re-attacher lors des navigations SPA YouTube + léger filet de sécurité
    window.addEventListener('yt-navigate-finish', attachObserver);
    setInterval(() => {
        if (!observedPlayer || !observedPlayer.isConnected) {
            attachObserver();
        } else if (
            observedPlayer.classList.contains('ad-showing') ||
            observedPlayer.classList.contains('ad-interrupting')
        ) {
            handleActiveAd();
        }
    }, 600);
})();
"""


def _build_general_cosmetic_js(allowlist: list[str]) -> str:
    allow_json = json.dumps(allowlist)
    return f"""
(() => {{
    const host = (location.hostname || '').toLowerCase();
    if (!host || location.protocol === 'arcanum:') return;
    const allowlist = {allow_json};
    for (const allowed of allowlist) {{
        if (host === allowed || host.endsWith('.' + allowed)) return;
    }}
    if (document.getElementById('arcanum-cosmetic-shield-css')) return;
    const style = document.createElement('style');
    style.id = 'arcanum-cosmetic-shield-css';
    style.textContent = `
        ins.adsbygoogle,
        iframe[id^="google_ads_iframe"],
        iframe[src*="doubleclick.net"],
        iframe[src*="googlesyndication.com"],
        [id^="div-gpt-ad"],
        .adsbygoogle,
        .taboola-container,
        .OUTBRAIN {{
            display: none !important;
        }}
    `;
    const attach = () => {{
        const parent = document.head || document.documentElement;
        if (parent && !document.getElementById('arcanum-cosmetic-shield-css')) {{
            parent.appendChild(style);
        }}
    }};
    if (document.readyState === 'loading') {{
        document.addEventListener('DOMContentLoaded', attach, {{ once: true }});
    }} else {{
        attach();
    }}
}})();
"""


def build_shield_scripts(blocker: TrackerBlocker) -> list[QWebEngineScript]:
    """Construit la liste des scripts QWebEngine pour Arcanum Shield (dont YouTube)."""
    if not blocker.enabled:
        return []

    scripts: list[QWebEngineScript] = []

    # Script dédié YouTube (uniquement si youtube.com n'est pas en liste blanche)
    if not blocker.is_site_allowed("youtube.com"):
        yt_script = QWebEngineScript()
        yt_script.setName(f"{SHIELD_SCRIPT_PREFIX}youtube")
        yt_script.setSourceCode(YOUTUBE_ADBLOCK_JS)
        yt_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        yt_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        yt_script.setRunsOnSubFrames(True)
        scripts.append(yt_script)

    # Script cosmétique générique pour les bannières publicitaires courantes
    general_script = QWebEngineScript()
    general_script.setName(f"{SHIELD_SCRIPT_PREFIX}cosmetic")
    general_script.setSourceCode(_build_general_cosmetic_js(blocker.allowlist))
    general_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    general_script.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
    general_script.setRunsOnSubFrames(True)
    scripts.append(general_script)

    return scripts


def sync_shield_scripts_on_profile(profile: QWebEngineProfile, blocker: TrackerBlocker) -> None:
    """Met à jour dynamiquement les scripts Arcanum Shield sur un profil Qt WebEngine."""
    collection = profile.scripts()
    for existing in list(collection.toList()):
        if existing.name().startswith(SHIELD_SCRIPT_PREFIX):
            collection.remove(existing)

    for script in build_shield_scripts(blocker):
        collection.insert(script)
