"""OpenWorld desktop entry point."""
from pathlib import Path
import multiprocessing

import webview

from backend import Api


def main() -> None:
    root = Path(__file__).resolve().parent
    api = Api()
    webview.create_window(
        "OpenWorld",
        str(root / "index.html"),
        js_api=api,
        width=1440,
        height=920,
        min_size=(1120, 720),
        background_color="#0b1017",
    )
    try:
        webview.start(private_mode=False, http_server=True, http_port=23948)
    finally:
        api.shutdown()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
