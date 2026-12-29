from datetime import datetime, timezone
from threading import Event, RLock, BoundedSemaphore
from uuid import uuid4

from .db import connection, initialize
from .daemon_executor import DaemonExecutor


class JobManager:
    MAX_OUTSTANDING = 40
    ACTIVE_STATES = ("queued", "running", "cancelling")

    def __init__(self, runner):
        self.runner = runner
        self.lock = RLock()
        self.slots = BoundedSemaphore(self.MAX_OUTSTANDING)
        self.events = {}
        self.futures = {}
        self.scheduled = set()
        self.closing = False
        self.io_pool = DaemonExecutor(max_workers=12, thread_name_prefix="ow-io")
        self.browser_pool = DaemonExecutor(max_workers=2, thread_name_prefix="ow-browser")
        self.cpu_pool = DaemonExecutor(max_workers=2, thread_name_prefix="ow-cpu")
        initialize()
        self._mark_stale_interrupted()

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _mark_stale_interrupted(self):
        """Never silently replay a job left active by a previous application session."""
        now = self._now()
        with connection() as db:
            rows = db.execute(
                "SELECT id FROM jobs WHERE status IN ('queued','running','cancelling')"
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE jobs SET status='cancelled', error=?, updated_at=? WHERE id=?",
                    ("Interrupted when OpenWorld last closed. Resume it explicitly to restart from the beginning.", now, row["id"]),
                )
                db.execute(
                    "INSERT INTO job_events(job_id,status,message,created_at) VALUES(?,?,?,?)",
                    (row["id"], "interrupted", "OpenWorld was closed before this task finished. It was not restarted automatically.", now),
                )

    def submit(self, tool, target, case_id=0):
        with self.lock:
            if self.closing:
                raise RuntimeError("OpenWorld is closing; a new background task cannot be started.")
            if not self.slots.acquire(blocking=False):
                raise RuntimeError("The background queue is full. Wait for active jobs to finish.")
        job_id, now = uuid4().hex, self._now()
        try:
            with connection() as db:
                db.execute(
                    "INSERT INTO jobs(id,tool,target,case_id,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                    (job_id, tool, target, int(case_id or 0), "queued", now, now),
                )
                db.execute(
                    "INSERT INTO job_events(job_id,status,message,created_at) VALUES(?,?,?,?)",
                    (job_id, "queued", "Added to background queue", now),
                )
            self._dispatch(job_id)
            return self.get(job_id)
        except Exception:
            self.slots.release()
            raise

    def _dispatch(self, job_id, reserved=False):
        with self.lock:
            if self.closing:
                self.slots.release()
                return
            if not reserved:
                # A queue refill may observe a just-inserted job before its
                # submitter reaches _dispatch(). Whichever path wins owns it.
                if job_id in self.scheduled:
                    self.slots.release()
                    return
                self.scheduled.add(job_id)
        with connection() as db:
            row = db.execute("SELECT tool FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            with self.lock:
                self.scheduled.discard(job_id)
            self.slots.release()
            return
        pool = self.browser_pool if row["tool"] == "page" else self.io_pool
        event, gate = Event(), Event()
        with self.lock:
            if self.closing:
                self.scheduled.discard(job_id)
                self.slots.release()
                return
            self.events[job_id] = event
        try:
            future = pool.submit(self._execute_after_gate, job_id, event, gate)
            with self.lock:
                self.futures[job_id] = future
            gate.set()
        except Exception:
            with self.lock:
                self.events.pop(job_id, None)
                self.futures.pop(job_id, None)
                self.scheduled.discard(job_id)
            # The submit/resume caller or queue dispatcher owns slot release.
            raise

    def _execute_after_gate(self, job_id, cancelled, gate):
        gate.wait()
        self._execute(job_id, cancelled)

    def _set(self, job_id, status=None, progress=None, output=None, error=None, message=""):
        """Persist progress only while the application session is open."""
        with self.lock:
            if self.closing:
                return
            now = self._now()
            with connection() as db:
                fields, values = ["updated_at=?"], [now]
                if status is not None:
                    fields.append("status=?")
                    values.append(status)
                if progress is not None:
                    fields.append("progress=?")
                    values.append(max(0, min(100, int(progress))))
                if output is not None:
                    fields.append("output=?")
                    values.append(str(output))
                if error is not None:
                    fields.append("error=?")
                    values.append(str(error))
                values.append(job_id)
                db.execute("UPDATE jobs SET " + ", ".join(fields) + " WHERE id=?", values)
                if status is not None or message:
                    db.execute(
                        "INSERT INTO job_events(job_id,status,message,created_at) VALUES(?,?,?,?)",
                        (job_id, status or "progress", message, now),
                    )

    def _dispatch_next(self):
        with self.lock:
            if self.closing or not self.slots.acquire(blocking=False):
                return
        with connection() as db:
            queued = db.execute(
                "SELECT id FROM jobs WHERE status='queued' ORDER BY created_at LIMIT ?",
                (self.MAX_OUTSTANDING,),
            ).fetchall()
        next_id = None
        with self.lock:
            if not self.closing:
                for row in queued:
                    if row["id"] not in self.scheduled:
                        next_id = row["id"]
                        self.scheduled.add(next_id)
                        break
        if next_id:
            try:
                self._dispatch(next_id, reserved=True)
            except Exception as exc:
                self._set(
                    next_id,
                    status="failed",
                    error=str(exc),
                    message="Worker could not be started",
                )
                self.slots.release()
                self._dispatch_next()
        else:
            self.slots.release()

    def _execute(self, job_id, cancelled):
        try:
            with connection() as db:
                row = db.execute(
                    "SELECT tool,target,case_id FROM jobs WHERE id=?", (job_id,)
                ).fetchone()
            if not row:
                return
            if cancelled.is_set():
                self._set(job_id, status="cancelled", message="Cancelled before execution")
                return
            self._set(job_id, status="running", progress=1, message="Worker started")
            if row["tool"] in ("sqli", "page"):
                def report(message, progress=None):
                    self._set(job_id, progress=progress, message=str(message)[:1200])
                result = self.runner(row["tool"], row["target"], row["case_id"], cancelled, report)
            else:
                result = self.runner(row["tool"], row["target"], row["case_id"], cancelled)
            if cancelled.is_set():
                self._set(job_id, status="cancelled", message="Cancellation acknowledged")
            else:
                self._set(job_id, status="completed", progress=100, output=result, message="Completed")
        except Exception as exc:
            self._set(job_id, status="failed", error=str(exc), message="Execution failed")
        finally:
            with self.lock:
                self.events.pop(job_id, None)
                self.futures.pop(job_id, None)
                self.scheduled.discard(job_id)
                should_dispatch = not self.closing
            self.slots.release()
            if should_dispatch:
                self._dispatch_next()

    def _latest_event_status(self, job_id):
        with connection() as db:
            row = db.execute(
                "SELECT status FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        return row["status"] if row else ""

    def is_interrupted(self, job_id):
        return self._latest_event_status(str(job_id)) == "interrupted"

    def get(self, job_id):
        with connection() as db:
            row = db.execute(
                "SELECT id,tool,target,case_id,status,progress,output,error,created_at,updated_at FROM jobs WHERE id=?",
                (job_id,),
            ).fetchone()
            if not row:
                return None
            events = db.execute(
                "SELECT id,status,message,created_at FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 400",
                (job_id,),
            ).fetchall()
        result = dict(row)
        result["events"] = [dict(event) for event in reversed(events)]
        result["interrupted"] = bool(result["status"] == "cancelled" and result["events"] and result["events"][-1]["status"] == "interrupted")
        return result

    def list(self, limit=50):
        with connection() as db:
            rows = db.execute(
                "SELECT id,tool,target,case_id,status,progress,output,error,created_at,updated_at FROM jobs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def interrupted(self, limit=80):
        with connection() as db:
            rows = db.execute(
                """
                SELECT j.id,j.tool,j.target,j.case_id,j.status,j.progress,j.output,j.error,j.created_at,j.updated_at
                FROM jobs j
                WHERE j.status='cancelled'
                  AND (SELECT e.status FROM job_events e WHERE e.job_id=j.id ORDER BY e.id DESC LIMIT 1)='interrupted'
                ORDER BY j.created_at DESC LIMIT ?
                """,
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def resume(self, job_id):
        job_id = str(job_id or "").strip()
        if not job_id:
            raise ValueError("A background task ID is required.")
        with self.lock:
            if self.closing:
                raise RuntimeError("OpenWorld is closing; tasks cannot be resumed.")
            if not self.slots.acquire(blocking=False):
                raise RuntimeError("The background queue is full. Wait for active jobs to finish.")
            try:
                with connection() as db:
                    row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
                    latest = db.execute(
                        "SELECT status FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 1",
                        (job_id,),
                    ).fetchone()
                    if not row or row["status"] != "cancelled" or not latest or latest["status"] != "interrupted":
                        raise ValueError("This task is not an interrupted OpenWorld task.")
                    now = self._now()
                    db.execute(
                        "UPDATE jobs SET status='queued',progress=0,output='',error='',updated_at=? WHERE id=?",
                        (now, job_id),
                    )
                    db.execute(
                        "INSERT INTO job_events(job_id,status,message,created_at) VALUES(?,?,?,?)",
                        (job_id, "queued", "Manually resumed. The task is restarting from the beginning.", now),
                    )
            except Exception:
                self.slots.release()
                raise
        try:
            self._dispatch(job_id)
        except Exception as exc:
            self._set(
                job_id,
                status="failed",
                error=str(exc),
                message="Resumed task could not be started",
            )
            self.slots.release()
            raise
        return self.get(job_id)

    def resume_all(self, limit=80):
        resumed, errors = [], []
        for row in self.interrupted(limit):
            try:
                resumed.append(self.resume(row["id"])["id"])
            except Exception as exc:
                errors.append({"id": row["id"], "error": str(exc)})
                if "queue is full" in str(exc).lower():
                    break
        return {"resumed": resumed, "errors": errors, "count": len(resumed)}

    def cancel(self, job_id):
        with self.lock:
            event, future = self.events.get(job_id), self.futures.get(job_id)
        job = self.get(job_id)
        if not job or job["status"] not in self.ACTIVE_STATES:
            return job
        if event:
            event.set()
        if future and future.cancel():
            self._set(job_id, status="cancelled", message="Cancelled while queued")
            with self.lock:
                self.events.pop(job_id, None)
                self.futures.pop(job_id, None)
                self.scheduled.discard(job_id)
            self.slots.release()
            self._dispatch_next()
        else:
            self._set(
                job_id,
                status="cancelling",
                message="Cancellation requested; current operation will finish or time out",
            )
        return self.get(job_id)

    def close(self):
        """Stop all app-owned tasks and leave an explicit, resumable interruption record."""
        with self.lock:
            if self.closing:
                return
            self.closing = True
            events = list(self.events.items())
            futures = list(self.futures.items())
            for _, event in events:
                event.set()

        # Futures cancelled before starting will never execute their cleanup block.
        for job_id, future in futures:
            if future.cancel():
                with self.lock:
                    self.events.pop(job_id, None)
                    self.futures.pop(job_id, None)
                    self.scheduled.discard(job_id)
                self.slots.release()

        now = self._now()
        with connection() as db:
            rows = db.execute(
                "SELECT id FROM jobs WHERE status IN ('queued','running','cancelling')"
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE jobs SET status='cancelled',error=?,updated_at=? WHERE id=?",
                    ("Interrupted when OpenWorld closed. Resume to restart this task from the beginning.", now, row["id"]),
                )
                db.execute(
                    "INSERT INTO job_events(job_id,status,message,created_at) VALUES(?,?,?,?)",
                    (row["id"], "interrupted", "OpenWorld closed. This task was stopped and will not run again until resumed.", now),
                )

        self.io_pool.shutdown(wait=False, cancel_futures=True)
        self.browser_pool.shutdown(wait=False, cancel_futures=True)
        self.cpu_pool.shutdown(wait=False, cancel_futures=True)
