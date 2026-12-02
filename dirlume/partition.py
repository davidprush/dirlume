"""Dirlume 1.4 partitioning: split a large folder into small, reviewable, resumable parts.

A part is one tidy scan with a narrow scope, so a review is dozens or hundreds of items instead of thousands:

  * by "subfolder": one part per top-level subfolder, plus one for the loose files at the top;
  * by "count":     at most N files per part — big folders are split into their subfolders (and their loose files into
                    alphabetical slices); small sibling folders are packed together;
  * by "both" (default): one part per subfolder, and any folder over N files split further (no packing).

Two whole-folder parts frame the others: "dupes" runs FIRST and only looks for identical files (by content) across the whole folder (so a
copy in one part and its original in another are matched before any name is cleaned); "final" runs LAST and only renames
the bad names of folders that were split (a split folder's own name cannot change while its parts are being worked on, so
the paths of the later parts stay valid). Neither renames files.

Progress is kept in ROOT/.dirlume/partitions.json: pending → planned (scanned; review/apply pending) → applied, or done
(nothing to change) / skipped. Resuming = the next pending part. Applying a part's reviewed plan marks it applied; undoing
that apply sets it back to pending. Nothing here moves a file: each part goes through the normal review queue, plan
hash, journaled apply and undo.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .apply import STATE_DIR, list_journals
from .paths import check_path
from .projects import detect_units

PARTS_FILE = "partitions.json"
VERSION = 1
BY = ("subfolder", "count", "both")
STATUSES = ("pending", "planned", "applied", "done", "skipped")
DEFAULT_MAX = 500
FINAL_ID = "final"
DUPES_ID = "dupes"


@dataclass
class Part:
    id: str
    label: str
    kind: str                                  # dupes (first) | folder (whole subtrees) | slice (loose files) | final (last)
    only: list[str] = field(default_factory=list)
    files: list[str] | None = None             # explicit files (slices); None = every file in scope
    dirs: list[str] | None = None              # folders this part may rename; None = every folder in scope
    depth: int = 0
    rest_of: str = ""                          # last slice of a folder: also takes that folder's files no other slice lists
    count: int = 0                             # files in the part when it was built
    status: str = "pending"
    proposals: int = 0
    hash: str = ""
    journal: str = ""
    updated: str = ""

    @property
    def signature(self) -> str:
        key = json.dumps([self.kind, self.only, self.files, self.dirs, self.depth, self.rest_of], sort_keys=True)
        return hashlib.sha256(key.encode()).hexdigest()[:16]


@dataclass
class Partition:
    root: str
    by: str = "both"
    max_files: int = DEFAULT_MAX
    parts: list[Part] = field(default_factory=list)
    created: str = ""
    version: int = VERSION

    # ------------------------------------------------------------------ persistence
    @staticmethod
    def path_for(root: str | Path) -> Path:
        return Path(root) / STATE_DIR / PARTS_FILE

    def save(self) -> Path:
        p = self.path_for(self.root)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({**asdict(self), "parts": [asdict(x) for x in self.parts]}, indent=1, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, p)
        return p

    @classmethod
    def load(cls, root: str | Path) -> Partition | None:
        p = cls.path_for(root)
        if not p.is_file():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        known = set(Part.__dataclass_fields__)
        parts = [Part(**{k: v for k, v in x.items() if k in known}) for x in d.get("parts") or []]
        part = cls(root=str(root), by=d.get("by", "both"), max_files=int(d.get("max_files", DEFAULT_MAX)), parts=parts,
                   created=d.get("created", ""), version=int(d.get("version", VERSION)))
        part.reconcile()
        return part

    # ------------------------------------------------------------------ queries
    def part(self, pid: str) -> Part:
        for x in self.parts:
            if x.id == pid:
                return x
        raise KeyError(f"No part {pid!r}. See the list: dirlume partition FOLDER")

    def next_part(self) -> Part | None:
        """The part to work on next: a scanned-but-unapplied one first (resume), then the first pending one. The whole-folder
        part comes last, after every other part is applied, done or skipped."""
        for status in ("planned", "pending"):
            for x in self.parts:
                if x.status == status and (x.id != FINAL_ID or self.others_finished()):
                    return x
        return None

    def others_finished(self) -> bool:
        return all(x.status in ("applied", "done", "skipped") for x in self.parts if x.id != FINAL_ID)

    def progress(self) -> dict[str, int]:
        c = {s: 0 for s in STATUSES}
        for x in self.parts:
            c[x.status] = c.get(x.status, 0) + 1
        c["total"] = len(self.parts)
        c["finished"] = c["applied"] + c["done"] + c["skipped"]
        return c

    def progress_line(self) -> str:
        c = self.progress()
        return (f"{c['finished']} of {c['total']} parts finished (applied {c['applied']} · nothing to change {c['done']} · "
                f"skipped {c['skipped']}) · scanned, not applied {c['planned']} · pending {c['pending']}")

    # ------------------------------------------------------------------ changes
    def mark(self, pid: str, status: str, **kw) -> Part:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        x = self.part(pid)
        x.status = status
        for k, v in kw.items():
            setattr(x, k, v)
        x.updated = time.strftime("%Y-%m-%d %H:%M:%S")
        return x

    def reconcile(self) -> bool:
        """An applied part whose journal was undone goes back to pending. Returns True when something changed."""
        changed = False
        names = {j.name for j in list_journals(self.root)} if Path(self.root).is_dir() else set()
        for x in self.parts:
            if x.journal and x.journal not in names:
                undone = x.journal.removesuffix(".jsonl") + ".undone.jsonl"
                if undone in names or not names:
                    if x.status in ("applied", "done"):   # 1.5: "done" too (a rescan after the apply proposed nothing)
                        x.status, x.hash = "pending", ""
                    x.journal = ""
                    changed = True
        return changed

    def tidy_config(self, pid: str, base=None):
        """The TidyConfig for one part (the base options: separator, duplicates, stray, titles … kept)."""
        from .tidy import TidyConfig
        x = self.part(pid)
        d = dict((base or TidyConfig()).to_dict())
        d.update(only=list(x.only), depth=int(x.depth), part=x.id,
                 files=None if x.files is None else list(x.files), dirs=None if x.dirs is None else list(x.dirs))
        if x.kind == "slice" and x.rest_of:
            d["files"] = sorted(set(d["files"] or []) | self._unlisted(x))
        if x.kind == FINAL_ID:
            d.update(rename_files=False, stray=False, duplicates=False, sensitive=False, sensitive_ai=False)
        elif x.kind == DUPES_ID:   # 1.5: identical files over the WHOLE folder (every group); the other parts never look again
            d.update(rename_files=False, rename_folders=False, stray=False, titles=False, duplicates=bool(d.get("duplicates", True)))
        else:
            d.update(duplicates=False)
        return TidyConfig.from_dict(d)

    def _unlisted(self, x: Part) -> set[str]:
        """Files directly in the slice's folder that no slice of that folder lists (new or moved in since the build)."""
        folder = x.rest_of if x.rest_of != "." else ""
        base = Path(self.root) / folder
        listed: set[str] = set()
        for y in self.parts:
            if y.kind == "slice" and _slice_folder(y) == folder and y.files:
                listed.update(y.files)
        pre = f"{folder}/" if folder else ""
        out = set()
        try:
            for e in os.scandir(base):
                if e.is_file(follow_symlinks=False) and not e.name.startswith(".") and pre + e.name not in listed:
                    out.add(pre + e.name)
        except OSError:
            pass
        return out


def _slice_folder(x: Part) -> str:
    return x.only[0] if x.only else ""


# ---------------------------------------------------------------------- building
@dataclass
class _Node:
    rel: str
    files: list[str] = field(default_factory=list)       # loose files (relative paths), sorted
    children: list[str] = field(default_factory=list)    # walked subfolders
    leaves: list[str] = field(default_factory=list)      # project units / bundles (renamed whole, never walked)
    total: int = 0


def _walk(root: Path, dup_folder: str = "_Duplicates") -> dict[str, _Node]:
    from .tidy import BUNDLE_EXT, is_junk
    units = {u.rel for u in detect_units(root)}
    nodes: dict[str, _Node] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        pre = f"{rel_dir}/" if rel_dir else ""
        node = nodes.setdefault(rel_dir, _Node(rel_dir))
        keep = []
        for d in sorted(dirnames, key=str.lower):
            rel = pre + d
            if d == STATE_DIR or d.startswith(".") or (Path(dirpath) / d).is_symlink() or (not rel_dir and d in (dup_folder, "_Sensitive_Data")):
                continue
            ext = d.rpartition(".")[2].lower() if "." in d else ""
            if rel in units or ext in BUNDLE_EXT:
                node.leaves.append(rel)
                continue
            node.children.append(rel)
            keep.append(d)
        dirnames[:] = keep
        node.files = sorted((pre + n for n in filenames if not n.startswith(".") and not is_junk(n)
                             and (Path(dirpath) / n).is_file() and not (Path(dirpath) / n).is_symlink()), key=str.lower)

    def total(rel: str) -> int:
        n = nodes[rel]
        n.total = len(n.files) + len(n.leaves) + sum(total(c) for c in n.children)
        return n.total
    total("")
    return nodes


def build(root: str | Path, by: str = "both", max_files: int = DEFAULT_MAX, dup_folder: str = "_Duplicates") -> Partition:
    if by not in BY:
        raise ValueError("Partition by 'subfolder', 'count' or 'both'.")
    max_files = int(max_files)
    if not 20 <= max_files <= 100000:
        raise ValueError("Files per part must be between 20 and 100000, e.g. 500.")
    root_p = check_path(root, "root", must_exist=True)
    assert root_p is not None
    nodes = _walk(root_p, dup_folder)
    parts: list[Part] = []
    split_dirs: list[str] = []

    def new(label: str, kind: str, **kw) -> None:
        parts.append(Part(id=f"p{len(parts) + 1:03d}", label=label, kind=kind, **kw))

    def slices(rel: str, extra_dirs: list[str]) -> None:
        n = nodes[rel]
        where = rel or "(top level)"
        size = max_files if by != "subfolder" else max(1, len(n.files))
        chunks = [n.files[i:i + size] for i in range(0, len(n.files), size)] or [[]]
        if not n.files and not extra_dirs:
            return
        for i, chunk in enumerate(chunks):
            span = f"{Path(chunk[0]).name[:12]} … {Path(chunk[-1]).name[:12]}" if chunk else ""
            label = f"{where} · loose files" + (f" {i + 1}/{len(chunks)} ({span})" if len(chunks) > 1 else "")
            last = i == len(chunks) - 1
            new(label, "slice", only=[rel] if rel else [], files=list(chunk), dirs=list(extra_dirs) if i == 0 else [],
                depth=0 if rel else 1, rest_of=(rel or ".") if last else "", count=len(chunk) + (len(extra_dirs) if i == 0 else 0))

    def split(rel: str) -> None:
        """rel is too big (or the top level): its loose files become slices; its subfolders are handled one by one."""
        n = nodes[rel]
        if rel:
            split_dirs.append(rel)
        slices(rel, n.leaves)
        pack: list[str] = []
        pack_n = 0

        def flush() -> None:
            nonlocal pack, pack_n
            if pack:
                label = pack[0] if len(pack) == 1 else f"{pack[0]} + {len(pack) - 1} more folders"
                new(label, "folder", only=list(pack), count=pack_n)
            pack, pack_n = [], 0
        for c in n.children:
            t = nodes[c].total
            if by == "subfolder" and rel == "":
                new(c, "folder", only=[c], count=t)
            elif t > max_files and by in ("count", "both"):
                flush()
                split(c)
            elif by == "count":
                if pack_n + t > max_files:
                    flush()
                pack.append(c)
                pack_n += t
            else:
                new(c, "folder", only=[c], count=t)
        flush()

    split("")
    # first: exact duplicates across the WHOLE folder (no renames), so a copy in one part and its original in another are
    # matched before any part cleans a name; last: the names of folders that were split (their paths stay valid until then)
    parts.insert(0, Part(id=DUPES_ID, label="whole folder · exact duplicates across all parts (no renames)", kind=DUPES_ID,
                         only=[], files=None, dirs=[], count=nodes[""].total))
    parts.append(Part(id=FINAL_ID, label="whole folder · names of the folders that were split", kind=FINAL_ID,
                      only=[], files=None, dirs=sorted(split_dirs, key=lambda d: (-d.count("/"), d.lower())),
                      count=len(split_dirs)))
    return Partition(root=str(root_p), by=by, max_files=max_files, parts=parts, created=time.strftime("%Y-%m-%d %H:%M:%S"))


def rebuild(root: str | Path, by: str | None = None, max_files: int | None = None) -> Partition:
    """Build again (after big changes); parts with the same scope keep their status."""
    old = Partition.load(root)
    new_p = build(root, by or (old.by if old else "both"), max_files or (old.max_files if old else DEFAULT_MAX))
    if old is not None:
        prev = {x.signature: x for x in old.parts}
        for x in new_p.parts:
            o = prev.get(x.signature)
            if o is not None and x.id != FINAL_ID:
                x.status, x.proposals, x.hash, x.journal, x.updated = o.status, o.proposals, o.hash, o.journal, o.updated
    return new_p


def on_scanned(root: str | Path, pid: str, proposals: int) -> None:
    p = Partition.load(root)
    if p is None:
        return
    try:
        x = p.part(pid)
    except KeyError:
        return
    # 1.5 fix: re-scanning an APPLIED part (the idempotency check) that proposes nothing keeps it applied and keeps its
    # journal, so undoing that apply still reopens the part. Before, it turned into "done" and undo left it there.
    if x.status == "applied" and x.journal and not proposals:
        return
    p.mark(pid, "planned" if proposals else "done", proposals=proposals, hash="", journal=x.journal if x.status == "applied" else "")
    p.save()


def on_applied(root: str | Path, pid: str, plan_hash: str, journal: str) -> None:
    p = Partition.load(root)
    if p is None:
        return
    try:
        p.mark(pid, "applied", hash=plan_hash, journal=journal)
    except KeyError:
        return
    p.save()


def refresh_after_undo(root: str | Path) -> None:
    p = Partition.load(root)
    if p is not None and p.reconcile():
        p.save()


def rows(p: Partition) -> list[dict]:
    """Counts-only rows for display (the label is the folder path, shown locally only)."""
    return [{"id": x.id, "label": x.label, "kind": x.kind, "files": x.count, "status": x.status, "proposals": x.proposals}
            for x in p.parts]
