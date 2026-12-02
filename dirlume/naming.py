"""Standardised file-naming conventions.

A convention is a *template* of tokens plus rules for case, dates, versions, length and
the characters each operating system forbids. Presets follow widely used records-
management guidance (ISO 8601 dates first for sorting; Name-Version-Date and
Date-Name-Version orders used by university data-management guides, Johnny.Decimal IDs,
client/project prefixes, Adobe Bridge/Bulk Rename style sequences). See docs/NAMING.md.

Tokens: {date} {year} {month} {name} {orig} {version} {project} {client} {topic}
        {kind} {para} {jd} {seq} {ext}
Empty tokens disappear together with the separator in front of them.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field, fields

from .names import ascii_fold, find_date, split_ext

TOKENS = ("date", "year", "month", "name", "orig", "version", "project", "client", "topic",
          "kind", "para", "jd", "seq", "ext")
CASES = ("kebab", "snake", "camel", "pascal", "title", "train", "lower", "keep")
DATE_FORMATS = {"YYYY-MM-DD": "%Y-%m-%d", "YYYYMMDD": "%Y%m%d", "YYYY_MM_DD": "%Y_%m_%d", "YYYY-MM": "%Y-%m", "YYYY": "%Y"}
# version formats: python format with n (major), m (minor), p (patch)
VERSION_FORMATS = {
    "v01": "v{n:02d}", "v001": "v{n:03d}", "v1": "v{n}", "V01": "V{n:02d}", "v1.0": "v{n}.{m}",
    "v1.0.0": "v{n}.{m}.{p}", "1.0": "{n}.{m}", "r01": "r{n:02d}", "rev1": "rev{n}", "ver1": "ver{n}",
}
TARGET_OS = ("portable", "macos", "windows", "linux")
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
                "COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"}
ILLEGAL = {
    "windows": set('<>:"/\\|?*'),
    "macos": set(":/"),
    "linux": set("/"),
}
ILLEGAL["portable"] = ILLEGAL["windows"] | ILLEGAL["macos"]
NOISE = {"final", "copy", "latest"}
MAX_BYTES = 255  # per path component on APFS, ext4, NTFS (UTF-16 units) alike


@dataclass
class NamingConvention:
    preset: str = "iso-kebab"
    template: str = "{name}-{version}-{date}"
    case: str = "kebab"
    date_format: str = "YYYY-MM-DD"
    version_format: str = "v01"
    max_words: int = 6
    max_length: int = 80          # characters of the stem
    target_os: str = "portable"
    seq_digits: int = 3
    seq_start: int = 1
    project: str = ""
    client: str = ""
    ascii_only: bool = False
    lowercase_ext: bool = True
    use_llm_stems: bool = True
    date_source: str = "content"  # content: dates found in name/content/EXIF only; any: fall back to modified date

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> NamingConvention:
        d = dict(d or {})
        base = preset(d.get("preset", "iso-kebab")) if d.get("preset") in PRESETS else cls()
        names = {f.name for f in fields(cls)}
        for k, v in d.items():
            if k in names:
                setattr(base, k, v)
        base.validate()
        return base

    def validate(self) -> None:
        if self.case not in CASES:
            raise ValueError(f"case must be one of {', '.join(CASES)}")
        if self.date_format not in DATE_FORMATS:
            raise ValueError(f"date format must be one of {', '.join(DATE_FORMATS)}")
        if self.version_format not in VERSION_FORMATS:
            raise ValueError(f"version format must be one of {', '.join(VERSION_FORMATS)}")
        if self.date_source not in ("content", "any"):
            raise ValueError("date source must be 'content' or 'any'")
        if self.target_os not in TARGET_OS:
            raise ValueError(f"target OS must be one of {', '.join(TARGET_OS)}")
        bad = [t for t in re.findall(r"\{(\w+)\}", self.template) if t not in TOKENS]
        if bad:
            raise ValueError(f"unknown token(s) {', '.join('{' + b + '}' for b in bad)}; use {', '.join('{' + t + '}' for t in TOKENS)}")
        self.template = date_last_template(self.template)
        if not re.search(r"\{(name|orig|seq|date|jd|topic|project)\}", self.template):
            raise ValueError("template needs at least one of {name} {orig} {seq} {date} {jd} {topic} {project}")
        self.max_length = max(8, min(int(self.max_length), 240))
        self.max_words = max(1, min(int(self.max_words), 20))
        self.seq_digits = max(1, min(int(self.seq_digits), 8))

    def label(self) -> str:
        return f"{PRESETS[self.preset][0] if self.preset in PRESETS else 'Custom'} · {self.template} · {self.case} · {self.version_format}"


# id: (label, description, overrides)
PRESETS: dict[str, tuple[str, str, dict]] = {
    "iso-kebab": ("Name + ISO date", "quarterly-report-v02-2025-03-14.pdf — date as a suffix, sorts by name, portable everywhere.",
                  {"template": "{name}-{version}-{date}", "case": "kebab"}),
    "name-version-date": ("Name-Version-Date", "quarterly-report_v02_2025-03-14.pdf — groups versions of one document.",
                          {"template": "{name}_{version}_{date}", "case": "kebab"}),
    "date-name-version": ("Records: Name_Version_Date", "quarterly_report_v02_20250314.pdf — records with an ISO 8601 basic date suffix.",
                          {"template": "{name}_{version}_{date}", "case": "snake", "date_format": "YYYYMMDD", "date_source": "any"}),
    "snake": ("snake_case", "quarterly_report_v02.pdf — code/data friendly.", {"template": "{name}_{version}", "case": "snake"}),
    "camel": ("camelCase", "quarterlyReportV02.pdf", {"template": "{name}{version}", "case": "camel", "version_format": "V01"}),
    "title": ("Title Case", "Quarterly Report v02.pdf — readable, macOS/Windows OK.", {"template": "{name} {version}", "case": "title"}),
    "johnny": ("Johnny.Decimal ID", "31.04-quarterly-report.pdf — ID prefix from the JD category.", {"template": "{jd}-{name}-{version}", "case": "kebab"}),
    "client-project": ("Client/Project prefix", "acme_website_kickoff-notes_v01.pdf", {"template": "{client}_{project}_{name}_{version}", "case": "kebab"}),
    "sequence": ("Name + sequence", "holiday-photos-001.jpg (Bridge / Bulk Rename style).", {"template": "{name}-{seq}", "case": "kebab"}),
    "bridge": ("Project-Sequence-Date", "acme_001_20250314.jpg (Adobe Bridge batch rename, date last).",
               {"template": "{project}_{seq}_{date}", "case": "kebab", "date_format": "YYYYMMDD", "date_source": "any"}),
    "keep": ("Keep names", "Only fixes illegal characters, collisions and length.", {"template": "{orig}", "case": "keep"}),
}
_LEAD_DATE_TOKENS = re.compile(r"^((?:\{(?:date|year|month)\}[-_ .]*)+)(.+)$")


def date_last_template(template: str) -> str:
    """1.3 policy: a date is never at the start of a name. '{date}-{name}-{version}' -> '{name}-{version}-{date}'."""
    m = _LEAD_DATE_TOKENS.match(template or "")
    if not m or not re.search(r"\{(?!date|year|month)\w+\}", m.group(2)):
        return template
    lead = m.group(1)
    sep = (re.search(r"[-_ .]", lead) or re.search(r"[-_ .]", m.group(2)))
    s_ = sep.group(0) if sep else "-"
    dates = re.findall(r"\{(?:date|year|month)\}", lead)
    return m.group(2).strip("-_ ./") + s_ + s_.join(dates)


# which convention suits which structure method by default
METHOD_PRESET = {"johnny": "johnny", "chrono": "date-name-version", "project": "client-project", "keep": "iso-kebab",
                 "type": "iso-kebab", "para": "iso-kebab", "hierarchy": "iso-kebab", "access": "iso-kebab",
                 "flatten": "keep"}


def preset(pid: str) -> NamingConvention:
    if pid not in PRESETS:
        raise KeyError(f"Unknown naming preset {pid!r}. Choose from: {', '.join(PRESETS)}")
    c = NamingConvention(preset=pid)
    for k, v in PRESETS[pid][2].items():
        setattr(c, k, v)
    return c


# ---------------------------------------------------------------- parsing
_VERSION = re.compile(r"(?:^|[\s_.\-(])(?:v|ver|version|rev|r)[\s_.\-]?(\d{1,4})(?:\.(\d{1,3}))?(?:\.(\d{1,3}))?(?=$|[\s_.\-)])", re.I)
_COPY = re.compile(r"(?:[\s_\-]*\((\d{1,3})\)|[\s_\-]+copy(?:[\s_\-]*\d+)?|[\s_\-]+final(?:[\s_\-]+final)*)$", re.I)
_DATES = [re.compile(p) for p in (r"(?<!\d)(?:19|20)\d{2}[-_/.]?\d{2}[-_/.]?\d{2}(?!\d)", r"(?<!\d)(?:19|20)\d{2}[-_/.]\d{1,2}(?!\d)")]


def parse_version(stem: str) -> tuple[int, int, int] | None:
    found = list(_VERSION.finditer(stem))
    if not found:
        return None
    m = found[-1]
    return int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0)


def format_version(v: tuple[int, int, int] | None, fmt: str) -> str:
    if not v:
        return ""
    return VERSION_FORMATS[fmt].format(n=v[0], m=v[1], p=v[2])


def format_date(iso: str, fmt: str) -> str:
    """iso: YYYY, YYYY-MM or YYYY-MM-DD; shorter dates keep only the parts they have."""
    parts = (iso or "").split("-")
    if not parts or not parts[0].isdigit() or len(parts[0]) != 4:
        return ""
    y = parts[0]
    mo = parts[1] if len(parts) > 1 and parts[1].isdigit() else ""
    d = parts[2] if len(parts) > 2 and parts[2].isdigit() else ""
    if fmt == "YYYY":
        return y
    if fmt == "YYYY-MM":
        return f"{y}-{mo}" if mo else y
    sep = {"YYYY-MM-DD": "-", "YYYYMMDD": "", "YYYY_MM_DD": "_"}[fmt]
    return sep.join(p for p in (y, mo, d) if p)


def words_of(text: str, max_words: int = 6, ascii_only: bool = False) -> list[str]:
    """Meaningful words of a stem: dates, versions, copy markers and punctuation removed."""
    s = unicodedata.normalize("NFC", text or "")
    s = _COPY.sub("", s)
    s = _VERSION.sub(" ", s)
    for rx in _DATES:
        s = rx.sub(" ", s)
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)       # camelCase -> camel Case
    s = ascii_fold(s)
    if ascii_only:
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    raw = [w.lower() for w in re.split(r"[^\w]+|_", s) if w]
    raw = [w for w in raw if w not in NOISE] or raw
    return raw[:max_words]


def apply_case(words: list[str], case: str, sep: str = "-") -> str:
    if not words:
        return ""
    if case == "kebab":
        return "-".join(words)
    if case == "snake":
        return "_".join(words)
    if case == "camel":
        return words[0] + "".join(w[:1].upper() + w[1:] for w in words[1:])
    if case == "pascal":
        return "".join(w[:1].upper() + w[1:] for w in words)
    if case == "title":
        return " ".join(w[:1].upper() + w[1:] for w in words)
    if case == "train":
        return "-".join(w[:1].upper() + w[1:] for w in words)
    if case == "lower":
        return " ".join(words)
    return sep.join(words)


# ---------------------------------------------------------------- OS rules
def issues(name: str, target_os: str = "portable") -> list[str]:
    """Problems that would make `name` invalid or awkward on the target OS."""
    out = []
    bad = sorted({c for c in name if c in ILLEGAL[target_os] or ord(c) < 32 or c == "\x7f"})
    if bad:
        out.append("illegal characters: " + " ".join(repr(c) for c in bad))
    if target_os in ("windows", "portable"):
        if name.split(".")[0].upper().rstrip() in WIN_RESERVED:
            out.append("reserved Windows device name")
        if name != name.rstrip(" ."):
            out.append("ends in a dot or space (Windows strips these)")
    if len(name.encode("utf-8")) > MAX_BYTES:
        out.append(f"longer than {MAX_BYTES} bytes")
    if name in ("", ".", ".."):
        out.append("empty name")
    if target_os == "portable" and name.startswith("-"):
        out.append("starts with '-' (looks like a command option)")
    return out


def sanitize(name: str, target_os: str = "portable") -> str:
    name = unicodedata.normalize("NFC", name)
    name = "".join("-" if (c in ILLEGAL[target_os] or ord(c) < 32 or c == "\x7f") else c for c in name)
    stem, ext = split_ext(name)
    if target_os in ("windows", "portable"):
        stem = stem.rstrip(" .")
        if stem.split(".")[0].upper() in WIN_RESERVED:
            stem = f"{stem}-file"
    if target_os == "portable":
        stem = stem.lstrip("-")
    stem = re.sub(r"-{2,}", "-", stem).strip() or "file"
    full = f"{stem}.{ext}" if ext else stem
    while len(full.encode("utf-8")) > MAX_BYTES:
        stem = stem[:-1]
        full = f"{stem}.{ext}" if ext else stem
    return full


# ---------------------------------------------------------------- render
@dataclass
class NameContext:
    orig: str                       # current file name
    ext: str = ""
    stem: str = ""                  # proposed meaningful words (rules or LLM); falls back to orig
    date: str = ""                  # ISO
    project: str = ""
    client: str = ""
    topic: str = ""
    kind: str = ""
    para: str = ""
    jd: str = ""                    # e.g. 31.04
    seq: int = 0
    extra: dict = field(default_factory=dict)


def render(conv: NamingConvention, ctx: NameContext) -> str:
    stem_orig, ext_orig = split_ext(ctx.orig)
    ext = (ctx.ext if ctx.ext is not None else ext_orig) or ""
    if conv.lowercase_ext:
        ext = ext.lower()
    ver = parse_version(stem_orig)
    if conv.preset == "keep" or conv.template.strip() == "{orig}":
        return sanitize(ctx.orig, conv.target_os)
    words = words_of(ctx.stem or stem_orig, conv.max_words, conv.ascii_only) or words_of(stem_orig, conv.max_words, conv.ascii_only)

    def cased(text: str, n: int = 4) -> str:
        return apply_case(words_of(text, n, conv.ascii_only), conv.case)

    date = ctx.date or find_date(stem_orig) or ""
    values = {
        "date": format_date(date, conv.date_format),
        "year": date[:4] if date[:4].isdigit() else "",
        "month": date[5:7] if len(date) >= 7 else "",
        "name": apply_case(words, conv.case),
        "orig": stem_orig,
        "version": format_version(ver, conv.version_format),
        "project": cased(conv.project or ctx.project),
        "client": cased(conv.client or ctx.client),
        "topic": cased(ctx.topic),
        "kind": cased(ctx.kind, 2),
        "para": cased(ctx.para, 1),
        "jd": ctx.jd,
        "seq": f"{ctx.seq:0{conv.seq_digits}d}" if ctx.seq else "",
        "ext": "",
    }
    # do not repeat the project/client words, or the date already in the template, inside the name
    drop: set[str] = set()
    if values["project"] or values["client"]:
        drop = set(words_of(values["project"], 8)) | set(words_of(values["client"], 8))
    if date and re.search(r"\{(date|year|month)\}", conv.template):
        drop |= set(re.findall(r"\d+", date)) | {re.sub(r"\D", "", date)}
    if values["name"] and drop:
        kept = [w for w in words if w not in drop]
        if kept:
            values["name"] = apply_case(kept, conv.case)
    out: list[str] = []
    pending = ""
    for part in re.split(r"(\{\w+\})", conv.template):
        if not part:
            continue
        if part.startswith("{") and part.endswith("}"):
            v = values.get(part[1:-1], "")
            if v:
                if out or re.search(r"[^\W_]", pending):
                    out.append(pending)
                out.append(v)
            elif re.search(r"[^\W_]", pending):
                out.append(pending)
            pending = ""
        else:
            pending += part
    if re.search(r"[^\W_]", pending):
        out.append(pending)
    stem = "".join(out).strip(" -_.") or values["name"] or "file"
    if len(stem) > conv.max_length:
        stem = stem[:conv.max_length].rstrip(" -_.")
    return sanitize(f"{stem}.{ext}" if ext else stem, conv.target_os)


def preview(conv: NamingConvention, samples: list[NameContext]) -> list[tuple[str, str, list[str]]]:
    """(old, new, issues) for each sample — used by the live preview."""
    rows = []
    for s in samples:
        new = render(conv, s)
        rows.append((s.orig, new, issues(new, conv.target_os)))
    return rows


EXAMPLES = [
    NameContext("Quarterly Report FINAL v2.docx", "docx", date="2025-03-14", project="Acme", topic="Finance"),
    NameContext("IMG_0042.JPG", "jpg", stem="beach sunset", date="2024-08-02", topic="Travel"),
    NameContext("meeting notes (1).txt", "txt", date="2025-01-09", project="Website", client="Acme"),
    NameContext("Résumé – Jane Doe_ver3.1.pdf", "pdf", date="2023-11-30"),
    NameContext("CON.txt", "txt"),
]
