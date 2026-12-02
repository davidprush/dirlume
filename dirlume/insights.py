"""Search/filter, statistics and dry-run report export."""

from __future__ import annotations

import csv
import io
import json
import re
import shlex
from collections import Counter
from dataclasses import dataclass, field

from .naming import issues
from .rules import Facts
from .scan import FileNode, Tree, format_bytes
from .userrules import parse_size

HELP = ('words match name, path and content · "exact phrase" · -exclude · ext:pdf,docx · kind:Images · tag:x · '
        'size>2MB size<10KB · after:2024-01 before:2025 · path:Projects · name:report · topic:Taxes · dup:yes')


@dataclass
class Query:
    words: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    filters: list[tuple[str, str, str]] = field(default_factory=list)   # (key, op, value)


_FILTER = re.compile(r"^(-?)(ext|kind|tag|size|after|before|path|name|topic|project|dup|engine)(:|>=|<=|>|<|=)(.+)$", re.I)


def parse(text: str) -> Query:
    q = Query()
    try:
        parts = shlex.split(text or "")
    except ValueError:
        parts = (text or "").split()
    for p in parts:
        m = _FILTER.match(p)
        if m:
            neg, key, op, val = m.groups()
            q.filters.append(((neg and "-") + key.lower(), op, val))
        elif p.startswith("-") and len(p) > 1:
            q.exclude.append(p[1:].lower())
        elif p:
            q.words.append(p.lower())
    return q


def _match_filter(key: str, op: str, val: str, f: FileNode, fa: Facts | None, dup_ids: set[str]) -> bool:
    neg = key.startswith("-")
    key = key.lstrip("-")
    v = val.lower()
    if key == "ext":
        ok = f.ext.lower() in [x.strip().lstrip(".") for x in v.split(",")]
    elif key == "kind":
        ok = (fa.kind.lower() if fa else "") in v.split(",")
    elif key == "tag":
        ok = bool(fa) and any(t.lower() in v.split(",") for t in fa.tags)
    elif key == "size":
        n = parse_size(val)
        ok = {">": f.size > n, "<": f.size < n, ">=": f.size >= n, "<=": f.size <= n, ":": f.size == n, "=": f.size == n}[op]
    elif key in ("after", "before"):
        d = (fa.date if fa else "") or f.mtime
        ok = d[:len(val)] >= val if key == "after" else d[:len(val)] < val
    elif key == "path":
        ok = v in f.rel.lower()
    elif key == "name":
        ok = v in f.name.lower()
    elif key in ("topic", "project", "engine"):
        ok = bool(fa) and v in str(getattr(fa, key)).lower()
    elif key == "dup":
        ok = (f.id in dup_ids) == (v in ("yes", "true", "1"))
    else:
        ok = True
    return not ok if neg else ok


def search(tree: Tree, facts: dict[str, Facts], text: str, dup_ids: set[str] | None = None, limit: int | None = None) -> list[FileNode]:
    q = parse(text)
    dup_ids = dup_ids or set()
    out = []
    for f in tree.files:
        fa = facts.get(f.id)
        hay = f"{f.rel} {f.excerpt[:3000]} {' '.join(fa.tags) if fa else ''}".lower()
        if any(w not in hay for w in q.words) or any(w in hay for w in q.exclude):
            continue
        if not all(_match_filter(k, o, v, f, fa, dup_ids) for k, o, v in q.filters):
            continue
        out.append(f)
        if limit and len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- stats
def stats(tree: Tree, facts: dict[str, Facts] | None = None, dup_groups=None) -> dict:
    facts = facts or {}
    kinds: Counter[str] = Counter()
    kind_bytes: Counter[str] = Counter()
    exts: Counter[str] = Counter()
    years: Counter[str] = Counter()
    for f in tree.files:
        k = facts[f.id].kind if f.id in facts else (f.ext or "none")
        kinds[k] += 1
        kind_bytes[k] += f.size
        exts[f.ext or "(none)"] += 1
        d = (facts[f.id].date if f.id in facts else "") or f.mtime
        years[d[:4] if d[:4].isdigit() else "undated"] += 1
    used_dirs = {f.parent for f in tree.files}
    for f in tree.files:
        p = f.parent
        while p:
            p = p.rpartition("/")[0]
            used_dirs.add(p)
    empty = [d for d in tree.dirs if d not in used_dirs]
    bad_names = [f.rel for f in tree.files if issues(f.name, "portable")]
    long_names = [f.rel for f in tree.files if len(f.name) > 80]
    depth = max((f.rel.count("/") for f in tree.files), default=0)
    out = {
        "files": len(tree.files), "folders": len(tree.dirs), "bytes": sum(f.size for f in tree.files),
        "zero_byte": sum(1 for f in tree.files if f.size == 0), "empty_folders": len(empty), "max_depth": depth,
        "kinds": {k: {"files": c, "bytes": kind_bytes[k]} for k, c in kinds.most_common()},
        "top_extensions": dict(exts.most_common(12)), "years": dict(sorted(years.items())),
        "largest": [(f.rel, f.size) for f in sorted(tree.files, key=lambda x: -x.size)[:10]],
        "non_portable_names": bad_names[:50], "non_portable_count": len(bad_names), "long_names": len(long_names),
        "scan": tree.stats,
    }
    if dup_groups is not None:
        out["duplicate_groups"] = len(dup_groups)
        out["duplicate_files"] = sum(len(g.ids) - 1 for g in dup_groups)
        out["duplicate_bytes"] = sum(g.wasted for g in dup_groups)
    return out


def stats_text(s: dict) -> str:
    lines = [f"{s['files']:,} files · {s['folders']:,} folders · {format_bytes(s['bytes'])} · depth {s['max_depth']}",
             f"zero-byte files {s['zero_byte']} · empty folders {s['empty_folders']} · non-portable names {s['non_portable_count']} · names > 80 chars {s['long_names']}"]
    if "duplicate_groups" in s:
        lines.append(f"duplicates: {s['duplicate_files']} extra copies in {s['duplicate_groups']} groups, {format_bytes(s['duplicate_bytes'])} reclaimable")
    lines.append("by kind:  " + " · ".join(f"{k} {v['files']} ({format_bytes(v['bytes'])})" for k, v in s["kinds"].items()))
    lines.append("by year:  " + " · ".join(f"{k} {v}" for k, v in s["years"].items()))
    lines.append("top ext:  " + " · ".join(f".{k} {v}" for k, v in s["top_extensions"].items()))
    lines.append("largest:  " + " · ".join(f"{r} ({format_bytes(n)})" for r, n in s["largest"][:5]))
    if s.get("scan"):
        sc = s["scan"]
        lines.append(f"scan: walk {sc.get('walk_s', 0)}s · extract {sc.get('extract_s', 0)}s · {sc.get('extracted', 0)} extracted, "
                     f"{sc.get('cached', 0)} from cache, {sc.get('reused', 0)} unchanged")
    return "\n".join(lines)


# ---------------------------------------------------------------- report
def report(tree: Tree, prop, facts: dict[str, Facts], fmt: str = "md") -> str:
    """Dry-run report of a proposal: every file's old and new path and the reason."""
    if fmt not in ("md", "csv", "json"):
        raise ValueError(f"unknown report format {fmt!r}; use md, csv or json")
    byid = tree.by_id()
    rows = []
    for fid, dst in sorted(prop.targets.items(), key=lambda kv: kv[1].lower()):
        f = byid.get(fid)
        if not f:
            continue
        fa = facts.get(fid)
        rows.append({"id": fid, "from": f.rel, "to": dst, "changed": f.rel != dst, "size": f.size,
                     "kind": fa.kind if fa else "", "engine": fa.engine if fa else "", "reason": fa.reason if fa else "",
                     "tags": ",".join(fa.tags) if fa else ""})
    if fmt == "json":
        return json.dumps({"root": tree.root, "proposal": prop.label, "naming": prop.naming, "files": rows}, indent=2, ensure_ascii=False)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0]) if rows else ["id", "from", "to"])
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()
    changed = sum(1 for r in rows if r["changed"])
    out = ["# Dirlume dry-run report", "", f"- Folder: `{tree.root}`", f"- Proposal: **{prop.label}**",
           f"- Naming: {prop.naming.get('preset', 'default') if prop.naming else 'default'} `{prop.naming.get('template', '') if prop.naming else ''}`",
           f"- {changed} of {len(rows)} files change; nothing has been moved.", "", "| From | To | Why |", "|---|---|---|"]
    for r in rows:
        if r["changed"]:
            out.append(f"| `{r['from']}` | `{r['to']}` | {r['reason'].replace('|', '/')} |")
    return "\n".join(out) + "\n"
