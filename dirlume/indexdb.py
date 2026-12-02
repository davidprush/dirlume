"""2.0.0-a1 (rules-first step 1): a content-hashing SQLite index of a folder.

One walk of ROOT (the scanner's skip lists, `.dirlumeignore`, `.obsidian` never descended into, Dirlume's own folders
skipped, symlinks recorded and never followed, iCloud placeholders never read, ~/Desktop refused) into
`{cache_dir()}/indexes/<sha256(resolved root)>.sqlite` (override: --index PATH or $DIRLUME_INDEX). Nothing is written
under ROOT. File bytes are read only by the hasher (`review.sha256_file`: SHA-256 in 1 MiB streamed chunks): no
excerpts, no extraction, no model calls. Kinds come from the extension only; `sensitive_hint` from the name only.

Incremental rule: when `dev, ino, size, mtime_ns` all match the previous row of the same `rel`, its sha256 is reused
and the bytes are not read again. A renamed file is a new `rel` and is hashed again (no matching by inode: simple and
safe; the old `rel` disappears from the index). `meta.completed_at` is set only when a scan finished cleanly; a scan that
finds it empty says it resumed an unfinished scan (hashes already written are reused by the same rule).
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import sqlite3
import stat as _stat
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .paths import PathRefused, check_path
from .review import sha256_file
from .scan import IGNORE_FILE, NEVER_SCAN, OWN_DIRS, ScanConfig, placeholder_reason, read_ignore_file
from .sensitive import best, name_hits
from .settings import cache_dir

SCHEMA_VERSION = 1
ENV_INDEX = "DIRLUME_INDEX"
DEFAULT_MAX_FILES = 200000
BATCH = 500
REQUIRED_META = ("schema_version", "hash_algo", "root", "created_at", "completed_at", "tool_version",
                 "files", "dirs", "skipped", "hashed", "errors", "bytes_hashed")
COLUMNS = ("id", "rel", "name", "ext", "kind", "is_dir", "size", "mtime_ns", "birthtime_ns", "mode", "dev", "ino",
           "sha256", "skip_reason", "sensitive_hint", "first_seen", "last_seen")
KINDS = ("document", "spreadsheet", "presentation", "image", "audio", "video", "archive", "code", "dir", "other")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
  id            INTEGER PRIMARY KEY,
  rel           TEXT    NOT NULL UNIQUE,
  name          TEXT    NOT NULL,
  ext           TEXT    NOT NULL,
  kind          TEXT    NOT NULL,
  is_dir        INTEGER NOT NULL,
  size          INTEGER NOT NULL,
  mtime_ns      INTEGER NOT NULL,
  birthtime_ns  INTEGER NOT NULL,
  mode          INTEGER NOT NULL,
  dev           INTEGER NOT NULL,
  ino           INTEGER NOT NULL,
  sha256        TEXT,
  skip_reason   TEXT,
  sensitive_hint TEXT,
  first_seen    TEXT    NOT NULL,
  last_seen     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS files_sha256 ON files(sha256);
CREATE INDEX IF NOT EXISTS files_kind   ON files(kind);
CREATE INDEX IF NOT EXISTS files_ext    ON files(ext);
"""

# Extension -> kind. The data table wins; `mimetypes` decides the rest; anything unknown is 'other'.
KIND_MAP: dict[str, str] = {}
for _kind, _exts in {
    "document": "pdf doc docx odt rtf txt md markdown rst tex pages epub mobi org log nfo",
    "spreadsheet": "xls xlsx xlsm ods csv tsv numbers",
    "presentation": "ppt pptx pps ppsx odp key",
    "image": "jpg jpeg png gif bmp tif tiff webp heic heif svg ico raw cr2 cr3 nef arw dng psd ai eps",
    "audio": "mp3 m4a aac wav flac ogg oga opus aif aiff wma mid midi caf",
    "video": "mp4 m4v mov avi mkv webm wmv flv mpg mpeg 3gp mts",
    "archive": "zip tar gz tgz bz2 tbz xz txz 7z rar dmg iso pkg zst lz lzma cab jar",
    "code": "py pyi ipynb js mjs cjs ts tsx jsx java kt swift c h cc cpp hpp cs go rs rb php sh bash zsh fish ps1 sql "
            "r pl lua dart html htm css scss sass less json yaml yml toml ini cfg xml plist vue svelte",
}.items():
    for _e in _exts.split():
        KIND_MAP[_e] = _kind
_MIME_KIND = {"image": "image", "audio": "audio", "video": "video"}


def kind_for(ext: str, is_dir: bool = False) -> str:
    """The kind of a file from its extension only (lowercase, no dot)."""
    if is_dir:
        return "dir"
    ext = ext.lower().lstrip(".")
    if not ext:
        return "other"
    if ext in KIND_MAP:
        return KIND_MAP[ext]
    mime, _ = mimetypes.guess_type(f"x.{ext}", strict=False)
    if mime:
        top, _, sub = mime.partition("/")
        if top in _MIME_KIND:
            return _MIME_KIND[top]
        if top == "text":
            return "document"
        if "zip" in sub or "compressed" in sub or "tar" in sub:
            return "archive"
    return "other"


def ext_of(name: str) -> str:
    return name.rpartition(".")[2].lower() if "." in name.lstrip(".") else ""


def fingerprint(root: Path | str) -> str:
    return hashlib.sha256(str(Path(root).expanduser().resolve()).encode("utf-8", "surrogateescape")).hexdigest()


def default_index_path(root: Path | str) -> Path:
    return cache_dir() / "indexes" / f"{fingerprint(root)}.sqlite"


def index_path_for(root: Path | str, override: str | os.PathLike | None = None) -> Path:
    """--index PATH, else $DIRLUME_INDEX, else the per-root default. Never inside ROOT, never on ~/Desktop."""
    raw = override or os.environ.get(ENV_INDEX) or ""
    p = Path(raw).expanduser().resolve() if raw else default_index_path(root)
    r = Path(root).expanduser().resolve()
    if p == r or r in p.parents:
        raise PathRefused("The index file must be outside the folder being indexed (Dirlume never writes into it). "
                          f"Drop --index / ${ENV_INDEX} to use {default_index_path(root)}.")
    check_path(str(p), "index file")      # ~/Desktop and iCloud placeholders refused, as for every path
    return p


def connect(path: Path, timeout: float = 30.0) -> sqlite3.Connection:
    """A connection that waits for a writer instead of failing (WAL: readers never block the writer)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=timeout)
    db.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
    try:
        db.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass
    return db


def ensure_schema(db: sqlite3.Connection) -> None:
    ver = db.execute("PRAGMA user_version").fetchone()[0]
    if ver not in (0, SCHEMA_VERSION):
        raise ValueError(f"index schema version {ver} is not supported by Dirlume {__version__} (want {SCHEMA_VERSION}); "
                         "delete the index file or pass --index NEW_PATH")
    db.executescript(SCHEMA)
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    db.commit()


def read_meta(path: Path) -> dict[str, str]:
    db = connect(path)
    try:
        return dict(db.execute("SELECT key, value FROM meta"))
    finally:
        db.close()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _birthtime_ns(st: os.stat_result) -> int:
    ns = getattr(st, "st_birthtime_ns", None)
    if ns:
        return int(ns)
    bt = getattr(st, "st_birthtime", None)
    return int(bt * 1_000_000_000) if bt else 0


class IndexLimit(ValueError):
    """More files under ROOT than scan.max_files allows (a hard cap; the index is left unfinished)."""


@dataclass
class IndexSummary:
    root: str
    index: str
    files: int = 0
    dirs: int = 0
    hashed: int = 0
    reused: int = 0
    errors: int = 0
    bytes_hashed: int = 0
    removed: int = 0
    elapsed_s: float = 0.0
    skipped: Counter = field(default_factory=Counter)
    mode: str = "fresh"           # fresh | incremental | resumed

    def lines(self) -> list[str]:
        """Counts only: never a file name from ROOT."""
        skipped = ", ".join(f"{k} {v}" for k, v in sorted(self.skipped.items())) or "none"
        how = {"fresh": "new index",
               "incremental": "incremental (unchanged files reused, not reread)",
               "resumed": "resumed: the previous scan did not finish; its hashes were reused by the same rule"}[self.mode]
        return [
            f"index: {self.files} files · {self.dirs} folders · {self.hashed} hashed · {self.reused} reused · "
            f"{self.errors} errors · {_fmt_bytes(self.bytes_hashed)} read · {self.elapsed_s:.2f}s",
            f"skipped: {skipped}" + (f" · {self.removed} gone since last scan" if self.removed else ""),
            f"{how} · {self.index}",
        ]


def _fmt_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _hash(path: Path) -> tuple[str | None, str | None, int]:
    """(sha256, skip_reason, bytes) — the only place the index reads file bytes."""
    try:
        return sha256_file(path), None, path.lstat().st_size
    except PermissionError:
        return None, "unreadable", 0
    except FileNotFoundError:
        return None, "vanished", 0
    except OSError:
        return None, "error", 0


Row = dict


def build_index(root: Path | str, config: ScanConfig | None = None, index: str | os.PathLike | None = None,
                workers: int | None = None, max_files: int | None = None,
                progress: Callable[[int, str], None] | None = None,
                verbose: Callable[[str], None] | None = None) -> IndexSummary:
    """Walk ROOT and fill (or refresh) its SQLite index. Read-only on ROOT."""
    t0 = time.perf_counter()
    config = config or ScanConfig()
    rootp = check_path(str(root), "root", must_exist=True)
    assert rootp is not None
    ipath = index_path_for(rootp, index)
    cap = max_files if max_files is not None else (config.max_files if config.max_files is not None else DEFAULT_MAX_FILES)
    nworkers = workers if workers is not None else config.workers
    nworkers = nworkers or min(8, os.cpu_count() or 4)
    ignore_cfg = ScanConfig(ignore=list(config.ignore) + read_ignore_file(rootp))
    summ = IndexSummary(root=str(rootp), index=str(ipath))

    db = connect(ipath)
    try:
        ensure_schema(db)
        meta = dict(db.execute("SELECT key, value FROM meta"))
        prev = {r[0]: r[1:] for r in db.execute(
            "SELECT rel, dev, ino, size, mtime_ns, sha256, first_seen FROM files")}
        if meta.get("root") and meta["root"] != str(rootp):
            prev = {}
            db.execute("DELETE FROM files")
            meta = {}
        if prev or meta:
            summ.mode = "incremental" if meta.get("completed_at") else "resumed"
        now = _now()
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [
            ("schema_version", str(SCHEMA_VERSION)), ("hash_algo", "sha256"), ("root", str(rootp)),
            ("created_at", meta.get("created_at") or now), ("completed_at", ""), ("started_at", now),
            ("tool_version", __version__)] + [(k, meta.get(k, "0")) for k in
                                              ("files", "dirs", "skipped", "hashed", "errors", "bytes_hashed")])
        db.commit()

        rows: list[Row] = []
        to_hash: list[int] = []        # indexes into rows

        def add(rel: str, name: str, st: os.stat_result | None, is_dir: bool, skip: str | None) -> Row:
            ext = "" if is_dir else ext_of(name)
            hint = ""
            if not is_dir and rel:
                h = best(name_hits(name))
                hint = h.category if h else ""
            row = {"rel": rel, "name": name, "ext": ext, "kind": kind_for(ext, is_dir), "is_dir": int(is_dir),
                   "size": 0 if (is_dir or st is None) else st.st_size,
                   "mtime_ns": st.st_mtime_ns if st else 0, "birthtime_ns": _birthtime_ns(st) if st else 0,
                   "mode": st.st_mode if st else 0, "dev": st.st_dev if st else 0, "ino": st.st_ino if st else 0,
                   "sha256": None, "skip_reason": skip, "sensitive_hint": hint}
            rows.append(row)
            if skip:
                summ.skipped[skip] += 1
            if verbose:
                verbose(f"{'dir ' if is_dir else 'file'} {rel or '.'}" + (f"  [{skip}]" if skip else ""))
            return row

        def onerror(err: OSError) -> None:
            summ.errors += 1
            summ.skipped["unlistable"] += 1

        add("", rootp.name, rootp.lstat(), True, None)
        nfiles = 0
        for dirpath, dirnames, filenames in os.walk(rootp, followlinks=False, onerror=onerror):
            here = Path(dirpath)
            keep = []
            for name in sorted(dirnames):
                p = here / name
                rel = p.relative_to(rootp).as_posix()
                try:
                    lst = p.lstat()
                except OSError:
                    summ.errors += 1
                    summ.skipped["unstatable"] += 1
                    continue
                if _stat.S_ISLNK(lst.st_mode):
                    add(rel, name, lst, False, "symlink" if p.exists() else "broken-symlink")
                    continue
                if name in NEVER_SCAN:
                    summ.skipped["never-scan"] += 1       # .obsidian: not even listed
                    continue
                if name in OWN_DIRS and not config.include_own:
                    summ.skipped["dirlume-own"] += 1
                    continue
                if config.skip_dir(name) or ignore_cfg.ignored(rel, True):
                    summ.skipped["skip-list"] += 1
                    continue
                if placeholder_reason(name, lst) == "icloud-stub":
                    add(rel, name, lst, True, "icloud-stub")
                    continue
                keep.append(name)
                add(rel, name, lst, True, None)
                summ.dirs += 1
            dirnames[:] = keep
            for name in sorted(filenames):
                p = here / name
                rel = p.relative_to(rootp).as_posix()
                try:
                    lst = p.lstat()
                except OSError:
                    summ.errors += 1
                    summ.skipped["unstatable"] += 1
                    continue
                if _stat.S_ISLNK(lst.st_mode):
                    add(rel, name, lst, False, "symlink" if p.exists() else "broken-symlink")
                    continue
                why = placeholder_reason(name, lst)
                if why == "icloud-stub":
                    add(rel, name, lst, False, why)
                    continue
                if name == IGNORE_FILE or config.skip_file(name) or ignore_cfg.ignored(rel):
                    summ.skipped["skip-list"] += 1
                    continue
                nfiles += 1
                if nfiles > cap:
                    raise IndexLimit(f"more than {cap} files under this folder: the index stops here, unfinished. "
                                     "Index a smaller folder, or raise the cap (--max-files N or settings scan.max_files).")
                if not _stat.S_ISREG(lst.st_mode):
                    add(rel, name, lst, False, "special")
                    continue
                if why:
                    add(rel, name, lst, False, why)
                    continue
                row = add(rel, name, lst, False, None)
                summ.files += 1
                old = prev.get(rel)
                if old and old[4] and old[:4] == (lst.st_dev, lst.st_ino, lst.st_size, lst.st_mtime_ns):
                    row["sha256"] = old[4]
                    summ.reused += 1
                else:
                    to_hash.append(len(rows) - 1)
                if progress and nfiles % 250 == 0:
                    progress(nfiles, "")

        def write(batch: list[Row]) -> None:
            db.executemany(
                "INSERT INTO files (rel, name, ext, kind, is_dir, size, mtime_ns, birthtime_ns, mode, dev, ino, sha256, "
                "skip_reason, sensitive_hint, first_seen, last_seen) VALUES (:rel, :name, :ext, :kind, :is_dir, :size, "
                ":mtime_ns, :birthtime_ns, :mode, :dev, :ino, :sha256, :skip_reason, :sensitive_hint, :first_seen, "
                ":last_seen) ON CONFLICT(rel) DO UPDATE SET name=excluded.name, ext=excluded.ext, kind=excluded.kind, "
                "is_dir=excluded.is_dir, size=excluded.size, mtime_ns=excluded.mtime_ns, "
                "birthtime_ns=excluded.birthtime_ns, mode=excluded.mode, dev=excluded.dev, ino=excluded.ino, "
                "sha256=excluded.sha256, skip_reason=excluded.skip_reason, sensitive_hint=excluded.sensitive_hint, "
                "last_seen=excluded.last_seen",
                [{**r, "first_seen": (prev.get(r["rel"]) or (None,) * 6)[5] or now, "last_seen": now} for r in batch])
            db.commit()

        # rows that need no hashing first (so an interrupted scan keeps them), then hashes in committed batches
        pending = set(to_hash)
        write([r for i, r in enumerate(rows) if i not in pending])
        done = 0
        with ThreadPoolExecutor(max_workers=max(1, nworkers)) as pool:
            for start in range(0, len(to_hash), BATCH):
                chunk = to_hash[start:start + BATCH]
                for i, (digest, skip, nbytes) in zip(chunk, pool.map(lambda i: _hash(rootp / rows[i]["rel"]), chunk),
                                                     strict=True):
                    r = rows[i]
                    if digest:
                        r["sha256"] = digest
                        summ.hashed += 1
                        summ.bytes_hashed += nbytes
                    else:
                        r["skip_reason"] = skip
                        summ.files -= 1
                        summ.skipped[skip or "error"] += 1
                        if skip in ("error", "vanished"):
                            summ.errors += 1
                write([rows[i] for i in chunk])
                done += len(chunk)
                if progress:
                    progress(done, "hashing")

        seen = {r["rel"] for r in rows}
        gone = [rel for rel in prev if rel not in seen]
        summ.removed = len(gone)
        db.executemany("DELETE FROM files WHERE rel = ?", [(g,) for g in gone])
        summ.elapsed_s = time.perf_counter() - t0
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [
            ("files", str(summ.files)), ("dirs", str(summ.dirs)), ("skipped", str(sum(summ.skipped.values()))),
            ("hashed", str(summ.hashed)), ("reused", str(summ.reused)), ("errors", str(summ.errors)),
            ("bytes_hashed", str(summ.bytes_hashed)), ("elapsed_s", f"{summ.elapsed_s:.3f}"), ("mode", summ.mode),
            ("completed_at", _now())])
        db.commit()
    finally:
        db.close()
    if index is None and not os.environ.get(ENV_INDEX):
        _write_pointer(rootp, ipath)
    return summ


def _write_pointer(root: Path, ipath: Path) -> None:
    """{cache_dir()}/indexes/last-root.txt: the resolved root and the index path only (for the TUI)."""
    try:
        p = cache_dir() / "indexes" / "last-root.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{root}\n{ipath}\n", encoding="utf-8")
    except OSError:
        pass
