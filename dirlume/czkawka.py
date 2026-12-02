"""2.0.0-a2 (rules-first step 2): exact duplicates from the external `czkawka_cli` binary (MIT CLI only).

Dirlume calls only `czkawka_cli` (never czkawka_gui, Krokiet or Cedinia, and nothing is vendored or wrapped). Czkawka
finds the groups; Dirlume owns the keeper choice and the plan fields (rulesfirst.py). The command (flags confirmed
against `czkawka_cli dup --help` of 12.0.2):

    czkawka_cli dup -d ROOT -s hash -t BLAKE3 -m 1 -H -N -M -W -T 2 -C OUT.json [-e EXCLUDED_DIR ...]

`-s hash` whole-file hash · `-m 1` every non-empty file (the default skips files under 8 KiB) · `-H` no cache file ·
`-N -M` print nothing (no file names on the console) · `-W` exit 0 when duplicates are found · `-T 2` two threads
(memory stays flat) · `-C` compact JSON written to a temp folder OUTSIDE ROOT, read once and removed · `-e` Dirlume's
own folders. Hard links are ignored by default (one inode = nothing to reclaim), as in identical.py.

Output (12.0.2): `{"<size>": [[{"path", "modified_date", "size", "hash"}, ...], ...]}` with absolute, resolved paths.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

PIN = "12.0.2"
BINARY = "czkawka_cli"
ENV_BIN = "DIRLUME_CZKAWKA"
EXTRA_DIRS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")
INSTALL_HINT = (f"Install czkawka_cli {PIN} (MIT CLI; Dirlume never uses Krokiet or the GUI): `brew install czkawka` "
                "(Dirlume calls only its czkawka_cli), or without sudo: download mac_czkawka_cli_arm64 from "
                f"https://github.com/qarmin/czkawka/releases/tag/{PIN}, save it as ~/.local/bin/czkawka_cli and "
                "`chmod +x` it. Or point $DIRLUME_CZKAWKA at the binary. Then run the same command again.")
FLAGS = ("-s", "hash", "-t", "BLAKE3", "-m", "1", "-H", "-N", "-M", "-W", "-T", "2")
_VERSION = re.compile(r"czkawka\D*(\d+\.\d+\.\d+)", re.I)


class CzkawkaMissing(FileNotFoundError):
    """czkawka_cli is not installed (or not on PATH); the message says what to type next."""


class CzkawkaError(RuntimeError):
    """czkawka_cli ran but failed or wrote output Dirlume cannot read (no file names in the message)."""


@dataclass
class RawGroup:
    """One Czkawka duplicate group: the BLAKE3 hash Czkawka printed, the size, and the members relative to ROOT."""
    hash: str
    size: int
    members: list[str] = field(default_factory=list)


def find_binary(explicit: str | None = None) -> str:
    """The czkawka_cli to run: explicit path, else $DIRLUME_CZKAWKA, else PATH, else the usual install folders.
    Only a binary named czkawka_cli* is accepted (never czkawka_gui, krokiet or cedinia)."""
    cand = explicit or os.environ.get(ENV_BIN) or shutil.which(BINARY) or ""
    if not cand:
        for d in EXTRA_DIRS:
            p = Path(d).expanduser() / BINARY
            if p.is_file() and os.access(p, os.X_OK):
                cand = str(p)
                break
    if not cand:
        raise CzkawkaMissing(f"czkawka_cli was not found on PATH. {INSTALL_HINT}")
    name = Path(cand).name.lower()
    if not name.startswith(BINARY):
        raise CzkawkaMissing(f"Dirlume only runs czkawka_cli (got {Path(cand).name!r}; never czkawka_gui, Krokiet or "
                             f"Cedinia). {INSTALL_HINT}")
    if not (Path(cand).is_file() and os.access(cand, os.X_OK)):
        raise CzkawkaMissing(f"czkawka_cli at {cand} is missing or not executable. {INSTALL_HINT}")
    return cand


def version(binary: str) -> str:
    """`czkawka_cli --version` as X.Y.Z ("" when it cannot be read)."""
    try:
        r = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = _VERSION.search(r.stdout or "") or _VERSION.search(r.stderr or "")
    return m.group(1) if m else ""


def command(binary: str, root: Path, out_json: Path, exclude: list[str] | tuple[str, ...] = ()) -> list[str]:
    cmd = [binary, "dup", "-d", str(root), *FLAGS, "-C", str(out_json)]
    if exclude:
        cmd += ["-e", *[str(e) for e in exclude]]
    return cmd


def _rel(path: str, root_real: str) -> str | None:
    real = os.path.realpath(path)
    rel = os.path.relpath(real, root_real)
    if rel == "." or rel.startswith(".." + os.sep) or rel == ".." or os.path.isabs(rel):
        return None
    return Path(rel).as_posix()


def parse(data: object, root: Path | str) -> list[RawGroup]:
    """Czkawka's JSON (dict keyed by size, each a list of groups; a bare list of groups is accepted too) -> RawGroups
    with members relative to ROOT (paths outside ROOT are dropped). Groups with fewer than 2 members are dropped."""
    root_real = os.path.realpath(str(root))
    if isinstance(data, dict):
        raw_groups = [g for groups in data.values() if isinstance(groups, list) for g in groups]
    elif isinstance(data, list):
        raw_groups = list(data)
    else:
        raise CzkawkaError("czkawka_cli wrote JSON Dirlume cannot read (expected groups of files).")
    out: list[RawGroup] = []
    for g in raw_groups:
        if not isinstance(g, list):
            continue
        members: list[str] = []
        digest, size = "", 0
        for e in g:
            if not isinstance(e, dict) or "path" not in e:
                continue
            rel = _rel(str(e["path"]), root_real)
            if rel is None:
                continue
            members.append(rel)
            digest = digest or str(e.get("hash") or "")
            size = size or int(e.get("size") or 0)
        members = sorted(set(members))
        if len(members) >= 2:
            out.append(RawGroup(digest, size, members))
    out.sort(key=lambda g: (g.members[0], g.hash))
    return out


def run(root: Path | str, binary: str | None = None, exclude: list[str] | tuple[str, ...] = (), timeout: float = 1800.0
        ) -> tuple[list[RawGroup], dict]:
    """Run czkawka_cli on ROOT (read-only) and parse its groups. Returns (groups, info) where info holds the binary
    path, its version and the exact argv shape (no file names)."""
    exe = find_binary(binary)
    ver = version(exe)
    rootp = Path(os.path.realpath(str(root)))
    tmp = Path(tempfile.mkdtemp(prefix="dirlume-czkawka-"))
    try:
        if tmp.resolve() == rootp or rootp in tmp.resolve().parents:
            raise CzkawkaError("The temporary output folder would be inside the folder being organised; set TMPDIR elsewhere.")
        out = tmp / "dupes.json"
        excl = [str(rootp / e) for e in exclude if (rootp / e).is_dir()]
        cmd = command(exe, rootp, out, excl)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False, cwd=str(tmp))
        except subprocess.TimeoutExpired as exc:
            raise CzkawkaError(f"czkawka_cli did not finish within {int(timeout)} s; nothing was proposed.") from exc
        except OSError as exc:
            raise CzkawkaMissing(f"czkawka_cli could not be started ({exc.strerror}). {INSTALL_HINT}") from exc
        if r.returncode != 0:
            raise CzkawkaError(f"czkawka_cli exited with status {r.returncode}; nothing was proposed. Try the same command "
                               "again; if it keeps failing, run `czkawka_cli dup --help` to check the install.")
        if not out.is_file():           # 12.0.2 writes no file when it found no duplicates in some cases
            data: object = {}
        else:
            try:
                data = json.loads(out.read_text(encoding="utf-8") or "{}")
            except ValueError as exc:
                raise CzkawkaError("czkawka_cli wrote JSON Dirlume cannot read; nothing was proposed.") from exc
        groups = parse(data, rootp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    shape = [Path(exe).name, "dup", "-d", "ROOT", *FLAGS, "-C", "TMP/dupes.json"] + (["-e", f"<{len(excl)} own folders>"] if excl else [])
    return groups, {"binary": exe, "version": ver, "pinned": PIN, "argv": " ".join(shape)}
