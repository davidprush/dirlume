"""Project-folder integrity (1.2.1): find project roots and treat each as ONE atomic unit.

A project root is a folder that holds a marker (git, package.json, pyproject.toml, Cargo.toml, go.mod,
an Xcode project/workspace, …). The deep scan classifies the folder as a whole and the review shows it
as one row; apply moves or renames the root folder in one rename — inner files are never scattered
across PARA buckets. The outermost root wins (nested projects travel with their parent).

Unit kinds:  code      code markers and mostly code/config files
             research  a paper/notes project (LaTeX + bib, or a user `.dirlume-unit` marker) of mostly documents
             mixed     anything unclear — always routed to the Inbox for review, never split
Only names and sizes are read here (no file contents), except a README excerpt for the model brief.
"""

from __future__ import annotations

import hashlib
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .apply import STATE_DIR

FILE_MARKERS = {
    "package.json": "node", "pyproject.toml": "python", "setup.py": "python", "setup.cfg": "python",
    "Cargo.toml": "rust", "go.mod": "go", "Gemfile": "ruby", "pom.xml": "java", "build.gradle": "java",
    "build.gradle.kts": "java", "settings.gradle": "java", "composer.json": "php", "CMakeLists.txt": "c/c++",
    "meson.build": "c/c++", "Package.swift": "swift", "pubspec.yaml": "dart", "mix.exs": "elixir",
    "deno.json": "deno", "Project.toml": "julia", "stack.yaml": "haskell", "dune-project": "ocaml",
    "Podfile": "ios", "WORKSPACE": "bazel", "MODULE.bazel": "bazel", "flake.nix": "nix",
}
DIR_MARKERS = {".git": "git", ".hg": "mercurial", ".svn": "svn"}
SUFFIX_MARKERS = {".xcodeproj": "xcode", ".xcworkspace": "xcode", ".sln": ".net", ".csproj": ".net",
                  ".fsproj": ".net", ".Rproj": "r", ".uvprojx": "embedded"}
USER_MARKER = ".dirlume-unit"            # a user's "keep this folder together" marker (any project)
CODE_EXT = {"py", "js", "ts", "tsx", "jsx", "mjs", "cjs", "rs", "go", "rb", "java", "kt", "kts", "swift", "m", "mm", "c", "h",
            "cc", "cpp", "hpp", "cs", "fs", "php", "dart", "ex", "exs", "jl", "hs", "ml", "scala", "sh", "zsh", "bash", "lua",
            "r", "sql", "toml", "yaml", "yml", "json", "lock", "gradle", "xml", "plist", "pbxproj", "xcconfig", "storyboard",
            "html", "css", "scss", "vue", "svelte", "ipynb", "cmake", "mk", "makefile", "dockerfile", "nix", "proto"}
DOC_EXT = {"pdf", "md", "markdown", "txt", "doc", "docx", "odt", "rtf", "tex", "bib", "pages", "key", "ppt", "pptx",
           "xls", "xlsx", "csv", "epub", "html"}
SKIP_IN_UNIT = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "target", "build", "dist", ".build",
                "DerivedData", "Pods", ".gradle", ".idea", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", STATE_DIR}


@dataclass
class Unit:
    rel: str                         # folder relative to the organise root ("" never: the root itself is refused)
    name: str
    markers: list[str] = field(default_factory=list)   # e.g. ["git", "python"]
    kind: str = "mixed"              # code | research | mixed
    files: int = 0                   # files counted (build/dependency folders skipped for the counts only)
    size: int = 0
    ext_counts: dict = field(default_factory=dict)
    readme: str = ""                 # short README excerpt for the local model (never reported)

    def brief(self) -> dict:
        top = Counter(self.ext_counts).most_common(8)
        return {"markers": self.markers, "kind": self.kind, "files": self.files,
                "file_types": ", ".join(f"{e or 'none'} {n}" for e, n in top), "readme": self.readme}


def markers_in(path: Path) -> list[str]:
    """Project markers directly inside `path` (names only)."""
    out: list[str] = []
    try:
        with os.scandir(path) as it:
            for e in it:
                n = e.name
                if n in DIR_MARKERS and (e.is_dir(follow_symlinks=False) or e.is_file(follow_symlinks=False)):
                    out.append(DIR_MARKERS[n])          # .git may be a file (worktrees/submodules)
                elif n in FILE_MARKERS and e.is_file(follow_symlinks=False):
                    out.append(FILE_MARKERS[n])
                elif n == USER_MARKER:
                    out.append("user")
                else:
                    for suf, tag in SUFFIX_MARKERS.items():
                        if n.endswith(suf):
                            out.append(tag)
    except OSError:
        return []
    names = set()
    try:
        names = {e.name.lower() for e in os.scandir(path) if e.is_file(follow_symlinks=False)}
    except OSError:
        pass
    if any(n.endswith(".tex") for n in names) and any(n.endswith(".bib") for n in names):
        out.append("latex")
    return sorted(set(out))


def _stats(path: Path) -> tuple[int, int, Counter]:
    files = size = 0
    exts: Counter = Counter()
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in SKIP_IN_UNIT and not d.endswith((".xcodeproj", ".xcworkspace"))]
        for n in filenames:
            files += 1
            ext = n.rsplit(".", 1)[1].lower() if "." in n.strip(".") else n.lower()
            exts[ext] += 1
            try:
                size += os.lstat(os.path.join(dirpath, n)).st_size
            except OSError:
                pass
    return files, size, exts


def classify(markers: list[str], exts: Counter) -> str:
    total = sum(exts.values()) or 1
    code = sum(n for e, n in exts.items() if e in CODE_EXT and e not in ("html", "json", "csv"))
    docs = sum(n for e, n in exts.items() if e in DOC_EXT)
    code_markers = [m for m in markers if m not in ("user", "latex")]
    if code_markers and code / total >= 0.3 and code >= docs * 0.5:
        return "code"
    if not code_markers and ("latex" in markers or "user" in markers) and docs / total >= 0.5:
        return "research"
    if code_markers and code >= 1 and docs == 0:
        return "code"
    return "mixed"


def _readme(path: Path, limit: int = 600) -> str:
    for n in ("README.md", "README", "README.txt", "readme.md", "README.rst"):
        p = path / n
        try:
            if p.is_file() and not p.is_symlink():
                with open(p, encoding="utf-8", errors="replace") as fh:
                    return " ".join(fh.read(limit * 2).split())[:limit]
        except OSError:
            pass
    return ""


def detect_units(root: str | Path, skip_dirs: set[str] | None = None) -> list[Unit]:
    """Outermost project roots below `root` (not `root` itself)."""
    root = Path(root)
    skip = set(skip_dirs or ()) | {STATE_DIR}
    units: list[Unit] = []
    for dirpath, dirnames, _files in os.walk(root):
        here = Path(dirpath)
        keep = []
        for d in sorted(dirnames):
            if d in skip or d in SKIP_IN_UNIT:
                continue
            p = here / d
            if p.is_symlink():
                continue
            mk = markers_in(p)
            if mk:
                files, size, exts = _stats(p)
                rel = p.relative_to(root).as_posix()
                units.append(Unit(rel=rel, name=d, markers=mk, kind=classify(mk, exts), files=files, size=size,
                                  ext_counts=dict(exts), readme=_readme(p)))
            else:
                keep.append(d)
        dirnames[:] = keep
    return units


def root_markers(root: str | Path) -> list[str]:
    """Markers of the organise root itself: a project root is never reorganised from inside."""
    return markers_in(Path(root))


def unit_digest(path: str | Path) -> tuple[str, int, int]:
    """(sha256, files, bytes) over every entry's relative path, type, size and mtime (no contents read).
    Any change inside the unit — edits, new or removed files — changes the digest."""
    path = Path(path)
    h = hashlib.sha256()
    files = size = 0
    rows = []
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames.sort()
        rel_dir = Path(dirpath).relative_to(path).as_posix()
        for n in sorted(filenames) + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            fp = os.path.join(dirpath, n)
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            kind = "l" if os.path.islink(fp) else "f"
            rows.append(f"{rel_dir}/{n}\0{kind}\0{st.st_size}\0{st.st_mtime_ns}")
            files += 1
            size += st.st_size
    for r in sorted(rows):
        h.update(r.encode("utf-8", "surrogateescape") + b"\n")
    return h.hexdigest(), files, size
