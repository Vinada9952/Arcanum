"""Plugin natif : Mode Lecture sans distraction (Alt+R)."""

from __future__ import annotations

from arcanum.plugins.base import ArcanumPlugin, PluginCommand, PluginContext, PluginMetadata

_TOGGLE_READER_JS = r"""
(() => {
    const OVERLAY_ID = 'arcanum-reader-overlay';
    const existing = document.getElementById(OVERLAY_ID);
    if (existing) {
        existing.remove();
        document.documentElement.style.overflow = '';
        return false;
    }

    const source =
        document.querySelector('article') ||
        document.querySelector('main') ||
        document.querySelector('[role="main"]') ||
        document.body;

    const title = (document.querySelector('h1')?.innerText || document.title || 'Lecture').trim();
    const paragraphs = Array.from(source.querySelectorAll('h1, h2, h3, p, li, blockquote, pre'))
        .map(el => ({ tag: el.tagName.toLowerCase(), text: (el.innerText || '').trim() }))
        .filter(item => item.text.length > 0);

    const overlay = document.createElement('div');
    overlay.id = OVERLAY_ID;
    overlay.style.cssText = [
        'position:fixed', 'inset:0', 'z-index:2147483647',
        'background:#12141C', 'color:#E6EAF2', 'overflow-y:auto',
        'padding:48px 24px', 'font-family:Georgia, Cambria, "Times New Roman", serif',
        'line-height:1.75', 'font-size:19px'
    ].join(';');

    const container = document.createElement('div');
    container.style.cssText = 'max-width:740px;margin:0 auto;';

    const header = document.createElement('div');
    header.style.cssText = 'display:flex;justify-content:space-between;align-items:center;margin-bottom:24px;font-family:system-ui,sans-serif;';

    const badge = document.createElement('span');
    badge.textContent = 'Arcanum — Mode Lecture';
    badge.style.cssText = 'font-size:12px;letter-spacing:1.4px;text-transform:uppercase;color:#818CF8;font-weight:700;';

    const closeBtn = document.createElement('button');
    closeBtn.textContent = 'Quitter (Alt+R)';
    closeBtn.style.cssText = 'background:#24293B;color:#E6EAF2;border:1px solid #38405C;border-radius:8px;padding:6px 14px;cursor:pointer;font-size:13px;';
    closeBtn.onclick = () => {
        overlay.remove();
        document.documentElement.style.overflow = '';
    };

    header.appendChild(badge);
    header.appendChild(closeBtn);
    container.appendChild(header);

    const h1 = document.createElement('h1');
    h1.textContent = title;
    h1.style.cssText = 'font-size:34px;line-height:1.25;margin:0 0 28px 0;color:#FFFFFF;';
    container.appendChild(h1);

    if (paragraphs.length === 0) {
        const empty = document.createElement('p');
        empty.textContent = document.body?.innerText?.slice(0, 6000) || 'Aucun contenu textuel détecté.';
        container.appendChild(empty);
    } else {
        for (const item of paragraphs) {
            const node = document.createElement(item.tag === 'h1' ? 'h2' : item.tag);
            node.textContent = item.text;
            if (item.tag === 'blockquote') {
                node.style.cssText = 'border-left:3px solid #6366F1;padding-left:16px;color:#B8C2D8;margin:18px 0;';
            } else if (item.tag === 'pre') {
                node.style.cssText = 'background:#1B1F2E;padding:14px;border-radius:10px;overflow-x:auto;font-family:monospace;font-size:14px;';
            } else {
                node.style.cssText = 'margin:0 0 16px 0;';
            }
            container.appendChild(node);
        }
    }

    overlay.appendChild(container);
    document.body.appendChild(overlay);
    document.documentElement.style.overflow = 'hidden';
    return true;
})();
"""


class ReaderModePlugin(ArcanumPlugin):
    """Affiche l'article courant dans une mise en page épurée et confortable."""

    metadata = PluginMetadata(
        id="reader_mode",
        name="Mode Lecture",
        version="1.0.0",
        description="Extrait le contenu principal d'une page dans une vue sans distraction.",
        author="Arcanum",
        shortcut="Alt+R",
        builtin=True,
    )

    def on_load(self, context: PluginContext) -> None:
        super().on_load(context)
        context.register_command(
            PluginCommand(
                id="reader_mode.toggle",
                title="Basculer le Mode Lecture",
                callback=self.on_trigger,
                shortcut="Alt+R",
                category="Plugins",
            )
        )

    def on_trigger(self) -> None:
        if self.context is None:
            return
        url = self.context.current_url()
        if url.startswith("arcanum://"):
            self.context.show_status("Le Mode Lecture s'applique aux pages web externes.", 2500)
            return

        def _done(active) -> None:
            if self.context:
                state = "activé" if active else "désactivé"
                self.context.show_status(f"Mode Lecture {state}.", 2500)

        self.context.run_js(_TOGGLE_READER_JS, _done)
