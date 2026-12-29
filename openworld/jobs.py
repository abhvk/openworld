"""Persistent background job manager with I/O, browser and CPU worker pools."""
from __future__ import annotations

import threading
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from openworld.config import BROWSER_WORKERS, CPU_WORKERS, IO_WORKERS, MAX_PENDING_JOBS
from openworld.db import Database
from openworld.workers.tasks import TASKS


class JobCancelled(Exception):
    pass


class JobContext:
    def __init__(self, manager: "JobManager", job_id: str):
        self.manager = manager
        self.job_id = job_id

    def progress(self, percent: float, message: str) -> None:
        self.manager.db.update_job(self.job_id, progress=percent, message=str(message)[:500])

    def check_cancelled(self) -> None:
        event = self.manager._cancel_events.get(self.job_id)
        job = self.manager.db.get_job(self.job_id)
        if (event and event.is_set()) or (job and job.get("cancel_requested")):
            raise JobCancelled("Job cancelled by user")


class JobManager:
    def __init__(self, db: Database):
        self.db = db
        self._lock = threading.RLock()
        self._futures: dict[str, Future] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._io = ThreadPoolExecutor(max_workers=IO_WORKERS, thread_name_prefix="openworld-io")
        self._browser = ThreadPoolExecutor(max_workers=BROWSER_WORKERS, thread_name_prefix="openworld-browser")
        self._cpu = ProcessPoolExecutor(max_workers=CPU_WORKERS)

        # A process that disappeared cannot have a live running task. Keep the record for audit.
        for job in self.db.list_jobs(250):
            if job["status"] == "running":
                self.db.update_job(job["id"], status="failed", message="Interrupted when OpenWorld closed",
                                   error="The application closed before this job completed.", finished_at=self._now())
        # Resume jobs that were persisted as queued before an orderly shutdown.
        for job in self.db.queued_jobs():
            if job["kind"] in TASKS:
                self._schedule(job["id"], job["kind"], job["payload"])
            else:
                self.db.update_job(job["id"], status="failed", message="Unknown job type", error="No worker is registered for this job.", finished_at=self._now())

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def submit(self, kind: str, payload: dict | None = None, investigation_id: str | None = None) -> dict:
        if kind not in TASKS:
            raise ValueError(f"Unsupported job type: {kind}")
        function, worker = TASKS[kind]
        payload = payload or {}
        active_count = sum(1 for item in self.db.list_jobs(MAX_PENDING_JOBS + 1) if item["status"] in ("queued", "running"))
        if active_count >= MAX_PENDING_JOBS:
            raise RuntimeError(f"The job queue is full ({MAX_PENDING_JOBS} active or queued jobs). Wait for existing jobs to finish.")
        if investigation_id and not self.db.get_investigation(investigation_id):
            raise ValueError("The selected investigation does not exist")
        job_id = self.db.create_job(kind, worker, payload, investigation_id)
        self._schedule(job_id, kind, payload)
        return self.db.get_job(job_id) or {"id": job_id, "status": "queued"}

    def _schedule(self, job_id: str, kind: str, payload: dict) -> None:
        function, worker = TASKS[kind]
        self._cancel_events[job_id] = threading.Event()
        if worker == "compute":
            self.db.update_job(job_id, status="running", progress=1, message="Running in CPU worker pool", started_at=self._now())
            future = self._cpu.submit(function, payload)
            future.add_done_callback(lambda done, jid=job_id: self._complete_compute(jid, done))
        else:
            executor = self._browser if worker == "browser" else self._io
            future = executor.submit(self._execute, job_id, function, payload)
        with self._lock:
            self._futures[job_id] = future
        # A very short task may finish before it is entered in the registry.
        if future.done():
            with self._lock:
                if self._futures.get(job_id) is future:
                    self._futures.pop(job_id, None)

    def _execute(self, job_id: str, function: Callable, payload: dict) -> None:
        self.db.update_job(job_id, status="running", progress=1, message="Starting", started_at=self._now())
        context = JobContext(self, job_id)
        try:
            context.check_cancelled()
            result = function(payload, context)
            context.check_cancelled()
            self._finish_success(job_id, result)
        except JobCancelled as exc:
            self.db.update_job(job_id, status="cancelled", message="Cancelled", error=str(exc), finished_at=self._now())
        except Exception as exc:
            self.db.update_job(job_id, status="failed", message="Failed", error=f"{type(exc).__name__}: {exc}"[:2000], finished_at=self._now())
        finally:
            with self._lock:
                self._futures.pop(job_id, None)
                self._cancel_events.pop(job_id, None)

    def _complete_compute(self, job_id: str, future: Future) -> None:
        try:
            result = future.result()
            job = self.db.get_job(job_id)
            if job and job.get("cancel_requested"):
                self.db.update_job(job_id, status="cancelled", message="Cancelled after worker finished", error="Cancellation was requested while the CPU task was running.", finished_at=self._now())
            else:
                self._finish_success(job_id, result)
        except Exception as exc:
            self.db.update_job(job_id, status="failed", message="CPU task failed", error=f"{type(exc).__name__}: {exc}"[:2000], finished_at=self._now())
        finally:
            with self._lock:
                self._futures.pop(job_id, None)
                self._cancel_events.pop(job_id, None)

    def _finish_success(self, job_id: str, result: dict) -> None:
        job = self.db.get_job(job_id)
        if not job:
            return
        self.db.update_job(job_id, status="completed", progress=100, message="Completed", result_json=__import__("json").dumps(result, ensure_ascii=False, default=str), finished_at=self._now())
        if job.get("investigation_id"):
            self.db.ingest_job_result(job_id, job["investigation_id"], job["kind"], result)

    def get(self, job_id: str) -> dict | None:
        return self.db.get_job(job_id)

    def list(self, limit: int = 100) -> list[dict]:
        return self.db.list_jobs(limit)

    def cancel(self, job_id: str) -> bool:
        job = self.db.get_job(job_id)
        if not job or job["status"] not in ("queued", "running"):
            return False
        event = self._cancel_events.get(job_id)
        if event:
            event.set()
        future = self._futures.get(job_id)
        if future and future.cancel():
            self.db.update_job(job_id, status="cancelled", message="Cancelled before execution", error="Cancelled by user.", finished_at=self._now())
            with self._lock:
                self._futures.pop(job_id, None)
                self._cancel_events.pop(job_id, None)
        else:
            self.db.update_job(job_id, cancel_requested=1, message="Cancellation requested")
        return True

    def shutdown(self) -> None:
        with self._lock:
            for event in self._cancel_events.values():
                event.set()
        self._io.shutdown(wait=False, cancel_futures=True)
        self._browser.shutdown(wait=False, cancel_futures=True)
        self._cpu.shutdown(wait=False, cancel_futures=True)
