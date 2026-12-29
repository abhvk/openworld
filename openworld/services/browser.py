"""Isolated Playwright browser used by OpenWorld's browser and SQLi workspaces.

All Playwright objects live on one dedicated worker thread. SQLi receives a structured
DOM inventory; the native desktop browser renders live content in its own isolated view.
"""

from __future__ import annotations

import re
import subprocess
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from openworld.config import DATA_DIR
from openworld.services.url_crawler import normalize_http_url
from openworld.services.sqli_discovery import build_parameter_inventory, observed_request_metadata
from openworld.daemon_executor import DaemonExecutor


MAX_INSPECTED_FIELDS = 200
MAX_SCAN_FIELDS = 5
MAX_BROWSER_INTERACTION_ACTIONS = 40
SENSITIVE_NAME = re.compile(
    r"(?:csrf|xsrf|nonce|token|session|password|passwd|secret|authorization|(?:^|[_-])auth(?:$|[_-])|api.?key|cookie|captcha|signature)",
    re.I,
)
TESTABLE_TYPES = {"text", "search", "number"}


def _same_origin(left: str, right: str) -> bool:
    a, b = urlsplit(left), urlsplit(right)
    def origin(value):
        scheme = value.scheme.lower()
        return (
            scheme,
            (value.hostname or "").lower(),
            value.port or (443 if scheme == "https" else 80),
        )
    return origin(a) == origin(b)


class PlaywrightBrowser:
    """A single isolated Chromium page, serialized through a dedicated worker."""

    VIEWPORT = {"width": 1280, "height": 800}

    def __init__(self):
        self._pool = DaemonExecutor(max_workers=1, thread_name_prefix="ow-playwright")
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._closed = False
        self._last_analysis = None
        self._install_process = None
        self._visible_mode = False
        self._browser_engine = "not started"
        self._last_response_status = None
        self._request_failures = []
        self._console_errors = []
        self._discovery_scope_url = ""
        self._observed_sqli_requests = []
        self._profile_dir = DATA_DIR / "sqli-playwright-profile"

    def _call(self, method, *args, timeout=50):
        if self._closed and method != "_shutdown_internal":
            raise RuntimeError("The OpenWorld browser is closed.")
        return self._pool.submit(getattr(self, method), *args).result(timeout=timeout)

    def _launch_persistent_context(self):
        """Launch a persistent profile, preferring branded Chrome in visible mode."""
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        options = {
            "viewport": self.VIEWPORT,
            "ignore_https_errors": False,
            "java_script_enabled": True,
            "accept_downloads": False,
            "service_workers": "block",
        }

        if self._visible_mode:
            try:
                context = self._playwright.chromium.launch_persistent_context(
                    str(self._profile_dir),
                    channel="chrome",
                    headless=False,
                    **options,
                )
                self._browser_engine = "Google Chrome (visible)"
            except Exception as chrome_error:
                try:
                    context = self._playwright.chromium.launch_persistent_context(
                        str(self._profile_dir),
                        headless=False,
                        **options,
                    )
                    self._browser_engine = "Playwright Chromium (visible)"
                except Exception as chromium_error:
                    raise RuntimeError(
                        "Could not start a visible Chrome window. Install Google Chrome or "
                        "run the Playwright Chromium installer. Chrome error: "
                        + str(chrome_error)[:500]
                        + " · Chromium error: "
                        + str(chromium_error)[:700]
                    ) from chromium_error
        else:
            try:
                # The chromium channel selects the modern headless implementation,
                # which is closer to regular Chrome than the legacy headless shell.
                context = self._playwright.chromium.launch_persistent_context(
                    str(self._profile_dir),
                    channel="chromium",
                    headless=True,
                    **options,
                )
                self._browser_engine = "Playwright Chromium (new headless)"
            except Exception:
                context = self._playwright.chromium.launch_persistent_context(
                    str(self._profile_dir),
                    headless=True,
                    **options,
                )
                self._browser_engine = "Playwright Chromium (headless)"
        return context

    def _install_chromium(self, cause):
        """Install Playwright's bundled browser when no usable binary is present."""
        installer = subprocess.Popen(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._install_process = installer
        try:
            stdout, stderr = installer.communicate(timeout=240)
        finally:
            self._install_process = None
        if installer.returncode:
            detail = (stderr or stdout or "").strip()[-1200:]
            raise RuntimeError(
                "Could not install Playwright Chromium. Check the internet connection and retry. "
                + detail
            ) from cause

    def _attach_page_diagnostics(self):
        self._request_failures = []
        self._console_errors = []

        def on_request(request):
            try:
                if request.resource_type not in ("document", "xhr", "fetch"):
                    return
                headers = request.headers
                metadata = observed_request_metadata(
                    request.url,
                    request.method,
                    headers.get("content-type", ""),
                    request.post_data or "",
                    self._discovery_scope_url,
                    header_names=list(headers.keys()),
                )
                if metadata:
                    metadata["resource_type"] = request.resource_type
                    self._observed_sqli_requests = (self._observed_sqli_requests + [metadata])[-240:]
            except Exception:
                # Discovery is passive enrichment; it must never interrupt page loading.
                pass

        def on_request_failed(request):
            try:
                error = request.failure or "request failed"
                item = self._safe_display_url(request.url) + " · " + str(error)[:180]
                self._request_failures.append(item)
                self._request_failures = self._request_failures[-10:]
            except Exception:
                pass

        def on_console(message):
            try:
                if message.type == "error":
                    self._console_errors.append(str(message.text)[:220])
                    self._console_errors = self._console_errors[-8:]
            except Exception:
                pass

        def on_page_error(error):
            self._console_errors.append(("Page error: " + str(error))[:220])
            self._console_errors = self._console_errors[-8:]

        def on_response(response):
            try:
                if response.request.is_navigation_request() and response.frame == self._page.main_frame:
                    self._last_response_status = int(response.status)
            except Exception:
                pass

        self._page.on("request", on_request)
        self._page.on("requestfailed", on_request_failed)
        self._page.on("response", on_response)
        self._page.on("console", on_console)
        self._page.on("pageerror", on_page_error)

    @staticmethod
    def _safe_display_url(value):
        try:
            parts = urlsplit(str(value))
            query = urlencode([(key, "[redacted]") for key, _ in parse_qsl(parts.query, keep_blank_values=True)])
            return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
        except Exception:
            return "(URL unavailable)"

    @staticmethod
    def _diagnostic_message(status, title="", body="", failures=None, visible_mode=False, url=""):
        text = (str(title) + " " + str(body)).lower()
        failures = failures or []
        host = (urlsplit(str(url)).hostname or "").lower()
        if status == 403:
            return (
                "The site returned HTTP 403 and denied this browser session. Try the visible Chrome "
                "session or Open externally; OpenWorld does not bypass site access checks."
            )
        if status == 429:
            return (
                "The site returned HTTP 429 (rate limited). Stop retrying and wait before trying again, "
                "or open the page in your regular browser."
            )
        if status in (401,):
            return "The site requires sign-in. Use the visible Chrome session to sign in, or Open externally."
        if status and status >= 500:
            return f"The site returned HTTP {status}. This may be a temporary server-side problem."
        if (
            "challenge" in text
            or "verify you are" in text
            or "confirm it's you" in text
            or "please wait a few minutes" in text
            or "suspicious activity" in text
            or "try again later" in text
        ):
            return (
                "The site is showing a verification or security challenge. Complete it manually in the "
                "visible Chrome session or use Open externally."
            )
        if host.endswith("instagram.com") and (
            "log in" in text or "sign up" in text or "login" in text
        ):
            return "Instagram is showing its sign-in wall. Switch on visible Chrome mode and sign in manually."
        if failures and status is None:
            return "The page did not complete navigation. Check the network failure details below."
        if visible_mode:
            return "Visible Chrome session. Sign-in and verification state is saved in the OpenWorld browser profile."
        return ""

    def _ensure(self):
        if self._page is not None and not self._page.is_closed():
            return
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Install the OpenWorld requirements and restart."
            ) from exc

        if self._playwright is None:
            self._playwright = sync_playwright().start()

        try:
            self._context = self._launch_persistent_context()
        except Exception as first_error:
            # Missing bundled Chromium is repaired automatically. If the failure
            # is a missing local Chrome installation, the fallback uses bundled Chromium.
            try:
                self._install_chromium(first_error)
                self._context = self._launch_persistent_context()
            except Exception as retry_error:
                raise RuntimeError(
                    "The OpenWorld Playwright browser could not start. "
                    + str(retry_error)
                ) from first_error

        self._browser = None  # Persistent context owns the browser process.
        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        self._page.set_default_timeout(8000)
        self._page.set_default_navigation_timeout(45000)
        self._attach_page_diagnostics()
    @staticmethod
    def _normalise(raw_url: str) -> str:
        return normalize_http_url(str(raw_url or "").strip())

    def navigate(self, raw_url: str):
        return self._call("_navigate_internal", raw_url, timeout=55)

    def _navigate_internal(self, raw_url: str):
        self._ensure()
        url = self._normalise(raw_url)
        self._last_response_status = None
        self._request_failures = []
        self._console_errors = []
        self._discovery_scope_url = url
        self._observed_sqli_requests = []
        response = None
        try:
            response = self._page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if response is not None:
                self._last_response_status = int(response.status)
        except Exception as error:
            # Some sites continue rendering after a navigation timeout. Return
            # a diagnostic snapshot when a document actually reached the page.
            if not self._page.url or self._page.url == "about:blank":
                detail = str(error)
                failures = " · ".join(self._request_failures[-3:])
                raise RuntimeError(
                    detail + (("\nNetwork details: " + failures) if failures else "")
                ) from error
            self._console_errors.append(("Navigation: " + str(error))[:220])

        if urlsplit(self._page.url).scheme.lower() not in ("http", "https"):
            raise ValueError("The page redirected outside HTTP(S); the navigation was blocked.")
        try:
            delay = 1400 if (urlsplit(self._page.url).hostname or "").lower().endswith("instagram.com") else 450
            self._page.wait_for_timeout(delay)
        except Exception:
            pass
        return self._snapshot_internal()
    def snapshot(self):
        return self._call("_snapshot_internal")

    def _snapshot_internal(self, refresh_analysis=True):
        self._ensure()
        if not self._page.url or self._page.url == "about:blank":
            return {
                "url": "",
                "title": "Blank page",
                "analysis": self._empty_analysis(),
                "can_back": False,
                "browser_engine": self._browser_engine,
                "visible_mode": self._visible_mode,
                "http_status": None,
                "diagnostic": "Enter a URL to begin.",
                "request_failures": self._request_failures[-10:],
                "console_errors": self._console_errors[-8:],
            }
        if refresh_analysis or self._last_analysis is None:
            analysis = self._inspect_internal()
        else:
            analysis = self._last_analysis
        body = ""
        try:
            body = self._page.locator("body").inner_text(timeout=1500)[:2500]
        except Exception:
            pass
        diagnostic = self._diagnostic_message(
            self._last_response_status,
            analysis.get("title", ""),
            body,
            self._request_failures,
            self._visible_mode,
            self._page.url,
        )
        return {
            "url": self._page.url,
            "title": analysis.get("title", ""),
            "analysis": analysis,
            "can_back": bool(self._page.evaluate("() => history.length > 1")),
            "browser_engine": self._browser_engine,
            "visible_mode": self._visible_mode,
            "http_status": self._last_response_status,
            "diagnostic": diagnostic,
            "request_failures": self._request_failures[-10:],
            "console_errors": self._console_errors[-8:],
        }
    @staticmethod
    def _empty_analysis():
        return {
            "url": "",
            "title": "Blank page",
            "counts": {
                "forms": 0, "inputs": 0, "visible_inputs": 0, "hidden_inputs": 0,
                "visible_controls": 0, "hidden_controls": 0, "buttons": 0,
                "selects": 0, "textareas": 0, "links": 0,
            },
            "forms_detail": [],
            "fields": [],
            "discovered_parameters": [],
        }

    def _inspect_internal(self):
        self._ensure()
        analysis = self._page.evaluate(
            """() => {
              const visible = el => {
                const style = getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return !el.hidden && style.display !== 'none' &&
                  style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
              };
              const typeOf = el => el.tagName.toLowerCase() === 'input'
                ? (el.getAttribute('type') || 'text').toLowerCase()
                : el.tagName.toLowerCase();
              const labelOf = el => {
                const labels = el.labels ? Array.from(el.labels).map(x => x.innerText || x.textContent || '') : [];
                return (labels.join(' ') || el.getAttribute('aria-label') || '').trim().slice(0, 180);
              };
              const describe = (el, formIndex, fieldIndex) => ({
                tag: el.tagName.toLowerCase(),
                type: typeOf(el),
                name: (el.getAttribute('name') || '').slice(0, 120),
                id: (el.id || '').slice(0, 120),
                label: labelOf(el),
                placeholder: (el.getAttribute('placeholder') || '').slice(0, 120),
                autocomplete: (el.getAttribute('autocomplete') || '').slice(0, 80),
                visible: visible(el),
                required: Boolean(el.required),
                disabled: Boolean(el.disabled),
                readonly: Boolean(el.readOnly),
                form_index: formIndex,
                field_index: fieldIndex
              });
              const controls = Array.from(document.querySelectorAll('input,textarea,select'));
              const forms = Array.from(document.forms).slice(0, 60).map((form, formIndex) => {
                const local = Array.from(form.querySelectorAll('input,textarea,select')).slice(0, 120);
                const fields = local.map((el, fieldIndex) => describe(el, formIndex, fieldIndex));
                return {
                  index: formIndex,
                  action: form.action || location.href,
                  method: (form.getAttribute('method') || 'GET').toUpperCase(),
                  enctype: form.enctype || '',
                  name: (form.getAttribute('name') || '').slice(0, 120),
                  id: (form.id || '').slice(0, 120),
                  visible: visible(form),
                  fields,
                  input_count: fields.filter(f => f.tag === 'input').length,
                  visible_input_count: fields.filter(f => f.tag === 'input' && f.visible).length,
                  hidden_input_count: fields.filter(f => f.tag === 'input' && !f.visible).length,
                  required_hidden_count: fields.filter(f => f.type === 'hidden' && f.required).length
                };
              });
              const inputs = controls.filter(el => el.tagName.toLowerCase() === 'input');
              const visibleInputs = inputs.filter(visible);
              return {
                url: location.href,
                title: (document.title || '').slice(0, 300),
                counts: {
                  forms: document.forms.length,
                  inputs: inputs.length,
                  visible_inputs: visibleInputs.length,
                  hidden_inputs: inputs.length - visibleInputs.length,
                  visible_controls: controls.filter(visible).length,
                  hidden_controls: controls.length - controls.filter(visible).length,
                  buttons: document.querySelectorAll('button,input[type=button],input[type=submit],input[type=reset]').length,
                  selects: document.querySelectorAll('select').length,
                  textareas: document.querySelectorAll('textarea').length,
                  links: document.links.length
                },
                forms_detail: forms,
                links: Array.from(document.querySelectorAll("a[href]")).slice(0, 200).map(a => ({ href: a.href })),
                fields: controls.slice(0, 200).map(el => {
                  const formIndex = Array.from(document.forms).indexOf(el.form);
                  const local = el.form ? Array.from(el.form.querySelectorAll('input,textarea,select')) : controls;
                  return describe(el, formIndex, local.indexOf(el));
                })
              };
            }"""
        )
        self._annotate_candidates(analysis)
        cookie_names = []
        try:
            cookie_names = [
                str(cookie.get("name") or "")
                for cookie in self._context.cookies([analysis.get("url", "")])[:120]
                if isinstance(cookie, dict) and cookie.get("name")
            ]
        except Exception:
            # Cookie enumeration is optional; never interrupt passive DOM inspection.
            pass
        analysis["discovered_parameters"] = build_parameter_inventory(
            analysis.get("url", ""),
            links=analysis.get("links", []),
            forms=analysis.get("forms_detail", []),
            observed_requests=self._observed_sqli_requests,
            cookie_names=cookie_names,
        )
        analysis.pop("links", None)
        counts = analysis.setdefault("counts", {})
        counts["discovered_endpoints"] = len(analysis["discovered_parameters"])
        counts["discovered_parameters"] = sum(
            item.get("parameter_count", 0) for item in analysis["discovered_parameters"]
        )
        self._last_analysis = analysis
        return analysis

    def _annotate_candidates(self, analysis):
        page_url = analysis.get("url", "")
        for form in analysis.get("forms_detail", []):
            same_origin = _same_origin(page_url, form.get("action", ""))
            action_parts = urlsplit(form.get("action", page_url))
            action_pairs = parse_qsl(action_parts.query, keep_blank_values=True)
            sensitive_action = any(SENSITIVE_NAME.search(key) for key, _ in action_pairs)
            form["action_display"] = urlunsplit((
                action_parts.scheme, action_parts.netloc, action_parts.path,
                urlencode([(key, "[redacted]") for key, _ in action_pairs]), ""
            ))
            form["sensitive_action"] = sensitive_action
            sensitive_hidden_count = sum(
                1 for field in form.get("fields", [])
                if field.get("type") == "hidden" and SENSITIVE_NAME.search(field.get("name", ""))
            )
            form["sensitive_hidden_count"] = sensitive_hidden_count
            safe_form = (
                form.get("method") == "GET"
                and same_origin
                and not form.get("required_hidden_count")
                and not sensitive_hidden_count
                and not sensitive_action
            )
            form["same_origin"] = same_origin
            form["safe_get_candidate"] = safe_form
            for field in form.get("fields", []):
                name = field.get("name", "").strip()
                field_type = field.get("type", "").lower()
                eligible = (
                    safe_form
                    and field.get("visible")
                    and not field.get("disabled")
                    and bool(name)
                    and field_type in TESTABLE_TYPES
                    and not SENSITIVE_NAME.search(name)
                )
                field["testable"] = eligible
                if eligible:
                    field["test_value"] = "1" if field_type == "number" else "OpenWorldProbe"
                    field["test_note"] = "GET field; neutral placeholder will be used, not the page's current value."
                elif not same_origin:
                    field["test_note"] = "Different origin; inspection only."
                elif form.get("sensitive_action"):
                    field["test_note"] = "Sensitive query token in form action; inspection only."
                elif form.get("method") != "GET":
                    field["test_note"] = "POST or other method; not auto-submitted."
                elif form.get("required_hidden_count") or form.get("sensitive_hidden_count"):
                    field["test_note"] = "Hidden token/session-like field present; inspection only."
                elif SENSITIVE_NAME.search(name):
                    field["test_note"] = "Sensitive token/session-like field; excluded from testing."
                elif field_type not in TESTABLE_TYPES:
                    field["test_note"] = "Field type is inventory-only."
                elif not field.get("visible"):
                    field["test_note"] = "Hidden field; inventory-only."
                elif field.get("disabled"):
                    field["test_note"] = "Disabled field; inventory-only."
                else:
                    field["test_note"] = "No usable field name."
        # Mirror form eligibility onto the flattened browser inventory.
        candidates = {
            (form["index"], field["field_index"]): field
            for form in analysis.get("forms_detail", [])
            for field in form.get("fields", [])
        }
        for field in analysis.get("fields", []):
            candidate = candidates.get((field.get("form_index"), field.get("field_index")))
            if candidate:
                field["testable"] = candidate.get("testable", False)
                field["test_note"] = candidate.get("test_note", "")
        counts = analysis.setdefault("counts", {})
        counts["testable_get_fields"] = sum(
            1 for form in analysis.get("forms_detail", [])
            for field in form.get("fields", []) if field.get("testable")
        )

    def back(self):
        return self._call("_history_internal", "back")

    def forward(self):
        return self._call("_history_internal", "forward")

    def reload(self):
        return self._call("_reload_internal")

    def _history_internal(self, direction):
        self._ensure()
        if direction == "back":
            self._page.go_back(wait_until="domcontentloaded", timeout=15000)
        else:
            self._page.go_forward(wait_until="domcontentloaded", timeout=15000)
        self._page.wait_for_timeout(150)
        return self._snapshot_internal()

    def _reload_internal(self):
        self._ensure()
        self._page.reload(wait_until="domcontentloaded", timeout=30000)
        self._page.wait_for_timeout(120)
        return self._snapshot_internal()

    def interact(self, actions):
        """Apply a short batch of page inputs and capture one updated preview."""
        if not isinstance(actions, (list, tuple)):
            raise ValueError("Browser input must be a list of actions.")
        return self._call(
            "_interact_internal",
            list(actions)[:MAX_BROWSER_INTERACTION_ACTIONS],
            timeout=70,
        )

    def _interact_internal(self, actions):
        self._ensure()
        start_url = self._page.url
        viewport = self._page.viewport_size or self.VIEWPORT
        viewport_width = max(1.0, float(viewport.get("width") or self.VIEWPORT["width"]))
        viewport_height = max(1.0, float(viewport.get("height") or self.VIEWPORT["height"]))
        errors = []
        applied = 0
        refresh_analysis = False

        allowed_keys = {
            "Enter", "Backspace", "Tab", "Escape", "ArrowUp", "ArrowDown",
            "ArrowLeft", "ArrowRight", "Delete", "Home", "End", "PageUp",
            "PageDown", "Space",
        }

        for action in actions[:MAX_BROWSER_INTERACTION_ACTIONS]:
            if not isinstance(action, dict):
                errors.append("Ignored an invalid browser input.")
                continue
            kind = str(action.get("type") or "").lower()
            try:
                if kind == "click":
                    image_width = max(1.0, float(action.get("width") or viewport_width))
                    image_height = max(1.0, float(action.get("height") or viewport_height))
                    x = float(action.get("x", 0))
                    y = float(action.get("y", 0))
                    px = max(0.0, min(viewport_width - 1, x * viewport_width / image_width))
                    py = max(0.0, min(viewport_height - 1, y * viewport_height / image_height))
                    self._page.mouse.click(px, py)
                    refresh_analysis = True
                elif kind == "scroll":
                    dx = max(-2400.0, min(2400.0, float(action.get("delta_x") or 0)))
                    dy = max(-2400.0, min(2400.0, float(action.get("delta_y") or 0)))
                    self._page.mouse.wheel(dx, dy)
                elif kind == "press":
                    key = str(action.get("key") or "")
                    if key not in allowed_keys:
                        raise ValueError("Unsupported browser key.")
                    self._page.keyboard.press(key)
                elif kind == "type":
                    value = str(action.get("text") or "")[:1000]
                    if value:
                        self._page.keyboard.insert_text(value)
                else:
                    raise ValueError("Unsupported browser input action.")
                applied += 1
            except Exception as error:
                errors.append(kind[:24] + ": " + str(error)[:180])
                break

        if applied:
            try:
                self._page.wait_for_timeout(110 if refresh_analysis else 65)
            except Exception:
                pass

        try:
            snapshot = self._snapshot_internal(refresh_analysis=refresh_analysis)
        except Exception as error:
            try:
                snapshot = self._snapshot_internal(refresh_analysis=False)
                errors.append("Page inspection refresh: " + str(error)[:180])
            except Exception as fallback_error:
                raise RuntimeError(
                    "Input was sent, but the page preview could not be refreshed: "
                    + str(fallback_error)[:220]
                ) from error

        snapshot["interaction_errors"] = errors
        snapshot["actions_applied"] = applied
        snapshot["page_navigated"] = bool(
            start_url and snapshot.get("url") and start_url != snapshot["url"]
        )
        return snapshot

    def click(self, x, y, width, height):
        return self._call("_click_internal", x, y, width, height)

    def _click_internal(self, x, y, width, height):
        self._ensure()
        width = max(1.0, float(width or self.VIEWPORT["width"]))
        height = max(1.0, float(height or self.VIEWPORT["height"]))
        px = max(0.0, min(self.VIEWPORT["width"] - 1, float(x) * self.VIEWPORT["width"] / width))
        py = max(0.0, min(self.VIEWPORT["height"] - 1, float(y) * self.VIEWPORT["height"] / height))
        self._page.mouse.click(px, py)
        self._page.wait_for_timeout(160)
        if urlsplit(self._page.url).scheme.lower() not in ("http", "https", "about"):
            raise ValueError("The page navigated outside HTTP(S).")
        return self._snapshot_internal()

    def scroll(self, delta_x=0, delta_y=500):
        return self._call("_scroll_internal", delta_x, delta_y)

    def _scroll_internal(self, delta_x, delta_y):
        self._ensure()
        self._page.mouse.wheel(float(delta_x or 0), max(-2400, min(2400, float(delta_y or 0))))
        self._page.wait_for_timeout(120)
        return self._snapshot_internal()

    def press(self, key):
        return self._call("_press_internal", str(key)[:32])

    def _press_internal(self, key):
        self._ensure()
        self._page.keyboard.press(key)
        self._page.wait_for_timeout(100)
        return self._snapshot_internal()

    def type_text(self, value):
        return self._call("_type_internal", str(value)[:1000])

    def _type_internal(self, value):
        self._ensure()
        self._page.keyboard.insert_text(value)
        self._page.wait_for_timeout(100)
        return self._snapshot_internal()

    def set_visible_mode(self, enabled):
        return self._call("_set_visible_mode_internal", bool(enabled), timeout=70)

    def _set_visible_mode_internal(self, enabled):
        if self._visible_mode == bool(enabled) and self._context is not None:
            return self._snapshot_internal()
        current_url = self._page.url if self._page and not self._page.is_closed() else ""
        self._close_context_internal()
        self._visible_mode = bool(enabled)
        if current_url and current_url != "about:blank":
            return self._navigate_internal(current_url)
        return self._snapshot_internal()

    def prepare_sqli_scan(self, raw_url, selected_fields):
        return self._call("_prepare_sqli_internal", raw_url, selected_fields)

    def _prepare_sqli_internal(self, raw_url, selected_fields):
        self._ensure()
        target = self._normalise(raw_url)
        if not self._page.url or urlsplit(self._page.url)._replace(fragment="") != urlsplit(target)._replace(fragment=""):
            self._navigate_internal(target)
        analysis = self._inspect_internal()
        chosen = list(selected_fields or [])
        if not chosen:
            from openworld.services.sqli import validate_scan_url
            return {
                "url": validate_scan_url(target),
                "parameter_indexes": None,
                "selected_names": [],
            }
        if len(chosen) > MAX_SCAN_FIELDS:
            raise ValueError(f"Select no more than {MAX_SCAN_FIELDS} GET form fields per scan.")

        form_ids = {int(item.get("form_index", -1)) for item in chosen}
        if len(form_ids) != 1 or -1 in form_ids:
            raise ValueError("Select fields from one GET form at a time.")
        form_index = next(iter(form_ids))
        forms = analysis.get("forms_detail", [])
        if not (0 <= form_index < len(forms)):
            raise ValueError("The selected form no longer exists; load the page again.")
        form = forms[form_index]
        if not form.get("safe_get_candidate"):
            raise ValueError("This form is not eligible for automated GET testing.")

        requested = {int(item.get("field_index", -1)) for item in chosen}
        fields = form.get("fields", [])
        if -1 in requested or any(
            index >= len(fields) or not fields[index].get("testable")
            for index in requested
        ):
            raise ValueError("One or more selected fields are no longer eligible for testing.")

        if form.get("sensitive_action"):
            raise ValueError("The selected form action contains a sensitive query parameter and is inspection-only.")
        action = self._normalise(form.get("action", target))
        action_parts = urlsplit(action)
        pairs = parse_qsl(action_parts.query, keep_blank_values=True)
        indexes, names = [], []
        for field_index, field in enumerate(fields):
            if field_index not in requested:
                continue
            name = field["name"]
            indexes.append(len(pairs))
            names.append(name)
            pairs.append((name, field["test_value"]))
        if len(pairs) > 5:
            raise ValueError("The selected form plus its action URL exceeds the five-parameter scan limit.")
        scan_url = urlunsplit((
            action_parts.scheme, action_parts.netloc, action_parts.path or "/",
            urlencode(pairs, doseq=True), ""
        ))
        from openworld.services.sqli import validate_scan_url
        return {
            "url": validate_scan_url(scan_url),
            "parameter_indexes": indexes,
            "selected_names": names,
        }

    def shutdown(self):
        if self._closed:
            return
        self._closed = True
        installer = self._install_process
        if installer is not None and installer.poll() is None:
            try:
                installer.terminate()
                installer.wait(timeout=2)
            except Exception:
                try:
                    installer.kill()
                except Exception:
                    pass
        try:
            self._pool.submit(self._shutdown_internal).result(timeout=3)
        except Exception:
            pass
        # Do not cancel the queued close callback: it must run after an in-flight
        # navigation has returned, so Chromium is always torn down.
        self._pool.shutdown(wait=False, cancel_futures=False)

    def _close_context_internal(self):
        try:
            if self._context:
                self._context.close()
        except Exception:
            pass
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        self._page = self._context = self._browser = None

    def _shutdown_internal(self):
        self._close_context_internal()
        try:
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass
        self._playwright = None

