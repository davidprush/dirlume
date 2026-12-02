"""Duplicate and similar-name detection (Czkawka-style staged hashing).

Content only, never names (1.6.5: the same rule as identical.py, so "identical = same SHA-256 content" everywhere):
Stage 1: group by size (zero-byte files are skipped: they are all "equal").
Stage 2: a quick prefilter over the first and last 64 KiB (BLAKE2b; only narrows the candidates).
Stage 3: full streaming SHA-256 for every candidate that still collides; a group = one SHA-256.
Merging moves extra copies into .dirlume/duplicates/<stamp>/ with a journal, so
History ▸ Undo restores them; nothing is deleted.
"""

from __future__ import annotations

import difflib
import hashlib
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .apply import STATE_DIR, inside, move_files
from .names import split_ext
from .ops import Operation
from .scan import FileNode, Tree

CHUNK = 64 * 1024


@dataclass
class DupGroup:
    size: int
    digest: str
    ids: list[str]
    keep: str = ""          # file id to keep
    rels: list[str] = field(default_factory=list)

    @property
    def wasted(self) -> int:
        return self.size * (len(self.ids) - 1)


def _hash(path: Path, partial: bool) -> str:
    h = hashlib.blake2b(digest_size=20) if partial else hashlib.sha256()
    with open(path, "rb") as fh:
        if partial:
            h.update(fh.read(CHUNK))
            try:
                fh.seek(-CHUNK, 2)
            except OSError:
                fh.seek(0)
            h.update(fh.read(CHUNK))
        else:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()


def keeper(files: list[FileNode]) -> FileNode:
    """Keep the copy with the most meaningful location: not a 'copy (2)' name, shallowest
    path, oldest modification, then alphabetical."""
    def score(f: FileNode):
        stem = split_ext(f.name)[0].lower()
        copyish = bool(re.search(r"(\(\d+\)|copy|kopie|-\d$| \d$)", stem))
        return (copyish, f.rel.count("/"), f.mtime_ns or 0, f.rel.lower())
    return min(files, key=score)


def find_duplicates(tree: Tree, op: Operation | None = None, min_size: int = 1) -> list[DupGroup]:
    root = Path(tree.root)
    by_size: dict[int, list[FileNode]] = defaultdict(list)
    for f in tree.files:
        if f.size >= min_size:
            by_size[f.size].append(f)
    cands = [g for g in by_size.values() if len(g) > 1]
    if op is not None:
        op.total, op.done = sum(len(g) for g in cands), 0
    groups: list[DupGroup] = []
    for same in cands:
        partial: dict[str, list[FileNode]] = defaultdict(list)
        for f in same:
            if op is not None:
                op.check()
                op.done += 1
                op.item = f.rel
            try:
                partial[_hash(inside(root, f.rel), True)].append(f)
            except OSError:
                continue
        for pg in partial.values():
            if len(pg) < 2:
                continue
            full: dict[str, list[FileNode]] = defaultdict(list)
            for f in pg:
                try:
                    full[_hash(inside(root, f.rel), False)].append(f)      # full SHA-256, also for small files
                except OSError:
                    continue
            for digest, fg in full.items():
                if len(fg) > 1:
                    k = keeper(fg)
                    groups.append(DupGroup(fg[0].size, digest, [f.id for f in fg], k.id, [f.rel for f in fg]))
    groups.sort(key=lambda g: -g.wasted)
    return groups


def merge_plan(tree: Tree, groups: list[DupGroup], stamp: str | None = None) -> list[tuple[str, str]]:
    byid = tree.by_id()
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    pairs = []
    for g in groups:
        for fid in g.ids:
            if fid != g.keep:
                rel = byid[fid].rel
                pairs.append((rel, f"{STATE_DIR}/duplicates/dupes-{stamp}/{rel}"))
    return pairs


def merge(tree: Tree, groups: list[DupGroup], op: Operation | None = None) -> Path:
    """Move every non-kept copy into .dirlume/duplicates/<stamp>/ (journaled, undoable)."""
    pairs = merge_plan(tree, groups)
    root = Path(tree.root)
    for _, dst in pairs:
        inside(root, dst)
    return move_files(root, pairs, f"merge {len(pairs)} duplicates", mode="dedupe", op=op)


# ---------------------------------------------------------------- similar names
def norm_stem(name: str) -> str:
    stem = split_ext(name)[0].lower().replace("_", " ")
    stem = re.sub(r"\(\d+\)|\bcopy\b|\bkopie\b|\bfinal\b|\bv\d+(\.\d+)*\b|\d{4}[-_]?\d{2}[-_]?\d{2}", " ", stem)
    return re.sub(r"[^a-z0-9]+", " ", stem).strip()


def similar_names(tree: Tree, threshold: float = 0.88, limit: int = 200) -> list[list[str]]:
    """Groups of file rels whose names differ only by copy markers, versions or dates, or are
    near-identical (difflib ratio >= threshold) within the same extension."""
    by_norm: dict[tuple[str, str], list[FileNode]] = defaultdict(list)
    for f in tree.files:
        n = norm_stem(f.name)
        if n:
            by_norm[(f.ext, n)].append(f)
    groups = [[f.rel for f in g] for g in by_norm.values() if len(g) > 1]
    # fuzzy pass over distinct normalised stems, bucketed by ext and first letter to stay fast
    buckets: dict[tuple[str, str], list[str]] = defaultdict(list)
    for ext, n in by_norm:
        buckets[(ext, n[:1])].append(n)
    seen: set[tuple[str, str]] = set()
    for (ext, _), stems in buckets.items():
        stems.sort()
        for i, a in enumerate(stems[:2000]):
            for b in stems[i + 1:i + 40]:
                if (ext, a) in seen or abs(len(a) - len(b)) > 6:
                    continue
                if difflib.SequenceMatcher(None, a, b).ratio() >= threshold:
                    seen.add((ext, b))
                    groups.append([f.rel for f in by_norm[(ext, a)] + by_norm[(ext, b)]])
        if len(groups) >= limit:
            break
    return groups[:limit]
