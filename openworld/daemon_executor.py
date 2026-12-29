"""Small daemon-backed executor for desktop background work.

Unlike ThreadPoolExecutor, running jobs cannot keep the desktop process alive after
the main application exits. Their cancellation events are set before shutdown.
"""

from __future__ import annotations

from concurrent.futures import Future
from queue import Empty, Queue
from threading import Lock, Thread


class DaemonExecutor:
    def __init__(self, max_workers: int, thread_name_prefix: str = "ow-worker"):
        self._queue = Queue()
        self._lock = Lock()
        self._shutdown = False
        self._threads = []
        for index in range(max(1, int(max_workers))):
            worker = Thread(
                target=self._worker,
                name=f"{thread_name_prefix}_{index}",
                daemon=True,
            )
            self._threads.append(worker)
            worker.start()

    def submit(self, fn, /, *args, **kwargs):
        future = Future()
        with self._lock:
            if self._shutdown:
                raise RuntimeError("Cannot schedule new background work after shutdown.")
            self._queue.put((future, fn, args, kwargs))
        return future

    def _worker(self):
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                future, fn, args, kwargs = item
                if not future.set_running_or_notify_cancel():
                    continue
                try:
                    result = fn(*args, **kwargs)
                except BaseException as exc:
                    future.set_exception(exc)
                else:
                    future.set_result(result)
            finally:
                self._queue.task_done()

    def shutdown(self, wait: bool = False, *, cancel_futures: bool = False):
        with self._lock:
            if self._shutdown:
                return
            self._shutdown = True
            if cancel_futures:
                while True:
                    try:
                        item = self._queue.get_nowait()
                    except Empty:
                        break
                    try:
                        if item is not None:
                            item[0].cancel()
                    finally:
                        self._queue.task_done()
            for _ in self._threads:
                self._queue.put(None)

        if wait:
            for worker in self._threads:
                worker.join()
