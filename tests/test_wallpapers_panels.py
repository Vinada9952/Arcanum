"""Tests : onglets épinglés compacts, pages rapides coulissantes et fonds d'écran."""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QColor, QImage

from arcanum.app import ArcanumApplication
from arcanum.core.web_panels import PanelSpec, normalize_panel_url
from arcanum.media.local_server import LocalMediaServer
from arcanum.ui.wallpapers import WALLPAPER_MODES, build_wallpaper_html, safe_color


def test_wallpaper_html_modes() -> None:
    assert build_wallpaper_html(mode="none") == ""
    aurora = build_wallpaper_html(mode="aurora")
    assert "arc-cv" in aurora and "bakeProceduralGLSL" in aurora and "AURORA_FRAG" in aurora
    galaxy = build_wallpaper_html(mode="galaxy")
    assert "bakeProceduralGLSL" in galaxy and "evalGalacticDisk" in galaxy and "GALAXY_FRAG" in galaxy
    grad = build_wallpaper_html(mode="gradient", colors=("#112233", "#445566", "#778899"))
    assert "#112233" in grad and "wp-grad" in grad
    assert 'src="http://127.0.0.1:1/x.png"' in build_wallpaper_html(
        mode="image", media_url="http://127.0.0.1:1/x.png"
    )
    video = build_wallpaper_html(mode="video", media_url="http://127.0.0.1:1/x.mp4")
    assert "<video" in video and "loop" in video
    # Sans média, repli sur le dégradé ; couleur invalide -> valeur par défaut
    assert "wp-grad" in build_wallpaper_html(mode="image", media_url="")
    assert safe_color("red;}</style>", "#6366F1") == "#6366F1"
    assert {m for m, _ in WALLPAPER_MODES} >= {"aurora", "galaxy", "gradient", "image", "video"}


def test_panel_spec_normalization() -> None:
    assert normalize_panel_url("exemple.com") == "https://exemple.com"
    assert normalize_panel_url("javascript:alert(1)") == ""
    spec = PanelSpec.from_dict({"name": "Ma Musique", "url": "music.example", "color": "bad"})
    assert spec.id == "ma_musique" and spec.url == "https://music.example"
    assert spec.color == "#6366F1"


def test_local_media_server_supports_ranges(tmp_path: Path) -> None:
    media = tmp_path / "clip.bin"
    media.write_bytes(bytes(range(200)))
    server = LocalMediaServer()
    try:
        url = server.url_for(media)
        with urllib.request.urlopen(url, timeout=5) as resp:
            assert resp.status == 200 and len(resp.read()) == 200
        req = urllib.request.Request(url, headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 206
            assert resp.read() == bytes(range(10, 20))
            assert resp.headers["Content-Range"] == "bytes 10-19/200"
        with pytest.raises(HTTPError) as err:
            urllib.request.urlopen(url.rsplit("/", 1)[0] + "/inconnu.bin", timeout=5)
        assert err.value.code == 404
    finally:
        server.stop()


def test_pinned_tabs_panels_and_image_wallpaper(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    win = app.create_window(is_private=False, initial_urls=["arcanum://newtab"])
    try:
        # 1. Onglet épinglé nettement plus petit qu'un onglet normal
        win.open_new_tab("arcanum://about")
        tm = win.tab_manager
        tm.toggle_pin_tab(1)
        app.qt_app.processEvents()
        assert tm.view_at(0).pinned is True  # regroupés en début de barre
        assert tm.tab_bar.tabRect(0).width() <= 50
        assert tm.tab_bar.tabRect(1).width() >= 100

        # 2. Page rapide : ajout, panneau coulissant, fermeture, persistance
        spec = PanelSpec(id="notes", name="Notes", url="https://example.org", icon="N", color="#10B981")
        win.add_panel(spec)
        assert win.web_panel.is_open() and win.web_panel.current_panel_id() == "notes"

        # Redimensionnement du panneau (poignée de droite) mémorisé dans la configuration
        win.web_panel.resize_to(600, commit=True)
        assert win.web_panel.width() == 600
        assert app.config_manager.config.panel_width == 600
        win.web_panel.resize_to(50)  # borné au minimum
        assert win.web_panel.width() == 320
        win.web_panel.resize_to(600, commit=True)
        assert win.workspace_rail._panel_buttons["notes"].text() == "N"
        assert app.config_manager.config.web_panels[0]["url"] == "https://example.org"
        win.close_web_panel()
        assert win.web_panel.is_open() is False
        win.delete_panel("notes")
        assert app.config_manager.config.web_panels == []

        # 3. Fond d'écran image : chargé pour de vrai via le serveur local (aucun blocage)
        image = tmp_path / "wall.png"
        img = QImage(64, 36, QImage.Format.Format_RGB32)
        img.fill(QColor("#3366CC"))
        assert img.save(str(image))
        app.config_manager.update(wallpaper_mode="image", wallpaper_path=str(image))

        view = win.current_view()
        loop = QEventLoop()
        results: list[object] = []

        def _probe(_ok: bool) -> None:
            def _read() -> None:
                view.page().runJavaScript(
                    "(document.querySelector('.wp-img')||{}).naturalWidth||0",
                    0,
                    lambda value: (results.append(value), loop.quit()),
                )

            QTimer.singleShot(700, _read)

        view.loadFinished.connect(_probe)
        view.load(__import__("PySide6.QtCore", fromlist=["QUrl"]).QUrl("arcanum://newtab"))
        QTimer.singleShot(8000, loop.quit)
        loop.exec()
        assert results and results[0] == 64
    finally:
        win.close()
        app.media_server.stop()
        app.storage.close()
