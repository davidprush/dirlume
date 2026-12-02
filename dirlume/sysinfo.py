"""System memory: total and available RAM on macOS (incl. Apple-silicon unified memory) and Linux.

psutil is used when installed; otherwise macOS uses `sysctl` + `vm_stat` and Linux reads
/proc/meminfo. Every probe is best-effort and never raises.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
from dataclasses import dataclass


@dataclass
class Memory:
    total: int            # bytes
    available: int        # bytes the OS could hand out now (free + reclaimable)
    unified: bool         # Apple silicon: CPU and GPU share this memory
    source: str           # how it was measured
    gpu_budget: int = 0   # bytes a local model may use on the GPU (unified: ~2/3-3/4 of total)

    @property
    def total_gb(self) -> float:
        return self.total / 1024 ** 3

    @property
    def available_gb(self) -> float:
        return self.available / 1024 ** 3


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_vm_stat(text: str) -> int:
    """Available bytes from `vm_stat`: free + inactive + speculative + purgeable pages."""
    m = re.search(r"page size of (\d+) bytes", text)
    page = int(m.group(1)) if m else 4096
    pages = 0
    for key in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
        mm = re.search(re.escape(key) + r":\s+(\d+)", text)
        if mm:
            pages += int(mm.group(1))
    return pages * page


def parse_meminfo(text: str) -> tuple[int, int]:
    vals = {}
    for line in text.splitlines():
        k, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            vals[k.strip()] = int(parts[0]) * 1024
    total = vals.get("MemTotal", 0)
    avail = vals.get("MemAvailable") or (vals.get("MemFree", 0) + vals.get("Cached", 0) + vals.get("Buffers", 0))
    return total, avail


def unified_budget(total: int) -> int:
    """macOS lets Metal wire about 2/3 of RAM up to 36 GB machines and about 3/4 above."""
    return int(total * (0.75 if total > 36 * 1024 ** 3 else 0.67))


def memory() -> Memory:
    system = platform.system()
    unified = system == "Darwin" and platform.machine() == "arm64"
    try:
        import psutil  # optional
        vm = psutil.virtual_memory()
        total, avail = int(vm.total), int(vm.available)
        return Memory(total, avail, unified, "psutil", unified_budget(total) if unified else total)
    except Exception:
        pass
    if system == "Darwin":
        out = _run(["sysctl", "-n", "hw.memsize"]).strip()
        total = int(out) if out.isdigit() else 0
        avail = parse_vm_stat(_run(["vm_stat"]))
        if total:
            return Memory(total, min(avail or total // 2, total), unified, "sysctl + vm_stat",
                          unified_budget(total) if unified else total)
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            total, avail = parse_meminfo(fh.read())
        if total:
            return Memory(total, avail, False, "/proc/meminfo", total)
    except OSError:
        pass
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        avail = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_AVPHYS_PAGES")
        return Memory(total, avail, unified, "sysconf", total)
    except (ValueError, OSError, AttributeError):
        return Memory(0, 0, unified, "unknown", 0)
