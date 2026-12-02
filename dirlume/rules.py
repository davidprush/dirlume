"""Rule-based analysis: turns each scanned file into facts that every method can use.

The LLM (see llm.py) can overlay these facts; rules are always the fallback.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .names import find_date, propose_rule_name, slugify, split_ext
from .scan import FileNode, Tree

PARA = ("Projects", "Areas", "Resources", "Archives")
HIERARCHY = ("Work", "Personal", "Finance", "Media", "Reference", "Software", "Archive")

KINDS = {
    "Documents": {"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "pages", "tex", "org", "epub"},
    "Spreadsheets": {"xls", "xlsx", "xlsm", "csv", "tsv", "ods", "numbers"},
    "Presentations": {"ppt", "pptx", "key", "odp"},
    "Images": {"jpg", "jpeg", "png", "gif", "webp", "heic", "tif", "tiff", "bmp", "svg", "raw", "cr2", "nef"},
    "Video": {"mp4", "mov", "mkv", "avi", "webm", "m4v"},
    "Audio": {"mp3", "wav", "flac", "m4a", "aac", "ogg"},
    "Archives": {"zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar"},
    "Code": {"py", "js", "ts", "tsx", "jsx", "rs", "go", "c", "h", "cpp", "java", "rb", "php",
             "sh", "zsh", "html", "css", "json", "yml", "yaml", "toml", "sql", "swift", "kt", "ipynb"},
    "Installers": {"dmg", "pkg", "exe", "msi", "deb", "rpm", "appimage", "iso"},
}


def kind_of(ext: str) -> str:
    for kind, exts in KINDS.items():
        if ext.lower() in exts:
            return kind
    return "Other"


@dataclass
class Facts:
    id: str
    rel: str
    name: str
    ext: str
    new_name: str
    para: str
    hierarchy: str
    topic: str
    project: str
    kind: str
    date: str  # YYYY-MM-DD / YYYY-MM / YYYY
    reason: str
    confidence: float
    engine: str = "rules"
    stem: str = ""                       # meaningful words for the name (LLM or rules)
    tags: list[str] = field(default_factory=list)

    @property
    def year(self) -> str:
        return self.date[:4]

    @property
    def month(self) -> str:
        return self.date[:7] if len(self.date) >= 7 else ""

    def to_dict(self) -> dict:
        return asdict(self)


# (keywords, para, hierarchy, topic, reason, confidence)
RULES: list[tuple[tuple[str, ...], str, str, str, str, float]] = [
    (("tax-return", "tax return", "filed federal", "1040", "w-2", "w2"), "Archives", "Finance", "Taxes",
     "Filed tax paperwork is a closed record.", 0.8),
    (("estimated-tax", "estimated tax", "quarterly tax"), "Projects", "Finance", "Estimated Taxes",
     "Estimated taxes have a due date, so they are active work.", 0.78),
    (("invoice", "receipt", "bank statement", "statement", "budget", "expense", "payroll", "bill"),
     "Areas", "Finance", "Money", "Money paperwork is an ongoing responsibility.", 0.72),
    (("lease", "mortgage", "rent", "landlord", "utility"), "Areas", "Finance", "Home",
     "Housing paperwork is ongoing home administration.", 0.76),
    (("contract", "sow", "statement of work", "proposal", "client", "kickoff", "deliverable",
      "deadline", "launch", "roadmap", "sprint", "milestone"), "Projects", "Work", "Client Work",
     "Mentions deliverables or deadlines: active project work.", 0.7),
    (("meeting", "minutes", "agenda", "standup", "1on1", "one-on-one", "board"), "Areas", "Work", "Meetings",
     "Meeting records belong to an ongoing role.", 0.72),
    (("resume", "cv", "cover letter", "offer letter", "performance review"), "Areas", "Personal", "Career",
     "Career documents are maintained over time.", 0.78),
    (("health", "medical", "doctor", "prescription", "lab result", "checkup", "physical", "insurance"),
     "Areas", "Personal", "Health", "Health records are an ongoing responsibility.", 0.78),
    (("recipe", "sourdough", "cooking", "baking"), "Resources", "Reference", "Cooking",
     "Recipes are reference you consult again.", 0.78),
    (("trip", "itinerary", "flight", "hotel", "booking", "travel", "vacation"), "Archives", "Personal", "Travel",
     "Travel plans are usually finished once the trip is over.", 0.62),
    (("notes", "how-to", "howto", "guide", "tutorial", "cheatsheet", "reference", "manual", "reading list",
      "article", "paper", "research"), "Resources", "Reference", "Notes",
     "Reference material to consult later.", 0.66),
    (("archive", "old", "backup", "deprecated", "obsolete", "final-final", "2019", "2020", "2021"),
     "Archives", "Archive", "Old", "Looks inactive or historical.", 0.55),
]


GENERIC_DIRS = {"misc", "stuff", "new-folder", "new", "untitled", "downloads", "desktop", "documents",
                "archive", "archives", "old", "old-stuff", "temp", "tmp", "inbox", "files", "folder", "phone-dump"}


def _topic_from_path(f: FileNode) -> str:
    parts = f.rel.split("/")[:-1]
    for part in reversed(parts):
        s = slugify(part)
        if s and len(s) >= 3 and s not in GENERIC_DIRS:
            return part.replace("_", " ").replace("-", " ").strip().title()[:40]
    return ""


def _has(hay: str, key: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])", hay) is not None


def guess(f: FileNode) -> Facts:
    hay = f"{f.name} {f.rel} {f.excerpt[:1500]}".lower().replace("_", " ")
    kind = kind_of(f.ext)
    date = f.meta.get("date") or find_date(f.name) or find_date(f.rel) or find_date(f.excerpt[:600]) or ""
    para, hier, topic, reason, conf = "Resources", "Reference", "", "No duty or deadline found: reference.", 0.4
    for keys, p, h, t, r, c in RULES:
        if any(_has(hay, k) for k in keys):
            para, hier, topic, reason, conf = p, h, t, r, c
            break
    else:
        if kind in ("Images", "Video", "Audio"):
            para, hier, topic, reason, conf = "Resources", "Media", kind, "Media with no project goes with other media.", 0.58
        elif kind == "Installers":
            para, hier, topic, reason, conf = "Archives", "Software", "Installers", "Installers are run once, then stored.", 0.74
        elif kind == "Code":
            para, hier, topic, reason, conf = "Resources", "Software", "Code", "Source and config files.", 0.5
        elif kind == "Archives":
            para, hier, topic, reason, conf = "Archives", "Archive", "Bundles", "Compressed bundles are usually stored.", 0.5
    path_topic = _topic_from_path(f)
    if not topic or topic in ("Notes", "Old"):
        topic = path_topic or topic or kind
    first = f.rel.split("/")[0] if "/" in f.rel else ""
    project = first.replace("_", " ").replace("-", " ").strip().title() if first else (topic or "General")
    if not date:
        date = f.mtime
    text = str(f.meta.get("title") or "") + " " + (f.excerpt if kind != "Images" else "")
    new_name = propose_rule_name(f.name, f.ext, topic, date if date != f.mtime or kind == "Images" else None, text[:400])
    return Facts(id=f.id, rel=f.rel, name=f.name, ext=f.ext, new_name=new_name, para=para, hierarchy=hier,
                 topic=topic or "General", project=project or "General", kind=kind, date=date,
                 reason=reason, confidence=conf, engine="rules")


def analyse(tree: Tree) -> dict[str, Facts]:
    return {f.id: guess(f) for f in tree.files}


def facts_from_dict(d: dict) -> Facts:
    known = {f for f in Facts.__dataclass_fields__}
    return Facts(**{k: v for k, v in d.items() if k in known})


def ext_of(name: str) -> str:
    return split_ext(name)[1].lower()
