"""Qt desktop host for OpenWorld.

The application shell and the native browser use separate WebEngine profiles.
Only the local application shell receives the privileged QWebChannel bridge.
Remote websites never receive access to the Python API.
"""
from __future__ import annotations

import json
import sys
from openworld.daemon_executor import DaemonExecutor
from pathlib import Path

from PySide6.QtCore import Qt, QObject, QTimer, Signal, Slot, QUrl
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QSplitter

from backend import Api
from openworld.config import DATA_DIR
from openworld.native_browser import NativeBrowserWidget
from openworld.tor import load_settings


APP_ROOT = Path(__file__).resolve().parent.parent
SHELL_FILE = APP_ROOT / "app_shell.html"

BRIDGE_API_METHODS = frozenset({
    "submit_job", "job_status", "cancel_job", "requirements", "version",
    "request_update", "wifi", "cases", "new_case", "pin_term", "unpin_term",
    "case", "export", "evidence_detail", "entity_detail",
    "set_entity_verification", "set_relationship_verification", "set_relationship_active",
    "create_manual_relationship", "merge_entities", "undo_entity_merge",
    "background_processes", "interrupted_jobs",
    "resume_background_process", "resume_interrupted_processes",
    "stop_background_process", "open_external_url", "prepare_sqli",
    "submit_sqli",
})


class HostBridge(QObject):
    requestFinished = Signal(str, str)
    openBrowserRequested = Signal(str)
    returnToAppRequested = Signal()

    def __init__(self, api, parent=None):
        super().__init__(parent)
        self.api = api
        self.pool = DaemonExecutor(max_workers=6, thread_name_prefix="ow-ui-bridge")
        self.closed = False

    @Slot(str, str, str)
    def invoke(self, request_id, method, args_json):
        request_id = str(request_id or "")[:80]
        method = str(method or "")
        try:
            args = json.loads(args_json or "[]")
            if not isinstance(args, list):
                raise ValueError("Bridge arguments must be an array.")
            if method == "open_browser_workspace":
                self.openBrowserRequested.emit("")
                self._finish(request_id, {"ok": True, "value": None})
                return
            if method == "open_browser_url":
                if len(args) != 1:
                    raise ValueError("A browser URL is required.")
                self.openBrowserRequested.emit(str(args[0] or ""))
                self._finish(request_id, {"ok": True, "value": None})
                return
            if method == "return_to_app":
                self.returnToAppRequested.emit()
                self._finish(request_id, {"ok": True, "value": None})
                return
            if method not in BRIDGE_API_METHODS:
                raise ValueError("This application action is not available.")
            if self.closed:
                raise RuntimeError("OpenWorld is closing.")
        except Exception as error:
            self._finish(request_id, {"ok": False, "error": str(error)})
            return

        future = self.pool.submit(self._call_api, method, args)
        future.add_done_callback(lambda done: self._complete(request_id, done))

    def _call_api(self, method, args):
        target = getattr(self.api, method, None)
        if not callable(target):
            raise ValueError("The requested application action is unavailable.")
        return target(*args)

    def _complete(self, request_id, future):
        if self.closed:
            return
        try:
            self._finish(request_id, {"ok": True, "value": future.result()})
        except Exception as error:
            self._finish(request_id, {"ok": False, "error": str(error)})

    def _finish(self, request_id, payload):
        try:
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            encoded = json.dumps({"ok": False, "error": "The application returned an unsupported response."})
        self.requestFinished.emit(request_id, encoded)

    def close(self):
        self.closed = True
        self.pool.shutdown(wait=False, cancel_futures=True)


class _CloseNotifier:
    """Adapter used by the existing update flow to close Qt on its own UI thread."""

    def __init__(self, window):
        self.window = window

    def destroy(self):
        self.window.closeRequested.emit()


class MainWindow(QMainWindow):
    closeRequested = Signal()

    def __init__(self, tor_active=False):
        super().__init__()
        self.setWindowTitle("OpenWorld")
        self.resize(1450, 920)
        self.setMinimumSize(1050, 680)
        self.api = Api()
        self.api._window = _CloseNotifier(self)

        # Keep the existing HTML navigation/case panel visible at the left.
        # The native browser occupies the central workspace beside it.
        self.workspace = QSplitter(Qt.Orientation.Horizontal, self)
        self.workspace.setChildrenCollapsible(False)
        self.workspace.setHandleWidth(3)
        self.setCentralWidget(self.workspace)

        self.shell_profile = self._persistent_profile(
            "OpenWorldApplication", DATA_DIR / "application-profile"
        )
        self.shell_view = QWebEngineView(self)
        self.shell_page = QWebEnginePage(self.shell_profile, self.shell_view)
        self.shell_view.setPage(self.shell_page)
        self.shell_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False
        )
        self.shell_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
        )

        self.bridge = HostBridge(self.api, self)
        self.channel = QWebChannel(self.shell_page)
        self.channel.registerObject("openworld", self.bridge)
        self.shell_page.setWebChannel(self.channel)

        tor_settings = load_settings()
        self.browser = NativeBrowserWidget(
            self.api, tor_settings=tor_settings, tor_active=tor_active, parent=self
        )
        self.workspace.addWidget(self.shell_view)
        self.workspace.addWidget(self.browser)
        self.workspace.setStretchFactor(0, 1)
        self.workspace.setStretchFactor(1, 1)
        self.browser.hide()

        self.bridge.openBrowserRequested.connect(self.open_browser)
        self.bridge.returnToAppRequested.connect(self.return_to_app)
        self.browser.sendToLookupRequested.connect(
            lambda url: self.send_browser_url_to_app("lookup", url)
        )
        self.browser.sendToSqliRequested.connect(
            lambda url: self.send_browser_url_to_app("sqli", url)
        )
        self.closeRequested.connect(self.close)

        self.shell_view.load(QUrl.fromLocalFile(str(SHELL_FILE)))

    @staticmethod
    def _persistent_profile(name, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        profile = QWebEngineProfile(name)
        profile.setPersistentStoragePath(str(directory / "storage"))
        profile.setCachePath(str(directory / "cache"))
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        return profile

    def open_browser(self, url=""):
        self.shell_view.setFixedWidth(250)
        self.browser.show()
        self.workspace.setSizes([250, max(500, self.width() - 253)])
        self.setWindowTitle("OpenWorld · Browser")
        self.shell_page.runJavaScript(
            "window.setNativeBrowserMode && window.setNativeBrowserMode(true);"
        )
        self.browser.refresh_case_list()
        if url:
            self.browser.open_url(url)
        else:
            self.browser.focus_address()

    def return_to_app(self):
        self.browser.hide()
        self.shell_view.setMinimumWidth(0)
        self.shell_view.setMaximumWidth(16777215)
        self.workspace.setSizes([self.workspace.width(), 0])
        self.setWindowTitle("OpenWorld")
        QTimer.singleShot(
            0,
            lambda: self.shell_page.runJavaScript(
                "(window.setNativeBrowserMode && window.setNativeBrowserMode(false));"
                "(window.returnFromNativeBrowser && window.returnFromNativeBrowser());"
            ),
        )

    def send_browser_url_to_app(self, destination, url):
        """Return the current Chromium page to a selected OpenWorld module."""
        destination = "sqli" if destination == "sqli" else "lookup"
        handoff = (
            "window.prepareBrowserHandoff("
            + json.dumps(destination) + ","
            + json.dumps(str(url or "")) + ");"
        )
        self.shell_page.runJavaScript(handoff)
        self.return_to_app()

    def closeEvent(self, event):
        self.bridge.close()
        self.browser.shutdown()
        try:
            self.api.shutdown()
        finally:
            super().closeEvent(event)


def run_desktop(tor_active=False):
    if not SHELL_FILE.is_file():
        raise FileNotFoundError(
            "OpenWorld cannot start: app_shell.html must be beside main.py. "
            f"Expected: {SHELL_FILE}"
        )
    app = QApplication(sys.argv)
    app.setApplicationName("OpenWorld")
    app.setOrganizationName("OpenWorld")
    window = MainWindow(tor_active=tor_active)
    window.show()
    return app.exec()
