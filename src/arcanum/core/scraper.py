"""Moteur pur Python du Page Scraper d'Arcanum (script DOM + export JSON/CSV/Markdown)."""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def build_scrape_js(css_selector: str = "", attribute: str = "textContent") -> str:
    """Génère le script JavaScript exécuté dans la page active pour extraire ses données."""
    sel_json = json.dumps(css_selector.strip())
    attr_json = json.dumps(attribute.strip() or "textContent")

    return f"""
(() => {{
    const selector = {sel_json};
    const attrName = {attr_json};
    const cleanText = (v) => (v || '').replace(/\\s+/g, ' ').trim();

    // 1. Métadonnées & OpenGraph
    const getMeta = (sel) => {{
        const el = document.querySelector(sel);
        return el ? (el.getAttribute('content') || el.getAttribute('href') || '').trim() : '';
    }};
    const og = {{}};
    document.querySelectorAll('meta[property^="og:"], meta[name^="twitter:"]').forEach(el => {{
        const k = el.getAttribute('property') || el.getAttribute('name');
        const v = (el.getAttribute('content') || '').trim();
        if (k && v) og[k] = v;
    }});

    const bodyText = cleanText(document.body ? document.body.innerText : '');
    const wordCount = bodyText ? bodyText.split(' ').length : 0;

    const meta = {{
        title: document.title || '',
        url: location.href || '',
        canonical: getMeta('link[rel="canonical"]'),
        description: getMeta('meta[name="description"]'),
        language: document.documentElement.lang || '',
        word_count: wordCount,
        reading_time_min: Math.max(1, Math.round(wordCount / 220)),
        opengraph: og,
    }};

    // 2. Titres & paragraphes
    const headings = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6'))
        .map(el => ({{ level: el.tagName.toLowerCase(), text: cleanText(el.innerText) }}))
        .filter(h => h.text.length > 0)
        .slice(0, 300);

    const rootNode =
        document.querySelector('article') ||
        document.querySelector('main') ||
        document.body;
    const paragraphs = rootNode
        ? Array.from(rootNode.querySelectorAll('p'))
            .map(p => cleanText(p.innerText))
            .filter(t => t.length > 0)
            .slice(0, 400)
        : [];

    // 3. Liens
    const originHost = location.hostname || '';
    const seenLinks = new Set();
    const links = [];
    document.querySelectorAll('a[href]').forEach(a => {{
        const href = a.href || '';
        if (!href || href.startsWith('javascript:') || seenLinks.has(href)) return;
        seenLinks.add(href);
        let isInternal = false;
        try {{ isInternal = new URL(href).hostname === originHost; }} catch (_) {{}}
        links.push({{
            text: cleanText(a.innerText) || a.getAttribute('aria-label') || href,
            href,
            internal: isInternal,
        }});
    }});

    // 4. Images & Médias
    const seenImgs = new Set();
    const images = [];
    document.querySelectorAll('img[src]').forEach(img => {{
        const src = img.currentSrc || img.src || '';
        if (!src || seenImgs.has(src)) return;
        seenImgs.add(src);
        images.push({{
            src,
            alt: cleanText(img.alt),
            width: img.naturalWidth || img.width || 0,
            height: img.naturalHeight || img.height || 0,
        }});
    }});

    // 5. Tableaux HTML
    const tables = [];
    document.querySelectorAll('table').forEach((tbl, idx) => {{
        if (idx >= 25) return;
        const headers = Array.from(tbl.querySelectorAll('thead th, tr:first-child th'))
            .map(th => cleanText(th.innerText));
        const rows = [];
        tbl.querySelectorAll('tbody tr, tr').forEach(tr => {{
            const cells = Array.from(tr.querySelectorAll('td')).map(td => cleanText(td.innerText));
            if (cells.length > 0) rows.push(cells);
        }});
        if (headers.length > 0 || rows.length > 0) {{
            tables.push({{ headers, rows: rows.slice(0, 200) }});
        }}
    }});

    // 6. Code source complet de la page (HTML, CSS et JS)
    let doctypeStr = '';
    if (document.doctype) {{
        const dt = document.doctype;
        doctypeStr = '<!DOCTYPE ' + dt.name
            + (dt.publicId ? ' PUBLIC "' + dt.publicId + '"' : '')
            + (!dt.publicId && dt.systemId ? ' SYSTEM' : '')
            + (dt.systemId ? ' "' + dt.systemId + '"' : '')
            + '>\\n';
    }}
    const htmlSource = doctypeStr + (document.documentElement ? document.documentElement.outerHTML : '');

    const stylesheets = [];
    document.querySelectorAll('link[rel="stylesheet"], style').forEach((el, idx) => {{
        if (el.tagName.toLowerCase() === 'link') {{
            stylesheets.push({{
                index: idx + 1,
                type: 'external',
                href: el.href || el.getAttribute('href') || '',
                media: el.media || 'all',
            }});
        }} else {{
            stylesheets.push({{
                index: idx + 1,
                type: 'inline',
                length: (el.textContent || '').length,
                content: el.textContent || '',
            }});
        }}
    }});

    const scripts = [];
    document.querySelectorAll('script').forEach((el, idx) => {{
        const src = el.src || el.getAttribute('src') || '';
        if (src) {{
            scripts.push({{
                index: idx + 1,
                type: 'external',
                src,
                script_type: el.type || 'text/javascript',
            }});
        }} else {{
            scripts.push({{
                index: idx + 1,
                type: 'inline',
                script_type: el.type || 'text/javascript',
                length: (el.textContent || '').length,
                content: el.textContent || '',
            }});
        }}
    }});

    // 7. Sélecteur CSS personnalisé
    let custom = [];
    let selectorError = '';
    if (selector) {{
        try {{
            const nodes = Array.from(document.querySelectorAll(selector)).slice(0, 500);
            custom = nodes.map((el, index) => {{
                let value = '';
                if (attrName === 'textContent') value = cleanText(el.innerText || el.textContent);
                else if (attrName === 'innerHTML') value = el.innerHTML;
                else if (attrName === 'outerHTML') value = el.outerHTML;
                else if (attrName === 'href' && 'href' in el) value = el.href;
                else if (attrName === 'src' && 'src' in el) value = el.currentSrc || el.src;
                else value = el.getAttribute(attrName) || '';
                return {{
                    index: index + 1,
                    tag: el.tagName.toLowerCase(),
                    value,
                    text: cleanText(el.innerText || el.textContent),
                }};
            }});
        }} catch (err) {{
            selectorError = String(err);
        }}
    }}

    return JSON.stringify({{
        meta,
        headings,
        paragraphs,
        links: links.slice(0, 500),
        images: images.slice(0, 300),
        tables,
        html_source: htmlSource,
        stylesheets,
        scripts,
        custom,
        selector_error: selectorError,
    }});
}})();
"""


def format_as_json(payload: Any) -> str:
    """Sérialise un résultat de scraping en JSON indenté UTF-8."""
    return json.dumps(payload, indent=2, ensure_ascii=False)


def format_as_csv(rows: list[dict[str, Any]]) -> str:
    """Convertit une liste de dictionnaires en CSV RFC 4180."""
    if not rows:
        return ""
    fieldnames: list[str] = []
    for row in rows:
        for key in row.keys():
            if key not in fieldnames:
                fieldnames.append(key)

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                for k, v in row.items()
            }
        )
    return buf.getvalue()


def format_as_markdown(data: dict[str, Any]) -> str:
    """Formate les données extraites d'une page en document Markdown lisible."""
    meta = data.get("meta", {}) or {}
    lines: list[str] = [
        f"# {meta.get('title') or 'Page extraite'}",
        "",
        f"- **URL** : {meta.get('url', '')}",
    ]
    if meta.get("description"):
        lines.append(f"- **Description** : {meta['description']}")
    lines.append(
        f"- **Mots** : {meta.get('word_count', 0)} (~{meta.get('reading_time_min', 1)} min de lecture)"
    )

    headings = data.get("headings") or []
    if headings:
        lines.extend(["", "## Structure des titres", ""])
        for h in headings[:80]:
            lvl = str(h.get("level", "h2")).upper()
            lines.append(f"- `{lvl}` {h.get('text', '')}")

    paragraphs = data.get("paragraphs") or []
    if paragraphs:
        lines.extend(["", "## Contenu", ""])
        for p in paragraphs[:100]:
            lines.append(p)
            lines.append("")

    links = data.get("links") or []
    if links:
        lines.extend(["", f"## Liens ({len(links)})", ""])
        for lnk in links[:100]:
            lines.append(f"- [{lnk.get('text') or lnk.get('href')}]({lnk.get('href', '')})")

    return "\n".join(lines).strip() + "\n"
