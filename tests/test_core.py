import time
from threading import Lock

import pytest

from backend import parse_wifi
from openworld.jobs import JobManager
from openworld.services.validation import clean_target

@pytest.mark.parametrize(("raw", "expected"), [
    ("example.com", "example.com"),
    ("Sub.Example.com.", "sub.example.com"),
    ("bücher.de", "xn--bcher-kva.de"),
    ("8.8.8.8", "8.8.8.8"),
    ("2001:4860:4860::8888", "2001:4860:4860::8888"),
])
def test_clean_target_accepts_hosts(raw, expected):
    assert clean_target(raw) == expected

@pytest.mark.parametrize("raw", [
    "", "https://example.com", "example.com/path", "example.com:443",
    "-invalid.example", "two..dots.example", "host name.example", "example.com..",
])
def test_clean_target_rejects_urls_and_invalid_hosts(raw):
    with pytest.raises(ValueError):
        clean_target(raw)

def test_wifi_parser_reads_access_point_fields():
    sample = """
    SSID 1 : Office
        Authentication : WPA2-Personal
        BSSID 1 : AA:BB:CC:DD:EE:FF
             Signal : 86%
             Channel : 36
             Band : 5 GHz
    """
    result = parse_wifi(sample)
    assert len(result) == 1
    assert result[0] == {
        "name": "Office", "security": "WPA2-Personal",
        "bssid": "AA:BB:CC:DD:EE:FF", "signal": 86,
        "channel": "36", "band": "5 GHz",
    }

def test_background_queue_does_not_schedule_jobs_twice(tmp_path, monkeypatch):
    import openworld.db as db_module
    monkeypatch.setattr(db_module, "DATABASE_PATH", tmp_path / "jobs.sqlite3")
    seen, lock = [], Lock()

    def runner(tool, target, case_id, cancelled):
        with lock:
            seen.append(target)
        time.sleep(0.015)
        return target

    manager = JobManager(runner)
    try:
        ids = [manager.submit("dns", f"host{i}.example")["id"] for i in range(35)]
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            states = [manager.get(job_id)["status"] for job_id in ids]
            if all(state in ("completed", "failed", "cancelled") for state in states):
                break
            time.sleep(0.03)
        assert all(manager.get(job_id)["status"] == "completed" for job_id in ids)
        assert len(seen) == 35
        assert len(set(seen)) == 35
    finally:
        manager.close()

def test_holehe_install_job_streams_log_events(tmp_path, monkeypatch):
    import openworld.db as db_module
    monkeypatch.setattr(db_module, "DATABASE_PATH", tmp_path / "jobs.sqlite3")

    def runner(tool, target, case_id, cancelled, report=None):
        assert tool == "holehe_install"
        report("Preparing isolated environment", 8)
        report("pip: Downloading package", 15)
        report("Installation verified", 100)
        return "installed"

    manager = JobManager(runner)
    try:
        job = manager.submit("holehe_install", "Holehe")
        deadline = time.monotonic() + 5
        current = manager.get(job["id"])
        while time.monotonic() < deadline and current["status"] not in ("completed", "failed", "cancelled"):
            time.sleep(0.02)
            current = manager.get(job["id"])
        assert current["status"] == "completed"
        messages = [event["message"] for event in current["events"]]
        assert "Preparing isolated environment" in messages
        assert "pip: Downloading package" in messages
        assert current["progress"] == 100
    finally:
        manager.close()
