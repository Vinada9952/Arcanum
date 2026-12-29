"""Générateur des pages internes ``arcanum://`` et gestionnaire de schéma Qt WebEngine.

Pages supportées :
- ``arcanum://newtab``    : Page Nouvel Onglet moderne (horloge, recherche, accès rapides, stats Shield)
- ``arcanum://history``   : Historique complet consultable
- ``arcanum://bookmarks`` : Liste des favoris enregistrés
- ``arcanum://about``     : Informations système, version et philosophie open-source
"""

from __future__ import annotations

import datetime
import html
import platform
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWebEngineCore import (
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)

from arcanum import APP_HOMEPAGE_REPO, APP_NAME, APP_TAGLINE, APP_VERSION
from arcanum.core.config import ConfigManager
from arcanum.core.storage import StorageManager
from arcanum.core.url_utils import INTERNAL_SCHEME, SEARCH_ENGINES, resolve_omnibox_input
from arcanum.privacy.blocklist import TrackerBlocker
from arcanum.themes.manager import Theme, ThemeManager
from arcanum.ui.wallpapers import build_wallpaper_html


def register_arcanum_url_scheme() -> None:
    """Enregistre le schéma personnalisé ``arcanum://`` avant l'initialisation de QApplication."""
    scheme = QWebEngineUrlScheme(INTERNAL_SCHEME.encode("ascii"))
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(
        QWebEngineUrlScheme.Flag.SecureScheme
        | QWebEngineUrlScheme.Flag.FetchApiAllowed
        | QWebEngineUrlScheme.Flag.CorsEnabled
    )
    QWebEngineUrlScheme.registerScheme(scheme)


def _base_css(theme: Theme, *, is_private: bool = False, has_wallpaper: bool = False) -> str:
    c = theme.colors
    accent = c["private_accent"] if is_private else c["accent"]
    body_bg = (
        "transparent"
        if has_wallpaper
        else "radial-gradient(circle at top center, color-mix(in srgb, var(--accent) 16%, var(--bg-primary)), var(--bg-primary) 58%)"
    )
    surface_bg = (
        "color-mix(in srgb, var(--bg-secondary) 64%, transparent)"
        if has_wallpaper
        else "var(--bg-secondary)"
    )
    elevated_bg = (
        "color-mix(in srgb, var(--bg-elevated) 68%, transparent)"
        if has_wallpaper
        else "var(--bg-elevated)"
    )
    border_col = (
        "color-mix(in srgb, #ffffff 15%, var(--border))"
        if has_wallpaper
        else "var(--border)"
    )
    card_blur = "backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);" if has_wallpaper else ""
    return f"""
    :root {{
      --bg-primary: {c['bg_primary']};
      --bg-secondary: {c['bg_secondary']};
      --bg-elevated: {c['bg_elevated']};
      --bg-hover: {c['bg_hover']};
      --surface-glass: {surface_bg};
      --elevated-glass: {elevated_bg};
      --border: {border_col};
      --text-primary: {c['text_primary']};
      --text-secondary: {c['text_secondary']};
      --accent: {accent};
      --success: {c['success']};
      --ease-out-expo: cubic-bezier(0.22, 1, 0.36, 1);
    }}
    * {{ box-sizing: border-box; }}
    html {{ background: {'#03050c' if has_wallpaper else 'var(--bg-primary)'}; }}
    body {{
      margin: 0;
      min-height: 100vh;
      font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif;
      background: {body_bg};
      color: var(--text-primary);
      display: flex;
      flex-direction: column;
      align-items: center;
      padding: 40px 24px;
      -webkit-font-smoothing: antialiased;
    }}
    a {{ color: var(--accent); text-decoration: none; transition: color 0.16s var(--ease-out-expo); }}
    a:hover {{ text-decoration: underline; }}
    .container {{ width: 100%; max-width: 920px; position: relative; z-index: 1; }}
    .card {{
      background: var(--surface-glass);
      {card_blur}
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 22px 26px;
      box-shadow: 0 16px 40px rgba(0, 0, 0, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.07);
    }}
    .muted {{ color: var(--text-secondary); }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px 14px;
      border-radius: 999px;
      background: var(--elevated-glass);
      border: 1px solid var(--border);
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.18), inset 0 1px 0 rgba(255, 255, 255, 0.06);
      font-size: 13px;
      font-weight: 600;
    }}
    .dot {{
      width: 8px; height: 8px; border-radius: 50%;
      background: var(--success);
      box-shadow: 0 0 10px var(--success);
      display: inline-block;
    }}
    """


def render_newtab_html(
    theme: Theme,
    config_manager: ConfigManager,
    storage: StorageManager,
    blocker: TrackerBlocker,
    *,
    is_private: bool = False,
    wallpaper_html: str = "",
) -> str:
    """Génère le HTML de ``arcanum://newtab``."""
    cfg = config_manager.config
    engine = SEARCH_ENGINES.get(cfg.search_engine, SEARCH_ENGINES["duckduckgo"])
    blocked_total = storage.get_stat("trackers_blocked")
    stripped_total = storage.get_stat("params_stripped")

    tiles_html = []
    for item in cfg.speed_dial:
        title = html.escape(item.get("title", "Lien"))
        url = html.escape(item.get("url", "https://duckduckgo.com"), quote=True)
        icon = html.escape((item.get("icon") or title[:1]).upper())
        tiles_html.append(
            f"""
            <a class="tile" href="{url}">
              <div class="tile-icon">{icon}</div>
              <div class="tile-title">{title}</div>
            </a>
            """
        )

    private_banner = ""
    if is_private:
        private_banner = """
        <div class="private-banner">
          <strong>Navigation Privée active</strong> — Aucun historique, aucun cookie ni cache disque ne sera conservé à la fermeture de cette fenêtre.
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <title>Nouvel onglet — {APP_NAME}</title>
  <style>
    {_base_css(theme, is_private=is_private, has_wallpaper=bool(wallpaper_html))}
    .hero {{ text-align: center; margin-top: 4vh; margin-bottom: 32px; text-shadow: 0 4px 24px rgba(0, 0, 0, 0.55); }}
    .clock {{ font-size: 60px; font-weight: 700; letter-spacing: -2px; margin: 0; line-height: 1.08; }}
    .brand {{ font-size: 14px; letter-spacing: 3.5px; text-transform: uppercase; color: var(--accent); font-weight: 700; margin-bottom: 10px; }}
    .search-box {{
      display: flex;
      gap: 10px;
      max-width: 660px;
      margin: 26px auto 20px;
      background: var(--surface-glass);
      {'backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);' if wallpaper_html else ''}
      border: 1.5px solid var(--border);
      border-radius: 999px;
      padding: 6px 8px 6px 22px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.26), inset 0 1px 0 rgba(255, 255, 255, 0.08);
      transition: border-color 0.22s var(--ease-out-expo), box-shadow 0.22s var(--ease-out-expo), transform 0.22s var(--ease-out-expo);
    }}
    .search-box:focus-within {{
      border-color: var(--accent);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.34), 0 0 0 3px color-mix(in srgb, var(--accent) 24%, transparent);
      transform: translateY(-1px);
    }}
    .search-box input {{
      flex: 1;
      background: transparent;
      border: none;
      outline: none;
      color: var(--text-primary);
      font-size: 15px;
    }}
    .search-box button {{
      background: var(--accent);
      color: {theme.color('accent_text')};
      border: none;
      border-radius: 999px;
      padding: 10px 22px;
      font-weight: 600;
      cursor: pointer;
      font-size: 14px;
      transition: transform 0.18s var(--ease-out-expo), filter 0.18s var(--ease-out-expo);
    }}
    .search-box button:hover {{ filter: brightness(1.1); transform: scale(1.02); }}
    .search-box button:active {{ transform: scale(0.98); }}
    .stats-row {{
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 12px;
      margin-bottom: 34px;
    }}
    .tiles {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
      gap: 14px;
      margin-bottom: 36px;
    }}
    .tile {{
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 10px;
      padding: 18px 12px;
      background: var(--surface-glass);
      border: 1px solid var(--border);
      border-radius: 16px;
      color: var(--text-primary);
      text-decoration: none !important;
      box-shadow: 0 8px 22px rgba(0, 0, 0, 0.2), inset 0 1px 0 rgba(255, 255, 255, 0.06);
      will-change: transform;
      transition: transform 0.22s var(--ease-out-expo), border-color 0.22s var(--ease-out-expo), background-color 0.22s var(--ease-out-expo), box-shadow 0.22s var(--ease-out-expo);
    }}
    .tile:hover {{
      transform: translate3d(0, -3px, 0);
      border-color: var(--accent);
      background: var(--elevated-glass);
      box-shadow: 0 14px 28px rgba(0, 0, 0, 0.3), inset 0 1px 0 rgba(255, 255, 255, 0.12);
    }}
    .tile-icon {{
      width: 44px; height: 44px;
      border-radius: 12px;
      display: flex; align-items: center; justify-content: center;
      background: color-mix(in srgb, var(--accent) 24%, var(--bg-elevated));
      color: var(--accent);
      font-weight: 800;
      font-size: 18px;
      transition: transform 0.22s var(--ease-out-expo);
    }}
    .tile:hover .tile-icon {{ transform: scale(1.06); }}
    .tile-title {{ font-size: 13px; font-weight: 600; text-align: center; }}
    .private-banner {{
      background: color-mix(in srgb, var(--accent) 20%, var(--surface-glass));
      border: 1px solid var(--accent);
      border-radius: 14px;
      padding: 14px 18px;
      margin-bottom: 24px;
      text-align: center;
      font-size: 13.5px;
    }}
    .hints {{
      display: flex; flex-wrap: wrap; justify-content: center; gap: 18px;
      font-size: 12.5px; color: var(--text-secondary);
      text-shadow: 0 2px 12px rgba(0, 0, 0, 0.65);
    }}
    kbd {{
      background: var(--elevated-glass);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 2px 7px;
      font-family: inherit;
      font-weight: 600;
      color: var(--text-primary);
    }}
  </style>
</head>
<body>
  {wallpaper_html}
  <div class="container">
    {private_banner}
    <div class="hero">
      <div class="brand">{APP_NAME} Browser</div>
      <h1 class="clock" id="clock">--:--</h1>
      <p class="muted" id="date-label"></p>
      <form class="search-box" action="arcanum://search" method="get">
        <input type="text" name="q" placeholder="Rechercher avec {html.escape(engine.name)} ou saisir une URL (!w, !gh, !mdn)..." autofocus autocomplete="off" />
        <button type="submit">Aller</button>
      </form>
    </div>

    <div class="stats-row">
      <span class="badge"><span class="dot"></span>Arcanum Shield {'actif' if cfg.shield_enabled else 'en pause'}</span>
      <span class="badge">{blocked_total:,} pisteurs bloqués</span>
      <span class="badge">{stripped_total:,} liens nettoyés</span>
      <span class="badge">{blocker.rule_count} règles chargées</span>
    </div>

    <div class="tiles">
      {''.join(tiles_html)}
    </div>

    <div class="hints">
      <span><kbd>Ctrl+K</kbd> Palette de commandes</span>
      <span><kbd>Ctrl+B</kbd> Panneau latéral</span>
      <span><kbd>Ctrl+Shift+V</kbd> Onglets verticaux</span>
      <span><kbd>Alt+R</kbd> Mode Lecture</span>
      <span><a href="arcanum://history">Historique</a> · <a href="arcanum://bookmarks">Favoris</a> · <a href="arcanum://about">À propos</a></span>
    </div>
  </div>
  <script>
    function updateClock() {{
      const now = new Date();
      document.getElementById('clock').textContent = now.toLocaleTimeString('fr-FR', {{ hour: '2-digit', minute: '2-digit' }});
      document.getElementById('date-label').textContent = now.toLocaleDateString('fr-FR', {{ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }});
    }}
    updateClock();
    setInterval(updateClock, 15000);
    setTimeout(() => {{
      const inp = document.querySelector('.search-box input');
      if (inp) inp.focus();
    }}, 30);
  </script>
</body>
</html>
"""


def render_history_html(theme: Theme, storage: StorageManager, wallpaper_html: str = "") -> str:
    """Génère le HTML de ``arcanum://history``."""
    entries = storage.get_history(limit=250)
    rows = []
    for entry in entries:
        dt = datetime.datetime.fromtimestamp(entry.visited_at).strftime("%d/%m/%Y %H:%M")
        title = html.escape(entry.title or entry.url)
        url = html.escape(entry.url, quote=True)
        rows.append(
            f"""
            <li class="row">
              <div class="row-main">
                <a href="{url}">{title}</a>
                <span class="url muted">{url}</span>
              </div>
              <span class="meta muted">{dt} · {entry.visit_count}×</span>
            </li>
            """
        )

    body_content = (
        f'<ul class="list">{"".join(rows)}</ul>'
        if rows
        else '<p class="muted">Aucune page visitée pour le moment.</p>'
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <title>Historique — {APP_NAME}</title>
  <style>
    {_base_css(theme, has_wallpaper=bool(wallpaper_html))}
    h1 {{ margin-top: 0; }}
    .filter {{ width: 100%; padding: 10px 14px; border-radius: 10px; border: 1px solid var(--border); background: var(--elevated-glass); color: var(--text-primary); margin-bottom: 18px; font-size: 14px; outline: none; transition: border-color 0.18s var(--ease-out-expo); }}
    .filter:focus {{ border-color: var(--accent); }}
    .list {{ list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }}
    .row {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 10px 14px; border-radius: 10px; background: var(--elevated-glass); border: 1px solid var(--border); transition: border-color 0.18s var(--ease-out-expo), transform 0.18s var(--ease-out-expo); }}
    .row:hover {{ border-color: var(--accent); transform: translate3d(2px, 0, 0); }}
    .row-main {{ display: flex; flex-direction: column; overflow: hidden; }}
    .url {{ font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 560px; }}
    .meta {{ font-size: 12px; white-space: nowrap; }}
  </style>
</head>
<body>
  {wallpaper_html}
  <div class="container card">
    <h1>Historique de navigation</h1>
    <input class="filter" id="q" type="search" placeholder="Filtrer l'historique..." oninput="filterRows()" />
    {body_content}
  </div>
  <script>
    function filterRows() {{
      const q = document.getElementById('q').value.toLowerCase();
      document.querySelectorAll('.row').forEach(row => {{
        row.style.display = row.textContent.toLowerCase().includes(q) ? 'flex' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""


def render_bookmarks_html(theme: Theme, storage: StorageManager, wallpaper_html: str = "") -> str:
    """Génère le HTML de ``arcanum://bookmarks``."""
    bookmarks = storage.get_bookmarks()
    cards = []
    for bm in bookmarks:
        title = html.escape(bm.title or bm.url)
        url = html.escape(bm.url, quote=True)
        folder = html.escape(bm.folder)
        cards.append(
            f"""
            <a class="bm-card" href="{url}">
              <div class="bm-folder">{folder}</div>
              <div class="bm-title">{title}</div>
              <div class="bm-url muted">{url}</div>
            </a>
            """
        )
    grid = (
        f'<div class="grid">{"".join(cards)}</div>'
        if cards
        else '<p class="muted">Aucun favori enregistré. Utilisez Ctrl+D sur une page pour l\'ajouter.</p>'
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <title>Favoris — {APP_NAME}</title>
  <style>
    {_base_css(theme, has_wallpaper=bool(wallpaper_html))}
    h1 {{ margin-top: 0; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 14px; }}
    .bm-card {{ display: block; padding: 14px 16px; border-radius: 12px; background: var(--elevated-glass); border: 1px solid var(--border); color: var(--text-primary); text-decoration: none !important; transition: transform 0.2s var(--ease-out-expo), border-color 0.2s var(--ease-out-expo); }}
    .bm-card:hover {{ border-color: var(--accent); transform: translate3d(0, -2px, 0); }}
    .bm-folder {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--accent); font-weight: 700; margin-bottom: 6px; }}
    .bm-title {{ font-weight: 600; margin-bottom: 4px; }}
    .bm-url {{ font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  </style>
</head>
<body>
  {wallpaper_html}
  <div class="container card">
    <h1>Favoris</h1>
    {grid}
  </div>
</body>
</html>
"""


def render_about_html(
    theme: Theme,
    config_manager: ConfigManager,
    blocker: TrackerBlocker,
    wallpaper_html: str = "",
) -> str:
    """Génère le HTML de ``arcanum://about``."""
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8" />
  <title>À propos — {APP_NAME}</title>
  <style>
    {_base_css(theme, has_wallpaper=bool(wallpaper_html))}
    h1 {{ margin-top: 0; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 16px; }}
    td {{ padding: 10px 8px; border-bottom: 1px solid var(--border); font-size: 14px; }}
    td:first-child {{ color: var(--text-secondary); width: 230px; }}
    code {{ background: var(--bg-elevated); padding: 2px 6px; border-radius: 6px; }}
  </style>
</head>
<body>
  {wallpaper_html}
  <div class="container card">
    <h1>{APP_NAME} <span class="muted">v{APP_VERSION}</span></h1>
    <p>{html.escape(APP_TAGLINE)}</p>
    <table>
      <tr><td>Moteur de rendu</td><td>Qt 6 WebEngine (Chromium) via PySide6</td></tr>
      <tr><td>Python</td><td>{html.escape(platform.python_version())} ({html.escape(platform.system())} {html.escape(platform.machine())})</td></tr>
      <tr><td>Thème actif</td><td><code>{html.escape(config_manager.config.theme)}</code></td></tr>
      <tr><td>Règles Arcanum Shield</td><td>{blocker.rule_count} domaines de pistage & publicité</td></tr>
      <tr><td>Dossier de profil</td><td><code>{html.escape(str(config_manager.data_dir))}</code></td></tr>
      <tr><td>Licence</td><td>GNU GPL v3 (Open-Source)</td></tr>
      <tr><td>Code source</td><td><a href="{APP_HOMEPAGE_REPO}">{APP_HOMEPAGE_REPO}</a></td></tr>
    </table>
  </div>
</body>
</html>
"""


class ArcanumSchemeHandler(QWebEngineUrlSchemeHandler):
    """Gestionnaire Qt WebEngine servant dynamiquement les URL ``arcanum://``."""

    def __init__(
        self,
        config_manager: ConfigManager,
        storage: StorageManager,
        theme_manager: ThemeManager,
        blocker: TrackerBlocker,
        *,
        is_private: bool = False,
        media_server=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.media_server = media_server
        self.config_manager = config_manager
        self.storage = storage
        self.theme_manager = theme_manager
        self.blocker = blocker
        self.is_private = is_private

    def _wallpaper_html(self) -> str:
        cfg = self.config_manager.config
        media_url = ""
        if cfg.wallpaper_mode in ("image", "video") and cfg.wallpaper_path and self.media_server:
            media_path = Path(cfg.wallpaper_path)
            if media_path.is_file():
                media_url = self.media_server.url_for(media_path)
        return build_wallpaper_html(
            mode=cfg.wallpaper_mode,
            colors=(cfg.wallpaper_color_a, cfg.wallpaper_color_b, cfg.wallpaper_color_c),
            media_url=media_url,
            dim=cfg.wallpaper_dim,
        )

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:  # noqa: N802 (Qt API)
        """Répond aux requêtes ``arcanum://<page>``."""
        raw_url = job.requestUrl().toString()
        parsed = urlparse(raw_url)
        host = (parsed.netloc or "newtab").lower()

        # Redirection de secours si arcanum://search atteint le gestionnaire de schéma
        if host == "search":
            params = parse_qs(parsed.query)
            query = params.get("q", [""])[0]
            cfg = self.config_manager.config
            target = resolve_omnibox_input(
                query,
                search_engine=cfg.search_engine,
                custom_search_url=cfg.custom_search_url,
            )
            escaped_target = html.escape(target, quote=True)
            redirect_html = (
                f'<!DOCTYPE html><html><head><meta charset="utf-8">'
                f'<meta http-equiv="refresh" content="0;url={escaped_target}">'
                f"<script>window.location.replace({target!r});</script>"
                f"</head><body></body></html>"
            )
            buf = QBuffer(job)
            buf.setData(redirect_html.encode("utf-8"))
            buf.open(QIODevice.OpenModeFlag.ReadOnly)
            job.reply(b"text/html; charset=utf-8", buf)
            return

        theme = self.theme_manager.get_theme(self.config_manager.config.theme)
        wallpaper = self._wallpaper_html()
        if host == "history":
            content = render_history_html(theme, self.storage, wallpaper)
        elif host == "bookmarks":
            content = render_bookmarks_html(theme, self.storage, wallpaper)
        elif host == "about":
            content = render_about_html(theme, self.config_manager, self.blocker, wallpaper)
        else:
            content = render_newtab_html(
                theme,
                self.config_manager,
                self.storage,
                self.blocker,
                is_private=self.is_private,
                wallpaper_html=wallpaper,
            )

        data = content.encode("utf-8")
        buf = QBuffer(job)
        buf.setData(data)
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(b"text/html; charset=utf-8", buf)
