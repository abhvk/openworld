"""Application paths and runtime configuration."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "OpenWorld"
REPOSITORY = "abhvk/openworld"
APP_ROOT = Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Return a per-user writable data directory, never the source directory."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif os.environ.get("XDG_DATA_HOME"):
        base = Path(os.environ["XDG_DATA_HOME"])
    else:
        base = Path.home() / ".local" / "share"
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


DATA_DIR = get_data_dir()
DATABASE_PATH = DATA_DIR / "openworld.sqlite3"
LOG_PATH = DATA_DIR / "openworld.log"

# Conservative defaults for a laptop. These can be changed in a future Settings UI.
IO_WORKERS = max(2, min(8, (os.cpu_count() or 4)))
BROWSER_WORKERS = 2
CPU_WORKERS = max(1, min(4, (os.cpu_count() or 2) - 1))
MAX_JOB_HISTORY = 250
MAX_PENDING_JOBS = 200
HTTP_TIMEOUT_SECONDS = 20
MAX_HTTP_RESPONSE_BYTES = 8 * 1024 * 1024
USER_AGENT = "OpenWorld-OSINT/0.2 (public-source research; contact: local desktop application)"
