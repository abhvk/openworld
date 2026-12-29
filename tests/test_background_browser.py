import backend


class FakeJobs:
    def __init__(self):
        self.rows = [{
            "id": "job-1",
            "tool": "page",
            "target": "https://example.com",
            "case_id": 7,
            "status": "running",
            "progress": 35,
            "created_at": "2026-12-29T12:00:00+00:00",
            "updated_at": "2026-12-29T12:00:05+00:00",
            "error": "",
            "output": "large response body must not reach the process panel",
        }]
        self.cancelled = []

    def list(self, limit=50):
        return self.rows[:limit]

    def get(self, job_id):
        return next((row for row in self.rows if row["id"] == job_id), None)

    def is_interrupted(self, job_id):
        return False

    def cancel(self, job_id):
        self.cancelled.append(job_id)
        row = self.get(job_id)
        row["status"] = "cancelling"
        return row


def test_background_processes_returns_only_openworld_job_metadata():
    api = object.__new__(backend.Api)
    api.jobs = FakeJobs()

    rows = api.background_processes(25)

    assert len(rows) == 1
    assert rows[0]["id"] == "job-1"
    assert rows[0]["status"] == "running"
    assert "output" not in rows[0]


def test_stop_background_process_only_cancels_known_job():
    api = object.__new__(backend.Api)
    api.jobs = FakeJobs()

    result = api.stop_background_process("job-1")

    assert result["requested"] is True
    assert result["status"] == "cancelling"
    assert api.jobs.cancelled == ["job-1"]


def test_stop_background_process_rejects_unknown_job():
    api = object.__new__(backend.Api)
    api.jobs = FakeJobs()

    try:
        api.stop_background_process("not-an-openworld-job")
    except ValueError as error:
        assert "no longer exists" in str(error)
    else:
        raise AssertionError("Unknown job IDs must not be accepted")


def test_open_external_url_uses_only_validated_http_urls(monkeypatch):
    opened = []
    monkeypatch.setattr(backend.webbrowser, "open", lambda url, **kwargs: opened.append((url, kwargs)))

    api = object.__new__(backend.Api)
    result = api.open_external_url("example.com")

    assert result["opened"] is True
    assert opened and opened[0][0].startswith("https://")




def test_api_shutdown_terminates_registered_command_children():
    import threading

    class Child:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

        def kill(self):
            self.terminated = True

    class Jobs:
        def close(self):
            pass

    class Browser:
        def shutdown(self):
            pass

    child = Child()
    api = object.__new__(backend.Api)
    api._closing = False
    api._child_lock = threading.RLock()
    api._child_processes = {123: child}
    api.jobs = Jobs()
    api.browser = Browser()

    api.shutdown()

    assert api._closing is True
    assert child.terminated is True


def test_command_terminates_its_own_child_when_cancelled(monkeypatch):
    from threading import Event
    import subprocess

    cancelled = Event()
    state = {"calls": 0, "terminated": False, "killed": False}

    class FakeProcess:
        returncode = -15
        pid = 123

        def __init__(self, *args, **kwargs):
            pass

        def communicate(self, timeout=None):
            state["calls"] += 1
            if state["calls"] == 1:
                cancelled.set()
                raise subprocess.TimeoutExpired("ping", timeout)
            return ("Stopped by OpenWorld", None)

        def terminate(self):
            state["terminated"] = True

        def kill(self):
            state["killed"] = True

    monkeypatch.setattr(backend.subprocess, "Popen", FakeProcess)
    api = object.__new__(backend.Api)

    result = api.command("ping", "example.com", cancelled=cancelled)

    assert state["terminated"] is True
    assert state["killed"] is False
    assert result == ""



def test_playwright_inventory_only_marks_safe_same_origin_get_inputs():
    from openworld.services.browser import PlaywrightBrowser

    browser = object.__new__(PlaywrightBrowser)
    analysis = {
        "url": "https://example.com/search",
        "counts": {},
        "forms_detail": [
            {
                "index": 0, "method": "GET", "action": "https://example.com/search",
                "fields": [
                    {"field_index": 0, "name": "q", "type": "search", "visible": True, "disabled": False},
                    {"field_index": 1, "name": "csrf_token", "type": "hidden", "visible": False, "disabled": False},
                ],
                "required_hidden_count": 0,
            },
            {
                "index": 1, "method": "POST", "action": "https://example.com/login",
                "fields": [
                    {"field_index": 0, "name": "username", "type": "text", "visible": True, "disabled": False},
                ],
                "required_hidden_count": 0,
            },
        ],
        "fields": [
            {"form_index": 0, "field_index": 0, "name": "q"},
            {"form_index": 1, "field_index": 0, "name": "username"},
        ],
    }

    browser._annotate_candidates(analysis)

    assert analysis["forms_detail"][0]["safe_get_candidate"] is False
    assert analysis["forms_detail"][0]["fields"][0]["testable"] is False
    assert analysis["forms_detail"][1]["safe_get_candidate"] is False
    assert analysis["forms_detail"][1]["fields"][0]["testable"] is False
    assert analysis["fields"][0]["testable"] is False

    action_token = {
        "url": "https://example.com/search",
        "counts": {},
        "forms_detail": [{
            "index": 0,
            "method": "GET",
            "action": "https://example.com/search?csrf_token=private",
            "fields": [{
                "field_index": 0,
                "name": "q",
                "type": "search",
                "visible": True,
                "disabled": False,
            }],
            "required_hidden_count": 0,
        }],
        "fields": [],
    }
    browser._annotate_candidates(action_token)
    form = action_token["forms_detail"][0]
    assert form["sensitive_action"] is True
    assert form["safe_get_candidate"] is False
    assert "redacted" in form["action_display"]
    assert "private" not in form["action_display"]



def test_browser_diagnoses_instagram_login_wall_and_http_blocks():
    from openworld.services.browser import PlaywrightBrowser

    login = PlaywrightBrowser._diagnostic_message(
        200,
        "Instagram",
        "Log in or sign up to see photos and videos from friends.",
        [],
        False,
        "https://www.instagram.com/",
    )
    blocked = PlaywrightBrowser._diagnostic_message(
        403,
        "Forbidden",
        "Access denied",
        [],
        False,
        "https://www.instagram.com/",
    )

    assert "sign-in wall" in login
    assert "HTTP 403" in blocked
    assert "does not bypass" in blocked


def test_browser_diagnostic_url_redacts_query_values():
    from openworld.services.browser import PlaywrightBrowser

    safe = PlaywrightBrowser._safe_display_url(
        "https://www.instagram.com/accounts/login/?next=%2Fprivate&token=abc123"
    )

    assert "abc123" not in safe
    assert "private" not in safe
    assert "%5Bredacted%5D" in safe


def test_browser_interact_batches_inputs_and_maps_screenshot_coordinates():
    from openworld.services.browser import PlaywrightBrowser

    class FakeMouse:
        def __init__(self):
            self.clicks = []
            self.scrolls = []

        def click(self, x, y):
            self.clicks.append((x, y))

        def wheel(self, x, y):
            self.scrolls.append((x, y))

    class FakeKeyboard:
        def __init__(self):
            self.pressed = []
            self.typed = []

        def press(self, key):
            self.pressed.append(key)

        def insert_text(self, value):
            self.typed.append(value)

    class FakePage:
        url = "https://example.com/"
        viewport_size = {"width": 1280, "height": 800}

        def __init__(self):
            self.mouse = FakeMouse()
            self.keyboard = FakeKeyboard()
            self.delays = []

        def wait_for_timeout(self, delay):
            self.delays.append(delay)

    browser = object.__new__(PlaywrightBrowser)
    browser._page = FakePage()
    browser._ensure = lambda: None
    browser._snapshot_internal = lambda refresh_analysis=True: {
        "url": browser._page.url,
        "analysis_refreshed": refresh_analysis,
    }

    result = browser._interact_internal([
        {"type": "click", "x": 640, "y": 400, "width": 2560, "height": 1600},
        {"type": "type", "text": "hello"},
        {"type": "press", "key": "Enter"},
        {"type": "scroll", "delta_x": 0, "delta_y": 120},
    ])

    assert browser._page.mouse.clicks == [(320, 200)]
    assert browser._page.keyboard.typed == ["hello"]
    assert browser._page.keyboard.pressed == ["Enter"]
    assert browser._page.mouse.scrolls == [(0.0, 120.0)]
    assert result["actions_applied"] == 4
    assert result["analysis_refreshed"] is True
    assert result["interaction_errors"] == []
