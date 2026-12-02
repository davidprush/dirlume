"""Safe application of a proposal: dry-run plan, in-place moves with an undo journal,
or a separate copy. Every path is validated to stay inside its root."""

from __future__ import annotations

import errno
import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .names import safe_relative
from .proposal import Proposal
from .scan import FileNode, Tree

FSYNC_EVERY = 100

STATE_DIR = ".dirlume"


class SafetyError(RuntimeError):
    pass


@dataclass
class Op:
    src: str  # rel to root
    dst: str  # rel to root (in place) or to dest (copy)


def inside(root: Path, rel: str) -> Path:
    clean = safe_relative(rel)
    if clean is None:
        raise SafetyError(f"Unsafe path: {rel!r}")
    p = (root / clean)
    resolved_parent = p.parent.resolve()
    if resolved_parent != root and root not in resolved_parent.parents:
        raise SafetyError(f"Path escapes root: {rel!r}")
    return p


def plan(tree: Tree, prop: Proposal) -> list[Op]:
    byid = tree.by_id()
    ops = []
    for fid, dst in sorted(prop.targets.items(), key=lambda kv: kv[1].lower()):
        if fid not in byid:
            continue
        if safe_relative(dst) is None:
            raise SafetyError(f"Unsafe target: {dst!r}")
        ops.append(Op(byid[fid].rel, safe_relative(dst)))
    lowered = [o.dst.lower() for o in ops]
    if len(set(lowered)) != len(lowered):
        raise SafetyError("Two files share one target. Resolve collisions first.")
    return ops


def preview(ops: list[Op], limit: int | None = None) -> str:
    lines = []
    changed = [o for o in ops if o.src != o.dst]
    for o in changed[:limit] if limit else changed:
        lines.append(f"{o.src}  ->  {o.dst}")
    if limit and len(changed) > limit:
        lines.append(f"... and {len(changed) - limit} more")
    lines.append(f"{len(changed)} of {len(ops)} files change.")
    return "\n".join(lines)


class Journal:
    """Append-only JSON lines. Every entry is flushed; fsync runs for header/done/failed and
    every FSYNC_EVERY entries. Moves are logged *before* they happen (intent), so a crash
    at any point leaves a journal that recover() can roll back."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(path, "a", encoding="utf-8")  # noqa: SIM115 - long-lived journal, closed in close()
        self._n = 0

    def log(self, **entry) -> None:
        self._fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._fh.flush()
        self._n += 1
        if entry.get("kind") in ("header", "done", "failed", "cancelled") or self._n % FSYNC_EVERY == 0:
            os.fsync(self._fh.fileno())

    def close(self) -> None:
        if not self._fh.closed:
            self._fh.flush()
            os.fsync(self._fh.fileno())
            self._fh.close()


def _journal_dir(root: Path) -> Path:
    return root / STATE_DIR / "journal"


def _stamp(root: Path) -> str:
    """Sortable, strictly increasing journal stamp: local time + microseconds of the same instant,
    bumped past the newest existing journal (two applies in one second must still undo in order)."""
    t = time.time()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(t)) + f"-{int((t % 1) * 1_000_000):06d}"
    existing = [_jstamp(j) for j in list_journals(root)]
    if existing and max(existing) >= stamp:
        stamp = max(existing) + "1"  # lexically just after the newest one
    return stamp


def _jstamp(p: Path) -> str:
    """Sort key of a journal: its stamp (1.3 names are journal-<stamp>.jsonl; older ones are <stamp>.jsonl)."""
    return p.name.split(".")[0].removeprefix("journal-").removesuffix("-copy")


def list_journals(root: Path | str) -> list[Path]:
    d = _journal_dir(Path(root).resolve())
    return sorted(d.glob("*.jsonl"), key=lambda p: (_jstamp(p), p.name)) if d.is_dir() else []


def describe_journal(path: Path | str) -> str:
    """One line for a journal: time, mode, proposal, operations."""
    try:
        head = json.loads(Path(path).read_text(encoding="utf-8").splitlines()[0])
    except (OSError, ValueError, IndexError):
        return Path(path).name
    return f"{head.get('time', '?')} · {head.get('mode', '?')} · {head.get('proposal', '?')} · {head.get('ops', '?')} files"


class ChangedError(SafetyError):
    """A file changed on disk after the scan (concurrent modification)."""


def _check_unchanged(root: Path, f: FileNode) -> None:
    p = inside(root, f.rel)
    try:
        st = p.lstat()
    except FileNotFoundError:
        raise ChangedError(f"Source vanished since scan: {f.rel}. Rescan first.") from None
    if not p.is_file() or p.is_symlink():
        raise ChangedError(f"{f.rel} is no longer a regular file. Rescan first.")
    if st.st_size != f.size or (f.mtime_ns and st.st_mtime_ns != f.mtime_ns):
        raise ChangedError(f"{f.rel} was modified since the scan. Rescan first.")


def apply_in_place(tree: Tree, prop: Proposal, progress=None, op=None) -> Path:
    """Two-phase move (src -> staging -> dst) so chains and case-only renames are safe.
    Any error, a cancel (op.cancel_event) or a concurrent modification rolls everything back."""
    root = Path(tree.root).resolve()
    ops = [o for o in plan(tree, prop) if o.src != o.dst]
    by_rel = {f.rel: f for f in tree.files}
    for o in ops:
        _check_unchanged(root, by_rel[o.src])
    stamp = _stamp(root)
    journal = Journal(_journal_dir(root) / f"journal-{stamp}.jsonl")
    journal.log(kind="header", mode="in-place", root=str(root), proposal=prop.label, ops=len(ops),
                time=time.strftime("%Y-%m-%d %H:%M:%S"))
    staging = root / STATE_DIR / "staging" / f"batch-{stamp}"
    staging.mkdir(parents=True)
    journal.log(kind="mkdir", path=staging.relative_to(root).as_posix())
    old_dirs = {o.src.rpartition("/")[0] for o in ops}
    total = 2 * len(ops)
    try:
        staged = []
        for i, o in enumerate(ops):
            if op is not None:
                op.check()
            _check_unchanged(root, by_rel[o.src])
            tmp = staging / f"{i}"
            journal.log(kind="move", src=o.src, dst=tmp.relative_to(root).as_posix())
            os.rename(inside(root, o.src), tmp)
            staged.append((tmp, o))
            if progress:
                progress(i + 1, total)
        for i, (tmp, o) in enumerate(staged):
            if op is not None:
                op.check()
            dst = inside(root, o.dst)
            for parent in reversed(list(Path(o.dst).parents)[:-1]):
                p = root / parent
                if not p.exists():
                    journal.log(kind="mkdir", path=parent.as_posix())
                    p.mkdir()
                elif not p.is_dir():
                    raise SafetyError(f"A file blocks folder {parent}")
            if os.path.lexists(dst):
                raise SafetyError(f"Refusing to overwrite {o.dst}")
            journal.log(kind="move", src=tmp.relative_to(root).as_posix(), dst=o.dst)
            os.rename(tmp, dst)
            if progress:
                progress(len(staged) + i + 1, total)
        # tidy folders emptied by the moves (deepest first), never ones that hold anything
        candidates = set()
        for d in old_dirs:
            while d:
                candidates.add(d)
                d = d.rpartition("/")[0]
        for d in sorted(candidates, key=lambda x: -x.count("/")):
            p = root / d
            if p.is_dir() and not p.is_symlink() and not any(p.iterdir()):
                p.rmdir()
                journal.log(kind="rmdir", path=d)
        staging.rmdir()
        _tidy_staging(root)
        _secure_sensitive(root, journal, [o.dst for o in ops])
        journal.log(kind="done")
    except BaseException as exc:
        journal.log(kind="cancelled" if type(exc).__name__ == "Cancelled" else "failed", error=str(exc)[:300])
        journal.close()
        undo(root, journal.path)
        raise
    journal.close()
    return journal.path


SENSITIVE_DIR = "_Sensitive_Data"


def _secure_sensitive(root: Path, journal: Journal, dsts) -> None:
    """1.6: after files moved into _Sensitive_Data, make that folder owner-only (mode 700). Best effort; the old mode is
    journaled, so undo puts it back (and a folder this apply created is removed by undo anyway)."""
    import stat as _st
    if not any(d == SENSITIVE_DIR or d.startswith(SENSITIVE_DIR + "/") for d in dsts):
        return
    p = root / SENSITIVE_DIR
    try:
        if not p.is_dir() or p.is_symlink():
            return
        old = _st.S_IMODE(p.stat().st_mode)
        if old == 0o700:
            return
        journal.log(kind="chmod", path=SENSITIVE_DIR, old=old, new=0o700)
        os.chmod(p, 0o700)
    except OSError as exc:
        journal.log(kind="chmod-failed", path=SENSITIVE_DIR, error=type(exc).__name__)


def _tidy_staging(root: Path) -> None:
    for d in (root / STATE_DIR / "staging", root / STATE_DIR / "staging"):
        if d.is_dir():
            for sub in sorted(d.iterdir()):
                if sub.is_dir() and not any(sub.iterdir()):
                    sub.rmdir()
            if not any(d.iterdir()):
                d.rmdir()


def move_files(root: Path | str, pairs: list[tuple[str, str]], label: str, mode: str = "in-place", op=None) -> Path:
    """Journaled moves of arbitrary (src, dst) pairs inside root (used by duplicate merging).
    Undo via undo(); rolled back on any error."""
    root = Path(root).resolve()
    for src, dst in pairs:
        if not inside(root, src).is_file():
            raise SafetyError(f"Source vanished: {src}")
        if os.path.lexists(inside(root, dst)):
            raise SafetyError(f"Refusing to overwrite {dst}")
    stamp = _stamp(root)
    journal = Journal(_journal_dir(root) / f"journal-{stamp}.jsonl")
    journal.log(kind="header", mode=mode, root=str(root), proposal=label, ops=len(pairs), time=time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        for src, dst in pairs:
            if op is not None:
                op.check()
            d = inside(root, dst)
            for parent in reversed(list(Path(dst).parents)[:-1]):
                p = root / parent
                if not p.exists():
                    journal.log(kind="mkdir", path=parent.as_posix())
                    p.mkdir()
            journal.log(kind="move", src=src, dst=dst)
            os.rename(inside(root, src), d)
        journal.log(kind="done")
    except BaseException as exc:
        journal.log(kind="failed", error=str(exc)[:300])
        journal.close()
        undo(root, journal.path)
        raise
    journal.close()
    return journal.path


def move_paths(root: Path | str, pairs: list[tuple[str, str]], label: str, op=None) -> Path:
    """Two-phase journaled moves of files AND whole folders (project units) inside root:
    every source goes to a private staging name first, then to its destination, so chains and
    case-only renames are safe. A folder moves in ONE rename (its inside is never touched).
    Never overwrites; rolled back on any error; undo() reverts it like apply_in_place."""
    root = Path(root).resolve()
    for src, _dst in pairs:
        s = inside(root, src)
        if s.is_symlink() or not (s.is_file() or s.is_dir()):
            raise SafetyError(f"Source vanished or is not a regular file/folder: {src}")
    moving = {src.lower() for src, _ in pairs}
    for _src, dst in pairs:
        if os.path.lexists(inside(root, dst)) and dst.lower() not in moving:
            raise SafetyError(f"Refusing to overwrite {dst}")
    stamp = _stamp(root)
    journal = Journal(_journal_dir(root) / f"journal-{stamp}.jsonl")
    journal.log(kind="header", mode="in-place", root=str(root), proposal=label, ops=len(pairs), time=time.strftime("%Y-%m-%d %H:%M:%S"))
    staging = root / STATE_DIR / "staging" / f"batch-{stamp}"
    try:
        staging.mkdir(parents=True)
        journal.log(kind="mkdir", path=staging.relative_to(root).as_posix())
        tmps = []
        for n, (src, _dst) in enumerate(pairs):
            if op is not None:
                op.check()
            tmp = staging / f"{n:06d}"
            journal.log(kind="move", src=src, dst=tmp.relative_to(root).as_posix())
            os.rename(inside(root, src), tmp)
            tmps.append(tmp)
        for tmp, (_src, dst) in zip(tmps, pairs, strict=True):
            if op is not None:
                op.check()
            d = inside(root, dst)
            if os.path.lexists(d):
                raise SafetyError(f"Refusing to overwrite {dst}")
            for parent in reversed(list(Path(dst).parents)[:-1]):
                pp = root / parent
                if not pp.exists():
                    journal.log(kind="mkdir", path=parent.as_posix())
                    pp.mkdir()
            journal.log(kind="move", src=tmp.relative_to(root).as_posix(), dst=dst)
            os.rename(tmp, d)
        staging.rmdir()
        _tidy_staging(root)
        _secure_sensitive(root, journal, [d for _s, d in pairs])
        journal.log(kind="done")
    except BaseException as exc:
        journal.log(kind="cancelled" if type(exc).__name__ == "Cancelled" else "failed", error=str(exc)[:300])
        journal.close()
        undo(root, journal.path)
        raise
    journal.close()
    return journal.path


def _follow(rel: str, pairs: list[tuple[str, str]]) -> str:
    """Where rel is after the renames in pairs (a file renamed itself, or one of its folders renamed)."""
    for src, dst in pairs:
        if rel == src:
            rel = dst
        elif rel.startswith(src + "/"):
            rel = dst + rel[len(src):]
    return rel


def _in_project(root: Path, rel: str) -> bool:
    from .projects import markers_in
    parts = rel.split("/")[:-1]
    return any(markers_in(root.joinpath(*parts[:n])) for n in range(1, len(parts) + 1))


def _manifest(root: Path, stamp: str, rows: list[dict]) -> None:
    import csv
    d = root / STATE_DIR / "identical"
    d.mkdir(parents=True, exist_ok=True)
    base = d / f"deleted-{stamp}"
    for ext in (".json", ".csv"):
        fd = os.open(str(base) + ext, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            if ext == ".json":
                json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": rows}, fh, indent=1, ensure_ascii=False)
            else:
                w = csv.DictWriter(fh, ["result", "action", "path", "size", "sha256", "keeper", "location", "reason"], extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)


def _delete_copies(root: Path, journal: Journal, deletes: list[dict], pairs: list[tuple[str, str]], stamp: str, op=None) -> dict:
    """1.5: delete identical copies (after every rename, so a failed rename never follows a delete). Right before each one the
    copy AND its keeper are hashed again; a mismatch, a missing keeper or a project folder means the copy is skipped."""
    from . import trash as trashmod
    from .identical import sha256_file
    rows: list[dict] = []
    stats = {"trashed": 0, "deleted": 0, "skipped": 0}
    try:
        for d in deletes:
            if op is not None:
                op.check()
            rel, keeper = _follow(d["src"], pairs), _follow(d["keeper"], pairs)
            row = {"action": "trash" if d["action"] == "trash" else "permanent", "path": rel, "size": d["size"], "sha256": d["sha256"],
                   "keeper": keeper, "location": "", "reason": ""}
            p, k = inside(root, rel), inside(root, keeper)
            why = ""
            if _in_project(root, rel):
                why = "inside a project folder (never deleted)"
            elif not p.is_file() or p.is_symlink():
                why = "copy missing or not a regular file"
            elif not k.is_file() or k.is_symlink():
                why = "keeper missing"
            elif p.stat().st_size != d["size"] or sha256_file(p) != d["sha256"]:
                why = "copy changed since the scan"
            elif sha256_file(k) != d["sha256"]:
                why = "keeper differs from the copy"
            if why:
                journal.log(kind="delete-skip", src=rel, reason=why)
                stats["skipped"] += 1
                rows.append({**row, "result": "skipped", "reason": why})
                continue
            if d["action"] == "trash":
                journal.log(kind="trash-intent", src=rel)
                try:
                    loc = trashmod.send(p, root)
                except trashmod.TrashLost as exc:
                    # it IS in the Trash (not in its folder any more): journal it as trashed, location unknown
                    journal.log(kind="trash", src=rel, size=d["size"], sha256=d["sha256"], keeper=keeper, location="")
                    stats["trashed"] += 1
                    rows.append({**row, "result": "trashed", "reason": str(exc)[:200]})
                    continue
                except OSError as exc:
                    journal.log(kind="delete-skip", src=rel, reason=f"Trash refused: {exc}"[:200])
                    stats["skipped"] += 1
                    rows.append({**row, "result": "skipped", "reason": f"Trash refused: {exc}"[:200]})
                    continue
                journal.log(kind="trash", src=rel, size=d["size"], sha256=d["sha256"], keeper=keeper, location=loc)
                stats["trashed"] += 1
                rows.append({**row, "result": "trashed", "location": loc})
            else:
                journal.log(kind="delete-intent", src=rel)
                os.unlink(p)       # 1.5 permanent mode only: approved by hash AND typed confirmation, re-verified just now
                journal.log(kind="delete", src=rel, size=d["size"], sha256=d["sha256"], keeper=keeper)
                os.fsync(journal._fh.fileno())
                stats["deleted"] += 1
                rows.append({**row, "result": "deleted"})
    finally:
        if rows:
            _manifest(root, stamp, rows)
    return stats


def rename_sequence(root: Path | str, pairs: list[tuple[str, str]], label: str, op=None, deletes: list[dict] | None = None) -> Path:
    """1.3 tidy: journaled renames applied ONE AT A TIME in the given order (files first, then folders deepest
    first), so a folder can be renamed after the files inside it changed. Never overwrites; a case-only rename
    goes through a temporary sibling name. Rolled back on any error; undo() reverses it.
    1.5: `deletes` (identical copies; {src, size, sha256, keeper, action: trash|delete}) run after the renames."""
    root = Path(root).resolve()
    deletes = list(deletes or [])
    for src, dst in pairs:
        s = inside(root, src)
        inside(root, dst)
        if s.is_symlink() or not (s.is_file() or s.is_dir()):
            raise SafetyError(f"Source vanished or is not a regular file/folder: {src}")
    stamp = _stamp(root)
    journal = Journal(_journal_dir(root) / f"journal-{stamp}.jsonl")
    journal.log(kind="header", mode="sequence", root=str(root), proposal=label, ops=len(pairs) + len(deletes),
                time=time.strftime("%Y-%m-%d %H:%M:%S"), **({"deletes": len(deletes)} if deletes else {}))
    stats: dict = {}
    try:
        for n, (src, dst) in enumerate(pairs):
            if op is not None:
                op.check()
            s, d = inside(root, src), inside(root, dst)
            same = src.lower() == dst.lower()
            if os.path.lexists(d) and not same:
                raise SafetyError(f"Refusing to overwrite {dst}")
            for parent in reversed(list(Path(dst).parents)[:-1]):
                pp = root / parent
                if not pp.exists():
                    journal.log(kind="mkdir", path=parent.as_posix())
                    pp.mkdir()
            if same and src != dst:
                tmp = s.with_name(f".dirlume-rename-{stamp}-{n}")
                tmp_rel = tmp.relative_to(root).as_posix()
                journal.log(kind="move", src=src, dst=tmp_rel)
                os.rename(s, tmp)
                journal.log(kind="move", src=tmp_rel, dst=dst)
                os.rename(tmp, d)
            elif src != dst:
                journal.log(kind="move", src=src, dst=dst)
                os.rename(s, d)
        _secure_sensitive(root, journal, [d for _s, d in pairs])
        if deletes:
            stats = _delete_copies(root, journal, deletes, pairs, stamp, op)
        journal.log(kind="done", **stats)
    except BaseException as exc:
        journal.log(kind="cancelled" if type(exc).__name__ == "Cancelled" else "failed", error=str(exc)[:300])
        journal.close()
        undo(root, journal.path)
        raise
    journal.close()
    return journal.path


def copy_tree_private(src: Path, dst: Path, file_mode: int | None = None) -> list[tuple[Path, int]]:
    """Copy a folder (regular files + symlinks as links; sockets/devices skipped). Returns copied (path, size).
    file_mode=None keeps permission bits; otherwise owner-only bits (exec kept) are used."""
    out: list[tuple[Path, int]] = []
    dst.mkdir(parents=True, exist_ok=False)
    for dirpath, dirnames, filenames in os.walk(src):
        rel = Path(dirpath).relative_to(src)
        target = dst / rel
        for d in dirnames:
            sp = Path(dirpath) / d
            if sp.is_symlink():
                os.symlink(os.readlink(sp), target / d)
            else:
                (target / d).mkdir()
                if file_mode is not None:
                    os.chmod(target / d, 0o700)
        dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
        for n in filenames:
            sp, tp = Path(dirpath) / n, target / n
            if sp.is_symlink():
                os.symlink(os.readlink(sp), tp)
                continue
            if not sp.is_file():
                continue
            shutil.copy2(sp, tp)
            if file_mode is not None:
                os.chmod(tp, file_mode | (0o100 if os.stat(sp).st_mode & 0o111 else 0))
            out.append((tp, tp.stat().st_size))
    return out


def copy_paths(root: Path | str, pairs: list[tuple[str, str]], dest: Path | str, label: str, op=None) -> Path:
    """Copy files and whole folders to dest (journaled per copied file, undo removes the copies)."""
    root = Path(root).resolve()
    dest = Path(dest).expanduser().resolve()
    if dest == root or root in dest.parents or dest in root.parents:
        raise SafetyError("The copy destination must be outside the scanned folder.")
    for _src, dst in pairs:
        if os.path.lexists(inside(dest, dst) if dest.exists() else dest / dst):
            raise SafetyError(f"Refusing to overwrite {dst}")
    dest.mkdir(parents=True, exist_ok=True)
    stamp = _stamp(root)
    journal = Journal(_journal_dir(root) / f"journal-{stamp}-copy.jsonl")
    journal.log(kind="header", mode="copy", root=str(root), dest=str(dest), proposal=label, ops=len(pairs),
                time=time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        for src, dst in pairs:
            if op is not None:
                op.check()
            s, d = inside(root, src), inside(dest, dst)
            d.parent.mkdir(parents=True, exist_ok=True)
            if s.is_dir():
                for fp, size in copy_tree_private(s, d):
                    journal.log(kind="copy", src=src, dst=fp.relative_to(dest).as_posix(), size=size)
            else:
                shutil.copy2(s, d)
                journal.log(kind="copy", src=src, dst=dst, size=d.stat().st_size)
        journal.log(kind="done")
    except BaseException as exc:
        journal.log(kind="cancelled" if type(exc).__name__ == "Cancelled" else "failed", error=str(exc)[:300])
        journal.close()
        undo(root, journal.path)
        raise
    journal.close()
    return journal.path


def apply_copy(tree: Tree, prop: Proposal, dest: Path | str, progress=None, op=None) -> Path:
    """Copy every file to dest/<target>. The source tree is never modified. On a full disk,
    an error or a cancel, the partial copy is removed again."""
    root = Path(tree.root).resolve()
    dest = Path(dest).expanduser().resolve()
    if dest == root or root in dest.parents:
        raise SafetyError("The copy destination must be outside the scanned folder.")
    if dest in root.parents:
        raise SafetyError("The copy destination cannot contain the scanned folder.")
    if dest.exists() and any(dest.iterdir()):
        raise SafetyError(f"{dest} is not empty. Choose a new or empty folder.")
    ops = plan(tree, prop)
    need = sum(f.size for f in tree.files)
    probe = dest if dest.exists() else next((p for p in dest.parents if p.exists()), dest.anchor)
    try:
        free = shutil.disk_usage(probe).free
    except OSError:
        free = None
    if free is not None and need > free:
        raise SafetyError(f"Not enough free space at {probe}: need {need:,} bytes, {free:,} free.")
    created = not dest.exists()
    dest.mkdir(parents=True, exist_ok=True)
    stamp = _stamp(root)
    journal = Journal(_journal_dir(root) / f"journal-{stamp}-copy.jsonl")
    journal.log(kind="header", mode="copy", root=str(root), dest=str(dest), proposal=prop.label, ops=len(ops),
                time=time.strftime("%Y-%m-%d %H:%M:%S"), created=created)
    try:
        for i, o in enumerate(ops):
            if op is not None:
                op.check()
            src = inside(root, o.src)
            dst = inside(dest, o.dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(dst):
                raise SafetyError(f"Refusing to overwrite {dst}")
            size = src.stat().st_size
            journal.log(kind="copy", src=o.src, dst=o.dst, size=size)
            try:
                shutil.copy2(src, dst)
            except OSError as exc:
                if os.path.lexists(dst):
                    dst.unlink()
                if exc.errno == errno.ENOSPC:
                    raise SafetyError(f"Disk full while copying {o.src}; the partial copy was removed.") from exc
                raise
            if progress:
                progress(i + 1, len(ops))
        journal.log(kind="done")
    except BaseException as exc:
        journal.log(kind="cancelled" if type(exc).__name__ == "Cancelled" else "failed", error=str(exc)[:300])
        journal.close()
        undo(root, journal.path)
        raise
    journal.close()
    return journal.path


def journal_result(path: Path | str) -> dict:
    """1.5: the identical-copy counts of a finished journal (trashed / deleted / skipped), {} when it had none."""
    try:
        for line in reversed(Path(path).read_text(encoding="utf-8").splitlines()):
            if line.strip():
                e = json.loads(line)
                if e.get("kind") == "done":
                    return {k: e[k] for k in ("trashed", "deleted", "skipped") if k in e}
                return {}
    except (OSError, ValueError):
        pass
    return {}


def incomplete_journals(root: Path | str) -> list[Path]:
    """Journals with no done/failed/cancelled marker: a crash (power loss, kill -9) mid-apply."""
    out = []
    for j in list_journals(root):
        if j.name.endswith(".undone.jsonl"):
            continue
        try:
            lines = [ln for ln in j.read_text(encoding="utf-8").splitlines() if ln.strip()]
            last = json.loads(lines[-1]).get("kind") if lines else ""
        except (OSError, ValueError):
            last = ""
        if last not in ("done",):
            if last in ("failed", "cancelled"):
                continue  # already rolled back when it failed
            out.append(j)
    return out


def recover(root: Path | str) -> list[str]:
    """Roll back every interrupted apply, newest first."""
    return [f"{j.name}: {undo(root, j)}" for j in reversed(incomplete_journals(root))]


def undo(root: Path | str, journal_path: Path | str | None = None) -> str:
    """Revert the newest (or a given) journal. Returns a summary."""
    root = Path(root).resolve()
    if journal_path is None:
        js = [j for j in list_journals(root) if not j.name.endswith(".undone.jsonl")]
        if not js:
            raise FileNotFoundError("Nothing to undo.")
        journal_path = js[-1]
    journal_path = Path(journal_path)
    entries = []
    for line in journal_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                entries.append(json.loads(line))
            except ValueError:
                break  # torn last line from a crash
    header = entries[0] if entries and entries[0].get("kind") == "header" else {}
    reverted = removed = 0
    restored = emptied = impossible = unknown = 0
    problems: list[str] = []
    if header.get("mode") == "copy":
        dest = Path(header["dest"])
        for e in reversed(entries):
            if e.get("kind") == "copy":
                p = inside(dest, e["dst"])
                if not os.path.lexists(p):
                    continue
                if p.is_file() and p.stat().st_size == e.get("size", p.stat().st_size):
                    p.unlink()
                    removed += 1
                elif p.exists():
                    problems.append(f"kept changed copy {e['dst']}")
        if dest.is_dir():
            for d in sorted((p for p in dest.rglob("*") if p.is_dir() and not p.is_symlink()), key=lambda p: -len(p.parts)):
                if not any(d.iterdir()):
                    d.rmdir()
            if not any(dest.iterdir()):
                dest.rmdir()
        summary = f"Removed {removed} copied files from {dest}."
    else:
        for e in reversed(entries):
            k = e.get("kind")
            if k == "move":
                s, d = inside(root, e["dst"]), inside(root, e["src"])
                if not os.path.lexists(s):
                    if os.path.lexists(d):
                        continue  # logged as intent, never happened (crash or failure before the rename)
                    problems.append(f"missing {e['dst']}")
                    continue
                if os.path.lexists(d):
                    problems.append(f"occupied {e['src']}")
                    continue
                d.parent.mkdir(parents=True, exist_ok=True)
                os.rename(s, d)
                reverted += 1
            elif k == "trash":        # 1.5: put an identical copy back from the Trash while it is still there
                from . import trash as trashmod
                if not e.get("location"):
                    unknown += 1
                    continue
                try:
                    trashmod.restore(e["location"], inside(root, e["src"]))
                    restored += 1
                except FileNotFoundError:
                    emptied += 1
                except FileExistsError:
                    problems.append(f"occupied {e['src']}")
            elif k == "delete":       # 1.5 permanent delete: nothing to restore
                impossible += 1
            elif k == "chmod":        # 1.6: _Sensitive_Data was made owner-only; put the old mode back
                p = inside(root, e["path"])
                try:
                    if p.is_dir() and not p.is_symlink():
                        os.chmod(p, int(e.get("old", 0o755)))
                except OSError:
                    problems.append(f"could not restore the mode of {e['path']}")
            elif k == "mkdir":
                p = inside(root, e["path"])
                if p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
            elif k == "rmdir":
                inside(root, e["path"]).mkdir(parents=True, exist_ok=True)
        _tidy_staging(root)
        files = reverted // 2 if header.get("mode") == "in-place" else reverted
        summary = f"Reverted {reverted} moves ({files} files)."
        if restored or emptied:
            summary += f" Restored {restored} identical copies from the Trash."
        if emptied:
            summary += f" {emptied} were already emptied from the Trash and cannot be restored."
        if unknown:
            summary += (f" {unknown} are in the Trash at a place macOS did not report: put them back with Finder ▸ Trash ▸ "
                        "Put Back (their paths are in .dirlume/identical/deleted-*.csv).")
        if impossible:
            summary += (f" UNDO IMPOSSIBLE for {impossible} permanently deleted identical copies (their paths, sizes and SHA-256 "
                        "are in .dirlume/identical/deleted-*.csv; the keepers still hold the same bytes).")
    done = journal_path.with_name(journal_path.stem + ".undone.jsonl")
    journal_path.rename(done)
    if problems:
        summary += " Problems: " + "; ".join(problems[:10])
    return summary
