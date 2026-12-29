from pathlib import Path
import os

import webview

from backend import Api

APP_ROOT = Path(__file__).resolve().parent
INDEX_FILE = APP_ROOT / "index.html"

if not INDEX_FILE.is_file():
    raise FileNotFoundError(
        "OpenWorld cannot start: index.html must be beside main.py. "
        f"Expected: {INDEX_FILE}"
    )

# pywebview serves relative paths from the current directory.
# Anchor it to this script so shortcuts and external launchers work.
os.chdir(APP_ROOT)

api = Api()
window = webview.create_window("OpenWorld", "index.html", js_api=api, width=1200, height=800)
api._window = window
window.events.closed += api.shutdown
webview.start(private_mode=False, http_server=True, http_port=23948)
