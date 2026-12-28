# -*- mode: python ; coding: utf-8 -*-
"""Spécification PyInstaller pour compiler le navigateur Arcanum en exécutable Windows (.exe).

Variables d'environnement optionnelles :
- ARCANUM_ONEFILE=1 : génère un fichier unique Arcanum.exe (démarrage un peu plus lent).
                      Par défaut (0) : dossier portable dist/Arcanum/Arcanum.exe (recommandé pour QtWebEngine).
- ARCANUM_CONSOLE=1 : conserve une console de débogage attachée à l'exécutable.
"""

from __future__ import annotations

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

PROJECT_ROOT = Path(SPECPATH).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
ICON_PATH = PROJECT_ROOT / "assets" / "arcanum.ico"

ONEFILE = os.environ.get("ARCANUM_ONEFILE", "0") == "1"
CONSOLE = os.environ.get("ARCANUM_CONSOLE", "0") == "1"

datas = [
    (
        str(SRC_DIR / "arcanum" / "privacy" / "default_blocklist.txt"),
        "arcanum/privacy",
    ),
    (
        str(SRC_DIR / "arcanum" / "themes" / "presets"),
        "arcanum/themes/presets",
    ),
]
if ICON_PATH.exists():
    datas.append((str(ICON_PATH), "arcanum/assets"))

hiddenimports = [
    "PySide6.QtSvg",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtPrintSupport",
    "yt_dlp",
    *collect_submodules("arcanum.plugins.builtin"),
]

# Exclure les modules lourds inutilisés pour alléger le binaire
excludes = [
    "tkinter",
    "unittest",
    "pytest",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia",
    "PySide6.QtQml",
    "PySide6.QtQuick3D",
    "PySide6.QtSql",
]

a = Analysis(
    [str(PROJECT_ROOT / "run_arcanum.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="Arcanum",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=CONSOLE,
        disable_windowed_traceback=False,
        icon=str(ICON_PATH) if ICON_PATH.exists() else None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="Arcanum",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=CONSOLE,
        disable_windowed_traceback=False,
        icon=str(ICON_PATH) if ICON_PATH.exists() else None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="Arcanum",
    )
