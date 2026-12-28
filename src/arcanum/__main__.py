"""Permet de lancer Arcanum via ``python -m arcanum``."""

import sys

from arcanum.core.bootstrap import configure_qt_environment

configure_qt_environment(sys.argv[1:])

from arcanum.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
