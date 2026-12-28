"""Tests unitaires et d'intégration pour le correctif WebGL ANGLE et la récupération anti-crash."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWebEngineCore import QWebEnginePage  # noqa: E402

from arcanum.app import ArcanumApplication  # noqa: E402
from arcanum.core.bootstrap import configure_qt_environment  # noqa: E402
from arcanum.core.crash_guard import (  # noqa: E402
    CrashJournal,
    analyze_crash_and_plan_recovery,
    build_worker_command,
    extract_recoverable_host,
    is_host_webgl_disabled,
    normalize_webgl_host,
    run_supervisor_loop,
    should_supervise_process,
)


def test_nuitka_worker_relaunches_current_executable(tmp_path: Path, monkeypatch) -> None:
    executable = tmp_path / "Arcanum.exe"
    executable.touch()
    monkeypatch.setattr(sys, "executable", str(tmp_path / "missing-python.exe"))
    monkeypatch.setattr(sys, "argv", [str(executable)])

    assert build_worker_command(["--private"]) == [str(executable), "--private"]


def test_bootstrap_windows_opengl_defaults_to_gpu_compatibility(monkeypatch) -> None:
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("QSG_RHI_BACKEND", raising=False)
    monkeypatch.delenv("QT_OPENGL", raising=False)
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    chosen = configure_qt_environment(["--renderer=opengl"])
    assert chosen == "opengl"
    assert os.environ["QSG_RHI_BACKEND"] == "opengl"
    assert os.environ["QT_OPENGL"] == "desktop"
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
    assert "--use-angle=gl" in flags
    assert "--disable-gpu-compositing" in flags
    assert "--disable-webgl" not in flags


def test_bootstrap_safe_gpu_fallback_keeps_webgl_available(monkeypatch) -> None:
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("QSG_RHI_BACKEND", raising=False)
    monkeypatch.delenv("QT_OPENGL", raising=False)
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    chosen = configure_qt_environment(["--renderer=opengl", "--safe-gpu"])

    assert chosen == "opengl"
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
    assert "--use-angle=gl" in flags
    assert "--disable-gpu-compositing" in flags
    assert "--use-angle=vulkan" not in flags
    assert "--disable-webgl" not in flags


def test_host_normalization_and_matching() -> None:
    assert normalize_webgl_host("https://www.GitHub.com/torvalds/linux") == "github.com"
    assert normalize_webgl_host("https://cad.onshape.com/documents") == "cad.onshape.com"
    assert extract_recoverable_host("arcanum://newtab") == ""
    assert extract_recoverable_host("about:blank") == ""

    disabled = ["github.com"]
    assert is_host_webgl_disabled("https://github.com", disabled)
    assert is_host_webgl_disabled("https://gist.github.com/user", disabled)
    assert not is_host_webgl_disabled("https://cad.onshape.com", disabled)


def test_per_site_webgl_policy_switches_dynamically_across_navigations(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path, webgl_enabled=True)
    app.config_manager.set("webgl_disabled_hosts", ["github.com"])
    win = app.create_window(initial_urls=["about:blank"])

    try:
        view = win.current_view()
        assert view is not None

        # Onshape (non bloqué) conserve WebGL activé
        assert view.apply_webgl_policy_for_url("https://cad.onshape.com/documents") is True
        assert view.is_webgl_currently_enabled() is True

        # GitHub (présent dans webgl_disabled_hosts) coupe WebGL uniquement pour ce site
        assert view.apply_webgl_policy_for_url("https://github.com/explore") is False
        assert view.is_webgl_currently_enabled() is False

        # Retour vers un autre site -> WebGL est immédiatement réactivé
        assert view.apply_webgl_policy_for_url("https://threejs.org/examples/") is True
        assert view.is_webgl_currently_enabled() is True

        # Bascule manuelle par site (menu contextuel / Préférences)
        win.toggle_webgl_for_host("github.com")
        assert "github.com" not in app.config_manager.config.webgl_disabled_hosts
        assert view.apply_webgl_policy_for_url("https://github.com/explore") is True
    finally:
        win.close()
        app.media_server.stop()
        app.storage.close()


def test_tier1_renderer_crash_disables_site_webgl_then_prevents_loop(tmp_path: Path) -> None:
    app = ArcanumApplication(data_dir=tmp_path, webgl_enabled=True)
    win = app.create_window(initial_urls=["about:blank"])

    try:
        view = win.current_view()
        assert view is not None

        # Simuler le début d'une navigation vers un site externe avec WebGL actif
        view._prepare_main_frame_navigation(QUrl("https://fragile-webgl.example/scene"))
        assert view.is_webgl_currently_enabled() is True

        # 1er crash renderer -> désactive automatiquement WebGL pour ce domaine
        view.renderer_crashed.emit(
            view,
            QWebEnginePage.RenderProcessTerminationStatus.CrashedTerminationStatus,
            1,
        )
        assert "fragile-webgl.example" in app.config_manager.config.webgl_disabled_hosts
        assert view.is_webgl_currently_enabled() is False

        # 2e crash renderer malgré WebGL désactivé -> coupe la boucle et affiche la page de secours
        view.renderer_crashed.emit(
            view,
            QWebEnginePage.RenderProcessTerminationStatus.CrashedTerminationStatus,
            1,
        )
        assert win._renderer_recovery_attempts["fragile-webgl.example"] >= 2
    finally:
        win.close()
        app.media_server.stop()
        app.storage.close()


def test_tier2_crash_analyzer_uses_safe_gpu_without_disabling_webgl(tmp_path: Path) -> None:
    journal = CrashJournal(tmp_path)
    journal.mark_session_started()
    journal.record_navigation("https://cad.onshape.com/documents")

    d1 = analyze_crash_and_plan_recovery(tmp_path, -1073741819, now=1000.0)
    assert d1.should_restart is True
    assert d1.reason == "safe_gpu_fallback"
    assert d1.force_safe_gpu is True
    assert not (tmp_path / "config.json").exists()

    d2 = analyze_crash_and_plan_recovery(
        tmp_path, -1073741819, now=1005.0, safe_gpu_active=True
    )
    assert d2.should_restart is False
    assert d2.reason == "safe_gpu_crashed"

    d3 = analyze_crash_and_plan_recovery(tmp_path, -1073741819, now=1010.0)
    assert d3.should_restart is False
    assert d3.reason == "crash_loop_detected"


def test_tier2_supervisor_end_to_end_subprocess_recovery(tmp_path: Path, monkeypatch) -> None:
    """Vérifie le repli GPU sans modifier la politique WebGL par site."""
    profile_dir = tmp_path / "profile"
    worker_script = tmp_path / "fake_worker.py"
    runs_log = tmp_path / "runs.jsonl"

    src_dir = Path(__file__).resolve().parent.parent / "src"
    worker_script.write_text(
        f"""from __future__ import annotations
import json, os, sys
from pathlib import Path
sys.path.insert(0, {str(src_dir)!r})
from arcanum.core.crash_guard import CrashJournal

argv = sys.argv[1:]
data_dir = Path({str(profile_dir)!r})
cfg_path = data_dir / "config.json"
disabled = []
if cfg_path.is_file():
    disabled = json.loads(cfg_path.read_text(encoding="utf-8")).get("webgl_disabled_hosts", [])

with Path({str(runs_log)!r}).open("a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"argv": argv, "disabled": disabled, "worker_env": os.environ.get("ARCANUM_SUPERVISED_WORKER")}}) + "\\n")

journal = CrashJournal(data_dir)
journal.mark_session_started()
journal.record_navigation("https://github.com/")

if "--safe-gpu" not in argv:
    # Simuler la terminaison native brutale 0xC0000005 (-1073741819)
    os._exit(-1073741819)

journal.mark_clean_exit()
raise SystemExit(0)
""",
        encoding="utf-8",
    )

    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("ARCANUM_SUPERVISED_WORKER", raising=False)
    assert should_supervise_process(["--data-dir", str(profile_dir)]) is True

    rc = run_supervisor_loop(["--data-dir", str(profile_dir)], entry_script=worker_script)
    assert rc == 0

    records = [
        json.loads(line)
        for line in runs_log.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(records) == 2
    assert records[0]["disabled"] == []
    assert records[1]["disabled"] == []
    assert "--safe-gpu" in records[1]["argv"]
