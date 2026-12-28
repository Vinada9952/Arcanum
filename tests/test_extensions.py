"""Tests unitaires pour le système d'extensions WebExtensions & Userscripts."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from arcanum.extensions.manager import ExtensionManager, parse_userscript_metadata
from arcanum.extensions.matcher import matches_pattern, url_matches_rules


def test_url_pattern_matcher() -> None:
    assert matches_pattern("<all_urls>", "https://www.youtube.com/watch?v=123") is True
    assert matches_pattern("<all_urls>", "arcanum://newtab") is False
    assert matches_pattern("*://*.youtube.com/*", "https://www.youtube.com/watch?v=abc") is True
    assert matches_pattern("*://*.youtube.com/*", "https://youtube.com/") is True
    assert matches_pattern("*://*.youtube.com/*", "https://example.com/") is False

    assert (
        url_matches_rules(
            "https://github.com/user/repo",
            includes=["https://github.com/*"],
            excludes=["https://github.com/settings/*"],
        )
        is True
    )
    assert (
        url_matches_rules(
            "https://github.com/settings/profile",
            includes=["https://github.com/*"],
            excludes=["https://github.com/settings/*"],
        )
        is False
    )


def test_parse_userscript_metadata() -> None:
    script = """
// ==UserScript==
// @name        Mon Super Script
// @version     2.3.1
// @description Améliore la lecture sur YouTube
// @author      Alice
// @match       *://*.youtube.com/*
// @exclude     *://*.youtube.com/embed/*
// @run-at      document-start
// ==/UserScript==
console.log("ok");
"""
    meta = parse_userscript_metadata(script)
    assert meta["name"] == "Mon Super Script"
    assert meta["version"] == "2.3.1"
    assert meta["author"] == "Alice"
    assert meta["matches"] == ["*://*.youtube.com/*"]
    assert meta["excludes"] == ["*://*.youtube.com/embed/*"]
    assert meta["run_at"] == "document_start"


def test_install_webext_zip_userscript_and_toggle(tmp_path: Path) -> None:
    ext_dir = tmp_path / "extensions"
    manager = ExtensionManager(ext_dir)

    # 1. Créer une archive .zip WebExtension factice
    zip_path = tmp_path / "sample_ext.zip"
    manifest = {
        "manifest_version": 3,
        "name": "Sample Enhancer",
        "version": "1.2.0",
        "description": "Ajoute un style personnalisé.",
        "content_scripts": [
            {
                "matches": ["https://example.com/*"],
                "js": ["content.js"],
                "css": ["style.css"],
                "run_at": "document_end",
            }
        ],
    }
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("content.js", "console.log('sample');")
        zf.writestr("style.css", "body { border-top: 2px solid red; }")

    installed = manager.install_from_zip(zip_path)
    assert installed.kind == "webext"
    assert installed.name == "Sample Enhancer"
    assert installed.enabled is True
    assert len(installed.content_scripts) == 1

    # 2. Créer un Userscript directement via l'API
    us = manager.create_userscript(
        name="YT Custom",
        match_pattern="*://*.youtube.com/*",
        code="console.log('yt');",
        description="Test YT",
    )
    assert us.kind == "userscript"
    assert len(manager.list_extensions()) == 2

    # 3. Compilation en QWebEngineScript + désactivation + désinstallation
    scripts = manager.build_webengine_scripts()
    assert len(scripts) == 2

    manager.set_enabled(installed.id, False)
    assert len(manager.build_webengine_scripts()) == 1

    assert manager.uninstall(us.id) is True
    assert len(manager.list_extensions()) == 1
