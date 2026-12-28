"""Tests pour les Espaces isolés (cookies séparés), Îlots d'onglets et Téléchargeur Vidéo yt-dlp."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")

from PySide6.QtCore import QEventLoop, QTimer

from arcanum.app import ArcanumApplication
from arcanum.core.scraper import build_scrape_js
from arcanum.core.workspaces import WorkspaceSpec
from arcanum.media.sniffer import detect_media_stream
from arcanum.media.video_downloader import is_yt_dlp_available, select_format_selector
from arcanum.ui.video_downloader_dialog import VideoDownloaderDialog


def test_media_stream_sniffer_and_format_selector() -> None:
    assert detect_media_stream("https://cdn.example.com/live/master.m3u8?token=abc") == (
        True,
        "Flux HLS (.m3u8)",
    )
    assert detect_media_stream("https://cdn.example.com/video/manifest.mpd") == (
        True,
        "Flux DASH (.mpd)",
    )
    assert detect_media_stream("https://cdn.example.com/clip.mp4") == (True, "Vidéo MP4")
    assert detect_media_stream("https://cdn.example.com/segment001.ts")[0] is False
    assert detect_media_stream("https://cdn.example.com/logo.png")[0] is False
    assert is_yt_dlp_available() is True
    assert "bestvideo" in select_format_selector("1080p", ffmpeg_available=True)
    assert "best[height<=1080]" in select_format_selector("1080p", ffmpeg_available=False)


def test_workspaces_isolated_cookie_profiles_tab_islands_and_video_dialog(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    win = app.create_window(is_private=False, initial_urls=["arcanum://newtab"])

    try:
        # 1. Vérifier que deux espaces possèdent deux QWebEngineProfile totalement distincts
        personal_profile = win.profile
        personal_storage = personal_profile.persistentStoragePath()

        win.switch_workspace("work")
        work_profile = win.profile
        work_storage = work_profile.persistentStoragePath()

        assert work_profile is not personal_profile
        assert work_storage != personal_storage
        assert "personal" in personal_storage.lower()
        assert "work" in work_storage.lower()

        # 2. Ajouter un espace personnalisé et vérifier sa persistance
        custom_ws = WorkspaceSpec(id="dev", name="Développement", icon="D", color="#06B6D4")
        win.add_workspace(custom_ws)
        assert win.active_workspace.id == "dev"
        assert "dev" in win.profile.persistentStoragePath().lower()
        assert any(w["id"] == "dev" for w in app.config_manager.config.workspaces)

        # 3. Créer un îlot / groupe d'onglets, y ajouter 2 onglets, réduire et déplier
        win.open_new_tab("arcanum://about")
        assert win.tab_manager.count() == 2
        grp = win.tab_manager.create_group("Docs", "#10B981")
        win.tab_manager.assign_tab_to_group(0, grp.id)
        win.tab_manager.assign_tab_to_group(1, grp.id)
        assert win.tab_manager.islands_bar.isHidden() is False

        # Réduire l'îlot masque les onglets non actifs de cet îlot
        assert win.tab_manager.toggle_group_collapsed(grp.id) is True
        assert win.tab_manager.tab_bar.count() == 1
        assert win.tab_manager.toggle_group_collapsed(grp.id) is False
        assert win.tab_manager.tab_bar.count() == 2

        # 4. Vérifier le Téléchargeur Vidéo yt-dlp avec flux sniffés
        dl_dlg = VideoDownloaderDialog(
            page_url="https://example.org/video-page",
            sniffed_streams=[("https://cdn.example.org/stream.m3u8", "Flux HLS (.m3u8)")],
            default_output_dir=str(tmp_path),
            user_agent=win.profile.httpUserAgent(),
            run_js=lambda _s, cb: cb("[]"),
            export_cookies_netscape=win.cookie_manager.export_netscape_cookies,
            parent=win,
        )
        assert dl_dlg.source_combo.count() == 2
        assert dl_dlg.download_btn.isEnabled() is True
        dl_dlg.close()

        # 5. Vérifier que le Page Scraper extrait vraiment le DOM réel via runJavaScript (JSON string)
        view = win.current_view()
        assert view is not None
        loop = QEventLoop()
        scraped: list[object] = []

        def _on_loaded(_ok: bool) -> None:
            win.run_js_in_current_tab(
                build_scrape_js(css_selector="h1"),
                lambda res: (scraped.append(res), loop.quit()),
            )

        view.loadFinished.connect(_on_loaded)
        view.setHtml(
            "<!DOCTYPE html><html><head><title>Scrape OK</title></head>"
            "<body><h1>Titre Réel</h1><p>Contenu extrait</p></body></html>"
        )
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        assert len(scraped) == 1
        assert isinstance(scraped[0], str)
        parsed = json.loads(scraped[0])
        assert parsed["meta"]["title"] == "Scrape OK"
        assert "<h1>Titre Réel</h1>" in parsed["html_source"]
        assert parsed["custom"][0]["value"] == "Titre Réel"

        # 6. Sauvegarde de session conserve espaces + îlots d'onglets
        win.close()
        saved = app.storage.load_session()
        assert any(t.workspace_id == "dev" and t.group_name == "Docs" for t in saved)
    finally:
        app.storage.close()
