"""Compatibility entrypoint for older OpenWorld shortcuts.

The desktop shell is hosted by PySide6/Qt WebEngine, not pywebview.
"""
from main import _TOR_ACTIVE, run_desktop


if __name__ == "__main__":
    raise SystemExit(run_desktop(tor_active=_TOR_ACTIVE))
