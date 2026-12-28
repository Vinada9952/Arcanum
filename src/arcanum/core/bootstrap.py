"""Initialisation précoce des variables Qt / Chromium AVANT tout import de PySide6.

Ce module ne doit JAMAIS importer PySide6 : Qt lit ``QSG_RHI_BACKEND``,
``QT_QUICK_BACKEND`` et ``QTWEBENGINE_CHROMIUM_FLAGS`` dès le chargement initial
des bibliothèques natives.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

VALID_RENDERERS = ("auto", "opengl", "d3d11", "software")


def _extract_cli_value(argv: Sequence[str], flag: str) -> str | None:
    args = list(argv)
    prefix = f"{flag}="
    for i, token in enumerate(args):
        if token.startswith(prefix):
            return token.split("=", 1)[1].strip()
        if token == flag and i + 1 < len(args):
            return args[i + 1].strip()
    return None


def default_config_dir(argv: Sequence[str]) -> Path:
    """Résout le dossier de profil Arcanum à partir des arguments CLI ou de l'OS."""
    cli_dir = _extract_cli_value(argv, "--data-dir")
    if cli_dir:
        return Path(cli_dir).expanduser().resolve()
    env_override = os.environ.get("ARCANUM_DATA_DIR")
    if env_override:
        return Path(env_override).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "Arcanum"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Arcanum"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "arcanum"


def _read_configured_renderer(argv: Sequence[str]) -> str:
    """Lit ``render_backend`` depuis ``config.json`` sans dépendre de PySide6."""
    try:
        cfg_path = default_config_dir(argv) / "config.json"
        if not cfg_path.is_file():
            return ""
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get("render_backend") or "").strip().lower()
    except Exception:
        pass
    return ""


def configure_qt_environment(argv: Sequence[str] | None = None) -> str:
    """Configure le backend graphique Qt et les flags Chromium avant tout import PySide6.

    Sous Windows, Chromium utilise toujours ANGLE/OpenGL sans composition GPU pour
    éviter le backend natif instable tout en conservant WebGL.
    ``--safe-gpu`` force ce mode sur les autres plateformes.
    L'utilisateur peut choisir ``--renderer=software`` (mode sans échec CPU) ou
    ``--renderer=d3d11``, ou modifier le réglage dans Préférences → Apparence.
    """
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return "offscreen"

    raw_args = list(sys.argv[1:] if argv is None else argv)
    chosen: str | None = None
    if "--disable-gpu" in raw_args:
        chosen = "software"
    else:
        cli_renderer = _extract_cli_value(raw_args, "--renderer")
        if cli_renderer:
            chosen = cli_renderer.lower()

    if not chosen:
        chosen = os.environ.get("ARCANUM_RENDERER", "").strip().lower()
    if not chosen:
        chosen = _read_configured_renderer(raw_args)

    if chosen not in VALID_RENDERERS or chosen == "auto":
        chosen = "opengl"

    compatibility_gpu = chosen != "software" and (
        "--safe-gpu" in raw_args or sys.platform == "win32"
    )
    if compatibility_gpu:
        chosen = "opengl"

    base_flags = [
        "--enable-smooth-scrolling",
        "--enable-quic",
        "--enable-parallel-downloading",
    ]

    if chosen == "software":
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        os.environ.setdefault("QSG_RHI_BACKEND", "software")
        chromium_flags = [*base_flags, "--disable-gpu", "--disable-gpu-compositing"]
    elif chosen == "opengl":
        os.environ.setdefault("QSG_RHI_BACKEND", "opengl")
        os.environ.setdefault("QT_OPENGL", "desktop")
        if compatibility_gpu:
            chromium_flags = [*base_flags, "--use-angle=gl", "--disable-gpu-compositing"]
        else:
            chromium_flags = base_flags
    else:  # d3d11
        os.environ.setdefault("QSG_RHI_BACKEND", "d3d11")
        chromium_flags = base_flags

    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", " ".join(chromium_flags))
    return chosen
