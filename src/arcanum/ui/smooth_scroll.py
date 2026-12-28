"""Défilement fluide à inertie indépendant du taux de rafraîchissement (60/120/144/240 Hz).

Transforme les crans brusques de la molette Windows en un glissement fluide via
``requestAnimationFrame``, tout en laissant intacts les trackpads, le zoom
(``Ctrl+Molette``), les cartes interactives et ``prefers-reduced-motion``.
"""

from __future__ import annotations

from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineScript

SMOOTH_SCROLL_SCRIPT_NAME = "arcanum_smooth_scroll"

SMOOTH_SCROLL_JS = r"""
(() => {
    if (window.__arcanumSmoothScrollInstalled) return;
    window.__arcanumSmoothScrollInstalled = true;

    // Respecter la préférence d'accessibilité système
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        return;
    }

    const activeAnimations = new WeakMap();

    function findScrollableTarget(startNode, deltaY) {
        let node = startNode;
        while (node && node !== document && node !== document.documentElement) {
            if (node instanceof Element) {
                // Ne pas interférer avec les zones interactives spécialisées
                const tag = node.tagName;
                if (tag === 'CANVAS' || tag === 'SELECT' || node.getAttribute('role') === 'application') {
                    return null;
                }
                const style = window.getComputedStyle(node);
                const ov = style.overflowY;
                if ((ov === 'auto' || ov === 'scroll' || ov === 'overlay') && node.scrollHeight > node.clientHeight + 2) {
                    const atTop = node.scrollTop <= 0 && deltaY < 0;
                    const atBottom = node.scrollTop + node.clientHeight >= node.scrollHeight - 1 && deltaY > 0;
                    if (!atTop && !atBottom) {
                        return node;
                    }
                }
            }
            node = node.parentNode;
        }
        return document.scrollingElement || document.documentElement;
    }

    function animateScroll(el) {
        const state = activeAnimations.get(el);
        if (!state) return;

        const now = performance.now();
        const dt = Math.min(0.05, Math.max(0.001, (now - state.lastTime) / 1000));
        state.lastTime = now;

        const diff = state.target - state.current;
        if (Math.abs(diff) < 0.6) {
            el.scrollTop = state.target;
            activeAnimations.delete(el);
            return;
        }

        // Lissage exponentiel indépendant du framerate (identique à 60Hz, 120Hz, 144Hz, 240Hz)
        const factor = 1 - Math.exp(-15 * dt);
        state.current += diff * factor;
        el.scrollTop = state.current;
        state.raf = requestAnimationFrame(() => animateScroll(el));
    }

    window.addEventListener('wheel', (e) => {
        if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;

        let deltaY = e.deltaY;
        if (e.deltaMode === 1) deltaY *= 36;       // lignes
        else if (e.deltaMode === 2) deltaY *= window.innerHeight * 0.85; // pages

        // Laisser passer les trackpads qui envoient déjà de petits deltas fluides
        if (e.deltaMode === 0 && Math.abs(deltaY) < 42) return;

        const targetEl = findScrollableTarget(e.target, deltaY);
        if (!targetEl) return;

        const maxScroll = targetEl.scrollHeight - targetEl.clientHeight;
        if (maxScroll <= 0) return;

        e.preventDefault();

        let state = activeAnimations.get(targetEl);
        if (!state) {
            state = {
                current: targetEl.scrollTop,
                target: targetEl.scrollTop,
                lastTime: performance.now(),
                raf: 0,
            };
            activeAnimations.set(targetEl, state);
            state.raf = requestAnimationFrame(() => animateScroll(targetEl));
        } else if (Math.abs(targetEl.scrollTop - state.current) > 40) {
            // Resynchroniser si la barre de défilement a été déplacée manuellement
            state.current = targetEl.scrollTop;
            state.target = targetEl.scrollTop;
        }

        state.target = Math.max(0, Math.min(maxScroll, state.target + deltaY * 1.05));
    }, { passive: false });
})();
"""


def sync_smooth_scroll_on_profile(profile: QWebEngineProfile, *, enabled: bool) -> None:
    """Active ou retire le script de défilement fluide à inertie sur un profil Qt WebEngine."""
    collection = profile.scripts()
    for existing in list(collection.toList()):
        if existing.name() == SMOOTH_SCROLL_SCRIPT_NAME:
            collection.remove(existing)

    if not enabled:
        return

    script = QWebEngineScript()
    script.setName(SMOOTH_SCROLL_SCRIPT_NAME)
    script.setSourceCode(SMOOTH_SCROLL_JS)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
    script.setRunsOnSubFrames(True)
    collection.insert(script)
