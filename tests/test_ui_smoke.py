"""Tests d'intégration UI headless (QT_QPA_PLATFORM=offscreen) pour Arcanum."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")

from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtWidgets import QMessageBox

from arcanum.app import ArcanumApplication, parse_args
from arcanum.ui.extensions_dialog import ExtensionsDialog
from arcanum.ui.internal_pages import (
    render_about_html,
    render_bookmarks_html,
    render_history_html,
    render_newtab_html,
)
from arcanum.ui.settings_dialog import SettingsDialog
from arcanum.ui.web_view import ArcanumWebView


def test_new_tab_focuses_its_search_input(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    win = app.create_window(initial_urls=["about:blank"])
    view = win.current_view()
    assert view is not None

    loop = QEventLoop()
    focused_element: list[str] = []

    def inspect_focus(ok: bool) -> None:
        if not ok:
            loop.quit()
            return
        QTimer.singleShot(
            50,
            lambda: view.page().runJavaScript(
                "document.activeElement?.name || ''",
                0,
                lambda name: (focused_element.append(name), loop.quit()),
            ),
        )

    view.loadFinished.connect(inspect_focus)
    view.setUrl(QUrl("arcanum://newtab"))
    QTimer.singleShot(5000, loop.quit)
    loop.exec()

    try:
        assert focused_element == ["q"]
    finally:
        win.close()
        app.media_server.stop()
        app.storage.close()


def test_disable_webgl_cli_option_preserves_other_gpu_features(tmp_path: Path) -> None:
    args = parse_args(["--disable-webgl"])
    app = ArcanumApplication(data_dir=tmp_path, webgl_enabled=not args.disable_webgl)
    win = app.create_window(initial_urls=["about:blank"])

    try:
        view = win.current_view()
        assert view is not None
        settings = view.page().settings()
        from PySide6.QtWebEngineCore import QWebEngineSettings

        assert not settings.testAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled)
        assert settings.testAttribute(
            QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled
        )
    finally:
        win.close()
        app.media_server.stop()
        app.storage.close()


def test_password_capture_and_autofill_on_secure_origin(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    view = ArcanumWebView(app.standard_profile, password_manager_enabled=True)
    view.resize(600, 400)
    view.show()
    loop = QEventLoop()
    submitted: list[tuple[str, str, str]] = []
    focused: list[str] = []
    loaded: list[bool] = []
    values: list[str] = []

    def wait_for_signal() -> None:
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(5000)
        loop.exec()
        timer.stop()

    view.loadFinished.connect(lambda ok: (loaded.append(ok), loop.quit()))
    view.credentials_submitted.connect(
        lambda origin, username, password: (
            submitted.append((origin, username, password)),
            loop.quit(),
        )
    )
    view.password_field_focused.connect(lambda origin: (focused.append(origin), loop.quit()))
    view.setHtml(
        """
        <form onsubmit="event.preventDefault()">
          <input type="text" name="username">
          <input type="password" name="password">
          <button type="submit">Sign in</button>
        </form>
        """,
        QUrl("https://example.com/login"),
    )
    wait_for_signal()

    try:
        assert loaded == [True]
        assert view.url().toString().startswith("https://example.com")
        view.page().runJavaScript("document.querySelector('[name=password]').focus()")
        wait_for_signal()
        assert focused == ["https://example.com"]
        view.autofill_credentials("alice", "secret-value")
        view.page().runJavaScript(
            "JSON.stringify([document.querySelector('[name=username]').value, "
            "document.querySelector('[name=password]').value])",
            0,
            lambda value: (values.append(value), loop.quit()),
        )
        wait_for_signal()
        assert values == ['["alice","secret-value"]']

        view.page().runJavaScript("document.querySelector('form').requestSubmit()")
        wait_for_signal()
        assert submitted == [("https://example.com", "alice", "secret-value")]
    finally:
        view.close()
        app.media_server.stop()
        app.storage.close()


def test_saved_credentials_require_selection_and_windows_hello(
    tmp_path: Path,
    monkeypatch,
) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    app.password_vault.create("master-password")
    app.password_vault.save("https://example.com", "alice", "secret-value")
    win = app.create_window(initial_urls=["about:blank"])
    view = win.current_view()
    assert view is not None
    loop = QEventLoop()
    loaded: list[bool] = []
    values: list[str] = []

    def wait_for_signal() -> None:
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(5000)
        loop.exec()
        timer.stop()

    view.loadFinished.connect(lambda ok: (loaded.append(ok), loop.quit()))
    view.setHtml(
        """
        <form>
          <input type="text" name="username">
          <input type="password" name="password">
        </form>
        """,
        QUrl("https://example.com/login"),
    )
    wait_for_signal()

    try:
        assert loaded[-1] is True
        monkeypatch.setattr(
            "arcanum.ui.main_window.QInputDialog.getItem",
            lambda *_args, **_kwargs: ("alice", True),
        )
        prompt_answers = [
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        ]
        prompt_messages: list[str] = []

        def answer_save_prompt(_parent, _title, message, *_args, **_kwargs):
            prompt_messages.append(message)
            return prompt_answers.pop(0)

        monkeypatch.setattr(
            "arcanum.ui.main_window.QMessageBox.question",
            answer_save_prompt,
        )
        win._windows_hello_verifier.request_verification = (
            lambda _hwnd, _message, callback: callback(True, "")
        )
        win._offer_saved_credentials(view, "https://example.com")
        view.page().runJavaScript(
            "JSON.stringify([document.querySelector('[name=username]').value, "
            "document.querySelector('[name=password]').value])",
            0,
            lambda value: (values.append(value), loop.quit()),
        )
        wait_for_signal()
        assert values == ['["alice","secret-value"]']

        win._on_credentials_submitted(
            view, "https://example.com", "alice", "secret-value"
        )
        assert prompt_messages == []
        win._on_credentials_submitted(
            view, "https://example.com", "alice", "changed-secret"
        )
        assert len(prompt_messages) == 1
        assert app.password_vault.entries_for_origin("https://example.com")[0].password == (
            "secret-value"
        )
        win._on_credentials_submitted(
            view, "https://example.com", "alice", "changed-secret"
        )
        assert len(prompt_messages) == 2
        assert app.password_vault.entries_for_origin("https://example.com")[0].password == (
            "changed-secret"
        )
    finally:
        win.close()
        app.media_server.stop()
        app.storage.close()


def test_internal_pages_render_valid_html(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    theme = app.theme_manager.get_theme("midnight")

    app.storage.add_history("https://example.org", "Example")
    app.storage.add_bookmark("https://python.org", "Python")

    newtab_html = render_newtab_html(theme, app.config_manager, app.storage, app.blocker)
    history_html = render_history_html(theme, app.storage)
    bookmarks_html = render_bookmarks_html(theme, app.storage)
    about_html = render_about_html(theme, app.config_manager, app.blocker)

    assert "Arcanum" in newtab_html
    assert "DuckDuckGo" in newtab_html
    assert "https://example.org" in history_html
    assert "https://python.org" in bookmarks_html
    assert "Qt 6 WebEngine" in about_html

    app.storage.close()


def test_main_window_tabs_shield_and_settings_smoke(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path)
    win = app.create_window(is_private=False, initial_urls=["arcanum://newtab"])

    try:
        assert win.current_view().password_manager_enabled is True
        assert win.tab_manager.count() == 1
        assert win.tab_manager.tab_position == "top"

        # Ajout, bascule, épinglage, mute, duplication
        win.open_new_tab("arcanum://about")
        assert win.tab_manager.count() == 2

        win.tab_manager.toggle_pin_tab(0)
        assert win.tab_manager.view_at(0).pinned is True

        win.tab_manager.toggle_mute_tab(1)
        assert win.tab_manager.view_at(1).is_muted() is True

        # Bascule onglets verticaux <-> horizontaux
        win.toggle_tab_layout()
        assert win.tab_manager.tab_position == "left"
        assert app.config_manager.config.tab_position == "left"

        # Panneau latéral & barre de recherche
        win.toggle_sidebar()
        assert win.sidebar.isVisible() is True
        win.find_bar.open_bar()
        assert win.find_bar.isVisible() is True
        win.find_bar.close_bar()
        assert win.find_bar.isVisible() is False

        # Arcanum Shield global & liste blanche
        win.toggle_shield_global()
        assert app.blocker.enabled is False
        win.toggle_shield_global()
        assert app.blocker.enabled is True
        win.toggle_shield_for_site("example.com")
        assert app.blocker.is_site_allowed("example.com") is True

        # Fenêtre de préférences instanciable proprement
        dlg = SettingsDialog(
            app.config_manager,
            app.theme_manager,
            app.storage,
            app.blocker,
            win.plugin_manager,
            parent=win,
        )
        assert dlg.tabs.count() == 6
        dlg.close()

        # Gestionnaire d'extensions + injection scripts YouTube Shield
        ext_dlg = ExtensionsDialog(
            app.extension_manager,
            win.plugin_manager,
            app.config_manager,
            parent=win,
        )
        ext_dlg.close()
        script_names = {s.name() for s in win.profile.scripts().toList()}
        assert "arcanum_shield_youtube" in script_names
        assert "arcanum_shield_cosmetic" in script_names
        assert "arcanum_smooth_scroll" in script_names
        assert win.nav_bar.reset_cookies_btn is not None
        assert win.nav_bar.scraper_btn is not None
        removed, kept = win.cookie_manager.clear_except(["github.com"])
        assert removed >= 0 and kept >= 0

        # Vérifier l'interception directe de arcanum://search sans redirection cross-scheme
        from PySide6.QtCore import QUrl
        from PySide6.QtWebEngineCore import QWebEnginePage

        view = win.current_view()
        assert view is not None
        accepted = view.page().acceptNavigationRequest(
            QUrl("arcanum://search?q=arcanum+browser"),
            QWebEnginePage.NavigationType.NavigationTypeFormSubmitted,
            True,
        )
        assert accepted is False
        app.qt_app.processEvents()
        assert view.page().requestedUrl().toString() == "https://duckduckgo.com/?q=arcanum+browser"

        # Vérifier qu'un clic depuis arcanum://newtab vers https://github.com passe par view.load()
        win.tab_manager.set_current_index(0)
        newtab_view = win.current_view()
        assert newtab_view is not None
        newtab_view.setUrl(QUrl("arcanum://newtab"))
        app.qt_app.processEvents()
        if newtab_view.url().scheme() == "arcanum":
            link_accepted = newtab_view.page().acceptNavigationRequest(
                QUrl("https://github.com"),
                QWebEnginePage.NavigationType.NavigationTypeLinkClicked,
                True,
            )
            assert link_accepted is False
            app.qt_app.processEvents()
            assert newtab_view.page().requestedUrl().toString().rstrip("/") == "https://github.com"

        # Vérifier le chargement différé (lazy tab) et le User-Agent nettoyé
        assert "QtWebEngine/" not in win.profile.httpUserAgent()
        lazy_view = win.tab_manager.add_tab(
            "https://example.org/deferred",
            switch=False,
            lazy=True,
            initial_title="Onglet différé",
        )
        assert lazy_view.pending_url == "https://example.org/deferred"
        assert lazy_view.url().toString() == ""
        win.tab_manager.set_current_index(win.tab_manager.count() - 1)
        assert lazy_view.pending_url == ""
        assert lazy_view.page().requestedUrl().toString() == "https://example.org/deferred"
        win.tab_manager.close_tab(win.tab_manager.count() - 1)

        # Fenêtre privée isolée
        private_win = app.create_window(is_private=True, initial_urls=["arcanum://newtab"])
        assert private_win.is_private is True
        assert private_win.profile.isOffTheRecord() is True
        assert private_win.current_view().password_manager_enabled is False
        private_win.close()

        # Fermeture sauvegarde la session
        win.close()
        saved_session = app.storage.load_session()
        assert len(saved_session) == 2
        assert saved_session[0].pinned is True
    finally:
        app.storage.close()
