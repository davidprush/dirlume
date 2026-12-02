"""Recursive scan of a root folder into a tree model."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import sqlite3
import stat as _stat
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .extract import extract
from .ops import Cancelled, Operation, Tracker

DEFAULT_SKIP_DIRS = [
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox",
    ".mypy_cache", ".pytest_cache", ".next", "dist", "build", "target", ".idea",
    ".vscode", ".dirlume", ".Trash", ".cache", "_Sensitive_Data", "_Duplicates", ".obsidian",
]
OWN_DIRS = (".dirlume", "_Duplicates", "_Sensitive_Data")   # 1.6.8: Dirlume's own output, never scanned by default
NEVER_SCAN = (".obsidian",)   # 1.6.9: an Obsidian vault's own settings/plugins: never scanned or extracted, even with hidden on
DEFAULT_SKIP_FILES = [".DS_Store", "Thumbs.db", "desktop.ini", "*.dirlume.json"]


@dataclass
class ScanConfig:
    skip_dirs: list[str] = field(default_factory=lambda: list(DEFAULT_SKIP_DIRS))
    skip_files: list[str] = field(default_factory=lambda: list(DEFAULT_SKIP_FILES))
    include_hidden: bool = False
    max_files: int | None = None  # None = unlimited
    extract_content: bool = True
    ignore: list[str] = field(default_factory=list)   # gitignore-style globs on the relative path
    workers: int = 0                                  # 0 = auto (min(8, cpu))
    cache: bool = True
    include_own: bool = False                         # 1.6.8: also scan _Duplicates / _Sensitive_Data / .dirlume

    def ignored(self, rel: str, is_dir: bool = False) -> bool:
        name = rel.rpartition("/")[2]
        for pat in self.ignore:
            pat = pat.strip()
            if not pat or pat.startswith("#"):
                continue
            if pat.endswith("/"):
                if not is_dir:
                    continue
                pat = pat[:-1]
            anchored = pat.startswith("/")
            pat = pat.lstrip("/")
            if "/" in pat or anchored:
                if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat + "/*"):
                    return True
            elif fnmatch.fnmatch(name, pat):
                return True
        return False

    def skip_dir(self, name: str) -> bool:
        if name in OWN_DIRS and not self.include_own:    # even when an older saved skip list lacks them
            return True
        if name in NEVER_SCAN:                           # 1.6.9: whatever the skip list or Include hidden say
            return True
        if not self.include_hidden and name.startswith("."):
            return True
        return any(fnmatch.fnmatch(name, pat) for pat in self.skip_dirs)

    def skip_file(self, name: str) -> bool:
        if not self.include_hidden and name.startswith("."):
            return True
        return any(fnmatch.fnmatch(name, pat) for pat in self.skip_files)


@dataclass
class FileNode:
    id: str
    rel: str
    name: str
    ext: str
    size: int
    mtime: str
    excerpt: str = ""
    meta: dict = field(default_factory=dict)
    mtime_ns: int = 0

    @property
    def parent(self) -> str:
        return self.rel.rpartition("/")[0]


@dataclass
class Tree:
    root: str
    files: list[FileNode] = field(default_factory=list)
    dirs: list[str] = field(default_factory=list)  # every directory rel path (incl. empty)
    note: str = ""
    skipped: int = 0
    stats: dict = field(default_factory=dict)

    def by_id(self) -> dict[str, FileNode]:
        return {f.id: f for f in self.files}

    def children(self) -> dict[str, list[str]]:
        """Map dir rel -> child names (dirs then files). Root is ''."""
        out: dict[str, list[str]] = {"": []}
        for d in sorted(self.dirs):
            out.setdefault(d, [])
            parent = d.rpartition("/")[0]
            out.setdefault(parent, []).append(d)
        for f in self.files:
            out.setdefault(f.parent, []).append(f.rel)
        return out

    def to_dict(self) -> dict:
        return {"root": self.root, "files": [asdict(f) for f in self.files], "dirs": self.dirs,
                "note": self.note, "skipped": self.skipped, "stats": self.stats}

    @classmethod
    def from_dict(cls, d: dict) -> Tree:
        known = set(FileNode.__dataclass_fields__)
        return cls(root=d["root"], files=[FileNode(**{k: v for k, v in f.items() if k in known}) for f in d.get("files", [])],
                   dirs=list(d.get("dirs", [])), note=d.get("note", ""), skipped=d.get("skipped", 0),
                   stats=dict(d.get("stats") or {}))


IGNORE_FILE = ".dirlumeignore"
SF_DATALESS = 0x40000000  # macOS st_flags bit: iCloud "dataless" file whose bytes are not on disk


def placeholder_reason(name: str, st) -> str:
    """Why a file is a cloud placeholder that must not be read ('' = fully local).

    Reading a placeholder would make macOS download it (or fail), so Dirlume never opens one:
    `.Name.icloud` stubs, files flagged SF_DATALESS, and non-empty files with no allocated blocks."""
    if name.startswith(".") and name.endswith(".icloud"):
        return "icloud-stub"
    if getattr(st, "st_flags", 0) & SF_DATALESS:
        return "dataless"
    if st.st_size > 0 and getattr(st, "st_blocks", 1) == 0:
        return "dataless"
    return ""


class ExtractCache:
    """Extracted text/metadata keyed by (absolute path, size, mtime_ns) in one SQLite file.
    Used from the scanning thread only; extraction workers never touch it."""

    def __init__(self, path: Path | None):
        self.db: sqlite3.Connection | None = None
        self.hits = self.misses = 0
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(str(path), check_same_thread=False)
            self.db.execute("CREATE TABLE IF NOT EXISTS x (k TEXT PRIMARY KEY, excerpt TEXT, meta TEXT, used REAL)")
        except (OSError, sqlite3.Error):
            self.db = None

    @staticmethod
    def key(path: Path, size: int, mtime_ns: int) -> str:
        return hashlib.blake2b(f"{path}\0{size}\0{mtime_ns}".encode("utf-8", "surrogateescape"), digest_size=16).hexdigest()

    def get_many(self, keys: list[str]) -> dict[str, tuple[str, dict]]:
        out: dict[str, tuple[str, dict]] = {}
        if not self.db or not keys:
            return out
        try:
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                q = f"SELECT k, excerpt, meta FROM x WHERE k IN ({','.join('?' * len(chunk))})"
                for k, ex, meta in self.db.execute(q, chunk):
                    out[k] = (ex, json.loads(meta))
        except (sqlite3.Error, ValueError):
            return {}
        return out

    def put_many(self, rows: list[tuple[str, str, dict]]) -> None:
        if not self.db or not rows:
            return
        try:
            now = time.time()
            self.db.executemany("INSERT OR REPLACE INTO x VALUES (?, ?, ?, ?)",
                                [(k, ex, json.dumps(meta, default=str), now) for k, ex, meta in rows])
            self.db.commit()
        except sqlite3.Error:
            pass

    def close(self) -> None:
        if self.db:
            self.db.close()
            self.db = None


def default_cache_path() -> Path:
    from .settings import cache_dir

    return cache_dir() / "extract.sqlite"


def read_ignore_file(root: Path) -> list[str]:
    try:
        return [ln.strip() for ln in (root / IGNORE_FILE).read_text(encoding="utf-8").splitlines() if ln.strip()]
    except (OSError, UnicodeDecodeError):
        return []


def scan(root: Path | str, config: ScanConfig | None = None,
         progress: Callable[[int, str], None] | None = None, tracker: Tracker | None = None,
         op: Operation | None = None, previous: Tree | None = None, cache_path: Path | None = None) -> Tree:
    """Walk root (never following symlinks), then extract content in parallel.

    previous: an earlier Tree of the same root; unchanged files (same size and mtime_ns)
    reuse its excerpt/meta (incremental rescan). The extract cache does the same across runs."""
    config = config or ScanConfig()
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"{root} is not a folder")
    t0 = time.perf_counter()
    ignore = list(config.ignore) + read_ignore_file(root)
    cfg_ignore = ScanConfig(ignore=ignore)
    tracker = tracker or Tracker()
    own_op = op is None
    op = op or tracker.start("scan")
    tracker.phase(op, "walking")
    files: list[FileNode] = []
    dirs: list[str] = []
    skipped = blocked = links = ignored = stubs = placeholders = 0
    paths: list[Path] = []

    def onerror(err: OSError) -> None:
        nonlocal blocked
        blocked += 1
        tracker.warn(f"cannot read {getattr(err, 'filename', '?')}: {err.strerror or err}")

    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=onerror):
            op.check()
            here = Path(dirpath)
            keep = []
            for name in sorted(dirnames):
                p = here / name
                rel = p.relative_to(root).as_posix()
                if config.skip_dir(name) or cfg_ignore.ignored(rel, True):
                    ignored += 1
                    continue
                if p.is_symlink():
                    links += 1
                    continue
                keep.append(name)
                dirs.append(rel)
            dirnames[:] = keep
            for name in sorted(filenames):
                if name.startswith(".") and name.endswith(".icloud"):
                    stubs += 1  # iCloud placeholder of a file that is not downloaded: never read, reported
                    continue
                if config.skip_file(name) or name == IGNORE_FILE:
                    continue
                path = here / name
                rel = path.relative_to(root).as_posix()
                if cfg_ignore.ignored(rel):
                    ignored += 1
                    continue
                try:
                    lst = path.lstat()
                except OSError as exc:
                    blocked += 1
                    tracker.warn(f"cannot stat {rel}: {exc.strerror or exc}")
                    continue
                if _stat.S_ISLNK(lst.st_mode):
                    links += 1
                    if not path.exists():
                        tracker.warn(f"broken symlink left alone: {rel}")
                    continue
                if not _stat.S_ISREG(lst.st_mode):
                    continue
                if config.max_files is not None and len(files) >= config.max_files:
                    skipped += 1
                    continue
                ext = path.suffix.lower().lstrip(".") if "." in name.lstrip(".") else ""
                files.append(FileNode(id="", rel=rel, name=name, ext=ext, size=lst.st_size,
                                      mtime=datetime.fromtimestamp(lst.st_mtime).strftime("%Y-%m-%d"),
                                      mtime_ns=lst.st_mtime_ns))
                why = placeholder_reason(name, lst)
                if why:
                    files[-1].meta = {"placeholder": why}
                    placeholders += 1
                paths.append(path)
                tracker.step(op, rel)
                if progress and len(files) % 250 == 0:
                    progress(len(files), rel)
        walk_s = time.perf_counter() - t0

        # --- extraction: previous tree, then cache, then parallel workers
        t1 = time.perf_counter()
        reused = cached = 0
        cache = ExtractCache((cache_path or default_cache_path()) if config.cache and config.extract_content else None)
        try:
            if config.extract_content:
                prev = {f.rel: f for f in previous.files} if previous and previous.root == str(root) else {}
                todo: list[int] = []
                keys = [ExtractCache.key(p, f.size, f.mtime_ns) for p, f in zip(paths, files, strict=True)]
                hit = cache.get_many(keys) if cache.db else {}
                for i, f in enumerate(files):
                    if f.meta.get("placeholder"):
                        continue  # never open a cloud placeholder (it would trigger a download)
                    pf = prev.get(f.rel)
                    if pf and pf.size == f.size and pf.mtime_ns == f.mtime_ns and pf.mtime_ns:
                        f.excerpt, f.meta = pf.excerpt, dict(pf.meta)
                        reused += 1
                    elif keys[i] in hit:
                        f.excerpt, f.meta = hit[keys[i]]
                        cached += 1
                    else:
                        todo.append(i)
                tracker.phase(op, "extracting", len(files))
                op.done = len(files) - len(todo)
                workers = config.workers or min(8, (os.cpu_count() or 2))
                fresh: list[tuple[str, str, dict]] = []

                def work(i: int) -> tuple[int, str, dict]:
                    if op.cancelled:
                        return i, "", {}
                    try:
                        ex, meta = extract(paths[i], files[i].ext, files[i].size)
                    except Exception as exc:
                        ex, meta = "", {"error": f"{type(exc).__name__}: {exc}"[:200]}
                    return i, ex, meta

                if todo:
                    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="dirlume-extract") as pool:
                        for i, ex, meta in pool.map(work, todo, chunksize=8):
                            files[i].excerpt, files[i].meta = ex, meta
                            if not op.cancelled:
                                fresh.append((keys[i], ex, meta))
                            if meta.get("error"):
                                tracker.warn(f"extract {files[i].rel}: {meta['error']}")
                            elif meta.get("encrypted"):       # 1.6.8: not a failure; name + metadata still classify it
                                tracker.log("info", f"extract {files[i].rel}: encrypted, content skipped")
                            tracker.step(op, files[i].rel)
                            if progress and op.done % 100 == 0:
                                progress(op.done, files[i].rel)
                op.check()
                cache.put_many(fresh)
        finally:
            cache.close()
        extract_s = time.perf_counter() - t1
    except Cancelled:
        if own_op:
            tracker.finish(op, "cancelled")
        raise
    files.sort(key=lambda f: f.rel.lower())
    for i, f in enumerate(files, 1):
        f.id = f"f{i}"
    note = f"Scanned {len(files)} files in {len(dirs)} folders."
    if skipped:
        note += f" {skipped} left out after max_files={config.max_files}."
    if blocked:
        note += f" {blocked} could not be opened."
    if links:
        note += f" {links} symlinks left alone."
    if placeholders or stubs:
        note += f" {placeholders + stubs} cloud placeholders not downloaded: listed, never read."
    stats = {"walk_s": round(walk_s, 3), "extract_s": round(extract_s, 3), "files": len(files), "dirs": len(dirs),
             "reused": reused, "cached": cached, "extracted": len(files) - reused - cached - placeholders if config.extract_content else 0,
             "blocked": blocked, "symlinks": links, "ignored": ignored, "icloud_stubs": stubs, "placeholders": placeholders}
    if own_op:
        tracker.finish(op, "done", note)
    return Tree(root=str(root), files=files, dirs=sorted(dirs), note=note, skipped=skipped, stats=stats)



def format_bytes(size: int) -> str:
    n = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{size} B"
