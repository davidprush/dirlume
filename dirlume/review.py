"""The reviewed deep-scan plan: per-file decisions, a SHA-256 plan hash, and apply of exactly that plan.

Flow: deep scan -> ReviewPlan (every item `pending`) -> review (accept / edit / reject) ->
finalize() (destinations fixed, numeric clash suffixes, hash) -> save -> apply_reviewed(hash).
apply_reviewed() refuses when the plan file was edited after finalising, when the hash David
approved differs, when any source file's bytes changed since the scan, or when a destination
leaves the PARA targets. The move itself reuses apply.py (journal, staging, rollback, undo,
never overwrite, never delete).

The plan file lives in the scanned folder's own `.dirlume/review/` (mode 600). It holds file
names because it is the local plan; summaries for reports use counts only (summary()).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import apply as applymod
from .names import safe_relative, split_ext
from .para import ParaTargets, name_issues, validate_destination
from .proposal import Proposal, Spec
from .scan import FileNode, Tree

PLAN_VERSION = 1
STATUSES = ("pending", "accepted", "rejected")
LEARNED_PREFIX = "Learned (review): "
LEARNED_TAG = "dirlume-learned"


def review_dir(root: str | Path) -> Path:
    return Path(root).resolve() / applymod.STATE_DIR / "review"


def plan_path(root: str | Path) -> Path:
    return review_dir(root) / "plan.json"


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


CHANGE_LABELS = {"rename": "rename", "folder": "folder rename", "identical": "identical copy", "duplicate": "identical copy",
                 "stray": "stray move", "sensitive": "sensitive move", "": "move"}


class PlanProblem(ValueError):
    """1.6.7: finalising stopped at one item. Carries the item id, its row number in the review (1-based, plan order),
    the change type and the rule it breaks, so the UI can name it plainly and jump to it. Never holds file contents."""

    def __init__(self, item_id: str, row: int, total: int, change: str, rule: str):
        self.item_id, self.row, self.total, self.change, self.rule = item_id, row, total, change, rule
        super().__init__(f"Row {row} of {total} ({change}, item {item_id}): {rule}.")


@dataclass
class PlanItem:
    id: str
    src: str                 # path relative to the scanned root
    sha256: str
    size: int
    ext: str
    old_name: str
    para: str
    subfolder: str
    name: str
    conf_para: float = 0.0
    conf_subfolder: float = 0.0
    conf_name: float = 0.0
    why_para: str = ""
    why_subfolder: str = ""
    why_name: str = ""
    source: str = "rules"    # model | rules | user-rule | inbox (confidence fallback) · 2.0: rules | dupes | embed | user-rule
    status: str = "pending"  # pending | accepted | rejected
    edited: bool = False
    cluster: str = ""
    dest: str = ""           # set by finalize(): para/subfolder/name with clash suffix
    kind: str = "file"       # file | unit (a project folder moved/renamed as ONE piece, never split)
    unit_kind: str = ""      # code | research | mixed (units only)
    files: int = 0           # files inside a unit (counts only)
    markers: list[str] = field(default_factory=list)   # project markers of a unit (git, python, node, …)
    change: str = ""         # 1.3 tidy: rename | folder | identical (1.4: duplicate) | stray
    action: str = ""         # 1.5 identical copies: "" = move · trash = to the Trash (restorable) · delete = PERMANENT (no undo)
    keeper: str = ""         # 1.5 identical copies: the copy that stays (re-verified before a delete)
    group: str = ""          # 1.5 identical copies: group id (g + SHA-256 prefix)
    sensitive: str = ""      # 1.6: the sensitive category (Keys, Credentials, Identity, Financial, Medical, Other); "" = not sensitive
    rule: str = ""           # 2.0.0-a2: the organize rule name, or the Czkawka group of a duplicate (optional; not hashed)

    @property
    def is_unit(self) -> bool:
        return self.kind == "unit"

    @property
    def deletes(self) -> bool:
        return self.action in ("trash", "delete")

    @property
    def folder(self) -> str:
        return "/".join(p for p in (self.para, self.subfolder) if p)

    @property
    def target(self) -> str:
        return f"{self.folder}/{self.name}" if self.folder else self.name

    @property
    def confidence(self) -> float:
        return min(self.conf_para, self.conf_subfolder if self.subfolder else 1.0, self.conf_name)


@dataclass
class ReviewPlan:
    root: str
    targets: ParaTargets
    threshold: float = 0.7
    items: list[PlanItem] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)   # {"src", "reason"} — placeholders, unreadable
    models: dict = field(default_factory=dict)          # names of the local models used (no content)
    passes: dict = field(default_factory=dict)          # pass -> "ran" | "skipped: why"
    stats: dict = field(default_factory=dict)           # counts only
    created: str = ""
    hash: str = ""                                      # set by finalize(); "" = not finalised / changed since
    version: int = PLAN_VERSION
    warnings: list[str] = field(default_factory=list)   # visible problems (e.g. the model produced nothing)
    mode: str = "para"                                  # para (1.2 deep scan) | tidy (1.3: structure preserved)
    report: dict = field(default_factory=dict)          # tidy: junk, empty folders, unfixable names (listed, never moved)
    identical: str = ""                                 # 1.5 tidy: consolidate | trash | permanent ("" = identical files off)
    method: str = ""                                    # 1.7.5: the chosen method's id when built from its proposal

    @property
    def is_tidy(self) -> bool:
        return self.mode == "tidy"

    def check_destination(self, it: PlanItem, folder: str | None = None, subfolder: str | None = None) -> tuple[str, str]:
        """Validated (folder, subfolder) for an item: PARA targets for deep-scan plans, existing folders for tidy plans."""
        folder = it.para if folder is None else folder
        subfolder = it.subfolder if subfolder is None else subfolder
        if not self.is_tidy:
            return validate_destination(self.targets, folder, subfolder)
        f = "/".join(p for p in str(folder or "").replace("\\", "/").split("/") if p)
        if subfolder:
            raise ValueError("Tidy keeps your folders: choose one of the existing folders (no new subfolders).")
        if f not in self.targets.buckets:
            raise ValueError(f"Folder {f or '(top level)'!r} is not an existing folder of this tidy scan.")
        return f, ""

    def name_problems(self, it: PlanItem, name: str) -> list[str]:
        if it.sensitive and name == it.old_name and "/" not in name and name not in (".", ".."):
            return []     # 1.6: a sensitive file keeps its own name as it is (.env, a leading date …); it is never renamed
        from .tidyname import LEADING_DATE_RULE, leading_date, name_problems
        if self.is_tidy:
            return name_problems(name, it.ext, it.kind == "dir")
        out = name_issues(name, it.ext)
        if not it.is_unit and leading_date(split_ext(name)[0] if it.ext else name) is not None:
            out.append(LEADING_DATE_RULE)        # 1.6.7: PARA plans follow the same date-suffix policy
        return out

    # --- 1.6.7 live validation: the same rules finalize() enforces, per item, before finalising -------------
    def item_problems(self, it: PlanItem) -> list[str]:
        """The rules this item breaks as it stands (empty = valid). Rejected items never count."""
        if it.status == "rejected" or it.deletes:
            return []
        out: list[str] = []
        try:
            self.check_destination(it)
        except ValueError as exc:
            out.append(f"destination: {exc}")
        out += [f"name: {p}" for p in self.name_problems(it, it.name)]
        return out

    def problem_items(self) -> list[PlanItem]:
        return [i for i in self.items if self.item_problems(i)]

    def change_label(self, it: PlanItem) -> str:
        if it.is_unit:
            return "project folder"
        return CHANGE_LABELS.get(it.change, it.change or "move") if self.is_tidy else (
            "sensitive move" if it.sensitive else "PARA move")

    def problem_for(self, it: PlanItem, rule: str) -> PlanProblem:
        row = next((n for n, i in enumerate(self.items, 1) if i is it), 0)
        return PlanProblem(it.id, row, len(self.items), self.change_label(it), rule)

    def fix_leading_date(self, iid: str) -> PlanItem:
        """Review quick fix (d): move a leading date in the proposed name to the end; validated like an edit."""
        from .tidyname import move_date_to_end
        it = self.item(iid)
        new = move_date_to_end(it.name, it.kind == "dir")
        if new == it.name:
            raise ValueError("This name does not start with a date.")
        return self.edit(iid, name=new)

    # --- lookups and decisions ---------------------------------------------------
    def by_id(self) -> dict[str, PlanItem]:
        return {i.id: i for i in self.items}

    def item(self, iid: str) -> PlanItem:
        it = self.by_id().get(iid)
        if it is None:
            raise KeyError(f"no plan item {iid!r}")
        return it

    def _changed(self) -> None:
        self.hash = ""
        for i in self.items:
            i.dest = ""

    def accept(self, iid: str) -> PlanItem:
        it = self.item(iid)
        it.status = "accepted"
        self._changed()
        return it

    def reject(self, iid: str) -> PlanItem:
        it = self.item(iid)
        it.status = "rejected"
        self._changed()
        return it

    def reset(self, iid: str) -> PlanItem:
        it = self.item(iid)
        it.status = "pending"
        self._changed()
        return it

    def edit(self, iid: str, para: str | None = None, subfolder: str | None = None, name: str | None = None) -> PlanItem:
        """Validate first, change nothing on error (the caller keeps the user's input)."""
        it = self.item(iid)
        if it.deletes:
            raise ValueError("An identical copy that is deleted has no destination to edit: reject it (x) to keep it, "
                             "or press k to choose another keeper.")
        new_para = it.para if para is None else para
        new_sub = it.subfolder if subfolder is None else subfolder
        if self.is_tidy and it.kind == "dir" and new_para != it.para:
            raise ValueError("A folder is renamed in place; only its name can change.")
        bucket, sub = self.check_destination(it, new_para, new_sub)
        new_name = it.name if name is None else name.strip()
        bad = self.name_problems(it, new_name)
        if bad:
            raise ValueError(f"Name {new_name!r}: {'; '.join(bad)}.")
        it.para, it.subfolder, it.name = bucket, sub, new_name
        it.edited, it.status = True, "accepted"
        it.source = "user" if it.source != "user-rule" else it.source
        self._changed()
        return it

    def identical_group(self, gid: str) -> dict | None:
        for g in ((self.report or {}).get("identical") or {}).get("groups") or []:
            if g.get("id") == gid:
                return g
        return None

    def next_keeper(self, iid: str) -> str:
        """1.5 review key k: make the next copy of this item's identical group the keeper. The old keeper takes the moved /
        deleted slot (with its own path); a copy inside a project folder never leaves, and when a group has project copies
        the keeper is always one of them. Returns the new keeper."""
        it = self.item(iid)
        g = self.identical_group(it.group) if it.change == "identical" else None
        if g is None:
            raise ValueError("k changes the keeper of an identical-files row; this row is not one.")
        proj = list(g.get("project") or [])
        allowed = sorted(proj or g["members"])
        old = g["keeper"]
        if len(allowed) < 2:
            raise ValueError("No other copy can be the keeper here (copies inside project folders never move).")
        new = allowed[(allowed.index(old) + 1) % len(allowed)] if old in allowed else allowed[0]
        mine = [i for i in self.items if i.group == it.group and i.change == "identical"]
        slot = next((i for i in mine if i.src == new), None)
        if slot is not None and old not in proj:
            folder_name = ((self.report or {}).get("identical") or {}).get("folder", "_Duplicates")
            parent = old.rpartition("/")[0] if "/" in old else ""
            name = old.rpartition("/")[2]
            if not slot.action:
                slot.para = "/".join(p for p in (folder_name, parent) if p)
                if slot.para not in self.targets.buckets:
                    self.targets.buckets.append(slot.para)
            slot.src, slot.old_name, slot.name = old, name, name
            slot.ext = split_ext(name)[1]
            slot.status, slot.edited = "pending", True
            # the old keeper now leaves: drop its other proposals (a re-run proposes the new keeper's name if needed)
            self.items = [i for i in self.items if i is slot or i.src != old]
        g["keeper"], g["reason"] = new, "chosen by you (k)"
        for i in self.items:
            if i.group == it.group and i.change == "identical":
                i.keeper = new
                note = f"identical (SHA-256) to {new}; keeper: chosen by you (k)"
                tail = {"trash": "; sent to the Trash (restorable)", "delete": "; PERMANENTLY deleted (no undo)"}.get(
                    i.action, "; moved into " + (((self.report or {}).get("identical") or {}).get("folder", "_Duplicates")))
                i.why_name, i.why_para = note, note + tail
        self._changed()
        return new

    def accept_all(self, min_confidence: float | None = None, include_inbox: bool = True) -> int:
        n = 0
        for it in self.items:
            if it.status != "pending":
                continue
            if min_confidence is not None and it.confidence < min_confidence:
                continue
            if not include_inbox and not self.is_tidy and it.para == self.targets.inbox:
                continue
            it.status = "accepted"
            n += 1
        if n:
            self._changed()
        return n

    # --- 1.6.5: Undo all (reset every decision) and its in-review restore --------------------
    def decisions(self) -> dict[str, str]:
        return {i.id: i.status for i in self.items}

    def reset_all(self) -> dict[str, str]:
        """Every decision back to pending; returns the previous decisions so the review can restore them."""
        before = self.decisions()
        for i in self.items:
            i.status = "pending"
        if any(v != "pending" for v in before.values()):
            self._changed()
        return before

    def restore(self, before: dict[str, str]) -> int:
        n = 0
        for i in self.items:
            st = before.get(i.id)
            if st in STATUSES and st != i.status:
                i.status, n = st, n + 1
        if n:
            self._changed()
        return n

    def counts(self) -> dict[str, int]:
        c = Counter(i.status for i in self.items)
        return {s: c.get(s, 0) for s in STATUSES}

    # --- finalising and hashing ------------------------------------------------------
    def finalize(self) -> str:
        """Fix destinations (numeric suffix on clashes, never overwrite) and compute the hash."""
        root = Path(self.root)
        accepted = sorted((i for i in self.items if i.status == "accepted"), key=lambda i: (i.target.lower(), i.src))
        moving = {i.src for i in accepted}
        if self.is_tidy:
            moving_l = {m.lower() for m in moving}
            units = {i.src for i in self.items if i.is_unit}
        else:
            moving_l = set()
            units = {i.src for i in self.items if i.is_unit}
        taken: set[str] = set()
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            prefix = "" if rel_dir == "." else rel_dir + "/"
            for d in [d for d in dirnames if prefix + d in units]:   # never look inside a project unit
                if prefix + d not in moving:
                    taken.add((prefix + d).lower())
            dirnames[:] = [d for d in dirnames if d != applymod.STATE_DIR and prefix + d not in units]
            for n in filenames:
                rel = n if rel_dir == "." else f"{rel_dir}/{n}"
                if rel not in moving:
                    taken.add(rel.lower())
            for d in dirnames:  # a folder blocks a file of the same name
                rel = (d if rel_dir == "." else f"{rel_dir}/{d}").lower()
                if rel not in moving_l:
                    taken.add(rel)
        for i in self.items:
            i.dest = ""
        unit_dirs = [u.lower() + "/" for u in units]
        for i in accepted:
            if i.deletes:      # 1.5: a deleted identical copy has no destination
                i.dest = ""
                continue
            try:
                self.check_destination(i)
            except ValueError as exc:
                raise self.problem_for(i, f"destination: {str(exc).rstrip('.')}") from exc
            if any((i.folder + "/").lower().startswith(u) for u in unit_dirs):
                raise self.problem_for(i, "its folder lies inside a project folder; project folders are never split")
            bad = self.name_problems(i, i.name)
            if bad:
                raise self.problem_for(i, f"name: {'; '.join(bad)}")
            stem, ext = split_ext(i.name) if i.kind != "dir" else (i.name, "")
            cand, k = i.target, 2
            while cand.lower() in taken:
                cand = f"{i.folder}/{stem}-{k}{'.' + ext if ext else ''}" if i.folder else f"{stem}-{k}{'.' + ext if ext else ''}"
                k += 1
            taken.add(cand.lower())
            i.dest = cand
        self.hash = self.compute_hash()
        return self.hash

    def canonical(self) -> bytes:
        rows = [{"src": i.src, "sha256": i.sha256, "size": i.size, "dest": i.dest, "old_name": i.old_name,
                 "para": i.para, "subfolder": i.subfolder, "name": i.name, **({"kind": i.kind} if i.kind != "file" else {}),
                 **({"action": i.action} if i.action else {}), **({"keeper": i.keeper} if i.keeper else {}),
                 **({"sensitive": i.sensitive} if i.sensitive else {})}
                for i in sorted((i for i in self.items if i.status == "accepted"), key=lambda i: i.src)]
        body = {"version": self.version, "root": self.root, "threshold": self.threshold,
                "targets": self.targets.fingerprint(), "accepted": rows, **({"mode": self.mode} if self.is_tidy else {}),
                **({"identical": self.identical} if self.identical else {})}
        return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    def compute_hash(self) -> str:
        return hashlib.sha256(self.canonical()).hexdigest()

    # --- persistence ------------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"version": self.version, "root": self.root, "created": self.created, "threshold": self.threshold,
                "targets": self.targets.to_dict(), "models": self.models, "passes": self.passes, "stats": self.stats,
                "skipped": self.skipped, "items": [asdict(i) for i in self.items], "hash": self.hash,
                "warnings": self.warnings, "mode": self.mode, "report": self.report, "identical": self.identical,
                **({"method": self.method} if self.method else {})}

    @classmethod
    def from_dict(cls, d: dict) -> ReviewPlan:
        known = set(PlanItem.__dataclass_fields__)
        return cls(root=str(d["root"]), targets=ParaTargets.from_dict(d.get("targets") or {}),
                   threshold=float(d.get("threshold", 0.7)),
                   items=[PlanItem(**{k: v for k, v in it.items() if k in known}) for it in d.get("items") or []],
                   skipped=list(d.get("skipped") or []), models=dict(d.get("models") or {}), passes=dict(d.get("passes") or {}),
                   stats=dict(d.get("stats") or {}), created=str(d.get("created") or ""), hash=str(d.get("hash") or ""),
                   version=int(d.get("version", PLAN_VERSION)), warnings=[str(w) for w in d.get("warnings") or []],
                   mode=str(d.get("mode") or "para"), report=dict(d.get("report") or {}), identical=str(d.get("identical") or ""),
                   method=str(d.get("method") or ""))

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path) if path else plan_path(self.root)
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(p.parent, 0o700)
        except OSError:
            pass
        tmp = p.with_name(p.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=1, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
        return p

    @classmethod
    def load(cls, path: str | Path) -> ReviewPlan:
        p = Path(path)
        if p.is_dir():
            p = plan_path(p)
        if not p.is_file():
            raise FileNotFoundError(f"No reviewed plan at {p}. Run `dirlume deep-scan FOLDER` first.")
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))

    # --- reports (counts only, never names or contents) ----------------------------------
    def summary(self) -> dict:
        acc = [i for i in self.items if i.status == "accepted"]
        return {"files": len(self.items), "units": sum(1 for i in self.items if i.is_unit), **self.counts(),
                "to_inbox": sum(1 for i in self.items if i.para == self.targets.inbox),
                "below_threshold": sum(1 for i in self.items if i.source == "inbox"),
                "by_bucket": dict(Counter(i.para for i in self.items)),
                "accepted_by_bucket": dict(Counter(i.para for i in acc)),
                "renamed": sum(1 for i in self.items if i.name != i.old_name),
                "skipped": dict(Counter(s.get("reason", "?") for s in self.skipped)),
                "sources": dict(Counter(i.source for i in self.items)),
                "targets": self.targets.source, "threshold": self.threshold, "passes": self.passes,
                "hash": self.hash or "(not finalised)", "warnings": len(self.warnings),
                "model_ok": int(self.stats.get("model_ok", 0)), "model_cached": int(self.stats.get("model_cached", 0))}


def tidy_summary(plan: ReviewPlan) -> dict:
    """Counts only (no names) for a tidy plan."""
    ch = Counter(i.change for i in plan.items)
    r = plan.report or {}
    return {"items": len(plan.items), **plan.counts(), "renames": ch.get("rename", 0), "folders": ch.get("folder", 0),
            "titles": sum(1 for i in plan.items if i.source == "model"), "duplicates": ch.get("identical", 0) + ch.get("duplicate", 0),
            "dup_groups": int(r.get("dup_groups", 0)), "stray": ch.get("stray", 0), "unfixable": len(r.get("unfixable") or []),
            "name_taken": len(r.get("name_taken") or []), "junk": len(r.get("junk") or []), "empty": len(r.get("empty") or []),
            "files": int(plan.stats.get("files", 0)), "dirs": int(plan.stats.get("dirs", 0)),
            "good": int(plan.stats.get("good_names", 0)), "skipped": dict(Counter(s.get("reason", "?") for s in plan.skipped)),
            "issues": dict(plan.stats.get("issues") or {}), "hash": plan.hash or "(not finalised)", "passes": plan.passes,
            **identical_summary(plan), **sensitive_summary(plan)}


def sensitive_summary(plan: ReviewPlan) -> dict:
    """1.6 counts only (never names or matched text): sensitive proposals per category, report-only, copies, classifier.
    1.6.2: weak rule hits are report-only too; counts per reason code (sensitive_reasons, …_by_reason)."""
    from .sensitive import CATEGORIES
    rep = (plan.report or {}).get("sensitive")
    if rep is None and not any(i.sensitive for i in plan.items):
        return {"sensitive_mode": "off", "sensitive": 0, "sensitive_by_category": {}, "sensitive_report_only": 0,
                "sensitive_split": {}, "sensitive_ai_report_only": 0, "sensitive_ai_report_only_by_category": {},
                "sensitive_duplicates": 0, "sensitive_ai": {}, "sensitive_weak": 0, "sensitive_weak_by_category": {},
                "sensitive_reasons": {}, "sensitive_proposed_by_reason": {}, "sensitive_report_only_by_reason": {},
                "sensitive_report_only_total": 0}
    rep = rep or {}
    c = Counter(i.sensitive for i in plan.items if i.sensitive)
    ro = dict(rep.get("report_only") or {})
    aro = {k: int(v) for k, v in (rep.get("ai_report_only") or {}).items()}
    wk = {k: int(v) for k, v in (rep.get("weak") or {}).items()}
    split = {k: {"proposed": c.get(k, 0), "report_only": int(ro.get(k, 0)) + aro.get(k, 0) + wk.get(k, 0)} for k in CATEGORIES}
    pbr = Counter({k: int(v) for k, v in (rep.get("proposed_by_reason") or {}).items()})
    if not pbr and c:
        pbr = Counter({"unknown": sum(c.values())})
    robr = Counter({k: int(v) for k, v in (rep.get("report_only_by_reason") or {}).items()})

    def srt(cn: Counter) -> dict:
        return dict(sorted(((k, v) for k, v in cn.items() if v), key=lambda kv: (-kv[1], kv[0])))
    return {"sensitive_split": split, "sensitive_ai_report_only": sum(aro.values()), "sensitive_ai_report_only_by_category": aro,
            "sensitive_mode": "on", "sensitive": sum(c.values()), "sensitive_by_category": {k: c.get(k, 0) for k in CATEGORIES},
            "sensitive_report_only": sum(int(v) for v in ro.values()), "sensitive_report_only_by_category": ro,
            "sensitive_duplicates": int(rep.get("duplicates", 0)), "sensitive_ai": dict(rep.get("ai") or {}),
            "sensitive_weak": sum(wk.values()), "sensitive_weak_by_category": wk,
            "sensitive_report_only_total": sum(v["report_only"] for v in split.values()),
            "sensitive_reasons": srt(pbr + robr), "sensitive_proposed_by_reason": srt(pbr),
            "sensitive_report_only_by_reason": srt(robr)}


def sensitive_line(plan: ReviewPlan) -> str:
    t = sensitive_summary(plan)
    if t["sensitive_mode"] == "off":
        return "sensitive files: off"
    cats = " · ".join(f"{k} {v}" for k, v in t["sensitive_by_category"].items() if v) or "none"
    ai = t["sensitive_ai"]
    return (f"sensitive files: {t['sensitive']} → _Sensitive_Data (undoable, never deleted; {cats}) · identical copies of them "
            f"{t['sensitive_duplicates']} · report-only in project folders {t['sensitive_report_only']}"
            + (f" · weak matches report-only (not proposed) {t['sensitive_weak']}" if t.get("sensitive_weak") else "")
            + (" · classifier report-only (not proposed) " + str(t["sensitive_ai_report_only"]) + " ("
               + (" · ".join(f"{k} {v}" for k, v in t["sensitive_ai_report_only_by_category"].items() if v)) + ")"
               if t.get("sensitive_ai_report_only") else "")
            + (f" · local classifier asked {ai.get('asked', 0)} (cached {ai.get('cached', 0)}, found {ai.get('found', 0)})" if ai else ""))


def identical_summary(plan: ReviewPlan) -> dict:
    """1.5 counts only: groups, extra copies, bytes reclaimable, the mode, and what was skipped."""
    ident = ((plan.report or {}).get("identical") or {}).get("totals") or {}
    return {"identical_mode": plan.identical or "off", "identical_groups": int(ident.get("groups", 0)),
            "identical_extras": int(ident.get("extras", 0)), "identical_bytes": int(ident.get("bytes", 0)),
            "identical_report_only": int(ident.get("report_only", 0)), "hardlinks": int(ident.get("hardlinks", 0)),
            "symlinks": int(ident.get("symlinks", 0)), "placeholders": int(ident.get("placeholders", 0)),
            "zero_byte": len((plan.report or {}).get("zero_byte") or []),
            "trash": sum(1 for i in plan.items if i.action == "trash"), "permanent": sum(1 for i in plan.items if i.action == "delete")}


def identical_line(plan: ReviewPlan) -> str:
    t = identical_summary(plan)
    if t["identical_mode"] == "off":
        return "identical files: off"
    from .scan import format_bytes as format_size
    where = {"consolidate": f"→ {(plan.report.get('identical') or {}).get('folder', '_Duplicates')} (undoable)",
             "trash": "→ DELETE to the Trash (restorable)", "permanent": "→ PERMANENT DELETE (NO UNDO)"}[t["identical_mode"]]
    return (f"identical files (by content): {t['identical_groups']} groups · {t['identical_extras']} extra copies · "
            f"{format_size(t['identical_bytes'])} reclaimable {where} · report-only (all in project folders) "
            f"{t['identical_report_only']} · skipped: hard links {t['hardlinks']}, symlinks {t['symlinks']}, placeholders "
            f"{t['placeholders']} · zero-byte files listed {t['zero_byte']}")


def summary_lines(plan: ReviewPlan) -> list[str]:
    if plan.is_tidy:
        t = tidy_summary(plan)
        lines = [f"WARNING: {w}" for w in plan.warnings]
        if plan.identical == "permanent":
            lines.append("WARNING: identical copies will be PERMANENTLY DELETED (no undo) — chosen for this run only.")
        elif plan.identical == "trash":
            lines.append("WARNING: identical copies will be sent to the Trash (restorable) — chosen for this run only.")
        lines += [f"tidy · {t['files']} files · {t['dirs']} folders scanned · {t['good']} good names left as they are · structure kept (no new folders)",
                  f"proposals {t['items']} (pending {t['pending']} · accepted {t['accepted']} · rejected {t['rejected']}): "
                  f"rename {t['renames']} files · rename {t['folders']} folders · {t['titles']} model titles · "
                  f"identical copies {t['duplicates']} (in {t['dup_groups']} groups) · stray {t['stray']}",
                  identical_line(plan),
                  sensitive_line(plan),
                  f"listed only (nothing moves): unfixable names {t['unfixable']} · name taken {t['name_taken']} · junk {t['junk']} · "
                  f"empty folders {t['empty']} · zero-byte files {t['zero_byte']}",
                  "issues: " + (", ".join(f"{k} {v}" for k, v in sorted(t["issues"].items())) or "none"),
                  "skipped: " + (", ".join(f"{k} {v}" for k, v in sorted(t["skipped"].items())) or "none"),
                  "passes: " + (", ".join(f"{k} {v}" for k, v in t["passes"].items()) or "-"),
                  f"plan hash {t['hash']}"]
        return lines + _warn_log_line(plan)
    s = plan.summary()
    lines = [f"WARNING: {w}" for w in plan.warnings]
    lines += [f"files {s['files']} · pending {s['pending']} · accepted {s['accepted']} · rejected {s['rejected']} · "
             f"to inbox {s['to_inbox']} (below threshold {s['below_threshold']}) · renamed {s['renamed']}"
             + (f" · project folders {s['units']} (each kept whole)" if s["units"] else ""),
             "by bucket: " + (", ".join(f"{k} {v}" for k, v in sorted(s["by_bucket"].items())) or "-"),
             "skipped: " + (", ".join(f"{k} {v}" for k, v in sorted(s["skipped"].items())) or "none"),
             "passes: " + ", ".join(f"{k} {v}" for k, v in s["passes"].items()),
             f"PARA targets: {s['targets']} · threshold {s['threshold']} · plan hash {s['hash']}"]
    return lines + _warn_log_line(plan)


def _warn_log_line(plan: ReviewPlan) -> list[str]:
    """1.4: PDF/font library warnings are never printed; only their count and where the log is."""
    n = int(plan.stats.get("extract_warnings") or 0)
    if not n:
        return []
    from .extract import warnings_log
    return [f"extraction warnings: {n} (PDF/font libraries; written to {warnings_log()}, not shown here)"]


# ---------------------------------------------------------------- rule learning
def learned_rules(plan: ReviewPlan, existing: list[dict] | None = None) -> list[dict]:
    """Turn accepted/rejected decisions into user rules (Rule dicts), merged into existing ones.

    Accepted: one rule per PARA destination, matching the exact original names -> move there.
    Rejected: one rule matching those names -> ignore (leave in place). Exact-name matching keeps
    the rules predictable; nothing is generalised behind the user's back."""
    rules = [dict(r) for r in (existing or [])]
    if plan.is_tidy:
        return rules  # tidy decisions are about names, not filing rules
    by_name = {r.get("name"): r for r in rules}

    def add(rule_name: str, names: list[str], actions: list[dict]) -> None:
        if not names:
            return
        cur = by_name.get(rule_name)
        if cur is None:
            cur = {"name": rule_name, "match": "any", "conditions": [], "actions": actions, "stop": True, "enabled": True}
            rules.insert(0, cur)  # learned rules run before generic ones
            by_name[rule_name] = cur
        have = {str(c.get("value")) for c in cur["conditions"]}
        cur["conditions"] += [{"field": "name", "op": "is", "value": n} for n in sorted(set(names)) if n not in have]

    folders: dict[str, list[str]] = {}
    rejected: list[str] = []
    for it in plan.items:
        if it.is_unit:
            continue  # rules match file names; a project folder decision is not generalised
        if it.status == "accepted":
            folders.setdefault(it.folder, []).append(it.old_name)
        elif it.status == "rejected":
            rejected.append(it.old_name)
    for folder, names in sorted(folders.items()):
        add(LEARNED_PREFIX + folder, names, [{"type": "move", "to": folder}, {"type": "tag", "value": LEARNED_TAG}])
    add(LEARNED_PREFIX + "leave in place", rejected, [{"type": "ignore"}])
    return rules


# ---------------------------------------------------------------- hashed apply
class PlanMismatch(applymod.SafetyError):
    """The plan on disk is not the one that was reviewed and approved."""


def verify(plan: ReviewPlan, expected_hash: str, check_sources: bool = True) -> list[PlanItem]:
    """Every check apply needs; returns the accepted items or raises PlanMismatch / ChangedError."""
    expected = (expected_hash or "").strip().lower()
    if not plan.hash:
        raise PlanMismatch("The plan is not finalised. Finish the review, then run `dirlume plan-hash FOLDER`.")
    actual = plan.compute_hash()
    if actual != plan.hash:
        raise PlanMismatch("The plan file changed after review (its content no longer matches its hash). Review it again.")
    if len(expected) != 64 or expected != actual:
        raise PlanMismatch(f"Plan hash mismatch: approved {expected[:16] or '(none)'}…, plan is {actual[:16]}…. "
                           f"Apply only the exact reviewed plan: dirlume apply-plan FOLDER --hash {actual}")
    root = Path(plan.root)
    items = [i for i in plan.items if i.status == "accepted"]
    if plan.is_tidy:
        return _verify_tidy(plan, items, root, check_sources)
    dests: set[str] = set()
    for i in items:
        if safe_relative(i.src) != i.src or safe_relative(i.dest) != i.dest or not i.dest:
            raise PlanMismatch(f"Unsafe path in plan item {i.id}.")
        validate_destination(plan.targets, i.para, i.subfolder)
        if i.dest.rsplit("/", 1)[0] != i.folder or name_issues(i.dest.rsplit("/", 1)[-1], i.ext):
            raise PlanMismatch(f"Destination of item {i.id} is outside its PARA folder or has an invalid name.")
        for u in plan.items:
            if u.is_unit and (i.dest.lower() + "/").startswith(u.src.lower() + "/") and u is not i:
                raise PlanMismatch(f"Item {i.id} would land inside a project folder; project folders are never split.")
        if i.is_unit and (i.dest.lower() + "/").startswith(i.src.lower() + "/"):
            raise PlanMismatch(f"Project folder {i.id} cannot move inside itself.")
        if i.dest.lower() in dests:
            raise PlanMismatch("Two plan items share one destination.")
        dests.add(i.dest.lower())
        if check_sources and i.is_unit:
            from .projects import unit_digest
            p = applymod.inside(root, i.src)
            if not p.is_dir() or p.is_symlink():
                raise applymod.ChangedError(f"Item {i.id}: project folder is missing. Rescan.")
            if unit_digest(p)[0] != i.sha256:
                raise applymod.ChangedError(f"Item {i.id}: something inside the project folder changed since the deep scan. "
                                            "Rescan and review again.")
        elif check_sources:
            p = applymod.inside(root, i.src)
            if not p.is_file() or p.is_symlink():
                raise applymod.ChangedError(f"Item {i.id}: source is missing or no longer a regular file. Rescan.")
            if p.stat().st_size != i.size or sha256_file(p) != i.sha256:
                raise applymod.ChangedError(f"Item {i.id}: file content changed since the deep scan. Rescan and review again.")
    return items


def _verify_tidy(plan: ReviewPlan, items: list[PlanItem], root: Path, check_sources: bool) -> list[PlanItem]:
    from .projects import unit_digest
    dests: set[str] = set()
    srcs = {i.src.lower() for i in items}
    leaving = {i.src for i in items if i.change == "identical"}
    units = [u.src.lower() + "/" for u in plan.items if u.is_unit]
    projects = [p.lower() + "/" for p in ((plan.report or {}).get("identical") or {}).get("projects", [])]
    sens_files = set(((plan.report or {}).get("sensitive") or {}).get("files") or []) | {i.src for i in plan.items if i.sensitive}
    for i in items:
        if i.deletes and (i.src in sens_files or i.sensitive):
            raise PlanMismatch(f"Item {i.id}: a sensitive file (or a copy of one) is never deleted.")
        if i.sensitive and any((i.src.lower()).startswith(u) for u in units + projects):
            raise PlanMismatch(f"Item {i.id}: files inside project folders are never moved.")
        if i.change == "identical":
            want = {"consolidate": "", "trash": "trash", "permanent": "delete"}.get(plan.identical or "consolidate")
            if i.action != want:
                raise PlanMismatch(f"Item {i.id}: its identical-files action does not match the plan's mode ({plan.identical}).")
            if not i.keeper or safe_relative(i.keeper) != i.keeper or i.keeper in leaving:
                raise PlanMismatch(f"Item {i.id}: its keeper is missing or leaves too; one copy must always stay.")
            if any((i.src.lower()).startswith(u) for u in units + projects):
                raise PlanMismatch(f"Item {i.id}: files inside project folders are never moved or deleted.")
        if i.deletes:
            if safe_relative(i.src) != i.src or i.dest:
                raise PlanMismatch(f"Unsafe path in plan item {i.id}.")
            if check_sources:
                p = applymod.inside(root, i.src)
                if not p.is_file() or p.is_symlink():
                    raise applymod.ChangedError(f"Item {i.id}: source is missing or no longer a regular file. Run tidy again.")
                if p.stat().st_size != i.size or sha256_file(p) != i.sha256:
                    raise applymod.ChangedError(f"Item {i.id}: file content changed since the tidy scan. Run tidy again.")
            continue
        if safe_relative(i.src) != i.src or safe_relative(i.dest) != i.dest or not i.dest:
            raise PlanMismatch(f"Unsafe path in plan item {i.id}.")
        try:
            plan.check_destination(i)
        except ValueError as exc:
            raise PlanMismatch(f"Item {i.id}: {exc}") from None
        name = i.dest.rpartition("/")[2]
        if i.dest.rpartition("/")[0] != i.folder or plan.name_problems(i, name):
            raise PlanMismatch(f"Destination of item {i.id} is outside its folder or has an invalid name.")
        if i.kind == "dir" and i.src.rpartition("/")[0] != i.folder:
            raise PlanMismatch(f"Folder item {i.id} may only be renamed in place.")
        for u in plan.items:
            if u.is_unit and u is not i and (i.dest.lower() + "/").startswith(u.src.lower() + "/"):
                raise PlanMismatch(f"Item {i.id} would land inside a project folder; project folders are never split.")
        if i.dest.lower() in dests or (i.dest.lower() in srcs and i.dest.lower() != i.src.lower()):
            raise PlanMismatch("Two plan items share one destination.")
        dests.add(i.dest.lower())
        if not check_sources:
            continue
        p = applymod.inside(root, i.src)
        if i.kind == "dir":
            if not p.is_dir() or p.is_symlink():
                raise applymod.ChangedError(f"Item {i.id}: folder is missing. Run tidy again.")
            if unit_digest(p)[0] != i.sha256:
                raise applymod.ChangedError(f"Item {i.id}: something inside the folder changed since the tidy scan. Run tidy again.")
        else:
            if not p.is_file() or p.is_symlink():
                raise applymod.ChangedError(f"Item {i.id}: source is missing or no longer a regular file. Run tidy again.")
            if p.stat().st_size != i.size or sha256_file(p) != i.sha256:
                raise applymod.ChangedError(f"Item {i.id}: file content changed since the tidy scan. Run tidy again.")
    return items


ACTION_LABELS = (("renames", "renames"), ("moves", "moves into existing folders"), ("projects", "project folders moved whole"),
                 ("duplicates", "identical copies → _Duplicates"), ("sensitive", "sensitive files → _Sensitive_Data"),
                 ("trash", "identical copies to the Trash"), ("delete", "identical copies PERMANENTLY deleted"))


def action_counts(plan: ReviewPlan) -> dict[str, int]:
    """1.6.5: the accepted changes by action type (counts only; for the Apply changes dialog)."""
    out = {k: 0 for k, _ in ACTION_LABELS}
    for i in plan.items:
        if i.status != "accepted":
            continue
        if i.action == "trash":
            out["trash"] += 1
        elif i.action == "delete":
            out["delete"] += 1
        elif i.sensitive:
            out["sensitive"] += 1
        elif i.change in ("identical", "duplicate"):
            out["duplicates"] += 1
        elif i.is_unit:
            out["projects"] += 1
        elif plan.is_tidy and i.change != "stray" and i.folder == _parent(i.src):
            out["renames"] += 1
        else:
            out["moves"] += 1
    return out


def _parent(rel: str) -> str:
    par = Path(rel).parent.as_posix()
    return "" if par == "." else par


def dry_run_counts(plan: ReviewPlan, expected_hash: str) -> dict[str, int]:
    """1.6.5: the same checks as apply (hash, every source still the same content), nothing written; counts only."""
    items = verify(plan, expected_hash)
    dels = [i for i in items if i.deletes]
    return {"checked": len(items), "renames_moves": len(items) - len(dels),
            "trash": sum(1 for i in dels if i.action == "trash"), "delete": sum(1 for i in dels if i.action == "delete")}


def permanent_count(plan: ReviewPlan) -> int:
    return sum(1 for i in plan.items if i.status == "accepted" and i.action == "delete")


def permanent_confirm_text(plan: ReviewPlan) -> str:
    from .identical import confirm_text
    return confirm_text(permanent_count(plan))


def delete_warning(plan: ReviewPlan) -> str:
    """The red warning shown before an apply that deletes identical copies ("" = none)."""
    acc = [i for i in plan.items if i.status == "accepted" and i.deletes]
    if not acc:
        return ""
    size = sum(i.size for i in acc)
    if acc[0].action == "trash":
        return (f"⚠ This plan sends {len(acc)} identical copies ({size:,} bytes) to the Trash. Each copy and its keeper are "
                "hashed again right before; a mismatch is skipped. Undo restores them while they are still in the Trash.")
    return (f"⚠ PERMANENT DELETE: this plan deletes {len(acc)} identical copies ({size:,} bytes) for good. UNDO IS IMPOSSIBLE. "
            f"Each copy and its keeper are hashed again right before; a mismatch is skipped. "
            f"Type exactly: {permanent_confirm_text(plan)}")


def tidy_pairs(items: list[PlanItem]) -> list[tuple[str, str]]:
    """Apply order for a tidy plan: file changes first (inside the folders' current names), then folder renames,
    deepest first, so every path in the plan is still valid when its turn comes. Deleted copies are not pairs."""
    items = [i for i in items if not i.deletes]
    files = sorted((i for i in items if i.kind != "dir"), key=lambda i: i.src.lower())
    dirs = sorted((i for i in items if i.kind == "dir"), key=lambda i: (-i.src.count("/"), i.src.lower()))
    return [(i.src, i.dest) for i in files + dirs]


def to_proposal(plan: ReviewPlan, items: list[PlanItem]) -> tuple[Tree, Proposal]:
    root = Path(plan.root).resolve()
    files = []
    for i in items:
        st = applymod.inside(root, i.src).lstat()
        files.append(FileNode(id=i.id, rel=i.src, name=i.old_name, ext=i.ext, size=st.st_size,
                              mtime=time.strftime("%Y-%m-%d", time.localtime(st.st_mtime)), mtime_ns=st.st_mtime_ns))
    tree = Tree(root=str(root), files=files)
    prop = Proposal(id="review", label=f"reviewed plan {plan.hash[:12]}", spec=Spec("para"),
                    targets={i.id: i.dest for i in items}, algorithm="deep", origin=f"review:{plan.hash}")
    return tree, prop


def from_proposal(root: str, tree: Tree, prop: Proposal, method: str, label: str) -> ReviewPlan:
    """1.7.5: the review plan of a method the user picked (Review button / V): every file that method moves or renames
    is one pending item; folders it needs are created on apply (tidy mode: journaled, undoable)."""
    items: list[PlanItem] = []
    folders = {f.parent for f in tree.files}
    for f in tree.files:
        dst = prop.targets.get(f.id, f.rel)
        if dst == f.rel:
            continue
        folder, _, name = dst.rpartition("/")
        folders.add(folder)
        p = applymod.inside(Path(root), f.rel)
        items.append(PlanItem(id=f"m{len(items) + 1:04d}", src=f.rel, sha256=sha256_file(p), size=p.stat().st_size,
                              ext=split_ext(f.name)[1], old_name=f.name, para=folder, subfolder="", name=name,
                              conf_para=1.0, conf_subfolder=1.0, conf_name=1.0, why_para=label, why_name=label,
                              change="folder" if folder != f.parent else "rename"))
    return ReviewPlan(root=str(root), targets=ParaTargets(["", *sorted(folders - {""})], {}, "tidy", ""), items=items,
                      stats={"files": len(tree.files), "method": label},
                      created=time.strftime("%Y-%m-%d %H:%M:%S"), mode="tidy", method=method)


def dry_run(plan: ReviewPlan, expected_hash: str, limit: int | None = 50) -> str:
    items = verify(plan, expected_hash)
    if plan.is_tidy:
        byid = {i.src: i for i in items}
        dels = [i for i in items if i.deletes]
        pairs = tidy_pairs(items)
        rows = [f"[{'TRASH' if i.action == 'trash' else 'PERMANENT DELETE'}] {i.src}  (identical to {i.keeper})"
                for i in sorted(dels, key=lambda i: i.src.lower())]
        rows += [f"{'[folder] ' if byid[s].kind == 'dir' else ''}{s} -> {d}" for s, d in pairs]
        more = len(rows) - (limit or len(rows))
        tail = f"\n{len(rows)} changes (renames and moves only; nothing is deleted)." if not dels else (
            f"\n{len(rows)} changes: {len(pairs)} renames/moves and {len(dels)} identical copies "
            + ("sent to the Trash (restorable; undo puts them back while they are still in the Trash)." if dels[0].action == "trash"
               else f"PERMANENTLY DELETED — undo is impossible for them. Apply needs the typed confirmation "
                    f"'{permanent_confirm_text(plan)}'."))
        return "\n".join(rows[:limit] if limit else rows) + (f"\n… and {more} more" if more > 0 else "") + tail
    if any(i.is_unit for i in items):
        rows = [f"{'[project] ' if i.is_unit else ''}{i.src} -> {i.dest}{'/' if i.is_unit else ''}"
                for i in sorted(items, key=lambda i: i.dest.lower())]
        more = len(rows) - (limit or len(rows))
        return "\n".join(rows[:limit] if limit else rows) + (f"\n… and {more} more" if more > 0 else "")
    tree, prop = to_proposal(plan, items)
    return applymod.preview(applymod.plan(tree, prop), limit)


def apply_reviewed(plan: ReviewPlan, expected_hash: str, mode: str = "in-place", dest: str | Path | None = None,
                   progress=None, op=None, confirm: str | None = None) -> Path:
    """Apply exactly the reviewed plan; journaled and undoable like every other apply."""
    if mode not in ("in-place", "copy"):
        raise ValueError("mode must be 'in-place' or 'copy'")
    if mode == "copy" and not dest:
        raise ValueError("A destination folder is required for copy mode: --dest /path/to/new-folder")
    items = verify(plan, expected_hash)
    if not items:
        raise ValueError("The reviewed plan accepts no files; nothing to apply.")
    label = f"reviewed plan {plan.hash[:12]}"
    if plan.is_tidy:
        if mode != "in-place":
            raise ValueError("A tidy plan renames inside the folder itself (journaled, undoable); use --mode in-place.")
        dels = [{"src": i.src, "size": i.size, "sha256": i.sha256, "keeper": i.keeper, "action": i.action}
                for i in sorted((i for i in items if i.deletes), key=lambda i: i.src.lower())]
        if any(d["action"] == "delete" for d in dels):
            want = permanent_confirm_text(plan)
            if (confirm or "").strip() != want:
                raise PlanMismatch(f"Permanent delete needs the typed confirmation exactly: {want!r}. Nothing changed.")
        journal = applymod.rename_sequence(Path(plan.root).resolve(), tidy_pairs(items), f"tidy {label}", op=op, deletes=dels)
        part = (plan.report or {}).get("partition")
        if part:   # 1.4 partitioning: this part is applied (undo sets it back to pending)
            from .partition import on_applied
            on_applied(plan.root, str(part), plan.hash, journal.name)
        return journal
    if any(i.is_unit for i in items):  # project folders move as one rename; files and folders in one journal
        pairs = [(i.src, i.dest) for i in items]
        if mode == "in-place":
            return applymod.move_paths(Path(plan.root).resolve(), pairs, label, op=op)
        return applymod.copy_paths(Path(plan.root).resolve(), pairs, Path(str(dest)), label, op=op)
    tree, prop = to_proposal(plan, items)
    if mode == "in-place":
        return applymod.apply_in_place(tree, prop, progress, op)
    return applymod.apply_copy(tree, prop, dest, progress, op)
