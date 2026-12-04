from __future__ import annotations

import secrets
import sys
import threading
import traceback
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable


class Cancelled(Exception):
    """Raised inside a job when it has been cancelled."""


@dataclass
class Job:
    id: str
    kind: str
    status: str = "running"          # running | done | cancelled | error
    done: int = 0
    total: int = 0
    message: str = ""
    result: Any = None
    error: str = ""
    error_code: str = ""
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _finished: threading.Event = field(default_factory=threading.Event, repr=False)

    def progress(self, done: int, total: int, message: str = "") -> None:
        self.done, self.total = done, total
        if message:
            self.message = message

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        """Call between units of work; raises Cancelled if the job was cancelled."""
        if self._cancel.is_set():
            raise Cancelled()

    def wait(self, timeout: float | None = None) -> bool:
        return self._finished.wait(timeout)

    def to_dict(self) -> dict:
        out = {
            "id": self.id, "kind": self.kind, "status": self.status,
            "done": self.done, "total": self.total, "message": self.message,
            "error": self.error, "error_code": self.error_code,
        }
        if self.status == "done":
            out["result"] = self.result
        return out


class Jobs:
    """Runs functions in background threads so a page can poll their progress."""

    def __init__(self, keep: int = 50) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()
        self._keep = keep

    def start(self, kind: str, fn: Callable[[Job], Any], exclusive: bool = True) -> Job:
        """Start fn(job). With exclusive, running jobs of the same kind are cancelled first."""
        job = Job(secrets.token_hex(4), kind)
        with self._lock:
            if exclusive:
                for other in self._jobs.values():
                    if other.kind == kind and other.status == "running":
                        other._cancel.set()
            self._jobs[job.id] = job
            while len(self._jobs) > self._keep:
                self._jobs.popitem(last=False)
        threading.Thread(target=self._run, args=(job, fn), daemon=True).start()
        return job

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        try:
            job.result = fn(job)
            # A job that was superseded while it ran has a stale result.
            job.status = "cancelled" if job._cancel.is_set() else "done"
        except Cancelled:
            job.status = "cancelled"
        except Exception as exc:  # noqa: BLE001 - reported to the caller, never raised
            job.error = str(exc) or exc.__class__.__name__
            job.error_code = getattr(exc, "code", "")
            job.status = "error"
            if exc.__class__.__name__ != "ApiError":
                traceback.print_exc(file=sys.stderr)
        finally:
            job._finished.set()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel_all(self) -> None:
        with self._lock:
            for job in self._jobs.values():
                if job.status == "running":
                    job._cancel.set()

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job is None or job.status != "running":
            return False
        job._cancel.set()
        return True