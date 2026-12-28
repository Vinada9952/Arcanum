"""Résolution fiable des ressources embarquées (source, PyInstaller et Nuitka)."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """Retourne True lorsque l'application tourne depuis un exécutable PyInstaller ou Nuitka."""
    return bool(getattr(sys, "frozen", False) or "__compiled__" in globals())


def package_resource_path(*parts: str) -> Path:
    """Retourne le chemin absolu d'une ressource du paquet ``arcanum``.

    Fonctionne dans tous les modes d'exécution :
    - Développement (``src/arcanum/...``)
    - PyInstaller ``onedir`` / ``onefile`` (``sys._MEIPASS/arcanum/...``)
    - Nuitka ``standalone`` / ``onefile`` (à côté de ``__file__`` ou de ``sys.executable``)
    """
    candidates: list[Path] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass is not None:
        candidates.append(Path(meipass).joinpath("arcanum", *parts))

    # Mode source & Nuitka standalone/onefile (arcanum/core/paths.py -> arcanum/)
    candidates.append(Path(__file__).resolve().parent.parent.joinpath(*parts))

    # Repli près de l'exécutable compilé
    candidates.append(Path(sys.executable).resolve().parent.joinpath("arcanum", *parts))

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]
