from pathlib import Path
import os

APP_NAME = "OpenWorld"

def data_dir() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    path = root / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path

DATA_DIR = data_dir()
DATABASE_PATH = DATA_DIR / "openworld.sqlite3"
LOG_PATH = DATA_DIR / "openworld.log"
