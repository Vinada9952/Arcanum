"""Lanceur direct pour exécuter Arcanum sans installation préalable du paquet."""

from __future__ import annotations

import sys
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parent
_SRC_DIR = _APP_ROOT / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

# En mode compilé (Nuitka standalone/onefile), rendre importables les paquets embarqués (ex: yt_dlp)
for _candidate in (_APP_ROOT, Path(sys.executable).resolve().parent):
    _cand_str = str(_candidate)
    if _cand_str not in sys.path:
        sys.path.append(_cand_str)

# Configurer le backend graphique Qt/Chromium AVANT tout import PySide6
from arcanum.core.bootstrap import configure_qt_environment  # noqa: E402

configure_qt_environment(sys.argv[1:])

from arcanum.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
