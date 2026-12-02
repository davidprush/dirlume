"""Organisation methods. Each method maps a list of Facts to folder segments per file.

A method returns {file_id: [segment, segment, ...]} (folders only; the file name is
added by the proposal). Methods receive the full subset so they can number things
(Johnny.Decimal) consistently within the subset — this is what makes hybrids work.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from .names import standardize_folder
from .rules import HIERARCHY, PARA, Facts

Assign = Callable[[list[Facts]], dict[str, list[str]]]


@dataclass(frozen=True)
class Method:
    id: str
    name: str
    summary: str
    assign: Assign
    top_level: Callable[[Facts], str]


def _topic(f: Facts) -> str:
    return standardize_folder(f.topic or "general")


# --- PARA (Tiago Forte) ---------------------------------------------------

def para_assign(files):
    return {f.id: [_para_bucket(f), _topic(f)] for f in files}


def _para_bucket(f: Facts) -> str:
    return f.para if f.para in PARA else "Resources"


# --- Hierarchy (classic life categories) -----------------------------------

def hier_assign(files):
    return {f.id: [_hier_bucket(f), _topic(f)] for f in files}


def _hier_bucket(f: Facts) -> str:
    return f.hierarchy if f.hierarchy in HIERARCHY else "Reference"


# --- Johnny.Decimal (Johnny Noble) -----------------------------------------
JD_AREAS = {
    "Work": (10, "Work"), "Personal": (20, "Personal"), "Finance": (30, "Finance"),
    "Media": (40, "Media"), "Reference": (50, "Reference"), "Software": (60, "Software"),
    "Archive": (90, "Archive"),
}


def jd_assign(files):
    """Areas 10-19 ... 90-99 from the hierarchy bucket. Categories (11, 12, ...) are
    numbered per area in alphabetical topic order; after eight, the rest share x9 'other'.
    Files sit directly in their category so names stay readable."""
    by_area: dict[str, list[Facts]] = defaultdict(list)
    for f in files:
        by_area[_hier_bucket(f)].append(f)
    out: dict[str, list[str]] = {}
    for area, items in by_area.items():
        base, label = JD_AREAS.get(area, (50, area))
        area_folder = f"{base:02d}-{base + 9:02d} {label}"
        topics = sorted({_topic(f) for f in items})
        cat_of = {}
        for i, t in enumerate(topics):
            n = base + 1 + i if i < 8 else base + 9
            cat_of[t] = f"{n:02d} {t if i < 8 else 'other'}"
        for f in items:
            out[f.id] = [area_folder, cat_of[_topic(f)]]
    return out


def _jd_top(f):
    base, label = JD_AREAS.get(_hier_bucket(f), (50, "Reference"))
    return f"{base:02d}-{base + 9:02d} {label}"


# --- Chronological ---------------------------------------------------------
MONTHS = ["01-jan", "02-feb", "03-mar", "04-apr", "05-may", "06-jun", "07-jul", "08-aug",
          "09-sep", "10-oct", "11-nov", "12-dec"]


def chrono_assign(files):
    out = {}
    for f in files:
        year = f.year if f.year.isdigit() else "undated"
        segs = [year]
        if f.month:
            segs.append(MONTHS[int(f.month[5:7]) - 1])
        out[f.id] = segs
    return out


# --- By file type / media --------------------------------------------------

def type_assign(files):
    out = {}
    for f in files:
        segs = [f.kind]
        if f.kind in ("Images", "Video") and f.year.isdigit():
            segs.append(f.year)
        out[f.id] = segs
    return out


# --- By project / client ---------------------------------------------------

def project_assign(files):
    return {f.id: [standardize_folder(f.project or "general")] +
            ([_topic(f)] if _topic(f) != standardize_folder(f.project or "general") else [])
            for f in files}


# --- ACCESS (Nick Milo, Linking Your Thinking) -----------------------------
# Atlas (maps & reference), Calendar (time-based), Cards (notes/ideas),
# Extras (attachments/media), Sources (external material), Spaces (areas & projects)

def _access_bucket(f: Facts) -> str:
    if f.kind in ("Images", "Video", "Audio", "Installers", "Archives"):
        return "Extras"
    if f.topic.lower() in ("meetings",) or (f.para == "Archives" and f.year.isdigit()):
        return "Calendar"
    if f.para in ("Projects", "Areas"):
        return "Spaces"
    if f.ext in ("md", "txt", "org"):
        return "Cards"
    if f.kind in ("Documents", "Presentations", "Spreadsheets"):
        return "Sources"
    return "Atlas"


def access_assign(files):
    out = {}
    for f in files:
        b = _access_bucket(f)
        sub = f.year if b == "Calendar" and f.year.isdigit() else _topic(f)
        out[f.id] = [b, sub]
    return out



# --- Flatten (all files in the selected root) -------------------------------

def flatten_assign(files):
    """No folder segments: every file is placed in the proposal root."""
    return {f.id: [] for f in files}


# --- Keep (standardise names in place) ------------------------------------

def keep_assign(files):
    return {f.id: [standardize_folder(p) for p in f.rel.split("/")[:-1]] for f in files}


def _keep_top(f):
    parts = f.rel.split("/")
    return standardize_folder(parts[0]) if len(parts) > 1 else ""


def _first(assign):
    return lambda f: (assign([f]).get(f.id) or [""])[0]


METHODS: dict[str, Method] = {}
for m in [
    Method("para", "PARA", "Projects / Areas / Resources / Archives by actionability (Tiago Forte).",
           para_assign, _para_bucket),
    Method("hierarchy", "Hierarchy", "Classic life categories: Work, Personal, Finance, Media, Reference, Software, Archive.",
           hier_assign, _hier_bucket),
    Method("johnny", "Johnny.Decimal", "Numbered areas (10-19) and categories (11, 12...) for stable addresses.",
           jd_assign, _jd_top),
    Method("chrono", "Chronological", "Year / month folders from content, EXIF or modified date.",
           chrono_assign, _first(chrono_assign)),
    Method("type", "By type", "Documents, Spreadsheets, Images, Video, Audio, Code, Installers... (media by year).",
           type_assign, lambda f: f.kind),
    Method("project", "By project/client", "One folder per project or client, topic inside.",
           project_assign, _first(project_assign)),
    Method("access", "ACCESS", "Atlas, Calendar, Cards, Extras, Sources, Spaces (Nick Milo, LYT).",
           access_assign, _access_bucket),
    Method("keep", "Keep + rename", "Keep the current structure; standardise every file and folder name.",
           keep_assign, _keep_top),
    Method("flatten", "Flatten", "Move every file to the folder root and drop emptied subdirectories. Names follow the current naming convention.",
           flatten_assign, lambda f: ""),
]:
    METHODS[m.id] = m


def get(method_id: str) -> Method:
    if method_id not in METHODS:
        raise KeyError(f"Unknown method {method_id!r}. Choose from: {', '.join(METHODS)}")
    return METHODS[method_id]
