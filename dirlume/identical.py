"""1.5: identical files by CONTENT, never by name.

Stages: group by size -> head/tail prefilter (first + last 64 KiB) -> full streaming SHA-256 (1 MB chunks). No model is
involved, memory stays flat. The scan covers the whole chosen scope, independent of partitions; the groups are written to
ROOT/.dirlume/identical/index.json (the local index, mode 600) so the partition's `dupes` part covers every group.

Never read or counted as copies: dataless / iCloud placeholders (SF_DATALESS, .icloud stubs), symlinks, extra hard links
to one inode (same bytes on disk, nothing to reclaim), zero-byte files (listed in the tidy report instead), junk and dot
files, `.dirlume`, version-control internals, bundles (.app, .photoslibrary …), and the copies folder itself.

Project folders (git, package.json, pyproject.toml, …): their files are walked so a copy inside a project can be the
keeper, but they are never moved or deleted. A group whose copies all sit inside project folders is report-only.

Keeper rule (deterministic): outside the copies folder › inside a project folder (it never moves, so it must be the one
that stays) › the cleanest name › the shallowest path › the oldest modification time › the path, alphabetically.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .apply import STATE_DIR
from .scan import placeholder_reason
from .sensitive import FOLDER as SENSITIVE_FOLDER

NOTE = "identical = same SHA-256 content"      # 1.6.5: shown in the review header and the Duplicates dialog
PREFILTER = 64 * 1024
CHUNK = 1 << 20
INDEX_VERSION = 1
LEGACY_FOLDER = "_Duplicates"
MODES = ("consolidate", "trash", "permanent")
MODE_LABEL = {"consolidate": "consolidate into _Duplicates (undoable)", "trash": "delete to the Trash (restorable)",
              "permanent": "PERMANENT delete (no undo)"}
VCS_DIRS = {".git", ".hg", ".svn"}


@dataclass
class Entry:
    rel: str
    name: str
    parent: str
    size: int
    mtime_ns: int
    project: str = ""          # the project folder this file sits in ("" = none)
    copies: bool = False       # inside the copies folder (never walked by default; kept for completeness)


@dataclass
class Group:
    id: str                    # "g" + first 12 hex of the SHA-256
    sha256: str
    size: int
    members: list[str]         # every copy (relative paths), sorted
    keeper: str
    reason: str                # why the keeper stays (shown in the review)
    project: list[str] = field(default_factory=list)   # members inside project folders (never moved or deleted)
    report_only: bool = False  # every copy is inside project folders

    @property
    def extras(self) -> list[str]:
        """The copies that leave (keeper and project files never do)."""
        proj = set(self.project)
        return [m for m in self.members if m != self.keeper and m not in proj]

    @property
    def reclaim(self) -> int:
        return self.size * len(self.extras)


@dataclass
class Result:
    groups: list[Group] = field(default_factory=list)
    counts: dict = field(default_factory=dict)      # placeholders, symlinks, hardlinks, zero_byte, bundles, project_files …
    zero_byte: list[str] = field(default_factory=list)

    def totals(self) -> dict:
        active = [g for g in self.groups if not g.report_only]
        return {"groups": len(active), "extras": sum(len(g.extras) for g in active),
                "bytes": sum(g.reclaim for g in active), "report_only": sum(1 for g in self.groups if g.report_only),
                "files": sum(len(g.members) for g in self.groups), **self.counts}


# ---------------------------------------------------------------- naming quality (keeper rule)
_MARKED = re.compile(r"(\(\d+\)|\[\d+\]|\bcopy\b|\bkopie\b|\bcopie\b|\bduplicate\b)", re.I)
_TRAIL = re.compile(r"([ _-]\d{1,2})$")


def name_score(name: str) -> tuple[int, int, int]:
    """Lower is cleaner: copy markers ((1), copy …) › a bad name by the naming rules › a trailing Finder/clash number."""
    from .tidyname import check_name, split_ext
    stem = split_ext(name)[0]
    return (1 if _MARKED.search(stem) else 0, 1 if check_name(name).bad else 0, 1 if _TRAIL.search(stem) else 0)


def keeper_key(e: Entry) -> tuple:
    return (1 if e.copies else 0, 0 if e.project else 1, name_score(e.name), e.rel.count("/"), e.mtime_ns or 0, e.rel.lower())


_REASONS = ("outside the copies folder", "inside a project folder (never moved, so it stays)", "cleanest name",
            "shallowest path", "oldest", "first by path")


def keeper_reason(best: Entry, others: list[Entry]) -> str:
    if not others:
        return "only copy"
    kb = keeper_key(best)
    ko = min(keeper_key(o) for o in others)
    for i, (a, b) in enumerate(zip(kb, ko, strict=True)):
        if a != b:
            return _REASONS[i]
    return _REASONS[-1]


def choose_keeper(members: list[Entry]) -> tuple[Entry, str]:
    best = min(members, key=keeper_key)
    return best, keeper_reason(best, [m for m in members if m is not best])


# ---------------------------------------------------------------- hashing
def head_tail(path: Path, size: int) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as fh:
        h.update(fh.read(PREFILTER))
        if size > 2 * PREFILTER:
            fh.seek(-PREFILTER, 2)
            h.update(fh.read(PREFILTER))
        elif size > PREFILTER:
            h.update(fh.read())
    return h.hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- walking
def _in_scope(rel: str, only: list[str]) -> bool:
    if not only:
        return True
    low = rel.lower()
    return any(low == o.lower() or low.startswith(o.lower() + "/") for o in only)


def _leads(rel: str, only: list[str]) -> bool:
    if not only:
        return True
    low = rel.lower()
    return any(o.lower() == low or o.lower().startswith(low + "/") or low.startswith(o.lower() + "/") for o in only)


def walk(root: Path, only: list[str] | None = None, depth: int = 0, copies_folder: str = LEGACY_FOLDER,
         units: set[str] | None = None, op=None) -> tuple[list[Entry], dict, list[str]]:
    """Every candidate file in scope (project folders included), the skip counts, and the zero-byte files (not in projects)."""
    from .projects import SKIP_IN_UNIT, detect_units
    from .tidy import BUNDLE_EXT, is_junk
    only = only or []
    if units is None:
        units = {u.rel for u in detect_units(root)}
    counts = {"placeholders": 0, "symlinks": 0, "hardlinks": 0, "zero_byte": 0, "bundles": 0, "project_files": 0}
    out: list[Entry] = []
    zero: list[str] = []
    inodes: dict[tuple[int, int], list[str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        if op is not None:
            op.check()
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        pre = f"{rel_dir}/" if rel_dir else ""
        project = next((u for u in units if rel_dir == u or rel_dir.startswith(u + "/")), "")
        keep = []
        for d in sorted(dirnames):
            rel = pre + d
            p = Path(dirpath) / d
            if d == STATE_DIR or d in VCS_DIRS or p.is_symlink():
                if p.is_symlink():
                    counts["symlinks"] += 1
                continue
            if not rel_dir and d in (copies_folder, SENSITIVE_FOLDER):
                continue
            if project and d in SKIP_IN_UNIT:
                continue
            if not project and d.startswith(".") and rel not in units:
                continue
            ext = d.rpartition(".")[2].lower() if "." in d else ""
            if ext in BUNDLE_EXT and rel not in units:
                counts["bundles"] += 1
                continue
            if not _leads(rel, only):
                continue
            if depth and rel.count("/") + 1 >= depth:     # tidy depth: folders at this level are not walked
                continue
            keep.append(d)
        dirnames[:] = keep
        for n in sorted(filenames):
            rel = pre + n
            if not _in_scope(rel, only):
                continue
            p = Path(dirpath) / n
            try:
                st = p.lstat()
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                counts["symlinks"] += 1
                continue
            if not stat.S_ISREG(st.st_mode) or is_junk(n):
                continue
            if placeholder_reason(n, st):
                counts["placeholders"] += 1
                continue
            if n.startswith("."):
                continue
            if st.st_size == 0:
                counts["zero_byte"] += 1
                if not project:
                    zero.append(rel)
                continue
            if st.st_nlink > 1:
                inodes.setdefault((st.st_dev, st.st_ino), []).append(rel)
            if project:
                counts["project_files"] += 1
            out.append(Entry(rel, n, rel_dir, st.st_size, st.st_mtime_ns, project))
    # hard links: two names of ONE file (no space to reclaim). Every name of such an inode is left alone and counted, so a
    # later run sees exactly the same thing (moving one name would leave the other behind as a "new" copy).
    linked = {r for rels in inodes.values() if len(rels) > 1 for r in rels}
    if linked:
        counts["hardlinks"] = len(linked)
        out = [e for e in out if e.rel not in linked]
    return out, counts, zero


def find(root: Path | str, entries: list[Entry], sha_of=None, op=None) -> list[Group]:
    """Groups of identical files among entries. sha_of(Entry) -> hex lets the caller cache full hashes."""
    root = Path(root)
    sha_of = sha_of or (lambda e: sha256_file(root / e.rel))
    by_size: dict[int, list[Entry]] = defaultdict(list)
    for e in entries:
        if e.size > 0:
            by_size[e.size].append(e)
    groups: list[Group] = []
    for size, same in by_size.items():
        if len(same) < 2:
            continue
        pre: dict[str, list[Entry]] = defaultdict(list)
        for e in same:
            if op is not None:
                op.check()
            try:
                pre[head_tail(root / e.rel, size)].append(e)
            except OSError:
                continue
        for cand in pre.values():
            if len(cand) < 2:
                continue
            full: dict[str, list[Entry]] = defaultdict(list)
            for e in cand:
                if op is not None:
                    op.check()
                try:
                    full[sha_of(e)].append(e)
                except OSError:
                    continue
            for digest, members in full.items():
                if len(members) < 2:
                    continue
                members.sort(key=lambda m: m.rel)
                keep, why = choose_keeper(members)
                proj = [m.rel for m in members if m.project]
                groups.append(Group(id="g" + digest[:12], sha256=digest, size=size, members=[m.rel for m in members],
                                    keeper=keep.rel, reason=why, project=proj, report_only=len(proj) == len(members)))
    groups.sort(key=lambda g: (-g.reclaim, g.keeper.lower()))
    return groups


def scan(root: Path | str, only: list[str] | None = None, depth: int = 0, copies_folder: str = LEGACY_FOLDER,
         sha_of=None, op=None, units: set[str] | None = None) -> Result:
    root = Path(root)
    entries, counts, zero = walk(root, only, depth, copies_folder, units, op)
    groups = find(root, entries, sha_of, op)
    return Result(groups, counts, zero)


# ---------------------------------------------------------------- the local index (.dirlume/identical/index.json)
def index_path(root: Path | str) -> Path:
    return Path(root) / STATE_DIR / "identical" / "index.json"


def save_index(root: Path | str, res: Result, scope: dict) -> Path:
    p = index_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"version": INDEX_VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "scope": scope,
                   "totals": res.totals(), "groups": [asdict(g) for g in res.groups]}, fh, ensure_ascii=False)
    os.replace(tmp, p)
    return p


def load_index(root: Path | str) -> dict | None:
    p = index_path(root)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def confirm_text(n: int) -> str:
    """The exact text a permanent delete must be confirmed with."""
    return f"PERMANENTLY DELETE {int(n)} FILES"
