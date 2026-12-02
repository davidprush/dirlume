"""Proposals: a complete target layout for every scanned file, plus editing and comparison."""

from __future__ import annotations

import re
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field

from .methods import get
from .names import dedupe, find_date, safe_relative, split_ext, standardize_folder, standardize_name
from .naming import NameContext, NamingConvention, render
from .rules import Facts
from .scan import Tree


@dataclass
class Spec:
    """method = top-level method. inner = optional method used inside each top bucket.
    overrides = {top bucket: method id} to choose a different inner method per subtree."""
    method: str
    inner: str | None = None
    overrides: dict[str, str] = field(default_factory=dict)

    def label(self) -> str:
        from .methods import METHODS
        s = METHODS[self.method].name
        if self.inner:
            s += " > " + METHODS[self.inner].name
        if self.overrides:
            s += " (" + ", ".join(f"{k}: {METHODS[v].name}" for k, v in self.overrides.items()) + ")"
        return s

    @classmethod
    def parse(cls, text: str) -> Spec:
        """'para', 'para>johnny', 'para>chrono,Archives=chrono,Projects=project'"""
        head, _, rest = text.partition(",")
        top, _, inner = head.partition(">")
        overrides = {}
        for item in filter(None, rest.split(",")):
            k, _, v = item.partition("=")
            get(v.strip())
            overrides[k.strip()] = v.strip()
        get(top.strip())
        if inner.strip():
            get(inner.strip())
        return cls(top.strip(), inner.strip() or None, overrides)

    def key(self) -> str:
        """Stable id used to match a proposal back to a strategy (para, para>chrono, flatten, …)."""
        s = self.method
        if self.inner:
            s += ">" + self.inner
        if self.overrides:
            s += "," + ",".join(f"{k}={v}" for k, v in self.overrides.items())
        return s


@dataclass
class Proposal:
    id: str
    label: str
    spec: Spec
    targets: dict[str, str]  # file id -> target rel path
    edits: int = 0
    naming: dict = field(default_factory=dict)
    algorithm: str = "rules"
    origin: str = ""  # strategy id or spec key this proposal was built from

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Proposal:
        return cls(id=d["id"], label=d["label"], spec=Spec(**d["spec"]), targets=dict(d["targets"]),
                   edits=d.get("edits", 0), naming=dict(d.get("naming") or {}), algorithm=d.get("algorithm", "rules"),
                   origin=str(d.get("origin") or ""))

    # --- structure -----------------------------------------------------
    def folders(self) -> list[str]:
        out = set()
        for t in self.targets.values():
            parts = t.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                out.add("/".join(parts[:i]))
        return sorted(out)

    def children(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {"": []}
        for d in self.folders():
            out.setdefault(d, [])
            out.setdefault(d.rpartition("/")[0], []).append(d)
        for fid, t in sorted(self.targets.items(), key=lambda kv: kv[1].lower()):
            out.setdefault(t.rpartition("/")[0], []).append("#" + fid)
        return out

    def files_under(self, folder: str) -> list[str]:
        pre = folder.rstrip("/") + "/"
        return [fid for fid, t in self.targets.items() if t.startswith(pre)]

    # --- edits ---------------------------------------------------------
    def rename_file(self, fid: str, new_name: str) -> str:
        old = self.targets[fid]
        _, ext = split_ext(old)
        clean = new_name.strip().replace("/", "-").replace("\\", "-").replace("\x00", "")
        if not clean or clean in (".", ".."):
            raise ValueError("Empty name")
        if not split_ext(clean)[1] and ext:
            clean = f"{clean}.{ext}"
        parent = old.rpartition("/")[0]
        self.targets[fid] = f"{parent}/{clean}" if parent else clean
        self._fix(fid)
        self.edits += 1
        return self.targets[fid]

    def rename_folder(self, folder: str, new_name: str) -> str:
        clean = new_name.strip().replace("/", "-").replace("\x00", "")
        if not clean or clean in (".", ".."):
            raise ValueError("Empty name")
        parent = folder.rpartition("/")[0]
        new = f"{parent}/{clean}" if parent else clean
        self._reprefix(folder, new)
        return new

    @staticmethod
    def _target_folder(folder: str) -> str:
        """'' / '/' / '.' mean the root; anything else must be a relative path that stays inside it."""
        folder = (folder or "").strip()
        if folder in ("", "/", "."):
            return ""
        safe = safe_relative(folder)
        if safe is None:
            raise ValueError(f"'{folder}' is not a folder inside the root (use a relative path, no '..')")
        return safe

    def move_file(self, fid: str, folder: str) -> str:
        folder = self._target_folder(folder)
        name = self.targets[fid].rpartition("/")[2]
        self.targets[fid] = f"{folder}/{name}" if folder else name
        self._fix(fid)
        self.edits += 1
        return self.targets[fid]

    def move_folder(self, folder: str, new_parent: str) -> str:
        new_parent = self._target_folder(new_parent)
        if new_parent == folder or new_parent.startswith(folder + "/"):
            raise ValueError("Cannot move a folder inside itself")
        name = folder.rpartition("/")[2]
        new = f"{new_parent}/{name}" if new_parent else name
        self._reprefix(folder, new)
        return new

    def rebucket(self, fid: str, bucket: str) -> str:
        parts = self.targets[fid].split("/")
        bucket = self._target_folder(bucket)
        if not bucket:
            raise ValueError("Empty bucket")
        if len(parts) > 1:
            parts[0] = bucket
        else:
            parts.insert(0, bucket)
        self.targets[fid] = "/".join(parts)
        self._fix(fid)
        self.edits += 1
        return self.targets[fid]

    def rebucket_folder(self, folder: str, bucket: str) -> str:
        """Move a folder (with everything in it) to another top-level bucket, keeping its sub-path:
        Archives/taxes -> Areas/taxes. A top-level folder goes inside the bucket."""
        bucket = self._target_folder(bucket)
        if not bucket or not folder:
            raise ValueError("Choose a folder and a bucket")
        rest = folder.split("/", 1)[1] if "/" in folder else folder
        new = f"{bucket}/{rest}"
        if new == folder or bucket == folder or bucket.startswith(folder + "/"):
            raise ValueError("Cannot move a folder inside itself")
        self._reprefix(folder, new)
        return new

    def _reprefix(self, old: str, new: str) -> None:
        if not any(t.startswith(old + "/") for t in self.targets.values()):
            raise KeyError(f"No folder {old!r} in proposal")
        moved = []
        for fid, t in self.targets.items():
            if t.startswith(old + "/"):
                self.targets[fid] = new + t[len(old):]
                moved.append(fid)
        for fid in moved:
            self._fix(fid)
        self.edits += 1

    def _fix(self, fid: str) -> None:
        """Resolve a collision for fid by renaming fid itself, never another file."""
        t = self.targets[fid]
        parent, _, name = t.rpartition("/")
        others = [x for k, x in self.targets.items() if k != fid]
        lower_files = {x.lower() for x in others}
        pl = parent.lower()
        parts = pl.split("/") if pl else []
        for i in range(1, len(parts) + 1):
            if "/".join(parts[:i]) in lower_files:
                raise ValueError(f"'{'/'.join(parts[:i])}' is a file, not a folder")
        taken = set()
        for x in others:
            xl = x.lower()
            if xl.rpartition("/")[0] == pl:
                taken.add(xl.rpartition("/")[2])
            if pl == "" or xl.startswith(pl + "/"):
                rest = xl[len(pl) + 1:] if pl else xl
                if "/" in rest:
                    taken.add(rest.split("/")[0])
        new = dedupe(name, taken)
        self.targets[fid] = f"{parent}/{new}" if parent else new

    # --- comparison ----------------------------------------------------
    def stats(self, tree: Tree) -> dict:
        byid = tree.by_id()
        folders = self.folders()
        depth = max((t.count("/") for t in self.targets.values()), default=0)
        moved = sum(1 for fid, t in self.targets.items() if byid[fid].rel.rpartition("/")[0] != t.rpartition("/")[0])
        renamed = sum(1 for fid, t in self.targets.items() if byid[fid].name != t.rpartition("/")[2])
        unchanged = sum(1 for fid, t in self.targets.items() if byid[fid].rel == t)
        top = Counter(t.split("/")[0] if "/" in t else "(root)" for t in self.targets.values())
        sizes: Counter[str] = Counter()
        for t in self.targets.values():
            sizes[t.rpartition("/")[0]] += 1
        return {"files": len(self.targets), "folders": len(folders), "top_level": len(top),
                "max_depth": depth, "moved": moved, "renamed": renamed, "unchanged": unchanged,
                "largest_folder": max(sizes.values(), default=0),
                "top": dict(top.most_common())}


def file_name(f, fa: Facts, conv: NamingConvention | None, jd: str = "", seq: int = 0) -> str:
    """The standardised name for one file under a naming convention."""
    if conv is None:
        return standardize_name(fa.new_name, f.ext, f.name)
    proposed = split_ext(fa.new_name)[0] if fa.new_name else ""
    stem = (fa.stem if conv.use_llm_stems and fa.stem else "") or proposed
    found = find_date(proposed) or find_date(split_ext(f.name)[0])
    date = found or (fa.date if conv.date_source == "any" or (fa.kind == "Images" and fa.date != getattr(f, "mtime", "")) else "")
    if not found and conv.date_source == "any":
        date = fa.date
    ctx = NameContext(orig=f.name, ext=f.ext, stem=stem, date=date, project=fa.project, topic=fa.topic,
                      kind=fa.kind, para=fa.para, jd=jd, seq=seq)
    return render(conv, ctx)


_JD = re.compile(r"^(\d{2}) ")


def build(tree: Tree, facts: dict[str, Facts], spec: Spec, rename: bool = True,
          label: str | None = None, naming: NamingConvention | None = None,
          assign: dict[str, list[str]] | None = None, algorithm: str = "rules", rules: list | None = None) -> Proposal:
    """assign: precomputed folder segments per file id (clustering algorithms); otherwise the
    spec's methods decide. naming: the file-naming convention (None = Dirlume default)."""
    flist = [facts[f.id] for f in tree.files]
    if assign is not None:
        segs = {fa.id: list(assign.get(fa.id) or []) for fa in flist}
    else:
        top = get(spec.method)
        segs = top.assign(flist)
    if assign is None and (spec.inner or spec.overrides):
        groups: dict[str, list[Facts]] = {}
        for fa in flist:
            groups.setdefault(segs[fa.id][0] if segs[fa.id] else "", []).append(fa)
        for bucket, items in groups.items():
            inner_id = spec.overrides.get(bucket, spec.inner)
            if not inner_id or inner_id == spec.method:
                continue
            inner = get(inner_id).assign(items)
            for fa in items:
                segs[fa.id] = ([bucket] if bucket else []) + inner[fa.id]
    templates: dict[str, str] = {}
    if rules:
        from .userrules import apply_rules
        segs, templates, _hits = apply_rules(rules, tree.files, facts, segs)
    targets: dict[str, str] = {}
    taken: dict[str, set[str]] = {}
    counters: dict[str, int] = {}
    for f in sorted(tree.files, key=lambda x: x.rel.lower()):
        folder_parts = [p for p in segs[f.id] if p]
        if spec.method == "keep" and not rename and assign is None:
            folder_parts = f.rel.split("/")[:-1]
        folder = "/".join(folder_parts)
        if rename:
            key = folder.lower()
            counters[key] = counters.get(key, (naming.seq_start if naming else 1) - 1) + 1
            jd = ""
            for part in reversed(folder_parts):
                m = _JD.match(part)
                if m:
                    jd = f"{m.group(1)}.{counters[key]:02d}"
                    break
            if f.id in templates:
                from .userrules import render_with
                base = naming or NamingConvention()
                fa = facts[f.id]
                name = render_with(templates[f.id], base, NameContext(
                    orig=f.name, ext=f.ext, stem=(fa.stem or split_ext(fa.new_name)[0]), date=fa.date, project=fa.project,
                    topic=fa.topic, kind=fa.kind, para=fa.para, jd=jd, seq=counters[key]))
            else:
                name = file_name(f, facts[f.id], naming, jd, counters[key])
        else:
            name = f.name
        used = taken.setdefault(folder.lower(), set())
        name = dedupe(name, used)
        used.add(name.lower())
        targets[f.id] = f"{folder}/{name}" if folder else name
    targets = {f.id: targets[f.id] for f in tree.files}
    prop = Proposal(id="p" + uuid.uuid4().hex[:7], label=label or spec.label(), spec=spec, targets=targets,
                    naming=naming.to_dict() if naming else {}, algorithm=algorithm, origin=spec.key())
    # safety pass: a file target may not equal a folder path
    folders = {f.lower() for f in prop.folders()}
    for fid, t in list(targets.items()):
        if t.lower() in folders:
            prop._fix(fid)
    return prop


DEFAULT_SPECS = [Spec("para"), Spec("hierarchy"), Spec("johnny"), Spec("chrono"), Spec("type"),
                 Spec("project"), Spec("access"), Spec("keep"), Spec("para", "chrono", {}),
                 Spec("para", None, {"Projects": "project", "Archives": "chrono"}), Spec("flatten")]


def build_many(tree: Tree, facts: dict[str, Facts], specs: list[Spec] | None = None,
               naming: NamingConvention | None = None) -> list[Proposal]:
    return [build(tree, facts, s, naming=naming) for s in (specs or DEFAULT_SPECS)]


def folder_rename_map(prop: Proposal) -> dict[str, str]:
    """For display only: standardised version of each target folder segment."""
    return {f: standardize_folder(f.rpartition("/")[2]) for f in prop.folders()}
