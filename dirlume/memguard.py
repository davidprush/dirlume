"""Memory guard for long local-model passes (1.2.2).

Why: on a 24 GB Mac the deep-scan chat pass grew Ollama's `llama-server` runner from ~17% to ~44% of RAM over ~20
minutes, whatever the model size, and pushed macOS into swap. Two things in the runner grow with request count, not
with model weights: the KV cache sized by the context window (`-c`, Dirlume asked for 8192), and llama-server's
host-RAM *prompt cache* (`--cache-ram`, llama.cpp default 8192 MiB, not exposed by Ollama), which saves the KV state of
every previous, different prompt. Dirlume cannot pass runner flags through Ollama, so it (a) asks for a small context,
(b) sends every batch as a fresh two-message chat that fits that context, (c) unloads models it no longer needs and
recycles the chat runner (Ollama `keep_alive: 0`, the same request `ollama stop` sends) every N requests or when the
runner's resident memory grows, and (d) watches *used* swap on macOS.

Swap: `sysctl vm.swapusage` prints `total = 1024.00M  used = 75.88M  free = 948.12M`. macOS reserves swap files in
1 GB steps, so `total` says nothing about pressure; only `used` counts. Thresholds are measured as growth of used swap
above the value when the chat pass started, so swap left over from other apps does not stop a scan. On Linux (and
anywhere `sysctl vm.swapusage` is missing) the guard reads nothing and never acts.
"""

from __future__ import annotations

import json as _json
import os
import platform
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

SwapReader = Callable[[], float | None]
RssReader = Callable[[], float | None]

_UNITS = {"K": 1 / 1024, "M": 1.0, "G": 1024.0, "T": 1024.0 * 1024}
_USED = re.compile(r"used\s*=\s*([\d.]+)\s*([KMGT])?", re.I)
CHECK_EVERY = 5.0           # seconds between swap readings (sysctl is cheap, but not per token)
SWAP_STOP_EXIT = 4          # `deep-scan` exit code when the swap guard stopped the chat pass (3 = --strict-model)
RUNNER_MARKERS = ("llama-server", "ollama runner", "ollama_llama_server")


class SwapStop(BaseException):
    """Used swap grew past the stop threshold: the model run was stopped to protect the machine (and its SSD).

    1.3: a BaseException (like KeyboardInterrupt) so that no `except Exception` around a model call can swallow it;
    the CLI turns it into exit 4, the TUI into a red log line. Nothing partial is written."""


def parse_swapusage(text: str) -> float | None:
    """Used swap in MB from `sysctl vm.swapusage` output; None when it cannot be read."""
    m = _USED.search(str(text or ""))
    if not m:
        return None
    try:
        return float(m.group(1)) * _UNITS[(m.group(2) or "M").upper()]
    except (ValueError, KeyError):
        return None


def used_swap_mb() -> float | None:
    """macOS only. Linux and others: None (the guard is a no-op there).

    DIRLUME_SWAP_SIM=/path/file (qualify script / tests only): read "used MB" from that file instead, on any OS."""
    sim = os.environ.get("DIRLUME_SWAP_SIM")
    if sim:
        try:
            return float(Path(sim).read_text(encoding="utf-8").strip() or "nan")
        except (OSError, ValueError):
            return None
    if platform.system() != "Darwin":
        return None
    try:
        r = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_swapusage(r.stdout) if r.returncode == 0 else None


def parse_runner_rss(ps_output: str) -> float | None:
    """Total resident MB of model runner processes in `ps -axo rss=,command=` output (rss in KiB); None if none run."""
    total, seen = 0.0, False
    for line in str(ps_output or "").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        if any(k in parts[1] for k in RUNNER_MARKERS):
            total += int(parts[0]) / 1024
            seen = True
    return total if seen else None


def runner_rss_mb() -> float | None:
    """Resident memory of local llama-server / Ollama runner processes (macOS and Linux `ps`)."""
    try:
        r = subprocess.run(["ps", "-axo", "rss=,command="], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_runner_rss(r.stdout) if r.returncode == 0 else None


class SwapGuard:
    """Checks used-swap growth; `check()` returns "off" | "ok" | "warn" | "stop".

    warn_mb / stop_mb are growth above the baseline (MB); 0 disables that level. `every` rate-limits sysctl calls."""

    def __init__(self, warn_mb: float = 512, stop_mb: float = 1024, reader: SwapReader | None = None,
                 every: float | None = None, clock: Callable[[], float] = time.monotonic):
        self.warn_mb, self.stop_mb = float(warn_mb or 0), float(stop_mb or 0)
        self.reader = reader or used_swap_mb
        self.every, self.clock = (CHECK_EVERY if every is None else every), clock
        self.baseline = self.reader() if (self.warn_mb or self.stop_mb) else None
        self.last = self.peak = self.baseline
        self.warned = False
        self._at = clock()

    @property
    def active(self) -> bool:
        return self.baseline is not None

    @property
    def growth(self) -> float:
        return max(0.0, (self.last or 0.0) - (self.baseline or 0.0)) if self.active else 0.0

    def check(self, force: bool = False) -> str:
        if not self.active:
            return "off"
        now = self.clock()
        if not force and now - self._at < self.every:
            return "ok"
        self._at = now
        used = self.reader()
        if used is None:
            return "ok"
        self.last = used
        self.peak = max(self.peak or 0.0, used)
        if self.stop_mb and self.growth >= self.stop_mb:
            return "stop"
        if self.warn_mb and self.growth >= self.warn_mb and not self.warned:
            self.warned = True
            return "warn"
        return "ok"

    def describe(self) -> str:
        if not (self.warn_mb or self.stop_mb):
            return "swap guard off"
        if not self.active:
            return "swap guard idle (no macOS swap reading)"
        parts = [f"warn +{self.warn_mb:g} MB" if self.warn_mb else "", f"stop +{self.stop_mb:g} MB" if self.stop_mb else ""]
        return "swap guard " + " / ".join(p for p in parts if p) + f" (used {self.baseline:.0f} MB at start)"


# ---------------------------------------------------------------- 1.3: swap protection for EVERY model request
# Heavy swapping writes gigabytes to the internal SSD of an Apple Silicon Mac; that SSD is soldered and wears with
# writes. So every request Dirlume sends to a local model (deep scan chat/caption/embeddings, tidy title suggestions,
# stray-file embeddings, LLM analysis, name stems, folder names, ranking) and every sb-para run passes through one
# guard. It is ON by default (settings `swap.enabled`, `swap.warn_mb`, `swap.stop_mb`; TUI: Settings ▸ Swap
# protection). Warn: the model runner is unloaded (recycled) and the run continues. Stop: SwapStop is raised before
# the request, so nothing partial is written; cached answers make a re-run continue where it stopped.



@dataclass
class Protection:
    enabled: bool = True
    warn_mb: float = 512.0
    stop_mb: float = 1024.0
    recycle_every: int = 25
    reader: SwapReader | None = None          # tests inject a fake reader; None = used_swap_mb
    every: float = CHECK_EVERY

    def read(self) -> float | None:
        return (self.reader or used_swap_mb)()

    def label(self) -> str:
        if not self.enabled:
            return "SWAP PROTECTION OFF"
        return f"swap protection on (warn +{self.warn_mb:g} MB · stop +{self.stop_mb:g} MB)"


PROTECTION = Protection()
_lock = threading.RLock()


def configure(enabled: bool | None = None, warn_mb: float | None = None, stop_mb: float | None = None,
              recycle_every: int | None = None, reader: SwapReader | None = None, every: float | None = None) -> Protection:
    with _lock:
        p = PROTECTION
        if enabled is not None:
            p.enabled = bool(enabled)
        if warn_mb is not None:
            p.warn_mb = max(0.0, float(warn_mb))
        if stop_mb is not None:
            p.stop_mb = max(0.0, float(stop_mb))
        if recycle_every is not None:
            p.recycle_every = max(0, int(recycle_every))
        if reader is not None:
            p.reader = reader
        if every is not None:
            p.every = float(every)
        return p


def configure_from_settings(st) -> Protection:
    """Apply settings `swap.*` (a Settings object or a plain dict)."""
    get = st.get if hasattr(st, "get") else (lambda k, d=None: d)
    sw = get("swap") or {}
    return configure(bool(sw.get("enabled", True)), float(sw.get("warn_mb", 512)), float(sw.get("stop_mb", 1024)))


def validate_limits(warn_mb: float, stop_mb: float) -> None:
    if float(warn_mb) < 0 or float(stop_mb) < 0:
        raise ValueError("Swap limits are MB of growth: 0 (off) or a positive number, e.g. warn 512, stop 1024.")
    if warn_mb and stop_mb and float(stop_mb) < float(warn_mb):
        raise ValueError("The stop limit must be at least the warn limit (e.g. warn 512, stop 1024).")


def effective_limits(warn_mb: float | None = None, stop_mb: float | None = None) -> tuple[float, float]:
    """(warn, stop) for a run: explicit values win; otherwise the settings; protection off = (0, 0)."""
    p = PROTECTION
    if not p.enabled and warn_mb is None and stop_mb is None:
        return 0.0, 0.0
    return (p.warn_mb if warn_mb is None else float(warn_mb)), (p.stop_mb if stop_mb is None else float(stop_mb))


def unload_url(url: str, model: str, timeout: float = 30.0) -> bool:
    """Ask the local model server to unload `model` (Ollama keep_alive 0, what `ollama stop` sends). Never raises."""
    if not model or not url:
        return False
    from .localonly import is_local_url
    root = url.split("/v1/")[0].split("/api/")[0].rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    if not is_local_url(root):
        return False
    req = urllib.request.Request(root + "/api/generate", data=_json.dumps({"model": model, "keep_alive": 0}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
        return True
    except urllib.error.HTTPError as exc:
        exc.close()
        return False
    except (OSError, ValueError):
        return False


@dataclass
class GuardedRun:
    """One model-backed operation. before_request() runs before every request it sends."""
    name: str
    warn_mb: float = 512.0
    stop_mb: float = 1024.0
    recycle_every: int = 25
    unload: Callable[[str], bool] | None = None
    managed: bool = False                     # the caller (deep scan chat pass) recycles by itself
    paused: bool = False                      # the caller checks swap itself right now (deep scan chat pass)
    requests: int = 0
    recycles: int = 0
    state: str = "ok"
    events: list[str] = field(default_factory=list)
    guard: SwapGuard | None = None
    last_model: str = ""
    last_url: str = ""
    started: float = field(default_factory=time.monotonic)

    def ensure_guard(self) -> SwapGuard:
        """The baseline is read at the run's first model request (lazily: no swap reading for runs that never call a model)."""
        if self.guard is None:
            every = 0.0 if os.environ.get("DIRLUME_SWAP_SIM") else PROTECTION.every
            self.guard = SwapGuard(self.warn_mb, self.stop_mb, PROTECTION.reader or used_swap_mb, every=every)
        return self.guard

    def _unload(self, model: str) -> bool:
        model = model or self.last_model
        ok = bool(self.unload(model)) if self.unload is not None else unload_url(self.last_url, model)
        if ok:
            self.recycles += 1
        return ok

    def before_request(self, model: str = "", url: str = "") -> None:
        self.last_model = model or self.last_model
        self.last_url = url or self.last_url
        if self.paused:
            g = self.guard
            self.requests += 1
            self.state = "ok" if g is not None and g.active else "off"
            return
        g = self.ensure_guard()
        state = g.check()
        self.state = state
        if state == "stop":
            assert g is not None
            self._unload(model)
            msg = (f"Swap protection stopped '{self.name}': used swap grew by {g.growth:.0f} MB (stop limit {g.stop_mb:g} MB; "
                   f"used {g.last:.0f} MB now, {g.baseline:.0f} MB at the start). Nothing partial was written; answers so far "
                   "are cached, so running it again continues from there.")
            self.events.append(msg)
            raise SwapStop(msg)
        if state == "warn":
            assert g is not None
            self.events.append(f"used swap grew by {g.growth:.0f} MB (warn limit {g.warn_mb:g} MB): model runner recycled")
            self._unload(model)
        if not self.managed and self.recycle_every and self.requests and self.requests % self.recycle_every == 0:
            self._unload(model)
        self.requests += 1

    def finish(self) -> None:
        if self.requests and not self.managed:
            self._unload(self.last_model)

    def live(self) -> dict:
        g = self.guard
        return {"run": self.name, "requests": self.requests, "recycles": self.recycles, "state": self.state,
                "active": bool(g and g.active), "growth_mb": round(g.growth, 1) if g else 0.0,
                "used_mb": None if not g or g.last is None else round(g.last, 1)}


_runs: list[GuardedRun] = []
_adhoc: GuardedRun | None = None
_adhoc_at = 0.0
ADHOC_IDLE = 600.0                           # an ad-hoc run (a request outside any guarded() block) restarts after 10 min idle
HISTORY: list[dict] = []                     # finished runs (counts only), newest last; tests and the TUI read it


@contextmanager
def guarded(name: str, unload: Callable[[str], bool] | None = None, warn_mb: float | None = None,
            stop_mb: float | None = None, recycle_every: int | None = None, managed: bool = False):
    """Wrap one model-backed operation. Protection off (and no explicit limits) = limits 0 = the guard never acts."""
    w, s = effective_limits(warn_mb, stop_mb)
    run = GuardedRun(name, w, s, PROTECTION.recycle_every if recycle_every is None else int(recycle_every), unload, managed)
    with _lock:
        _runs.append(run)
    try:
        yield run
    finally:
        with _lock:
            if run in _runs:
                _runs.remove(run)
            HISTORY.append({"run": name, "requests": run.requests, "recycles": run.recycles, "state": run.state,
                            "events": len(run.events)})
            del HISTORY[:-50]
        try:
            run.finish()
        except Exception:
            pass


def current() -> GuardedRun | None:
    with _lock:
        return _runs[-1] if _runs else None


def before_request(model: str = "", url: str = "") -> GuardedRun:
    """Called by every HTTP request to a model server (llm, cluster embeddings, deep scan, tidy). May raise SwapStop."""
    global _adhoc, _adhoc_at
    run = current()
    if run is None:
        with _lock:
            now = time.monotonic()
            if _adhoc is None or now - _adhoc_at > ADHOC_IDLE:
                w, s = effective_limits()
                _adhoc = GuardedRun("model request", w, s, PROTECTION.recycle_every)
            _adhoc_at = now
            run = _adhoc
    run.before_request(model, url)
    return run


def reset_adhoc() -> None:
    global _adhoc
    with _lock:
        _adhoc = None


def live() -> dict:
    """For the TUI status line: protection settings plus the running guard's used-swap delta."""
    p = PROTECTION
    run = current()
    out = {"enabled": p.enabled, "warn_mb": p.warn_mb, "stop_mb": p.stop_mb, "run": "", "growth_mb": 0.0, "used_mb": None,
           "active": False, "state": "", "requests": 0, "recycles": 0}
    if run is not None:
        out.update(run.live())
    return out


def watch_process(proc: subprocess.Popen, name: str, warn_mb: float | None = None, stop_mb: float | None = None,
                  poll: float = 1.0, max_wait: float | None = None) -> str:
    """Wait for an external process (sb-para) while watching used swap. Returns 'done', 'stopped' (terminated past the
    stop limit) or 'running' (max_wait seconds passed; the caller decides)."""
    w, s = effective_limits(warn_mb, stop_mb)
    end = None if max_wait is None else time.monotonic() + max_wait
    with guarded(name, unload=lambda _m: False, warn_mb=w, stop_mb=s, recycle_every=0, managed=True) as run:
        guard = run.ensure_guard()
        while True:
            try:
                proc.wait(timeout=poll)
                return "done"
            except subprocess.TimeoutExpired:
                pass
            st = guard.check(force=True)
            run.state = st
            if st == "stop":
                run.events.append(f"used swap grew by {guard.growth:.0f} MB: {name} terminated")
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                return "stopped"
            if end is not None and time.monotonic() >= end:
                return "running"
