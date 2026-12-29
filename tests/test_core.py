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



def test_closed_session_interupts_jobs_until_explicit_resume(tmp_path, monkeypatch):
    from threading import Event

    import openworld.db as db_module
    monkeypatch.setattr(db_module, "DATABASE_PATH", tmp_path / "resume.sqlite3")
    first_started = Event()
    runs = []

    def runner(tool, target, case_id, cancelled):
        runs.append(target)
        if len(runs) == 1:
            first_started.set()
            cancelled.wait(3)
            return "stopped"
        return "completed after explicit resume"

    first = JobManager(runner)
    job = first.submit("dns", "resume.example")
    assert first_started.wait(2)
    first.close()

    interrupted = first.get(job["id"])
    assert interrupted["status"] == "cancelled"
    assert interrupted["interrupted"] is True

    second = JobManager(runner)
    try:
        assert len(second.interrupted()) == 1
        assert runs == ["resume.example"]  # startup must not silently rerun it
        resumed = second.resume(job["id"])
        assert resumed["status"] in ("queued", "running", "completed")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            current = second.get(job["id"])
            if current["status"] == "completed":
                break
            time.sleep(0.02)
        assert second.get(job["id"])["status"] == "completed"
        assert runs == ["resume.example", "resume.example"]
        assert second.interrupted() == []
    finally:
        second.close()



def test_daemon_executor_workers_do_not_hold_process_open():
    from threading import Event
    from openworld.daemon_executor import DaemonExecutor

    started = Event()
    release = Event()
    pool = DaemonExecutor(max_workers=1, thread_name_prefix="test-daemon")

    def blocking_task():
        started.set()
        release.wait(2)

    running = pool.submit(blocking_task)
    assert started.wait(1)
    pending = pool.submit(lambda: "should be cancelled")
    assert all(worker.daemon for worker in pool._threads)

    pool.shutdown(wait=False, cancel_futures=True)

    assert pending.cancelled()
    release.set()
    assert running.result(timeout=1) is None
