"""Operation tracking: phase, current item, counts, rate, ETA, LLM call in flight, queue,
a warnings/errors log and cooperative cancellation. Thread-safe; the TUI polls snapshot()."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field


class Cancelled(Exception):
    """Raised inside a worker when the user cancels the running operation."""


@dataclass
class LogEntry:
    t: float
    level: str      # info | warn | error
    msg: str

    def line(self) -> str:
        return f"{time.strftime('%H:%M:%S', time.localtime(self.t))} {self.level.upper():5} {self.msg}"


@dataclass
class LLMCall:
    model: str = ""
    started: float = 0.0
    prompt_chars: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latency: float = 0.0
    status: str = "idle"     # idle | waiting | done | error


@dataclass
class Operation:
    name: str
    phase: str = ""
    total: int = 0
    done: int = 0
    item: str = ""
    started: float = field(default_factory=time.monotonic)
    finished: float = 0.0
    status: str = "running"  # running | done | cancelled | failed
    queue: int = 0
    cancel_event: threading.Event = field(default_factory=threading.Event)
    llm: LLMCall = field(default_factory=LLMCall)
    phase_started: float = field(default_factory=time.monotonic)
    phase_done0: int = 0

    @property
    def elapsed(self) -> float:
        return (self.finished or time.monotonic()) - self.started

    @property
    def rate(self) -> float:
        dt = (self.finished or time.monotonic()) - self.phase_started
        n = self.done - self.phase_done0
        return n / dt if dt > 0.05 and n > 0 else 0.0

    @property
    def eta(self) -> float | None:
        if not self.total or not self.rate or self.done >= self.total:
            return None
        return (self.total - self.done) / self.rate

    @property
    def fraction(self) -> float:
        return min(1.0, self.done / self.total) if self.total else 0.0

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check(self) -> None:
        if self.cancel_event.is_set():
            raise Cancelled(self.name)


def fmt_secs(s: float | None) -> str:
    if s is None:
        return "–"
    s = round(s)
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


def bar(fraction: float, width: int = 20) -> str:
    full = int(fraction * width)
    part = " ▏▎▍▌▋▊▉"[int((fraction * width - full) * 8)] if full < width else ""
    return ("█" * full + part).ljust(width, "·")[:width]


class Tracker:
    def __init__(self, log_size: int = 1000):
        self.lock = threading.RLock()
        self.current: Operation | None = None
        self.history: deque[Operation] = deque(maxlen=50)
        self.log_entries: deque[LogEntry] = deque(maxlen=log_size)
        self.warnings = 0
        self.errors = 0

    # lifecycle ---------------------------------------------------------
    def start(self, name: str, total: int = 0, phase: str = "") -> Operation:
        with self.lock:
            op = Operation(name=name, total=total, phase=phase or name)
            self.current = op
            self.log("info", f"{name} started")
            return op

    def finish(self, op: Operation, status: str = "done", note: str = "") -> None:
        with self.lock:
            op.finished = time.monotonic()
            op.status = "cancelled" if op.cancelled and status == "done" else status
            op.item = ""
            op.llm.status = "idle" if op.llm.status == "waiting" else op.llm.status
            self.history.appendleft(op)
            if self.current is op:
                self.current = None
            self.log("warn" if op.status in ("cancelled",) else "error" if op.status == "failed" else "info",
                     f"{op.name} {op.status} in {fmt_secs(op.elapsed)}" + (f" — {note}" if note else ""))

    def cancel(self) -> bool:
        with self.lock:
            if self.current and self.current.status == "running":
                self.current.cancel_event.set()
                self.log("warn", f"cancel requested: {self.current.name}")
                return True
            return False

    # progress ----------------------------------------------------------
    def phase(self, op: Operation, phase: str, total: int | None = None) -> None:
        with self.lock:
            op.phase = phase
            if total is not None:
                op.total, op.done = total, 0
            op.phase_started, op.phase_done0 = time.monotonic(), op.done

    def step(self, op: Operation, item: str = "", n: int = 1) -> None:
        op.done += n  # GIL-atomic enough for a progress counter
        if item:
            op.item = item

    def llm_begin(self, op: Operation | None, model: str, prompt_chars: int, queue: int = 0) -> None:
        if op is None:
            return
        with self.lock:
            op.llm = LLMCall(model=model, started=time.monotonic(), prompt_chars=prompt_chars, status="waiting")
            op.queue = queue

    def llm_end(self, op: Operation | None, ok: bool, tokens_in: int = 0, tokens_out: int = 0) -> None:
        if op is None:
            return
        with self.lock:
            op.llm.latency = time.monotonic() - op.llm.started
            op.llm.tokens_in, op.llm.tokens_out = tokens_in, tokens_out
            op.llm.status = "done" if ok else "error"
            op.queue = max(0, op.queue - 1)

    # log ---------------------------------------------------------------
    def log(self, level: str, msg: str) -> None:
        with self.lock:
            self.log_entries.append(LogEntry(time.time(), level, msg))
            if level == "warn":
                self.warnings += 1
            elif level == "error":
                self.errors += 1

    def warn(self, msg: str) -> None:
        self.log("warn", msg)

    def error(self, msg: str) -> None:
        self.log("error", msg)

    def tail(self, n: int = 50, level: str | None = None) -> list[LogEntry]:
        with self.lock:
            rows = [e for e in self.log_entries if level is None or e.level == level]
            return rows[-n:]

    def snapshot(self) -> dict:
        with self.lock:
            op = self.current or (self.history[0] if self.history else None)
            if op is None:
                return {"running": False, "name": "", "status": "idle", "warnings": self.warnings, "errors": self.errors}
            return {
                "running": op.status == "running", "name": op.name, "phase": op.phase, "status": op.status,
                "done": op.done, "total": op.total, "item": op.item, "fraction": op.fraction,
                "rate": op.rate, "eta": op.eta, "elapsed": op.elapsed, "queue": op.queue,
                "llm": {"model": op.llm.model, "status": op.llm.status, "latency": op.llm.latency
                        if op.llm.status != "waiting" else time.monotonic() - op.llm.started,
                        "tokens_in": op.llm.tokens_in, "tokens_out": op.llm.tokens_out, "prompt_chars": op.llm.prompt_chars},
                "warnings": self.warnings, "errors": self.errors,
            }

    def status_line(self) -> str:
        s = self.snapshot()
        if not s.get("name"):
            return "idle"
        if not s["running"]:
            return f"{s['name']}: {s['status']} ({s['done']}/{s['total'] or s['done']}, {fmt_secs(s['elapsed'])})"
        tot = f"/{s['total']}" if s["total"] else ""
        return (f"{s['phase']} {bar(s['fraction'], 14)} {s['done']}{tot} · {s['rate']:.0f}/s · ETA {fmt_secs(s['eta'])}"
                + (f" · LLM {s['llm']['model']} {s['llm']['latency']:.1f}s" if s["llm"]["status"] == "waiting" else ""))
