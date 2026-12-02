"""A Hazel/organize-style rule engine: conditions -> actions, evaluated top to bottom.

Rule (JSON/TOML-friendly dict):
  {"name": "Invoices", "match": "all",            # all | any
   "conditions": [{"field": "ext", "op": "in", "value": ["pdf"]},
                  {"field": "content", "op": "contains", "value": "invoice"}],
   "actions": [{"type": "move", "to": "Finance/Invoices/{year}"},
               {"type": "rename", "template": "{name}-{date}"},
               {"type": "tag", "value": "invoice"}],
   "stop": true, "enabled": true}

Fields: name, ext, path, size, age_days, content, kind, tag, date, topic, project
Ops: is, is_not, in, contains, not_contains, startswith, endswith, matches (regex), glob,
     gt, lt, ge, le
Actions: move (folder template), rename (naming template), tag, ignore (leave file where it is)
Rules always win over the selected method for the files they match.
"""

from __future__ import annotations

import fnmatch
import re
import time
from dataclasses import asdict, dataclass, field

from .naming import NameContext, NamingConvention, render
from .rules import Facts
from .scan import FileNode

FIELDS = ("name", "ext", "path", "size", "age_days", "content", "kind", "tag", "date", "topic", "project")
OPS = ("is", "is_not", "in", "contains", "not_contains", "startswith", "endswith", "matches", "glob", "gt", "lt", "ge", "le")
ACTIONS = ("move", "rename", "tag", "ignore")
_SIZE = re.compile(r"^\s*([\d.]+)\s*([kmgt]?i?b?)\s*$", re.I)


def parse_size(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    m = _SIZE.match(str(v))
    if not m:
        raise ValueError(f"bad size {v!r} (use e.g. 500KB, 2MB, 1.5GB)")
    mult = {"": 1, "b": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4}[m.group(2)[:1].lower()]
    return float(m.group(1)) * mult


@dataclass
class Condition:
    field: str
    op: str
    value: object

    def validate(self) -> None:
        if self.field not in FIELDS:
            raise ValueError(f"unknown field {self.field!r}; use {', '.join(FIELDS)}")
        if self.op not in OPS:
            raise ValueError(f"unknown operator {self.op!r}; use {', '.join(OPS)}")
        if self.op == "matches":
            re.compile(str(self.value))
        if self.field == "size" and self.op in ("gt", "lt", "ge", "le"):
            parse_size(self.value)


@dataclass
class Action:
    type: str
    to: str = ""
    template: str = ""
    value: str = ""

    def validate(self) -> None:
        if self.type not in ACTIONS:
            raise ValueError(f"unknown action {self.type!r}; use {', '.join(ACTIONS)}")
        if self.type == "move" and (not self.to or ".." in self.to.split("/") or self.to.startswith("/")):
            raise ValueError("move needs a relative folder (no '..', no leading '/')")
        if self.type == "rename" and not self.template:
            raise ValueError("rename needs a template, e.g. {name}-{date}")


@dataclass
class Rule:
    name: str
    conditions: list[Condition] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    match: str = "all"
    stop: bool = True
    enabled: bool = True

    @classmethod
    def from_dict(cls, d: dict) -> Rule:
        r = cls(name=str(d.get("name") or "rule"), match=d.get("match", "all"), stop=bool(d.get("stop", True)),
                enabled=bool(d.get("enabled", True)),
                conditions=[Condition(c["field"], c["op"], c.get("value")) for c in d.get("conditions", [])],
                actions=[Action(a["type"], a.get("to", ""), a.get("template", ""), str(a.get("value", ""))) for a in d.get("actions", [])])
        r.validate()
        return r

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> None:
        if self.match not in ("all", "any"):
            raise ValueError("match must be 'all' or 'any'")
        if not self.actions:
            raise ValueError(f"rule {self.name!r} has no actions")
        for c in self.conditions:
            c.validate()
        for a in self.actions:
            a.validate()


def _value(f: FileNode, fa: Facts | None, fld: str, now: float):
    if fld == "name":
        return f.name
    if fld == "ext":
        return f.ext
    if fld == "path":
        return f.rel
    if fld == "size":
        return f.size
    if fld == "age_days":
        return (now - (f.mtime_ns / 1e9 if f.mtime_ns else now)) / 86400
    if fld == "content":
        return f.excerpt
    if fld == "tag":
        return list(fa.tags) if fa else []
    if fa is None:
        return ""
    return {"kind": fa.kind, "date": fa.date, "topic": fa.topic, "project": fa.project}[fld]


def test(c: Condition, f: FileNode, fa: Facts | None, now: float | None = None) -> bool:
    v = _value(f, fa, c.field, now or time.time())
    want = c.value
    if c.field == "size" and c.op in ("gt", "lt", "ge", "le"):
        want = parse_size(want)
    if isinstance(v, list):  # tags
        vals = [str(x).lower() for x in v]
        w = [str(x).lower() for x in (want if isinstance(want, list) else [want])]
        hit = any(x in vals for x in w)
        return not hit if c.op in ("is_not", "not_contains") else hit
    if c.op in ("gt", "lt", "ge", "le"):
        try:
            a, b = float(v), float(want)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            a, b = str(v), str(want)  # type: ignore[assignment]
        return {"gt": a > b, "lt": a < b, "ge": a >= b, "le": a <= b}[c.op]
    s = str(v).lower()
    if c.op == "in":
        return s in [str(x).lower().lstrip(".") if c.field == "ext" else str(x).lower() for x in (want if isinstance(want, list) else str(want).split(","))]
    wv = str(want).lower()
    if c.field == "ext":
        wv = wv.lstrip(".")
    return {
        "is": s == wv, "is_not": s != wv, "contains": wv in s, "not_contains": wv not in s,
        "startswith": s.startswith(wv), "endswith": s.endswith(wv),
        "matches": re.search(str(want), str(v), re.I) is not None, "glob": fnmatch.fnmatch(s, wv),
    }[c.op]


def matches(rule: Rule, f: FileNode, fa: Facts | None, now: float | None = None) -> bool:
    if not rule.enabled:
        return False
    if not rule.conditions:
        return True
    res = (test(c, f, fa, now) for c in rule.conditions)
    return all(res) if rule.match == "all" else any(res)


@dataclass
class Outcome:
    folder: list[str] | None = None   # None = no move decided
    template: str = ""
    tags: list[str] = field(default_factory=list)
    ignore: bool = False
    rules: list[str] = field(default_factory=list)


def _folder(template: str, f: FileNode, fa: Facts | None) -> list[str]:
    d = (fa.date if fa else "") or f.mtime
    vals = {"year": d[:4], "month": d[5:7] or "00", "date": d, "ext": f.ext or "no-ext",
            "kind": fa.kind if fa else "", "topic": fa.topic if fa else "", "project": fa.project if fa else "",
            "para": fa.para if fa else ""}
    out = re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1), m.group(0)), template)
    return [p for p in out.split("/") if p and p not in (".", "..")]


def evaluate(rules: list[Rule], f: FileNode, fa: Facts | None, now: float | None = None) -> Outcome:
    out = Outcome()
    for r in rules:
        if not matches(r, f, fa, now):
            continue
        out.rules.append(r.name)
        for a in r.actions:
            if a.type == "move" and out.folder is None:
                out.folder = _folder(a.to, f, fa)
            elif a.type == "rename" and not out.template:
                out.template = a.template
            elif a.type == "tag" and a.value and a.value not in out.tags:
                out.tags.append(a.value)
            elif a.type == "ignore":
                out.ignore = True
        if r.stop:
            break
    return out


def apply_rules(rules: list[Rule], files: list[FileNode], facts: dict[str, Facts],
                segs: dict[str, list[str]]) -> tuple[dict[str, list[str]], dict[str, str], dict[str, list[str]]]:
    """Overlay rule outcomes on method segments. Returns (segments, rename templates, matched rule names)."""
    now = time.time()
    segs = dict(segs)
    templates: dict[str, str] = {}
    hits: dict[str, list[str]] = {}
    for f in files:
        fa = facts.get(f.id)
        o = evaluate(rules, f, fa, now)
        if not o.rules:
            continue
        hits[f.id] = o.rules
        if fa is not None:
            for t in o.tags:
                if t not in fa.tags:
                    fa.tags.append(t)
        if o.ignore:
            segs[f.id] = f.rel.split("/")[:-1]
            templates[f.id] = "{orig}"
        elif o.folder is not None:
            segs[f.id] = o.folder
        if o.template and not o.ignore:
            templates[f.id] = o.template
    return segs, templates, hits


def render_with(template: str, base: NamingConvention, ctx: NameContext) -> str:
    from .naming import date_last_template
    conv = NamingConvention(**{**base.to_dict(), "template": date_last_template(template), "preset": "custom"})
    if template.strip() == "{orig}":
        conv.preset = "keep"
    return render(conv, ctx)


EXAMPLE_RULES = [
    {"name": "Installers to Software", "conditions": [{"field": "ext", "op": "in", "value": ["dmg", "pkg", "exe", "msi", "deb"]}],
     "actions": [{"type": "move", "to": "Software/Installers"}, {"type": "tag", "value": "installer"}]},
    {"name": "Invoices by year", "match": "any",
     "conditions": [{"field": "name", "op": "contains", "value": "invoice"}, {"field": "content", "op": "contains", "value": "invoice number"}],
     "actions": [{"type": "move", "to": "Finance/Invoices/{year}"}, {"type": "rename", "template": "{name}-{date}"}, {"type": "tag", "value": "invoice"}]},
    {"name": "Big videos", "conditions": [{"field": "kind", "op": "is", "value": "Video"}, {"field": "size", "op": "gt", "value": "500MB"}],
     "actions": [{"type": "tag", "value": "large"}], "stop": False},
]
