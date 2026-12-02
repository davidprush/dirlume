"""Optional sb-para adapter (1.2.1) using sb-para's real subcommands only:

    sb-para propose        sb-para list        sb-para apply N        sb-para pull        sb-para cleanup

No invented flags: everything else (extra flags per subcommand, environment variable names, the
executable path) is user-configured in settings `sbpara.*` or on the command line.

Safety
  * `apply`, `pull` and `cleanup` change things, so they need explicit approval: the hand-off manifest
    hash (`--approve`). `propose` and `list` only read/prepare.
  * remote: a value containing ':' means SSH (host:path). The default is a LOCAL staging path with no
    colon, so pull stays on this machine; an SSH remote is refused unless `sbpara.allow_ssh` is true.
  * staging is a user-entered local folder, mode 700, never ~/Desktop or iCloud Drive, never inside the
    scanned folder or the vault.
  * the child process never gets XAI_API_KEY.
Tests use a fake sb-para that implements this CLI; nothing here touches a real vault.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from .models import DEFAULT_TIMEOUT, snap_timeout
from .paths import check_path

COMMANDS = ("propose", "list", "apply", "pull", "cleanup")
WRITES = frozenset({"apply", "pull", "cleanup"})
DEFAULT_ENV = {"SB_PARA_STAGING": "{staging}", "SB_PARA_REMOTE": "{remote}"}


@dataclass
class SbParaConfig:
    path: str = ""                       # sb-para executable; "" = `sb-para` on PATH
    staging: str = ""                    # local staging folder; "" = <cache>/sb-para-staging
    remote: str = ""                     # "" = the local staging path (no colon: never SSH)
    allow_ssh: bool = False
    args: dict[str, list[str]] = field(default_factory=dict)   # extra flags per subcommand, e.g. {"pull": ["--into", "{staging}"]}
    env: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ENV))
    timeout: int = DEFAULT_TIMEOUT       # 60 | 180 | 300 | 600 s

    @classmethod
    def from_dict(cls, d: dict | None) -> SbParaConfig:
        d = d or {}
        cfg = cls()
        cfg.path = str(d.get("path") or "")
        cfg.staging = str(d.get("staging") or "")
        cfg.remote = str(d.get("remote") or "")
        cfg.allow_ssh = bool(d.get("allow_ssh", False))
        if isinstance(d.get("args"), dict):  # 1.2.0's guessed list form (--manifest/--dry-run) is dropped
            cfg.args = {k: [str(a) for a in v] for k, v in d["args"].items() if k in COMMANDS and isinstance(v, list)}
        if isinstance(d.get("env"), dict):
            cfg.env = {str(k): str(v) for k, v in d["env"].items() if str(k) != "XAI_API_KEY"}
        cfg.timeout = snap_timeout(d.get("timeout", DEFAULT_TIMEOUT))
        return cfg

    def executable(self) -> str | None:
        if self.path:
            p = Path(self.path).expanduser()
            return str(p) if p.is_file() and os.access(p, os.X_OK) else None
        return shutil.which("sb-para")

    def staging_root(self) -> Path:
        if self.staging.strip():
            return Path(self.staging).expanduser()
        from .settings import cache_dir
        return cache_dir() / "sb-para-staging"

    def remote_value(self) -> str:
        return self.remote.strip() or str(self.staging_root().expanduser().resolve())

    def is_ssh(self) -> bool:
        return ":" in self.remote_value()


@dataclass
class SbResult:
    command: str
    argv0: str
    returncode: int
    output_tail: str = ""                # sb-para's own last lines (local terminal only, never in reports)

    def line(self) -> str:
        return f"sb-para {self.command}: exit {self.returncode}"


def argv(cfg: SbParaConfig, command: str, n: int | None = None, avoid: list[str] | None = None) -> tuple[list[str], dict[str, str], Path]:
    """The exact command line, environment additions and working folder (validated, nothing run)."""
    if command not in COMMANDS:
        raise ValueError(f"Unknown sb-para command {command!r}: use one of {', '.join(COMMANDS)}.")
    if command == "apply":
        if n is None or int(n) < 1:
            raise ValueError("sb-para apply needs a proposal number N (see `sb-para list`).")
    elif n is not None:
        raise ValueError(f"sb-para {command} takes no number.")
    exe = cfg.executable()
    if not exe:
        raise FileNotFoundError("sb-para not found. Type its path in settings (sbpara.path) or put it on PATH.")
    staging = check_path(cfg.staging_root(), "staging", avoid=avoid or [])
    assert staging is not None
    remote = cfg.remote_value()
    if ":" in remote and not cfg.allow_ssh:
        raise PermissionError("The sb-para remote contains ':' — that means SSH to another computer. Refused by default; "
                              "leave remote empty for a local staging path, or set sbpara.allow_ssh=true deliberately.")
    subs = {"{staging}": str(staging), "{remote}": remote}

    def fill(v: str) -> str:
        for k, val in subs.items():
            v = v.replace(k, val)
        return v
    args = [exe, command] + ([str(int(n))] if command == "apply" and n is not None else []) + [fill(a) for a in cfg.args.get(command, [])]
    env = {k: fill(v) for k, v in cfg.env.items() if k != "XAI_API_KEY"}
    return args, env, staging


def run(cfg: SbParaConfig, command: str, n: int | None = None, approved: bool = False, avoid: list[str] | None = None) -> SbResult:
    """Run one sb-para subcommand. Write commands (apply, pull, cleanup) require approved=True."""
    if command in WRITES and not approved:
        raise PermissionError(f"sb-para {command} changes files, so it needs explicit approval "
                              "(--approve with the hand-off manifest hash). Nothing was run.")
    args, extra, staging = argv(cfg, command, n, avoid)
    staging.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(staging, 0o700)
    env = {k: v for k, v in os.environ.items() if k != "XAI_API_KEY"}
    env.update(extra)
    # 1.3: sb-para may run local models itself, so the run is watched by swap protection (on by default): past the stop
    # limit it is terminated (exit 4 reported) — it never gets the chance to swap the Mac's SSD to death.
    import tempfile

    from . import memguard
    try:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as out:
            proc = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT, text=True, env=env, cwd=staging)
            deadline = time.monotonic() + cfg.timeout
            state = "done"
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    proc.kill()
                    proc.wait()
                    return SbResult(command, Path(args[0]).name, -1, f"timed out after {cfg.timeout // 60} min")
                state = memguard.watch_process(proc, f"sb-para {command}", poll=min(1.0, max(0.05, left)), max_wait=left)
                if state != "running":
                    break
            out.seek(0)
            tail = "\n".join(out.read().splitlines()[-8:])
        if state == "stopped":
            return SbResult(command, Path(args[0]).name, memguard.SWAP_STOP_EXIT,
                            (tail + "\n" if tail else "") + "STOPPED by swap protection: used swap grew past the stop limit; "
                            "sb-para was terminated. Let swap settle (sysctl vm.swapusage), then run it again.")
        return SbResult(command, Path(args[0]).name, int(proc.returncode or 0), tail)
    except OSError as exc:
        return SbResult(command, Path(args[0]).name, -1, f"could not run ({type(exc).__name__})")
