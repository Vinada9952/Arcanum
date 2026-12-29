"""Défilement fluide à inertie indépendant du taux de rafraîchissement (60/120/144/240 Hz).

Transforme les crans brusques de la molette Windows en un glissement fluide via
``requestAnimationFrame`` en contournant le double-lissage des sites ayant
``scroll-behavior: smooth``, tout en préservant les trackpads haute précision,
le zoom (``Ctrl+Molette``), les canevas interactifs et ``prefers-reduced-motion``.
"""

from __future__ import annotations

from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineScript

SMOOTH_SCROLL_SCRIPT_NAME = "arcanum_smooth_scroll"

SMOOTH_SCROLL_JS = r"""
(() => {
    if (window.__arcanumSmoothScrollInstalled) return;
    window.__arcanumSmoothScrollInstalled = true;

    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        return;
    }

    const activeAnimations = new WeakMap();
    const trackedElements = new Set();

    function stopAllAnimations() {
        for (const el of trackedElements) {
            const st = activeAnimations.get(el);
            if (st && st.raf) cancelAnimationFrame(st.raf);
            activeAnimations.delete(el);
        }
        trackedElements.clear();
    }

    function setInstantScroll(el, x, y) {
        // 'behavior: instant' évite le conflit catastrophique avec CSS 'scroll-behavior: smooth'
        try {
            el.scrollTo({ left: x, top: y, behavior: 'instant' });
        } catch (_err) {
            el.scrollLeft = x;
            el.scrollTop = y;
        }
    }

    function findScrollableTarget(startNode, dx, dy) {
        let node = startNode;
        const horiz = Math.abs(dx) > Math.abs(dy);
        while (node && node !== document && node !== document.documentElement && node !== document.body) {
            if (node instanceof Element) {
                const tag = node.tagName;
                if (tag === 'CANVAS' || tag === 'SELECT' || node.getAttribute('role') === 'application') {
                    return null;
                }
                const style = window.getComputedStyle(node);
                if (horiz) {
                    const ox = style.overflowX;
                    if ((ox === 'auto' || ox === 'scroll' || ox === 'overlay') && node.scrollWidth > node.clientWidth + 2) {
                        const atLeft = node.scrollLeft <= 0 && dx < 0;
                        const atRight = node.scrollLeft + node.clientWidth >= node.scrollWidth - 1 && dx > 0;
                        if (!atLeft && !atRight) return node;
                    }
                } else {
                    const oy = style.overflowY;
                    if ((oy === 'auto' || oy === 'scroll' || oy === 'overlay') && node.scrollHeight > node.clientHeight + 2) {
                        const atTop = node.scrollTop <= 0 && dy < 0;
                        const atBottom = node.scrollTop + node.clientHeight >= node.scrollHeight - 1 && dy > 0;
                        if (!atTop && !atBottom) return node;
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
        const dt = Math.min(0.05, Math.max(0.0005, (now - state.lastTime) / 1000));
        state.lastTime = now;

        const diffX = state.targetX - state.currentX;
        const diffY = state.targetY - state.currentY;
        if (Math.abs(diffX) < 0.45 && Math.abs(diffY) < 0.45) {
            setInstantScroll(el, state.targetX, state.targetY);
            activeAnimations.delete(el);
            trackedElements.delete(el);
            return;
        }

        // Réponse vive et soyeuse indépendante du framerate (60 / 120 / 144 / 240 Hz)
        const factor = 1.0 - Math.exp(-18.5 * dt);
        state.currentX += diffX * factor;
        state.currentY += diffY * factor;
        setInstantScroll(el, state.currentX, state.currentY);
        state.raf = requestAnimationFrame(() => animateScroll(el));
    }

    window.addEventListener('mousedown', stopAllAnimations, { passive: true });
    window.addEventListener('touchstart', stopAllAnimations, { passive: true });
    window.addEventListener('keydown', (e) => {
        if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(e.key)) {
            stopAllAnimations();
        }
    }, { passive: true });

    window.addEventListener('wheel', (e) => {
        if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;

        let dx = e.deltaX;
        let dy = e.deltaY;
        if (e.shiftKey && dx === 0) {
            dx = dy;
            dy = 0;
        }
        if (e.deltaMode === 1) {
            dx *= 38;
            dy *= 38;
        } else if (e.deltaMode === 2) {
            dx *= window.innerWidth * 0.85;
            dy *= window.innerHeight * 0.85;
        }

        // Laisser passer les pavés tactiles haute précision qui émettent déjà des micro-pas continus
        if (e.deltaMode === 0 && Math.abs(dy) < 40 && Math.abs(dx) < 40) return;

        const targetEl = findScrollableTarget(e.target, dx, dy);
        if (!targetEl) return;

        const maxX = Math.max(0, targetEl.scrollWidth - targetEl.clientWidth);
        const maxY = Math.max(0, targetEl.scrollHeight - targetEl.clientHeight);
        if (maxX <= 0 && maxY <= 0) return;

        e.preventDefault();

        let state = activeAnimations.get(targetEl);
        if (!state) {
            state = {
                currentX: targetEl.scrollLeft,
                currentY: targetEl.scrollTop,
                targetX: targetEl.scrollLeft,
                targetY: targetEl.scrollTop,
                lastTime: performance.now(),
                raf: 0,
            };
            activeAnimations.set(targetEl, state);
            trackedElements.add(targetEl);
            state.raf = requestAnimationFrame(() => animateScroll(targetEl));
        } else {
            // Resynchroniser si la barre de défilement a été manipulée ou en cas d'inversion de sens
            if (Math.abs(targetEl.scrollTop - state.currentY) > 48) {
                state.currentY = targetEl.scrollTop;
                state.targetY = targetEl.scrollTop;
            }
            if ((dy < 0 && state.targetY > state.currentY + 4) || (dy > 0 && state.targetY < state.currentY - 4)) {
                state.targetY = state.currentY;
            }
            if ((dx < 0 && state.targetX > state.currentX + 4) || (dx > 0 && state.targetX < state.currentX - 4)) {
                state.targetX = state.currentX;
            }
        }

        state.targetX = Math.max(0, Math.min(maxX, state.targetX + dx));
        state.targetY = Math.max(0, Math.min(maxY, state.targetY + dy));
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
