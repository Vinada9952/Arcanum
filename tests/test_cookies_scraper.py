"""Tests unitaires pour le nettoyage sélectif des cookies et le Page Scraper."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from arcanum.core.config import ConfigManager
from arcanum.core.scraper import (
    build_scrape_js,
    format_as_csv,
    format_as_json,
    format_as_markdown,
)
from arcanum.privacy.cookies import domain_matches_keep_list, normalize_site_domain
from arcanum.ui.clear_cookies_dialog import ClearCookiesDialog
from arcanum.ui.page_scraper import PageScraperDialog


def test_cookie_domain_normalization_and_matching() -> None:
    assert normalize_site_domain(".www.YouTube.com") == "youtube.com"
    assert normalize_site_domain("https://github.com/org/repo") == "github.com"

    keep = ["github.com", "youtube.com"]
    assert domain_matches_keep_list(".github.com", keep) is True
    assert domain_matches_keep_list("gist.github.com", keep) is True
    assert domain_matches_keep_list("m.youtube.com", keep) is True
    assert domain_matches_keep_list("doubleclick.net", keep) is False
    assert domain_matches_keep_list("notgithub.com", keep) is False


def test_clear_cookies_dialog_remembers_and_adds_protected_sites(tmp_path: Path) -> None:
    _app = QApplication.instance() or QApplication([])
    cm = ConfigManager(data_dir=tmp_path)
    cm.set("cookie_keep_sites", ["github.com"])

    dlg = ClearCookiesDialog(
        domain_cookie_counts={"github.com": 4, "doubleclick.net": 9, "youtube.com": 7},
        remembered_keep_sites=cm.config.cookie_keep_sites,
        extra_sites=["python.org"],
    )
    assert dlg.selected_keep_sites() == ["github.com"]

    # Ajouter un site manuellement -> automatiquement coché
    dlg.add_site_input.setText("https://www.youtube.com/watch?v=1")
    dlg._add_manual_site()
    assert dlg.selected_keep_sites() == ["github.com", "youtube.com"]

    # Vérifier la persistance dans ConfigManager
    cm.set("cookie_keep_sites", dlg.selected_keep_sites())
    cm_reloaded = ConfigManager(data_dir=tmp_path)
    assert cm_reloaded.config.cookie_keep_sites == ["github.com", "youtube.com"]
    dlg.close()


def test_scraper_formatters_and_dialog() -> None:
    _app = QApplication.instance() or QApplication([])

    js = build_scrape_js(css_selector="h2.title", attribute="textContent")
    assert "h2.title" in js
    assert "document.querySelectorAll" in js

    sample_data = {
        "meta": {
            "title": "Page Exemple",
            "url": "https://example.org",
            "description": "Une page de test",
            "word_count": 440,
            "reading_time_min": 2,
            "opengraph": {},
        },
        "headings": [{"level": "h1", "text": "Bienvenue"}],
        "paragraphs": ["Premier paragraphe."],
        "links": [{"text": "Docs", "href": "https://example.org/docs", "internal": True}],
        "images": [{"src": "https://example.org/logo.png", "alt": "Logo", "width": 120, "height": 40}],
        "tables": [{"headers": ["Nom", "Valeur"], "rows": [["A", "1"], ["B", "2"]]}],
        "html_source": "<!DOCTYPE html>\n<html><head><title>Page Exemple</title></head><body><h1>Bienvenue</h1></body></html>",
        "stylesheets": [{"index": 1, "type": "inline", "length": 20, "content": "body { color: #fff; }"}],
        "scripts": [{"index": 1, "type": "inline", "script_type": "text/javascript", "length": 15, "content": "console.log(1);"}],
        "custom": [{"index": 1, "tag": "h1", "value": "Bienvenue", "text": "Bienvenue"}],
        "selector_error": "",
    }

    assert '"Page Exemple"' in format_as_json(sample_data)
    csv_out = format_as_csv(sample_data["links"])
    assert "text,href,internal" in csv_out
    assert "https://example.org/docs" in csv_out

    md_out = format_as_markdown(sample_data)
    assert "# Page Exemple" in md_out
    assert "[Docs](https://example.org/docs)" in md_out

    dlg = PageScraperDialog(
        run_js=lambda _script, cb: cb(format_as_json(sample_data)),
        page_url="https://example.org",
    )
    _app.processEvents()
    # Le mode par défaut affiche directement le code HTML brut complet
    assert dlg.output_view.toPlainText().startswith("<!DOCTYPE html>")
    assert "<h1>Bienvenue</h1>" in dlg.output_view.toPlainText()

    # Basculer sur chaque mode pour vérifier l'absence d'erreur
    for idx in range(dlg.mode_combo.count()):
        dlg.mode_combo.setCurrentIndex(idx)
        assert dlg.output_view.toPlainText() != ""
    dlg.close()
