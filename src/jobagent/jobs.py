"""Run LangGraph graphs in background threads so the web UI can follow along.

A Job streams the graph (stream_mode custom + updates), stores every progress event with a sequence number,
and stops at interrupts. The browser polls `events since N`, so a page refresh or a dropped connection
never loses anything; it just catches up. Answers to interrupts come back through resume().
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from typing import Any

from langgraph.types import Command

MAX_JOBS = 50


class Job:
    def __init__(self, kind: str, graph, meta: dict | None = None):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.graph = graph
        self.meta = meta or {}
        self.config = {"configurable": {"thread_id": self.id}, "recursion_limit": 200}
        self.events: list[dict] = []
        self.status = "running"  # running | waiting | done | error
        self.interrupt: dict | None = None
        self.result: dict = {}
        self.error: str | None = None
        self.created = time.time()
        self._lock = threading.Lock()

    def _add(self, event: dict) -> None:
        with self._lock:
            event = {"seq": len(self.events) + 1, "ts": time.time(), **event}
            self.events.append(event)

    def start(self, inp: Any) -> "Job":
        threading.Thread(target=self._run, args=(inp,), daemon=True).start()
        return self

    def resume(self, value: str) -> None:
        with self._lock:
            if self.status != "waiting":
                raise ValueError(f"job is {self.status}, not waiting for input")
            self.status = "running"
            self.interrupt = None
        self._add({"type": "resumed", "value": value[:200]})
        threading.Thread(target=self._run, args=(Command(resume=value),), daemon=True).start()

    def cancel(self) -> None:
        """Ask a running graph to stop at its next checkpoint (nodes check scout.CANCELLED)."""
        from .scout import CANCELLED
        CANCELLED.add(self.id)
        self._add({"type": "progress", "stage": "stopping", "message": "Stopping after the current job...",
                   "level": "warn"})

    def _run(self, inp: Any) -> None:
        try:
            pending = None
            for mode, chunk in self.graph.stream(inp, self.config, stream_mode=["custom", "updates"]):
                if mode == "custom":
                    self._add({"type": "progress", **chunk})
                elif mode == "updates" and "__interrupt__" in chunk:
                    pending = chunk["__interrupt__"][0].value
            if pending is not None:
                with self._lock:
                    self.interrupt, self.status = pending, "waiting"
                self._add({"type": "interrupt"})
            else:
                values = self.graph.get_state(self.config).values
                with self._lock:
                    self.result = {k: values.get(k) for k in ("outcome", "out_dir", "saved_files", "saved_log",
                                                             "scan_id", "stop_reason", "audit_id", "oid", "run_id")}
                    self.status = "done"
                self._add({"type": "done", "result": self.result})
        except Exception as exc:  # never let a thread die silently
            traceback.print_exc()
            with self._lock:
                self.status, self.error = "error", _friendly(exc)
            self._add({"type": "error", "message": self.error})

    def snapshot(self, since: int = 0) -> dict:
        with self._lock:
            return {"id": self.id, "kind": self.kind, "status": self.status, "meta": self.meta,
                    "interrupt": self.interrupt, "result": self.result, "error": self.error,
                    "events": [e for e in self.events if e["seq"] > since]}


def _friendly(exc: Exception) -> str:
    text = str(exc) or exc.__class__.__name__
    low = text.lower()
    if "api key" in low or "google_api_key" in low or "permission" in low:
        return "Gemini rejected the request: check GOOGLE_API_KEY in .env. (" + text[:200] + ")"
    if "timeout" in low or "timed out" in low or "deadline" in low:
        return "Gemini took too long to answer. Please try again in a minute."
    if "429" in low or "quota" in low or "resource_exhausted" in low:
        return "Gemini rate limit reached. Wait a minute and try again."
    if "connect" in low or "network" in low or "getaddrinfo" in low:
        return "Could not reach Gemini. Check your internet connection and try again."
    return text[:400]


class JobStore:
    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def add(self, job: Job) -> Job:
        with self._lock:
            if len(self._jobs) >= MAX_JOBS:  # forget the oldest finished jobs
                for old in sorted(self._jobs.values(), key=lambda j: j.created):
                    if old.status in ("done", "error"):
                        del self._jobs[old.id]
                        break
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)
