"""Native tabbed Chromium browser workspace for OpenWorld."""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from PySide6.QtCore import Qt, QUrl, Signal, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWebEngineCore import (
    QWebEngineNewWindowRequest,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QPushButton, QProgressBar, QSpinBox, QSplitter, QTabWidget,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from openworld.config import DATA_DIR
from openworld.daemon_executor import DaemonExecutor
from openworld.tor import is_onion_host, proxy_listener_available, save_settings




SEARCH_ENGINES = {
    "DuckDuckGo": "https://duckduckgo.com/?q={query}",
    "Google": "https://www.google.com/search?q={query}",
    "Bing": "https://www.bing.com/search?q={query}",
    "Brave": "https://search.brave.com/search?q={query}",
    "Startpage": "https://www.startpage.com/sp/search?query={query}",
}
BROWSER_SETTINGS_DEFAULTS = {
    "search_engine": "DuckDuckGo",
    "same_host_only": True,
    "parallel_link_search": False,
    "max_link_pages": 100,
    "link_concurrency": 4,
    "link_sort": "Page order",
}




def filter_sort_browser_links(links, source_url, settings):
    """Deduplicate and apply the user's current host filter and URL sort mode."""
    try:
        source_host = (urlsplit(str(source_url or "")).hostname or "").lower()
    except ValueError:
        source_host = ""
    candidates = []
    seen = set()
    for item in links or []:
        raw = str(item.get("url") if isinstance(item, dict) else item or "").strip()
        if not raw or raw in seen:
            continue
        try:
            parts = urlsplit(raw)
        except ValueError:
            continue
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            continue
        if parts.username or parts.password:
            continue
        if settings.get("same_host_only", True) and (parts.hostname or "").lower() != source_host:
            continue
        seen.add(raw)
        candidates.append(item if isinstance(item, dict) else {"url": raw, "display": raw})

    sort_mode = settings.get("link_sort", "Page order")
    if sort_mode == "URL A–Z":
        candidates.sort(key=lambda item: str(item.get("url") or "").casefold())
    elif sort_mode == "Host A–Z":
        candidates.sort(key=lambda item: (
            (urlsplit(str(item.get("url") or "")).hostname or "").casefold(),
            str(item.get("url") or "").casefold(),
        ))
    elif sort_mode == "Shortest URL":
        candidates.sort(key=lambda item: (
            len(str(item.get("url") or "")),
            str(item.get("url") or "").casefold(),
        ))
    return candidates

def resolve_browser_input(raw, search_engine="DuckDuckGo"):
    """Resolve an address-bar value to a web URL or selected search-engine URL."""
    value = str(raw or "").strip()
    if not value:
        return ""
    if re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
        return value
    if value.startswith("//"):
        return "https:" + value
    host_candidate = value.split("/", 1)[0].split(":", 1)[0].lower()
    if host_candidate.endswith(".onion"):
        return "http://" + value
    looks_like_host = (
        "." in host_candidate
        or host_candidate == "localhost"
        or bool(re.fullmatch(r"[0-9.]+", host_candidate))
    )
    if any(character.isspace() for character in value) or not looks_like_host:
        engine = search_engine if search_engine in SEARCH_ENGINES else "DuckDuckGo"
        return SEARCH_ENGINES[engine].format(query=quote(value, safe=""))
    return "https://" + value


class BrowserSettingsDialog(QDialog):
    """Settings for address-bar search and current-page link discovery."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Browser search and link settings")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.same_host = QCheckBox("Only search links on the current host")
        self.same_host.setChecked(bool(settings.get("same_host_only", True)))
        form.addRow(self.same_host)

        self.parallel = QCheckBox("Search selected linked pages concurrently")
        self.parallel.setChecked(bool(settings.get("parallel_link_search", False)))
        form.addRow(self.parallel)

        self.max_pages = QComboBox()
        for value in (50, 100, 250, 500):
            self.max_pages.addItem(str(value), value)
        index = self.max_pages.findData(int(settings.get("max_link_pages", 100)))
        self.max_pages.setCurrentIndex(index if index >= 0 else 1)
        form.addRow("Maximum linked pages per search", self.max_pages)

        self.concurrency = QComboBox()
        for value in (2, 3, 4, 6, 8):
            self.concurrency.addItem(str(value), value)
        index = self.concurrency.findData(int(settings.get("link_concurrency", 4)))
        self.concurrency.setCurrentIndex(index if index >= 0 else 2)
        form.addRow("Parallel page limit", self.concurrency)

        self.sort = QComboBox()
        for value in ("Page order", "URL A–Z", "Host A–Z", "Shortest URL"):
            self.sort.addItem(value, value)
        index = self.sort.findData(settings.get("link_sort", "Page order"))
        self.sort.setCurrentIndex(index if index >= 0 else 0)
        form.addRow("Link sorting", self.sort)
        layout.addLayout(form)

        note = QLabel(
            "Link search uses the current browser profile and page session. "
            "It starts only when you press Search linked pages. Parallel mode "
            "uses a bounded number of concurrent page loads."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {
            "same_host_only": self.same_host.isChecked(),
            "parallel_link_search": self.parallel.isChecked(),
            "max_link_pages": int(self.max_pages.currentData()),
            "link_concurrency": int(self.concurrency.currentData()),
            "link_sort": str(self.sort.currentData()),
        }


LINK_SEARCH_SCRIPT = r"""
(() => ({
  title: (document.title || '').slice(0, 240),
  text: (document.body && document.body.innerText || '').slice(0, 120000)
}))()
"""

INSPECT_SCRIPT = r"""
(() => {
  const visible = el => {
    const style = getComputedStyle(el), rect = el.getBoundingClientRect();
    return !el.hidden && style.display !== 'none' && style.visibility !== 'hidden' &&
      rect.width > 0 && rect.height > 0;
  };
  const safeUrl = raw => {
    try {
      const url = new URL(raw, location.href);
      for (const key of [...url.searchParams.keys()]) url.searchParams.set(key, '[redacted]');
      url.hash = '';
      return url.href;
    } catch { return ''; }
  };
  const labelOf = el => {
    const labels = el.labels ? [...el.labels].map(item => item.innerText || item.textContent || '') : [];
    return (labels.join(' ') || el.getAttribute('aria-label') || '').trim().slice(0, 140);
  };
  const forms = [...document.forms].slice(0, 60).map((form, index) => ({
    index: index + 1,
    method: (form.getAttribute('method') || 'GET').toUpperCase(),
    action: safeUrl(form.action || location.href),
    count: form.querySelectorAll('input,textarea,select,button').length,
    visible: visible(form)
  }));
  const controls = [...document.querySelectorAll('input,textarea,select,button')].slice(0, 250);
  const fields = controls.map(el => ({
    form: el.form ? [...document.forms].indexOf(el.form) + 1 : 0,
    name: (el.getAttribute('name') || '').slice(0, 90),
    id: (el.id || '').slice(0, 90),
    label: labelOf(el),
    placeholder: (el.getAttribute('placeholder') || '').slice(0, 90),
    type: el.tagName.toLowerCase() === 'input'
      ? (el.getAttribute('type') || 'text').toLowerCase()
      : el.tagName.toLowerCase(),
    visible: visible(el),
    required: Boolean(el.required),
    disabled: Boolean(el.disabled),
    readonly: Boolean(el.readOnly)
  }));
  const links = [...new Set([...document.querySelectorAll('a[href]')]
    .map(anchor => anchor.href).filter(url => /^https?:/i.test(url)))]
    .slice(0, 500).map(url => ({url, display: safeUrl(url)}));
  const inputs = controls.filter(el => el.tagName.toLowerCase() === 'input');
  return {
    url: location.href,
    title: (document.title || '').slice(0, 240),
    counts: {
      forms: document.forms.length,
      inputs: inputs.length,
      visible_inputs: inputs.filter(visible).length,
      hidden_inputs: inputs.filter(el => !visible(el)).length,
      visible_controls: controls.filter(visible).length,
      hidden_controls: controls.filter(el => !visible(el)).length,
      links: links.length,
      links_truncated: document.querySelectorAll('a[href]').length > links.length
    },
    forms_detail: forms,
    fields,
    links
  };
})()
"""

HIGHLIGHT_SCRIPT = r"""
(terms) => {
  document.querySelectorAll('mark[data-openworld-pin]').forEach(mark => {
    mark.replaceWith(document.createTextNode(mark.textContent || ''));
  });
  if (document.body) document.body.normalize();
  const values = (Array.isArray(terms) ? terms : [])
    .map(value => String(value || '').trim())
    .filter(Boolean).sort((a, b) => b.length - a.length).slice(0, 30);
  if (!values.length || !document.body) return 0;
  const escapeRegExp = value => value.replace(/[.*+?^$()|[\]\\]/g, '\\$&');
  const pattern = new RegExp(values.map(escapeRegExp).join('|'), 'gi');
  const skip = new Set(['SCRIPT','STYLE','NOSCRIPT','TEXTAREA','INPUT','SELECT','OPTION','CODE','PRE']);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent || skip.has(parent.tagName) || parent.closest('[contenteditable="true"]') ||
          parent.closest('mark[data-openworld-pin]')) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }
  });
  const nodes = [];
  while (walker.nextNode() && nodes.length < 3000) nodes.push(walker.currentNode);
  let count = 0;
  for (const node of nodes) {
    const text = node.nodeValue || '';
    pattern.lastIndex = 0;
    let match, cursor = 0, changed = false;
    const fragment = document.createDocumentFragment();
    while ((match = pattern.exec(text))) {
      if (match.index > cursor) fragment.append(document.createTextNode(text.slice(cursor, match.index)));
      const mark = document.createElement('mark');
      mark.dataset.openworldPin = '1';
      mark.textContent = match[0];
      fragment.append(mark);
      cursor = match.index + match[0].length;
      count++;
      changed = true;
    }
    if (changed) {
      if (cursor < text.length) fragment.append(document.createTextNode(text.slice(cursor)));
      node.replaceWith(fragment);
    }
  }
  return count;
}
"""


class TorSettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tor SOCKS connection")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox("Route native browser traffic through a local Tor SOCKS proxy")
        self.enabled.setChecked(bool(settings.get("enabled")))
        self.host = QLineEdit(str(settings.get("host", "127.0.0.1")))
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(int(settings.get("port", 9050)))
        form = QFormLayout()
        form.addRow(self.enabled)
        form.addRow("Local SOCKS host", self.host)
        form.addRow("SOCKS port (Tor service: usually 9050; Tor Browser: usually 9150)", self.port)
        layout.addLayout(form)
        note = QLabel(
            "OpenWorld does not install or start Tor. Start your local Tor client first. "
            "The setting takes effect after restarting OpenWorld. Only the native browser uses "
            "this proxy; Lookup, SQLi automation and Python background requests are not routed through Tor."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {"enabled": self.enabled.isChecked(), "host": self.host.text().strip(), "port": self.port.value()}




class OpenWorldBrowserPage(QWebEnginePage):
    """Restrict browser navigations and guard onion routes before network access."""

    def __init__(self, profile, parent, browser):
        super().__init__(profile, parent)
        self.browser = browser

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        scheme = url.scheme().lower()
        if scheme not in {"http", "https", "about", "blob", "data"}:
            self.browser.status.setText("Blocked an unsupported browser URL scheme.")
            return False
        if scheme == "about" and url.toString().lower() not in {"about:blank", "about:srcdoc"}:
            return False
        if is_onion_host(url.host()) and not self.browser._tor_proxy_ready():
            self.browser.status.setText(
                "Blocked .onion navigation: an active local SOCKS5 proxy is required."
            )
            return False
        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)


class NativeBrowserWidget(QWidget):
    caseDataReady = Signal(int, int, object, str)
    sendToLookupRequested = Signal(str)
    sendToSqliRequested = Signal(str)

    def __init__(self, api, tor_settings=None, tor_active=False, parent=None):
        super().__init__(parent)
        self.api = api
        self.tor_settings = dict(tor_settings or {"enabled": False, "host": "127.0.0.1", "port": 9050})
        self.tor_active = bool(tor_active and self.tor_settings.get("enabled"))
        self.state_path = DATA_DIR / "browser-state.json"
        self.state = self._load_state()
        self.settings = dict(BROWSER_SETTINGS_DEFAULTS)
        saved_settings = self.state.get("settings")
        if isinstance(saved_settings, dict):
            self.settings.update(saved_settings)
        if self.settings.get("search_engine") not in SEARCH_ENGINES:
            self.settings["search_engine"] = "DuckDuckGo"
        self.settings["same_host_only"] = bool(self.settings.get("same_host_only", True))
        self.settings["parallel_link_search"] = bool(self.settings.get("parallel_link_search", False))
        try:
            max_pages = int(self.settings.get("max_link_pages", 100))
        except (TypeError, ValueError):
            max_pages = 100
        self.settings["max_link_pages"] = max_pages if max_pages in {50, 100, 250, 500} else 100
        try:
            concurrency = int(self.settings.get("link_concurrency", 4))
        except (TypeError, ValueError):
            concurrency = 4
        self.settings["link_concurrency"] = concurrency if concurrency in {2, 3, 4, 6, 8} else 4
        if self.settings.get("link_sort") not in {"Page order", "URL A–Z", "Host A–Z", "Shortest URL"}:
            self.settings["link_sort"] = "Page order"
        self.bookmarks = self.state.get("bookmarks", [])
        self.history = self.state.get("history", [])
        self.pinned_terms = []
        self.case_data = {}
        self._building_case_list = False
        self._case_request_id = 0
        self._case_executor = DaemonExecutor(max_workers=1, thread_name_prefix="ow-browser-case")
        self.caseDataReady.connect(self._apply_case_data)
        self.download_records = []
        self.current_page_links = []
        self._link_search_token = 0
        self._link_search_queue = []
        self._link_search_active = {}
        self._link_search_total = 0
        self._link_search_done = 0
        self._link_search_results = []
        self._link_search_errors = 0
        self._link_search_query = ""
        self._closing = False

        self.profile = QWebEngineProfile("OpenWorldBrowser", self)
        profile_dir = DATA_DIR / "browser-profile"
        (profile_dir / "storage").mkdir(parents=True, exist_ok=True)
        (profile_dir / "cache").mkdir(parents=True, exist_ok=True)
        self.profile.setPersistentStoragePath(str(profile_dir / "storage"))
        self.profile.setCachePath(str(profile_dir / "cache"))
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        settings = self.profile.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.PluginsEnabled, False)
        self.profile.downloadRequested.connect(self._download_requested)

        self._build_ui()
        self.refresh_case_list()
        restored = [item for item in self.state.get("tabs", []) if self._valid_http_url(item)]
        if restored:
            for url in restored[:8]:
                self.add_tab(url, switch=False)
            self.tabs.setCurrentIndex(0)
        else:
            self.add_tab("https://duckduckgo.com", switch=True)
        self._update_tor_status()

    def _load_state(self):
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    @staticmethod
    def _valid_http_url(value):
        try:
            parts = urlsplit(str(value or ""))
            return parts.scheme.lower() in {"http", "https"} and bool(parts.hostname)
        except ValueError:
            return False

    def _save_state(self):
        tabs = []
        for index in range(self.tabs.count()):
            view = self.tabs.widget(index)
            if view and self._valid_http_url(view.url().toString()):
                tabs.append(view.url().toString())
        payload = {
            "bookmarks": self.bookmarks[:300],
            "history": self.history[:300],
            "tabs": tabs[:8],
            "settings": self.settings,
        }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.state_path)

    def _build_ui(self):
        self.setObjectName("nativeBrowser")
        self.setStyleSheet("""
            QWidget#nativeBrowser { background:#0b0f14; color:#e8edf2; font:13px "Segoe UI"; }
            QToolButton,QPushButton { background:#1a222c; border:1px solid #2d3846; padding:7px 10px; color:#e8edf2; }
            QToolButton:hover,QPushButton:hover { border-color:#35d0ba; }
            QLineEdit,QComboBox,QSpinBox { background:#111820; border:1px solid #2d3846; padding:7px; color:#e8edf2; }
            QTabWidget::pane { border:1px solid #26303b; background:#080d12; }
            QTabBar::tab { background:#121820; color:#aeb8c3; border:1px solid #26303b; padding:8px 12px; min-width:90px; }
            QTabBar::tab:selected { color:#35d0ba; border-top:2px solid #35d0ba; background:#1a222c; }
            QListWidget,QTableWidget { background:#0c1218; border:1px solid #26303b; alternate-background-color:#111820; gridline-color:#26303b; }
            QHeaderView::section { background:#1a222c; color:#aeb8c3; border:1px solid #26303b; padding:5px; }
            QLabel#muted { color:#91a0ad; }
            QProgressBar { border:0; background:#202b36; height:3px; }
            QProgressBar::chunk { background:#35d0ba; }
            QSplitter::handle { background:#26303b; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(7)

        header = QHBoxLayout()
        self.return_button = QPushButton("←  OpenWorld")
        self.return_button.clicked.connect(self._return_to_app)
        header.addWidget(self.return_button)
        title = QLabel("OpenWorld Browser")
        title.setStyleSheet("color:#35d0ba;font-size:16px;font-weight:600;padding-left:8px;")
        header.addWidget(title)
        header.addStretch(1)
        self.tor_button = QPushButton("Tor settings")
        self.tor_button.clicked.connect(self._open_tor_settings)
        header.addWidget(self.tor_button)
        self.tor_status = QLabel()
        self.tor_status.setObjectName("muted")
        header.addWidget(self.tor_status)
        root.addLayout(header)

        toolbar = QHBoxLayout()
        self.back_button = QToolButton(); self.back_button.setText("←"); self.back_button.setToolTip("Back")
        self.forward_button = QToolButton(); self.forward_button.setText("→"); self.forward_button.setToolTip("Forward")
        self.reload_button = QToolButton(); self.reload_button.setText("↻"); self.reload_button.setToolTip("Reload")
        self.home_button = QToolButton(); self.home_button.setText("⌂"); self.home_button.setToolTip("Home")
        self.zoom_out_button = QToolButton(); self.zoom_out_button.setText("−"); self.zoom_out_button.setToolTip("Zoom out")
        self.zoom_reset_button = QToolButton(); self.zoom_reset_button.setText("100%"); self.zoom_reset_button.setToolTip("Reset zoom")
        self.zoom_in_button = QToolButton(); self.zoom_in_button.setText("+"); self.zoom_in_button.setToolTip("Zoom in")
        for widget in (self.back_button, self.forward_button, self.reload_button, self.home_button):
            toolbar.addWidget(widget)

        self.search_engine = QComboBox()
        self.search_engine.setToolTip("Address-bar search engine")
        self.search_engine.setMinimumWidth(112)
        self.search_engine.addItems(list(SEARCH_ENGINES))
        self.search_engine.setCurrentText(self.settings["search_engine"])
        toolbar.addWidget(self.search_engine)

        self.address = QLineEdit()
        self.address.setPlaceholderText("Website address or search query")
        self.address.setClearButtonEnabled(True)
        toolbar.addWidget(self.address, 1)

        self.settings_button = QToolButton()
        self.settings_button.setText("⚙")
        self.settings_button.setToolTip("Filters, sorting and linked-page search settings")
        toolbar.addWidget(self.settings_button)
        self.go_button = QPushButton("Go")
        toolbar.addWidget(self.go_button)
        self.send_lookup_button = QToolButton()
        self.send_lookup_button.setText("Lookup")
        self.send_lookup_button.setToolTip("Send the current page URL to Lookup")
        toolbar.addWidget(self.send_lookup_button)
        self.send_sqli_button = QToolButton()
        self.send_sqli_button.setText("SQLi")
        self.send_sqli_button.setToolTip("Send the current page URL to the authorized SQLi inspector")
        toolbar.addWidget(self.send_sqli_button)

        for widget in (self.zoom_out_button, self.zoom_reset_button, self.zoom_in_button):
            toolbar.addWidget(widget)
        self.bookmark_button = QToolButton(); self.bookmark_button.setText("☆"); self.bookmark_button.setToolTip("Bookmark this page")
        self.bookmarks_button = QToolButton(); self.bookmarks_button.setText("Bookmarks")
        self.history_button = QToolButton(); self.history_button.setText("History")
        self.downloads_button = QToolButton(); self.downloads_button.setText("Downloads")
        for widget in (self.bookmark_button, self.bookmarks_button,
                       self.history_button, self.downloads_button):
            toolbar.addWidget(widget)
        root.addLayout(toolbar)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(3)
        self.progress.hide()
        root.addWidget(self.progress)

        self.find_row = QWidget()
        find_layout = QHBoxLayout(self.find_row)
        find_layout.setContentsMargins(0, 0, 0, 0)
        self.find_input = QLineEdit(); self.find_input.setPlaceholderText("Find on this page")
        self.find_next = QPushButton("Find next")
        self.find_close = QToolButton(); self.find_close.setText("×")
        find_layout.addWidget(self.find_input, 1)
        find_layout.addWidget(self.find_next)
        find_layout.addWidget(self.find_close)
        self.find_row.hide()
        root.addWidget(self.find_row)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        plus = QToolButton(); plus.setText("+"); plus.setToolTip("New tab")
        plus.clicked.connect(lambda: self.add_tab("https://duckduckgo.com", True))
        self.tabs.setCornerWidget(plus, Qt.Corner.TopRightCorner)

        self.inspector = self._build_inspector()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.tabs)
        splitter.addWidget(self.inspector)
        splitter.setStretchFactor(0, 5); splitter.setStretchFactor(1, 2)
        splitter.setSizes([1050, 360])
        root.addWidget(splitter, 1)

        self.status = QLabel("Ready")
        self.status.setObjectName("muted")
        root.addWidget(self.status)

        self.back_button.clicked.connect(lambda: self._current_view() and self._current_view().back())
        self.forward_button.clicked.connect(lambda: self._current_view() and self._current_view().forward())
        self.reload_button.clicked.connect(lambda: self._current_view() and self._current_view().reload())
        self.home_button.clicked.connect(lambda: self.open_url("https://duckduckgo.com"))
        self.zoom_out_button.clicked.connect(lambda: self._change_zoom(-0.1))
        self.zoom_in_button.clicked.connect(lambda: self._change_zoom(0.1))
        self.zoom_reset_button.clicked.connect(self._reset_zoom)
        self.go_button.clicked.connect(self.navigate_address)
        self.send_lookup_button.clicked.connect(lambda: self._send_current_url("lookup"))
        self.send_sqli_button.clicked.connect(lambda: self._send_current_url("sqli"))
        self.address.returnPressed.connect(self.navigate_address)
        self.search_engine.currentTextChanged.connect(self._search_engine_changed)
        self.settings_button.clicked.connect(self._open_browser_settings)
        self.link_search_button.clicked.connect(self.start_link_search)
        self.link_search_input.returnPressed.connect(self.start_link_search)
        self.link_search_stop.clicked.connect(self.stop_link_search)
        self.bookmark_button.clicked.connect(self.add_bookmark)
        self.bookmarks_button.clicked.connect(self.show_bookmarks)
        self.history_button.clicked.connect(self.show_history)
        self.downloads_button.clicked.connect(self.show_downloads)
        self.find_next.clicked.connect(self.find_text)
        self.find_input.returnPressed.connect(self.find_text)
        self.find_close.clicked.connect(lambda: self.find_row.hide())
        self.tabs.currentChanged.connect(self._current_tab_changed)

        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.focus_address)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=lambda: self.add_tab("https://duckduckgo.com", True))
        QShortcut(QKeySequence("Ctrl+W"), self, activated=lambda: self.close_tab(self.tabs.currentIndex()))
        QShortcut(QKeySequence("Ctrl+R"), self, activated=lambda: self._current_view() and self._current_view().reload())
        QShortcut(QKeySequence("Ctrl+0"), self, activated=self._reset_zoom)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.show_find)
        QShortcut(QKeySequence("Ctrl+Tab"), self, activated=self.next_tab)
        QShortcut(QKeySequence("Ctrl+Shift+Tab"), self, activated=self.previous_tab)

    def _build_inspector(self):
        panel = QWidget(); panel.setMinimumWidth(280); panel.setMaximumWidth(520)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 6, 4, 4)
        layout.setSpacing(6)
        self.case_combo = QComboBox()
        layout.addWidget(QLabel("Investigation case"))
        layout.addWidget(self.case_combo)
        self.case_stats = QLabel("Choose a case to inspect pinned terms and collected links.")
        self.case_stats.setWordWrap(True); self.case_stats.setObjectName("muted")
        layout.addWidget(self.case_stats)

        link_search_row = QHBoxLayout()
        self.link_search_input = QLineEdit()
        self.link_search_input.setPlaceholderText("Search linked pages for text")
        self.link_search_button = QPushButton("Search links")
        self.link_search_stop = QToolButton(); self.link_search_stop.setText("×")
        self.link_search_stop.setToolTip("Stop linked-page search")
        link_search_row.addWidget(self.link_search_input, 1)
        link_search_row.addWidget(self.link_search_button)
        link_search_row.addWidget(self.link_search_stop)
        layout.addLayout(link_search_row)
        self.link_search_status = QLabel("Link search is manual and uses the current browser session.")
        self.link_search_status.setWordWrap(True)
        self.link_search_status.setObjectName("muted")
        layout.addWidget(self.link_search_status)

        self.case_tabs = QTabWidget()
        self.pinned_list = QListWidget(); self.linked_list = QListWidget()
        self.page_links_list = QListWidget(); self.link_search_list = QListWidget()
        self.link_search_list.setWordWrap(True)
        self.case_tabs.addTab(self.pinned_list, "Pinned")
        self.case_tabs.addTab(self.linked_list, "Case URLs")
        self.case_tabs.addTab(self.page_links_list, "Page links")
        self.case_tabs.addTab(self.link_search_list, "Search hits")
        layout.addWidget(self.case_tabs, 1)
        self.dom_summary = QLabel("Load a page to inspect its forms and controls.")
        self.dom_summary.setWordWrap(True); self.dom_summary.setObjectName("muted")
        layout.addWidget(QLabel("Current page · forms and controls"))
        layout.addWidget(self.dom_summary)
        self.dom_table = QTableWidget(0, 5)
        self.dom_table.setHorizontalHeaderLabels(["Form", "Field", "Type", "State", "Flags"])
        self.dom_table.setAlternatingRowColors(True)
        self.dom_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.dom_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.dom_table.horizontalHeader().setStretchLastSection(True)
        self.dom_table.setColumnWidth(0, 42); self.dom_table.setColumnWidth(1, 110)
        self.dom_table.setColumnWidth(2, 70); self.dom_table.setColumnWidth(3, 65)
        layout.addWidget(self.dom_table, 2)
        self.linked_list.itemDoubleClicked.connect(
            lambda item: self.open_url(item.data(Qt.ItemDataRole.UserRole) or item.text())
        )
        self.page_links_list.itemDoubleClicked.connect(
            lambda item: self.open_url(item.data(Qt.ItemDataRole.UserRole) or item.text())
        )
        self.pinned_list.itemDoubleClicked.connect(self._find_pinned_term)
        self.link_search_list.itemDoubleClicked.connect(
            lambda item: self.open_url(item.data(Qt.ItemDataRole.UserRole) or "")
        )
        self.case_combo.currentIndexChanged.connect(self.refresh_case_data)
        return panel

    def _current_view(self):
        view = self.tabs.currentWidget()
        return view if isinstance(view, QWebEngineView) else None

    def add_tab(self, url="", switch=True):
        view = QWebEngineView(self.tabs)
        page = OpenWorldBrowserPage(self.profile, view, self)
        view.setPage(page)
        page.newWindowRequested.connect(lambda request, source=view: self._new_window_request(source, request))
        page.windowCloseRequested.connect(lambda source=view: self.close_tab(self.tabs.indexOf(source)))
        view.urlChanged.connect(lambda current, source=view: self._view_url_changed(source, current))
        view.titleChanged.connect(lambda title, source=view: self._view_title_changed(source, title))
        view.loadProgress.connect(lambda value, source=view: self._view_progress(source, value))
        view.loadFinished.connect(lambda ok, source=view: self._view_loaded(source, ok))
        self.tabs.addTab(view, "New tab")
        index = self.tabs.indexOf(view)
        if switch:
            self.tabs.setCurrentIndex(index)
        if url:
            self._navigate_view(view, url)
        if self.tabs.count() == 1 or switch:
            self._sync_toolbar(view)
        return view

    def _new_window_request(self, source, request):
        if not request.isUserInitiated():
            self.status.setText("Blocked an unsolicited pop-up window.")
            return
        background = request.destination() == QWebEngineNewWindowRequest.DestinationType.InNewBackgroundTab
        view = self.add_tab("", switch=not background)
        request.openIn(view.page())

    def close_tab(self, index):
        if index < 0 or index >= self.tabs.count():
            return
        view = self.tabs.widget(index)
        if self.tabs.count() == 1:
            view.setUrl(QUrl("about:blank"))
            self.tabs.setTabText(index, "New tab")
            return
        self.tabs.removeTab(index)
        view.deleteLater()
        self._save_state()

    def _navigate_view(self, view, raw):
        value = resolve_browser_input(
            raw,
            self.search_engine.currentText() if hasattr(self, "search_engine") else self.settings.get("search_engine", "DuckDuckGo"),
        )
        if not value:
            return
        url = QUrl.fromUserInput(value)
        if not url.isValid() or url.scheme().lower() not in {"http", "https"}:
            self.status.setText("Only HTTP and HTTPS web addresses are supported.")
            return
        if is_onion_host(url.host()) and not self._tor_proxy_ready():
            self.status.setText("This .onion address requires an active local SOCKS5 proxy. Open Tor settings.")
            QMessageBox.warning(
                self, "Tor connection required",
                "This is an onion address. Start your Tor client, enable the local SOCKS connection in Tor settings, and restart OpenWorld."
            )
            return
        view.setUrl(url)

    def open_url(self, raw):
        view = self._current_view() or self.add_tab("", True)
        self._navigate_view(view, raw)
        self.focus_address()

    def _send_current_url(self, destination):
        view = self._current_view()
        url = view.url().toString() if view else ""
        if not url or urlsplit(url).scheme.lower() not in {"http", "https"}:
            self.status.setText("Load an HTTP(S) page before sending it to another workspace.")
            return
        if destination == "sqli":
            self.sendToSqliRequested.emit(url)
        else:
            self.sendToLookupRequested.emit(url)

    def navigate_address(self):
        self.open_url(self.address.text())

    def focus_address(self):
        self.address.setFocus(); self.address.selectAll()

    def _change_zoom(self, delta):
        view = self._current_view()
        if view:
            view.setZoomFactor(max(0.5, min(3.0, view.zoomFactor() + float(delta))))
            self.zoom_reset_button.setText(f"{round(view.zoomFactor() * 100)}%")

    def _reset_zoom(self):
        view = self._current_view()
        if view:
            view.setZoomFactor(1.0)
            self.zoom_reset_button.setText("100%")

    def _current_tab_changed(self, index):
        view = self._current_view()
        if view:
            self._sync_toolbar(view)
            self.zoom_reset_button.setText(f"{round(view.zoomFactor() * 100)}%")
            self._inspect_view(view)
        self._update_nav_buttons()

    def _sync_toolbar(self, view):
        self.address.setText(view.url().toString())
        self.back_button.setEnabled(view.history().canGoBack())
        self.forward_button.setEnabled(view.history().canGoForward())

    def _view_url_changed(self, view, url):
        if self.tabs.currentWidget() is view:
            self._sync_toolbar(view)
        self._update_nav_buttons()

    def _view_title_changed(self, view, title):
        index = self.tabs.indexOf(view)
        if index < 0:
            return
        parsed = urlsplit(view.url().toString())
        label = title.strip() or parsed.hostname or "New tab"
        self.tabs.setTabText(index, label[:24])
        if self.tabs.currentWidget() is view:
            self.setWindowTitle("OpenWorld Browser · " + label)

    def _view_progress(self, view, value):
        if self.tabs.currentWidget() is view:
            self.progress.setVisible(0 < value < 100)
            self.progress.setValue(value)

    def _view_loaded(self, view, ok):
        if view is self._current_view():
            self.stop_link_search(quiet=True)
        if ok:
            self._record_history(view)
        if view is not self._current_view():
            return
        self.progress.hide()
        self.status.setText("Page loaded." if ok else "Page could not finish loading. Check the address and connection.")
        self._sync_toolbar(view)
        if ok:
            self._inspect_view(view)
            self.refresh_case_data()
            view.setFocus()

    def _update_nav_buttons(self):
        view = self._current_view()
        self.back_button.setEnabled(bool(view and view.history().canGoBack()))
        self.forward_button.setEnabled(bool(view and view.history().canGoForward()))

    def _inspect_view(self, view):
        if view is None or view.url().scheme().lower() not in {"http", "https"}:
            self.current_page_links = []
            self.dom_summary.setText("No HTTP page is currently loaded.")
            self.dom_table.setRowCount(0)
            self.page_links_list.clear()
            return
        view.page().runJavaScript(
            INSPECT_SCRIPT,
            lambda data, source=view: self._apply_inspection(source, data),
        )

    def _apply_inspection(self, source, data):
        if source is not self._current_view() or not isinstance(data, dict):
            return
        counts = data.get("counts") or {}
        truncated = " · first 500 retained" if counts.get("links_truncated") else ""
        self.dom_summary.setText(
            f"{counts.get('forms', 0)} forms · {counts.get('inputs', 0)} inputs "
            f"({counts.get('visible_inputs', 0)} visible / {counts.get('hidden_inputs', 0)} hidden) "
            f"· {counts.get('links', 0)} links{truncated}"
        )
        fields = data.get("fields") or []
        self.dom_table.setRowCount(min(250, len(fields)))
        for row, field in enumerate(fields[:250]):
            form_index = int(field.get("form") or 0)
            label = field.get("label") or field.get("name") or field.get("id") or field.get("placeholder") or "(unnamed)"
            flags = []
            if field.get("required"): flags.append("required")
            if field.get("disabled"): flags.append("disabled")
            if field.get("readonly"): flags.append("readonly")
            values = [
                str(form_index or "—"), str(label)[:90], str(field.get("type") or ""),
                "Visible" if field.get("visible") else "Hidden", " · ".join(flags) or "—"
            ]
            for column, value in enumerate(values):
                self.dom_table.setItem(row, column, QTableWidgetItem(value))
        self.current_page_links = list(data.get("links") or [])
        self._render_page_links()
        if self.pinned_terms:
            source.page().runJavaScript(
                f"({HIGHLIGHT_SCRIPT})({json.dumps(self.pinned_terms, ensure_ascii=False)})"
            )

    def _render_page_links(self):
        view = self._current_view()
        source_url = view.url().toString() if view else ""
        links = filter_sort_browser_links(
            self.current_page_links,
            source_url,
            self.settings,
        )
        self.page_links_list.clear()
        for link in links[:500]:
            url = str(link.get("url") or "")
            item = QListWidgetItem(str(link.get("display") or self._display_url(url)))
            item.setData(Qt.ItemDataRole.UserRole, url)
            self.page_links_list.addItem(item)

    def _search_engine_changed(self, engine):
        if engine not in SEARCH_ENGINES:
            return
        self.settings["search_engine"] = engine
        self._save_state()

    def _open_browser_settings(self):
        dialog = BrowserSettingsDialog(self.settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.settings.update(dialog.values())
        self._save_state()
        self._render_page_links()
        self.link_search_status.setText(
            "Settings saved · "
            + ("parallel page loads enabled" if self.settings["parallel_link_search"] else "sequential page loads")
            + f" · maximum {self.settings['max_link_pages']} links"
        )

    def start_link_search(self):
        query = self.link_search_input.text().strip()
        if not query:
            self.link_search_status.setText("Enter text to search in linked pages.")
            return
        view = self._current_view()
        if not view or not self.current_page_links:
            self.link_search_status.setText("Load a page with links before starting a linked-page search.")
            return

        self.stop_link_search(quiet=True)
        self._link_search_token += 1
        token = self._link_search_token
        ordered_links = filter_sort_browser_links(
            self.current_page_links,
            view.url().toString(),
            self.settings,
        )
        candidates = []
        for item in ordered_links:
            raw = str(item.get("url") or "")
            host = urlsplit(raw).hostname or ""
            if is_onion_host(host) and not self._tor_proxy_ready():
                continue
            candidates.append(raw)
        limit = max(1, min(500, int(self.settings.get("max_link_pages", 100))))
        self._link_search_queue = candidates[:limit]
        self._link_search_total = len(self._link_search_queue)
        self._link_search_done = 0
        self._link_search_results = []
        self._link_search_errors = 0
        self._link_search_query = query
        self.link_search_list.clear()
        self.case_tabs.setCurrentWidget(self.link_search_list)

        if not self._link_search_total:
            self.link_search_status.setText("No links match the current host/filter settings.")
            return

        mode = "parallel" if self.settings.get("parallel_link_search") else "sequential"
        self.link_search_status.setText(
            f"Searching {self._link_search_total} linked page(s) · {mode} · starting..."
        )
        self.status.setText("Searching linked pages...")
        self._pump_link_search(token)

    def _pump_link_search(self, token):
        if token != self._link_search_token or self._closing:
            return
        parallel = bool(self.settings.get("parallel_link_search"))
        max_active = int(self.settings.get("link_concurrency", 4)) if parallel else 1
        max_active = max(1, min(8, max_active))

        while self._link_search_queue and len(self._link_search_active) < max_active:
            url = self._link_search_queue.pop(0)
            page = OpenWorldBrowserPage(self.profile, self, self)
            key = id(page)
            self._link_search_active[key] = {"page": page, "url": url}
            page.loadFinished.connect(
                lambda ok, p=page, u=url, t=token: self._link_page_loaded(t, p, u, ok)
            )
            page.load(QUrl(url))
            QTimer.singleShot(
                25000,
                lambda p=page, u=url, t=token: self._link_page_timeout(t, p, u),
            )

        if not self._link_search_queue and not self._link_search_active:
            self._finish_link_search(token)
        else:
            self.link_search_status.setText(
                f"Searching linked pages · {self._link_search_done}/{self._link_search_total} "
                f"· {len(self._link_search_active)} active"
            )

    def _link_page_loaded(self, token, page, url, ok):
        key = id(page)
        if token != self._link_search_token or key not in self._link_search_active:
            try:
                page.deleteLater()
            except RuntimeError:
                pass
            return
        if not ok:
            self._complete_link_page(token, page, url, None)
            return
        page.runJavaScript(
            LINK_SEARCH_SCRIPT,
            lambda payload, t=token, p=page, u=url: self._complete_link_page(t, p, u, payload),
        )

    def _link_page_timeout(self, token, page, url):
        key = id(page)
        if token != self._link_search_token or key not in self._link_search_active:
            return
        try:
            page.stop()
        except RuntimeError:
            pass
        self._complete_link_page(token, page, url, None)

    def _complete_link_page(self, token, page, url, payload):
        key = id(page)
        if token != self._link_search_token or key not in self._link_search_active:
            try:
                page.deleteLater()
            except RuntimeError:
                pass
            return
        self._link_search_active.pop(key, None)
        try:
            if isinstance(payload, dict):
                title = str(payload.get("title") or urlsplit(url).hostname or url)[:180]
                text_value = str(payload.get("text") or "")[:120000]
                position = text_value.casefold().find(self._link_search_query.casefold())
                if position >= 0:
                    start = max(0, position - 100)
                    end = min(len(text_value), position + len(self._link_search_query) + 180)
                    snippet = " ".join(text_value[start:end].split())
                    display = self._display_url(url)
                    item = QListWidgetItem(f"{title} · {display}\n{snippet}")
                    item.setToolTip(display)
                    item.setData(Qt.ItemDataRole.UserRole, url)
                    self._link_search_results.append((url, item))
                    self.link_search_list.addItem(item)
            else:
                self._link_search_errors += 1
        finally:
            page.deleteLater()
        self._link_search_done += 1
        self._pump_link_search(token)

    def _finish_link_search(self, token):
        if token != self._link_search_token:
            return
        self.link_search_status.setText(
            f"Completed · {self._link_search_total} page(s) checked · "
            f"{len(self._link_search_results)} match(es) · {self._link_search_errors} load error(s)"
        )
        self.status.setText(
            f"Linked-page search complete · {len(self._link_search_results)} match(es)"
        )

    def stop_link_search(self, quiet=False):
        if not hasattr(self, "_link_search_token"):
            return
        if not quiet and not self._link_search_queue and not self._link_search_active:
            return
        self._link_search_token += 1
        active = list(self._link_search_active.values())
        self._link_search_active.clear()
        self._link_search_queue.clear()
        for entry in active:
            page = entry["page"]
            try:
                page.stop()
                page.deleteLater()
            except RuntimeError:
                pass
        if not quiet:
            self.link_search_status.setText("Linked-page search stopped.")
            self.status.setText("Linked-page search stopped.")

    def _record_history(self, view):
        url = view.url().toString()
        if not self._valid_http_url(url):
            return
        title = view.title() or urlsplit(url).hostname or url
        self.history = [{"title": title[:180], "url": url}] + [
            item for item in self.history if item.get("url") != url
        ]
        self.history = self.history[:300]
        self._save_state()

    def refresh_case_list(self):
        selected = self.case_combo.currentData() if hasattr(self, "case_combo") else None
        try:
            cases = self.api.cases()
        except Exception as error:
            self.status.setText("Could not load cases: " + str(error))
            return
        self._building_case_list = True
        self.case_combo.clear()
        self.case_combo.addItem("No case selected", 0)
        for case in cases:
            self.case_combo.addItem(str(case.get("name") or "Unnamed case"), int(case["id"]))
        index = self.case_combo.findData(selected)
        self.case_combo.setCurrentIndex(index if index >= 0 else 0)
        self._building_case_list = False
        self.refresh_case_data()

    def refresh_case_data(self, *_):
        if self._building_case_list or self._closing:
            return
        self._case_request_id += 1
        request_id = self._case_request_id
        case_id = int(self.case_combo.currentData() or 0)

        # Clear old case data immediately so a slow response cannot leave the
        # previous investigation's pinned terms visible under a newly selected case.
        self.case_data = {}
        self.pinned_terms = []
        self.pinned_list.clear()
        self.linked_list.clear()
        view = self._current_view()
        if view:
            view.page().runJavaScript(f"({HIGHLIGHT_SCRIPT})([])")

        if not case_id:
            self.case_stats.setText("No case selected. Choose a case to view pinned words and saved URLs.")
            return

        self.case_stats.setText("Loading case intelligence in the background...")
        self._case_executor.submit(self._fetch_case_data, request_id, case_id)

    def _fetch_case_data(self, request_id, case_id):
        try:
            data = self.api.case(case_id)
            error = ""
        except Exception as exception:
            data = None
            error = str(exception)
        if not self._closing:
            self.caseDataReady.emit(request_id, case_id, data, error)

    def _apply_case_data(self, request_id, case_id, data, error):
        if self._closing or request_id != self._case_request_id:
            return
        if int(self.case_combo.currentData() or 0) != case_id:
            return
        if error:
            self.case_stats.setText("Case inspection failed: " + error)
            return
        if not isinstance(data, dict):
            self.case_stats.setText("Case inspection returned an invalid response.")
            return

        self.case_data = data
        self.pinned_terms = list(data.get("pinned_terms") or [])
        pages = data.get("pages") or []
        links = data.get("links") or []
        urls = {str(page.get("url")) for page in pages if page.get("url")}
        for pair in links:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                urls.add(str(pair[1]))
        ordered = sorted(urls)
        self.case_stats.setText(
            f"{len(self.pinned_terms)} pinned words · {len(ordered)} linked URLs · "
            f"{len(pages)} crawled pages · {data.get('matched_pages', 0)} matched pages"
        )
        self.pinned_list.clear()
        for term in self.pinned_terms:
            self.pinned_list.addItem(str(term))
        self.linked_list.clear()
        for url in ordered[:250]:
            item = QListWidgetItem(self._display_url(url))
            item.setData(Qt.ItemDataRole.UserRole, url)
            self.linked_list.addItem(item)

        view = self._current_view()
        if view and self.pinned_terms:
            view.page().runJavaScript(
                f"({HIGHLIGHT_SCRIPT})({json.dumps(self.pinned_terms, ensure_ascii=True)})"
            )

    @staticmethod
    def _display_url(raw):
        try:
            parts = urlsplit(raw)
            query = urlencode([(key, "[redacted]") for key, _ in parse_qsl(parts.query, keep_blank_values=True)])
            return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
        except Exception:
            return str(raw)[:220]

    def _find_pinned_term(self, item):
        view = self._current_view()
        if view:
            view.findText(item.text())

    def add_bookmark(self):
        view = self._current_view()
        if not view or not self._valid_http_url(view.url().toString()):
            return
        url = view.url().toString()
        title = view.title() or url
        self.bookmarks = [{"title": title[:180], "url": url}] + [
            item for item in self.bookmarks if item.get("url") != url
        ]
        self.bookmarks = self.bookmarks[:300]
        self.bookmark_button.setText("★")
        self._save_state()
        self.status.setText("Bookmark saved.")

    def _show_url_menu(self, button, rows, empty):
        menu = QMenu(self)
        if not rows:
            action = menu.addAction(empty); action.setEnabled(False)
        for row in rows:
            title = str(row.get("title") or row.get("url") or "Page")
            url = str(row.get("url") or "")
            action = menu.addAction(title[:70])
            action.triggered.connect(lambda _=False, value=url: self.open_url(value))
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def show_bookmarks(self):
        self._show_url_menu(self.bookmarks_button, self.bookmarks, "No bookmarks saved.")

    def show_history(self):
        self._show_url_menu(self.history_button, self.history[:100], "No browsing history.")

    def show_downloads(self):
        if not self.download_records:
            QMessageBox.information(self, "Downloads", "No downloads have started in this session.")
            return
        menu = QMenu(self)
        for row in self.download_records[-30:]:
            action = menu.addAction(row["label"])
            action.setEnabled(bool(row.get("path")))
            action.triggered.connect(lambda _=False, path=row.get("path", ""): self._open_download(path))
        menu.exec(self.downloads_button.mapToGlobal(self.downloads_button.rect().bottomLeft()))

    @staticmethod
    def _open_download(path):
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _download_requested(self, item):
        suggested = item.suggestedFileName() or "download"
        default = str(Path.home() / "Downloads" / suggested)
        path, _ = QFileDialog.getSaveFileName(self, "Save download", default)
        if not path:
            item.cancel()
            return
        destination = Path(path)
        record = {"label": destination.name + " · downloading", "path": str(destination)}
        self.download_records.append(record)
        item.setDownloadDirectory(str(destination.parent))
        item.setDownloadFileName(destination.name)
        item.stateChanged.connect(
            lambda state, row=record, name=destination.name: self._download_state(row, state, name)
        )
        item.accept()
        self.status.setText("Downloading " + destination.name)

    def _download_state(self, record, state, name):
        state_name = (getattr(state, "name", "") or str(state)).lower()
        if "completed" in state_name:
            record["label"] = name + " · complete"
            self.status.setText("Download completed: " + name)
        elif "cancel" in state_name:
            record["label"] = name + " · cancelled"
        elif "interrupt" in state_name or "fail" in state_name:
            record["label"] = name + " · failed"
            self.status.setText("Download failed: " + name)

    def _open_tor_settings(self):
        dialog = TorSettingsDialog(self.tor_settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.tor_settings = save_settings(dialog.values())
        except ValueError as error:
            QMessageBox.warning(self, "Invalid Tor settings", str(error))
            return
        QMessageBox.information(
            self, "Tor settings saved",
            "Restart OpenWorld for the proxy configuration to take effect. "
            "Start your Tor client before restarting. This configures the native browser only."
        )
        self.tor_status.setText("Tor: settings saved · restart OpenWorld to apply")

    def _tor_proxy_ready(self):
        if not self.tor_active or self._closing:
            return False
        if not proxy_listener_available(self.tor_settings):
            self.tor_active = False
            self.tor_status.setText("Tor SOCKS5 listener disconnected · onion navigation blocked")
            return False
        return True

    def _update_tor_status(self):
        enabled = bool(self.tor_settings.get("enabled"))
        if not enabled:
            self.tor_status.setText("Tor: Off")
        elif self.tor_active:
            self.tor_status.setText(
                f"SOCKS5 listener: {self.tor_settings.get('host')}:{self.tor_settings.get('port')} reachable"
            )
        else:
            self.tor_status.setText("Tor: configured · local SOCKS port unavailable")

    def shutdown(self):
        if self._closing:
            return
        self._closing = True
        self._case_request_id += 1
        self.stop_link_search(quiet=True)
        self._case_executor.shutdown(wait=False, cancel_futures=True)
        self._save_state()

    def _return_to_app(self):
        self._save_state()
        parent = self.parent()
        while parent is not None and not hasattr(parent, "return_to_app"):
            parent = parent.parent()
        if parent is not None:
            parent.return_to_app()

    def show_find(self):
        self.find_row.show()
        self.find_input.setFocus()
        self.find_input.selectAll()

    def find_text(self):
        view = self._current_view()
        if view:
            view.findText(self.find_input.text())

    def next_tab(self):
        if self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % self.tabs.count())

    def previous_tab(self):
        if self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % self.tabs.count())
