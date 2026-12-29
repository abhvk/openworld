import json

import backend


def write_installed_layout(root):
    app = root / "app"
    app.mkdir(parents=True)
    (app / "main.py").write_text("print('OpenWorld')", encoding="utf-8")
    (app / "app_shell.html").write_text("<html></html>", encoding="utf-8")
    (root / "state.json").write_text(
        json.dumps({"repo": backend.REPO, "sha": "a" * 40}),
        encoding="utf-8",
    )
    return app


def test_launcher_managed_install_requires_matching_app_and_state(tmp_path):
    app = write_installed_layout(tmp_path)

    assert backend.launcher_managed_install(tmp_path, app)
    assert not backend.launcher_managed_install(tmp_path, tmp_path)


def test_launcher_managed_install_rejects_invalid_state(tmp_path):
    app = write_installed_layout(tmp_path)
    (tmp_path / "state.json").write_text(
        json.dumps({"repo": "someone/else", "sha": "invalid"}),
        encoding="utf-8",
    )

    assert not backend.launcher_managed_install(tmp_path, app)


def test_request_update_writes_flag_and_schedules_window_close(tmp_path, monkeypatch):
    monkeypatch.setattr(backend, "DATA", tmp_path)
    monkeypatch.setattr(backend, "launcher_managed_install", lambda *_: True)

    scheduled = {}

    class FakeWindow:
        def destroy(self):
            scheduled["closed"] = True

    class FakeTimer:
        def __init__(self, delay, callback):
            scheduled["delay"] = delay
            scheduled["callback"] = callback
            self.daemon = False

        def start(self):
            scheduled["started"] = True

    monkeypatch.setattr(backend.threading, "Timer", FakeTimer)

    api = backend.Api()
    api._window = FakeWindow()
    try:
        result = api.request_update()
        assert result == {"requested": True}
        assert (tmp_path / "update.flag").is_file()
        assert scheduled["started"] is True
        assert scheduled["delay"] > 0
        scheduled["callback"]()
        assert scheduled["closed"] is True
    finally:
        api.shutdown()
