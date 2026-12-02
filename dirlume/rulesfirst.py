"""2.0.0-a2 (rules-first step 2): rules and exact duplicates -> pending plan items. Simulate only; nothing moves.

Pipeline for one folder (ROOT):
1. The step-1 index (indexdb) is brought up to date (incremental: unchanged files are not reread) or, with
   `reindex=False`, refused when it is missing, unfinished or stale.
2. organize-tool 3.4.0 runs the editable rule pack (rulepacks/default.yaml, or settings `rulesfirst.pack`) with
   `Config.execute(simulate=True)` through the Python API; a SavingOutput captures every simulated move as a structured
   event (rule name, source, destination). Only allowed filters (extension, name, lastmodified, created, size) and
   actions (move, echo) pass the guard; `organize run` is never called.
3. czkawka_cli 12.0.2 finds exact-duplicate groups (czkawka.py). Every member is cross-checked against the index
   SHA-256 ("identical = same SHA-256 content"). Dirlume picks the keeper with 1.7.5's identical.choose_keeper (so the
   Review wording stays the same); surplus copies get action=trash (to the Trash, restorable; never a permanent delete,
   no _Duplicates folder).
4. Name/extension sensitive hints from the index propose `_Sensitive_Data/<Category>`; saved user rules (settings
   `rules`) take the `user-rule` source; everything else matched by the pack goes to its type bucket at ROOT.
   Unmatched files stay put and are listed as leftovers (relative paths in the plan only).
5. The partial plan is written to ROOT/.dirlume/review/plan.json (mode 600) as a 1.7.5 tidy-mode ReviewPlan with
   method `rules-first`; every item is pending until reviewed. Nothing else is written under ROOT.

No model calls, no content filters, no file bytes read here (the hasher in indexdb and czkawka_cli read bytes).
"""

from __future__ import annotations

import hashlib
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from . import czkawka, indexdb, memguard
from .identical import Entry, choose_keeper
from .names import split_ext
from .para import ParaTargets
from .paths import check_path
from .review import PlanItem, ReviewPlan, plan_path
from .scan import DEFAULT_SKIP_DIRS, NEVER_SCAN, OWN_DIRS, FileNode, ScanConfig
from .sensitive import FOLDER as SENSITIVE_FOLDER

METHOD_ID = "rules-first"
ORGANIZE_PIN = "3.4.0"
DUPE_ACTION = "trash"            # David, 23 Nov 2026: surplus exact duplicates go to the Trash (no _Duplicates folder)
BUCKETS = ("Documents", "Spreadsheets", "Presentations", "Images", "Audio", "Video", "Archives", "Code")
KIND_BUCKET = dict(zip(("document", "spreadsheet", "presentation", "image", "audio", "video", "archive", "code"),
                       BUCKETS, strict=True))
ALLOWED_FILTERS = ("extension", "name", "lastmodified", "created", "size")
ALLOWED_ACTIONS = ("move", "echo")
RULE_KEYS = ("name", "filters", "filter_mode", "actions", "subfolders", "enabled", "tags")
DEFAULT_PACK = Path(__file__).with_name("rulepacks") / "default.yaml"
SETTINGS_KEY = "rulesfirst"      # settings: {"rulesfirst": {"pack": "", "date_nest": false}}


class RulePackError(ValueError):
    """The rule pack breaks the step-2 contract (forbidden filter or action, locations set, bad destination)."""


class IndexNotReady(ValueError):
    """The index is missing, unfinished or stale; the message says what to type next."""


class OrganizeError(RuntimeError):
    """organize did not run in simulate mode, or its simulate run failed."""


# ---------------------------------------------------------------- rule pack
def _key(entry: Any) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict) and len(entry) == 1:
        return str(next(iter(entry))).strip()
    raise RulePackError(f"cannot read the filter/action entry {entry!r} (use one key per entry)")


def validate_pack(data: Any) -> dict:
    """Raise RulePackError unless the pack keeps the step-2 contract; returns the pack."""
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list) or not data["rules"]:
        raise RulePackError("a rule pack needs a non-empty `rules:` list")
    seen: set[str] = set()
    for r in data["rules"]:
        if not isinstance(r, dict) or not str(r.get("name") or "").strip():
            raise RulePackError("every rule needs a `name`")
        name = str(r["name"])
        if name in seen:
            raise RulePackError(f"rule name {name!r} is used twice")
        seen.add(name)
        if "locations" in r:
            raise RulePackError(f"rule {name!r}: remove `locations`; Dirlume sets them to the folder being organised")
        if str(r.get("targets", "files")) != "files":
            raise RulePackError(f"rule {name!r}: only `targets: files` is supported")
        for f in r.get("filters") or []:
            k = _key(f)
            base = k[4:].strip() if k.lower().startswith("not ") else k
            if base not in ALLOWED_FILTERS:
                raise RulePackError(f"rule {name!r}: filter {base!r} is not allowed (allowed: {', '.join(ALLOWED_FILTERS)}; "
                                    "filecontent, exif, duplicates and python are never used in step 2)")
        acts = r.get("actions") or []
        if not acts:
            raise RulePackError(f"rule {name!r} has no actions")
        for a in acts:
            k = _key(a)
            if k not in ALLOWED_ACTIONS:
                raise RulePackError(f"rule {name!r}: action {k!r} is not allowed (allowed: {', '.join(ALLOWED_ACTIONS)})")
            if k == "move":
                dest = _move_dest(a)
                parts = dest.split("/")
                if not dest or dest.startswith(("/", "~")) or ".." in parts or not dest.endswith("/") or "{" in dest:
                    raise RulePackError(f"rule {name!r}: move needs a plain folder inside the organised folder, ending "
                                        f"in / (e.g. Documents/), not {dest!r}")
    return data


def _move_dest(a: Any) -> str:
    v = a.get("move") if isinstance(a, dict) else None
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return str(v.get("dest") or "")
    return ""


def load_pack(path: str | os.PathLike | None = None) -> tuple[dict, str]:
    """(pack, label). Default: the shipped pack. Label is the file name plus the first 12 hex of its SHA-256."""
    p = Path(path).expanduser() if path else DEFAULT_PACK
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise RulePackError(f"cannot read the rule pack {p}: {exc.strerror}. Fix the path in settings "
                            f"`{SETTINGS_KEY}.pack` or --pack, or leave it empty for the default pack.") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RulePackError(f"the rule pack {p.name} is not valid YAML: {exc}") from exc
    validate_pack(data)
    return data, f"{'default' if not path else p.name} {hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}"


def skip_dirs() -> list[str]:
    out: list[str] = []
    for d in [*OWN_DIRS, *NEVER_SCAN, *DEFAULT_SKIP_DIRS]:
        if d not in out:
            out.append(d)
    return out


def organize_config(pack: dict, root: Path) -> str:
    """The organize YAML Dirlume simulates: the pack's rules, each pinned to ROOT (own folders excluded), every move
    destination made absolute under ROOT."""
    rules = []
    for r in pack["rules"]:
        if r.get("enabled", True) is False:
            continue
        rr: dict[str, Any] = {k: r[k] for k in RULE_KEYS if k in r and k != "enabled"}
        rr["locations"] = [{"path": str(root), "exclude_dirs": skip_dirs(), "ignore_errors": True}]
        rr.setdefault("subfolders", True)
        acts = []
        for a in r["actions"]:
            if _key(a) == "move":
                v = a["move"]
                opts = dict(v) if isinstance(v, dict) else {}
                opts["dest"] = f"{root}/{_move_dest(a)}"
                opts.setdefault("on_conflict", "rename_new")
                acts.append({"move": opts})
            else:
                acts.append(a)
        rr["actions"] = acts
        rules.append(rr)
    return yaml.safe_dump({"rules": rules}, sort_keys=False, allow_unicode=True)


@dataclass
class OrganizeHit:
    rel: str               # source, relative to ROOT
    rule: str              # organize rule name
    folder: str            # destination folder relative to ROOT ("" = ROOT)
    in_place: bool = False  # organize found the file already where the rule puts it


def _rel_under(path: str, root_real: str) -> str | None:
    rel = os.path.relpath(os.path.realpath(path), root_real)
    if rel == "." or rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
        return None
    return Path(rel).as_posix()


def parse_organize_events(events: list[dict], root: Path | str) -> tuple[list[OrganizeHit], dict]:
    """organize SavingOutput events (as dicts) -> the first hit per file, plus counts. Refuses a non-simulated run."""
    root_real = os.path.realpath(str(root))
    starts = [e for e in events if e.get("type") == "START"]
    if not starts or any(not e.get("simulate") for e in starts):
        raise OrganizeError("organize did not run in simulate mode; Dirlume only ever simulates. Nothing was proposed.")
    hits: dict[str, OrganizeHit] = {}
    order: dict[str, int] = {}
    counts: Counter = Counter()
    for e in events:
        if e.get("type") == "REPORT":
            counts["errors"] += int(e.get("error_count") or 0)
            continue
        if e.get("type") != "MSG":
            continue
        if e.get("level") == "error":
            counts["error_msgs"] += 1
            continue
        src = _rel_under(str(e.get("path") or ""), root_real)
        if src is None:
            continue
        nr = int(e.get("rule_nr") or 0)
        msg = str(e.get("msg") or "")
        if e.get("sender") == "move" and msg.startswith("Move to "):
            dst = _rel_under(msg[len("Move to "):].strip(), root_real)
            if dst is None:
                counts["outside"] += 1
                continue
            hit = OrganizeHit(src, str(e.get("rule_name") or f"rule-{nr}"), dst.rpartition("/")[0])
        elif e.get("sender") == "conflict" and msg.startswith("Same resource"):
            hit = OrganizeHit(src, str(e.get("rule_name") or f"rule-{nr}"), src.rpartition("/")[0], in_place=True)
        else:
            continue
        if src not in hits or nr < order[src]:
            hits[src], order[src] = hit, nr
    return [hits[k] for k in sorted(hits)], dict(counts)


def organize_simulate(pack: dict, root: Path) -> tuple[list[OrganizeHit], dict]:
    """Run the pack through organize's Python API with simulate=True (the only mode Dirlume calls)."""
    from organize import Config
    from organize.output.saving import SavingOutput
    try:
        cfg = Config.from_string(organize_config(pack, root))
    except Exception as exc:          # organize raises its own ConfigError (pydantic); keep the message short
        raise RulePackError(f"organize rejected the rule pack: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}") from exc
    out = SavingOutput()
    cwd = os.getcwd()
    try:
        cfg.execute(simulate=True, output=out, working_dir=str(root))
    except Exception as exc:
        raise OrganizeError(f"organize simulate failed ({type(exc).__name__}); nothing was proposed.") from exc
    finally:
        os.chdir(cwd)                 # organize chdirs into working_dir
    return parse_organize_events([e.model_dump(mode="json") for e in out.queue], root)


def organize_version() -> str:
    try:
        from organize.__version__ import __version__ as v
        return str(v)
    except Exception:
        return ""


# ---------------------------------------------------------------- index
@dataclass
class Row:
    rel: str
    name: str
    ext: str
    kind: str
    is_dir: bool
    size: int
    mtime_ns: int
    birthtime_ns: int
    dev: int
    ino: int
    sha256: str | None
    skip_reason: str | None
    sensitive_hint: str


def load_rows(ipath: Path) -> list[Row]:
    db = indexdb.connect(ipath)
    try:
        cur = db.execute("SELECT rel, name, ext, kind, is_dir, size, mtime_ns, birthtime_ns, dev, ino, sha256, skip_reason, "
                         "sensitive_hint FROM files ORDER BY rel")
        return [Row(r[0], r[1], r[2], r[3], bool(r[4]), int(r[5]), int(r[6]), int(r[7]), int(r[8]), int(r[9]), r[10], r[11],
                    r[12] or "") for r in cur]
    finally:
        db.close()


def check_index(root: Path, ipath: Path, rows: list[Row] | None = None, fresh: bool = False) -> dict[str, str]:
    """Meta of a usable index, else IndexNotReady. With fresh=True every file row is lstat-checked (no bytes read)."""
    q = f"dirlume index {_q(str(root))}"
    if not ipath.is_file():
        raise IndexNotReady(f"There is no index for this folder yet. Run: {q}  (or drop --no-reindex)")
    meta = indexdb.read_meta(ipath)
    if not meta.get("completed_at"):
        raise IndexNotReady(f"The index of this folder is unfinished (the last scan did not complete). Run: {q}")
    if meta.get("root") != str(root):
        raise IndexNotReady(f"The index belongs to another folder. Run: {q}")
    if fresh:
        for r in rows or []:
            if r.is_dir or r.skip_reason:
                continue
            try:
                st = (root / r.rel).lstat()
            except OSError:
                raise IndexNotReady(f"The index is stale (a file is gone since it was built). Run: {q}") from None
            if (st.st_size, st.st_mtime_ns, st.st_ino) != (r.size, r.mtime_ns, r.ino):
                raise IndexNotReady(f"The index is stale (a file changed since it was built). Run: {q}")
    return meta


def _q(s: str) -> str:
    return s if s and all(c.isalnum() or c in "/._-~" for c in s) else "'" + s.replace("'", "'\\''") + "'"


# ---------------------------------------------------------------- the proposal
@dataclass
class DupeGroup:
    id: str                 # "g" + first 12 hex of the index SHA-256 (as identical.py)
    sha256: str
    size: int
    members: list[str]
    keeper: str
    reason: str
    czkawka_hash: str
    report_only: str = ""   # why no copy leaves ("" = surplus copies go to the Trash)

    @property
    def surplus(self) -> list[str]:
        return [] if self.report_only else [m for m in self.members if m != self.keeper]


@dataclass
class RulesResult:
    plan: ReviewPlan
    path: Path | None
    counts: dict
    groups: list[DupeGroup] = field(default_factory=list)
    index_lines: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        """Counts only: never a file name from ROOT."""
        c = self.counts
        return [
            f"rules-first: {c['files']} files · {c['claimed']} with a proposal ({c['claimed_pct']:.1f}%) · "
            f"rules {c['rules']} · dupes {c['dupes']} · sensitive {c['sensitive']} · user-rule {c['user_rule']} · "
            f"already in place {c['in_place']} · leftovers {c['leftovers']} · skipped {c['skipped']}",
            f"duplicates: czkawka_cli {c['czkawka_version'] or '?'} · {c['dupe_groups']} groups · {c['surplus']} surplus "
            f"copies → Trash (action=trash) · keeper: identical.choose_keeper",
            f"organize-tool {c['organize_version'] or '?'}: simulate only (Python API) · {c['organize_errors']} errors · "
            f"nothing moved" + (" · date nest YYYY/YYYY-MM on" if c.get("date_nest") else ""),
            (f"plan: {self.path} · {len(self.plan.items)} pending items · method {METHOD_ID}" if self.path else
             f"plan not written (--dry-run) · {len(self.plan.items)} items · method {METHOD_ID}"),
        ]


def _date_nest(r: Row) -> str:
    ns = r.birthtime_ns or r.mtime_ns
    d = datetime.fromtimestamp(ns / 1e9)
    return f"{d:%Y}/{d:%Y-%m}"


def _node(r: Row) -> FileNode:
    mt = datetime.fromtimestamp(r.mtime_ns / 1e9).strftime("%Y-%m-%d") if r.mtime_ns else ""
    return FileNode(id=r.rel, rel=r.rel, name=r.name, ext=r.ext, size=r.size, mtime=mt, excerpt="", mtime_ns=r.mtime_ns)


def _parent(rel: str) -> str:
    return rel.rpartition("/")[0]


def reconcile_groups(raw: list[czkawka.RawGroup], byrel: dict[str, Row]) -> tuple[list[DupeGroup], int]:
    """Czkawka groups -> Dirlume groups: members must be indexed regular files with one SHA-256; keeper by
    identical.choose_keeper. Returns (groups, members dropped by the cross-check)."""
    out: list[DupeGroup] = []
    dropped = 0
    for g in raw:
        by_sha: dict[str, list[Row]] = {}
        for m in g.members:
            r = byrel.get(m)
            if r is None or not r.sha256:
                dropped += 1
                continue
            by_sha.setdefault(r.sha256, []).append(r)
        for sha, rows in sorted(by_sha.items()):
            if len(rows) < 2:
                dropped += len(rows)
                continue
            entries = [Entry(rel=r.rel, name=r.name, parent=_parent(r.rel), size=r.size, mtime_ns=r.mtime_ns) for r in rows]
            best, why = choose_keeper(entries)
            sens = sorted({r.sensitive_hint for r in rows if r.sensitive_hint})
            out.append(DupeGroup(id="g" + sha[:12], sha256=sha, size=rows[0].size, members=sorted(r.rel for r in rows),
                                 keeper=best.rel, reason=why, czkawka_hash=g.hash,
                                 report_only="a sensitive file (or a copy of one) is never deleted" if sens else ""))
    out.sort(key=lambda d: d.members[0])
    return out, dropped


def _user_rules(rules: list[dict] | None) -> list:
    from .userrules import Rule
    out = []
    for d in rules or []:
        try:
            out.append(Rule.from_dict(d))
        except (KeyError, TypeError, ValueError):
            continue                  # an invalid saved rule is shown by `dirlume rules`; it never blocks a proposal
    return out


def propose(root: str | os.PathLike, *, index: str | None = None, reindex: bool = True, pack: str | None = None,
            date_nest: bool = False, user_rules: list[dict] | None = None, czkawka_bin: str | None = None,
            config: ScanConfig | None = None, max_files: int | None = None, write: bool = True) -> RulesResult:
    """Build (and by default save) the rules-first partial plan for ROOT. Read-only on ROOT except plan.json."""
    rootp = check_path(str(root), "root", must_exist=True)
    assert rootp is not None
    rootp = Path(os.path.realpath(rootp))
    swap0 = memguard.used_swap_mb()
    ipath = indexdb.index_path_for(rootp, index)
    index_lines: list[str] = []
    if reindex:
        summ = indexdb.build_index(rootp, config, index=index, max_files=max_files)
        index_lines = summ.lines()
    rows = load_rows(ipath) if ipath.is_file() else []
    check_index(rootp, ipath, rows, fresh=not reindex)
    files = [r for r in rows if not r.is_dir and not r.skip_reason and r.sha256]
    skipped = [r for r in rows if not r.is_dir and (r.skip_reason or not r.sha256)]
    byrel = {r.rel: r for r in files}

    pack_data, pack_label = load_pack(pack)
    hits, ocounts = organize_simulate(pack_data, rootp)
    # files organize sees but the index does not hold (hidden, .dirlumeignore'd, or new since a --no-reindex index):
    # never proposed, only counted
    skipped_rels = {s.rel for s in skipped}
    unindexed = [h for h in hits if h.rel not in byrel and h.rel not in skipped_rels]
    hit_by = {h.rel: h for h in hits if h.rel in byrel}

    raw, cinfo = czkawka.run(rootp, czkawka_bin, exclude=[*OWN_DIRS, *NEVER_SCAN])
    groups, dropped = reconcile_groups(raw, byrel)
    surplus = {m: g for g in groups for m in g.surplus}
    keeper_of = {g.keeper: g for g in groups}
    urules = _user_rules(user_rules)

    from .userrules import evaluate
    specs: dict[str, dict] = {}
    in_place: list[str] = []
    kept_dupes: list[str] = []
    user_kept: list[str] = []
    now = time.time()
    for r in files:
        g = surplus.get(r.rel)
        if g is not None:
            specs[r.rel] = {"folder": _parent(r.rel), "source": "dupes", "rule": f"czkawka:{g.czkawka_hash[:12] or g.id}",
                            "change": "identical", "action": DUPE_ACTION, "keeper": g.keeper, "group": g.id,
                            "why": f"identical copy of the keeper ({g.reason}); to the Trash"}
            continue
        kg = keeper_of.get(r.rel)
        dupe_fields = {"keeper": r.rel, "group": kg.id} if kg else {}
        if r.sensitive_hint:
            folder = f"{SENSITIVE_FOLDER}/{r.sensitive_hint}"
            if folder == _parent(r.rel):
                in_place.append(r.rel)
                continue
            specs[r.rel] = {"folder": folder, "source": "rules", "rule": f"sensitive-name:{r.sensitive_hint}",
                            "change": "sensitive", "sensitive": r.sensitive_hint, **dupe_fields,
                            "why": f"name/extension hint: {r.sensitive_hint}"}
            continue
        if urules:
            o = evaluate(urules, _node(r), None, now)
            if o.rules and o.ignore:
                user_kept.append(r.rel)
                continue
            if o.rules and o.folder is not None:
                folder = "/".join(o.folder)
                if folder == _parent(r.rel):
                    in_place.append(r.rel)
                    continue
                specs[r.rel] = {"folder": folder, "source": "user-rule", "rule": ", ".join(o.rules), "change": "folder",
                                **dupe_fields, "why": f"user rule {o.rules[0]}"}
                continue
        h = hit_by.get(r.rel)
        if h is not None:
            folder = h.folder
            if date_nest and folder.split("/", 1)[0] in BUCKETS:
                folder = f"{folder}/{_date_nest(r)}"
            if folder == _parent(r.rel):
                in_place.append(r.rel)
                continue
            specs[r.rel] = {"folder": folder, "source": "dupes" if kg else "rules", "rule": h.rule, "change": "folder",
                            **dupe_fields, "why": f"organize rule {h.rule}" + (" (keeper of an identical group)" if kg else "")}
            continue
        if kg is not None:
            kept_dupes.append(r.rel)      # the keeper of a group whose type stays put: decided by the dupes step

    items: list[PlanItem] = []
    for n, rel in enumerate(sorted(specs), 1):
        s, r = specs[rel], byrel[rel]
        items.append(PlanItem(
            id=f"r{n:05d}", src=rel, sha256=r.sha256 or "", size=r.size, ext=split_ext(r.name)[1], old_name=r.name,
            para=s["folder"], subfolder="", name=r.name, conf_para=1.0, conf_subfolder=1.0, conf_name=1.0,
            why_para=s["why"], why_name="name kept", source=s["source"], change=s["change"], action=s.get("action", ""),
            keeper=s.get("keeper", ""), group=s.get("group", ""), sensitive=s.get("sensitive", ""), rule=s["rule"]))
    _carry_decisions(rootp, items)
    handled = set(specs) | set(in_place) | set(kept_dupes) | set(user_kept)
    leftovers = [r.rel for r in files if r.rel not in handled]

    folders = {r.rel for r in rows if r.is_dir and r.rel} | {_parent(r.rel) for r in files}
    for it in items:
        parts = it.para.split("/")
        folders |= {"/".join(parts[:i]) for i in range(1, len(parts) + 1)}
    folders.discard("")
    src_count = Counter(i.source for i in items)
    total = len(files)
    claimed = len(handled)
    counts = {
        "files": total, "claimed": claimed, "claimed_pct": round(100.0 * claimed / total, 1) if total else 0.0,
        "items": len(items), "rules": sum(1 for i in items if i.source == "rules" and not i.sensitive),
        "dupes": src_count.get("dupes", 0), "sensitive": sum(1 for i in items if i.sensitive),
        "user_rule": src_count.get("user-rule", 0) + len(user_kept), "in_place": len(in_place) + len(kept_dupes),
        "leftovers": len(leftovers), "skipped": len(skipped), "dupe_groups": len(groups),
        "surplus": sum(len(g.surplus) for g in groups), "report_only_groups": sum(1 for g in groups if g.report_only),
        "czkawka_dropped": dropped, "organize_errors": int(ocounts.get("errors", 0)) + int(ocounts.get("error_msgs", 0)),
        "organize_unindexed": len(unindexed), "organize_version": organize_version(), "czkawka_version": cinfo["version"],
        "date_nest": bool(date_nest), "pack": pack_label,
    }
    plan = ReviewPlan(
        root=str(rootp), targets=ParaTargets(["", *sorted(folders)], {}, "tidy", ""), items=items,
        skipped=[{"src": r.rel, "reason": r.skip_reason or "unhashed"} for r in skipped],
        passes={"index": "refreshed (incremental)" if reindex else "current (checked, not refreshed)",
                "organize": f"simulate (organize-tool {counts['organize_version']}, Python API)",
                "czkawka": f"czkawka_cli {cinfo['version']}: {len(groups)} groups"},
        stats={k: v for k, v in counts.items() if isinstance(v, int | float | bool | str)} | {"method": METHOD_ID},
        created=time.strftime("%Y-%m-%d %H:%M:%S"), mode="tidy", identical=DUPE_ACTION, method=METHOD_ID,
        report={"leftovers": leftovers, "in_place": sorted(in_place + kept_dupes), "user_kept": user_kept,
                "identical": {"projects": []},
                "rules_first": {"pack": pack_label, "date_nest": bool(date_nest), "czkawka_argv": cinfo["argv"],
                                "dupe_groups": [{"id": g.id, "keeper": g.keeper, "members": g.members, "reason": g.reason,
                                                 "czkawka_hash": g.czkawka_hash, "report_only": g.report_only}
                                                for g in groups]}})
    _swap_check(swap0)
    path = plan.save() if write else None
    return RulesResult(plan=plan, path=path, counts=counts, groups=groups, index_lines=index_lines)


def _swap_check(start: float | None) -> None:
    """Swap protection: stop (exit 4 in the CLI) before anything is written when used swap grew past stop_mb."""
    p = memguard.PROTECTION
    if not p.enabled or not p.stop_mb or start is None:
        return
    now = p.read()
    if now is not None and now - start >= p.stop_mb:
        raise memguard.SwapStop(f"used swap grew by {now - start:.0f} MB during the rules-first proposal "
                                f"(stop at +{p.stop_mb:g} MB); no plan was written")


def _carry_decisions(root: Path, items: list[PlanItem]) -> None:
    """A repeated proposal keeps the review decision of every item that is exactly the same as before."""
    p = plan_path(root)
    if not p.is_file():
        return
    try:
        old = ReviewPlan.load(p)
    except (OSError, ValueError, KeyError, TypeError):
        return
    if old.method != METHOD_ID:
        return
    key = lambda i: (i.src, i.sha256, i.para, i.name, i.action, i.keeper)  # noqa: E731
    prev = {key(i): i.status for i in old.items}
    for it in items:
        st = prev.get(key(it))
        if st in ("accepted", "rejected"):
            it.status = st


def settings_options(st: Any) -> dict:
    """(pack, date_nest, user rules) from a Settings object; the date nest is off unless turned on."""
    get = st.get if hasattr(st, "get") else (lambda k, d=None: d)
    rf = get(SETTINGS_KEY, {}) or {}
    return {"pack": str(rf.get("pack") or "") or None, "date_nest": bool(rf.get("date_nest", False)),
            "user_rules": list(get("rules", []) or [])}
