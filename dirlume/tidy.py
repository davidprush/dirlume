"""Dirlume 1.3 Tidy: tidy ONE folder while keeping its structure.

  * targets are the folder's existing subfolders — no PARA, no new folders (except `_Duplicates` for exact copies);
  * only BAD names are renamed (rules in tidyname.py); good names are left alone, and a second run proposes nothing;
  * exact duplicates (SHA-256) are proposed into `_Duplicates/<original folder>/` (moved, never deleted);
  * empty folders, junk files (.DS_Store, Thumbs.db, ~$ temp files) and names rules cannot fix are only LISTED;
  * optional helpers: a local chat model suggests titles for camera/default names (IMG_1234), and stray-file
    suggestions (a file that fits an existing sibling folder better) — both off by default.

The result is a ReviewPlan (mode "tidy") in the folder's .dirlume/review/plan.json: the same review queue, plan hash,
journaled apply with undo and hand-off as the deep scan. Nothing moves before the user approves the plan hash.
Every model request runs under the swap protection guard (memguard.guarded).
"""

from __future__ import annotations

import math
import os
import re
import stat
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import memguard
from .apply import STATE_DIR
from .deepscan import TEXT_VERSION, DeepCache, ModelError, _post_json
from .localonly import DEFAULT_OLLAMA, check_endpoint
from .ops import Operation, Tracker
from .para import ParaTargets
from .paths import check_path
from .projects import detect_units, unit_digest
from .review import PlanItem, ReviewPlan, sha256_file
from .scan import placeholder_reason
from .tidyname import SEPARATORS, check_name, leading_date, move_date_to_end, split_ext, titled_name


def sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


JUNK_NAMES = {".ds_store", "thumbs.db", "ehthumbs.db", "desktop.ini", ".localized", "icon\r", ".directory"}
BUNDLE_EXT = {"app", "bundle", "photoslibrary", "musiclibrary", "pages", "numbers", "key", "rtfd", "band", "logicx",
              "fcpbundle", "imovielibrary", "framework", "plugin", "kext", "xcodeproj", "xcworkspace", "playground",
              "scriptd", "lpdf", "sparsebundle", "dmgpart"}
TITLE_VERSION = "tidy-title-1"
TITLE_SYSTEM = ("You name files. Reply with JSON only: {\"title\": \"...\", \"confidence\": 0.0-1.0}. The title is 2-8 words "
                "saying what the document is, in natural casing, no date, no file extension, no quotes. If unsure, "
                "give your best short guess with low confidence.")


@dataclass
class TidyConfig:
    only: list[str] = field(default_factory=list)   # relative subfolders to tidy (empty = the whole folder)
    depth: int = 0                                  # 0 = all levels; 1 = only the folder's own entries; 2 = one level down…
    rename_files: bool = True
    rename_folders: bool = True
    duplicates: bool = True
    move_dates: bool = True                         # leading dates move to the end (False: only reported)
    separator: str = "auto"                         # for names Dirlume builds: auto (keep the name's style) | space | dash | underscore
    stray: bool = False                             # suggest moving a file into an existing sibling folder
    stray_method: str = "names"                     # names (TF-IDF on names, no model) | embed (local embedding model)
    stray_threshold: float = 0.25                   # names: minimum TF-IDF score
    stray_margin: float = 0.15
    embed_model: str = "nomic-embed-text"           # stray_method "embed": local embedding model (Ollama)
    stray_embed_threshold: float = 0.6              # embed: minimum cosine similarity to the sibling folder
    stray_embed_margin: float = 0.05                # embed: how much closer than the current folder
    files: list[str] | None = None                  # 1.4 partitioning: only these files (relative paths); None = all in scope
    dirs: list[str] | None = None                   # 1.4 partitioning: only these folders may be renamed; None = all in scope
    part: str = ""                                  # 1.4 partitioning: the part id this scan belongs to
    titles: bool = False                            # ask a local chat model for titles of camera/default names
    chat_model: str = ""
    endpoint: str = DEFAULT_OLLAMA
    timeout: float = 300.0
    num_ctx: int = 2048
    recycle_every: int = 25
    swap_warn_mb: float | None = None               # None = settings swap.* (on by default)
    swap_stop_mb: float | None = None
    dup_folder: str = "_Duplicates"
    identical: str = "consolidate"                  # 1.5: consolidate (default) | trash | permanent — the delete modes are per-run opt-ins
    max_text: int = 1200
    sensitive: bool = True                          # 1.6: PII / private keys / credentials -> _Sensitive_Data/<category>/ (proposals)
    sensitive_min: float = 0.6                      # 1.6: minimum detector confidence for a proposal
    sensitive_ai: bool = False                      # 1.6: also ask a LOCAL chat model about documents the rules miss
    sensitive_model: str = "phi4-mini"
    sensitive_ai_other: bool = False                # 1.6.1: classifier-only 'Other' hits are REPORT-ONLY unless opted in
    sensitive_ai_min: float = 0.8                   # 1.6.1: classifier-only hits below this are REPORT-ONLY (never proposed)
    sensitive_ai_max: int = 300                     # 1.6: at most this many documents go to the classifier per run

    @classmethod
    def from_dict(cls, d: dict | None) -> TidyConfig:
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in (d or {}).items() if k in known and v is not None})

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> None:
        if self.separator not in SEPARATORS:
            raise ValueError("separator must be auto, space, dash or underscore.")
        if int(self.depth) < 0:
            raise ValueError("depth must be 0 (all levels) or a positive number, e.g. --depth 1.")
        if not 0.0 <= float(self.stray_threshold) <= 1.0 or not 0.0 <= float(self.stray_embed_threshold) <= 1.0:
            raise ValueError("The stray threshold must be between 0 and 1, e.g. 0.35 (names) or 0.6 (embeddings).")
        if self.stray_method not in ("names", "embed"):
            raise ValueError("The stray method must be 'names' (no model) or 'embed' (local embedding model).")
        if self.stray and self.stray_method == "embed":
            if not str(self.embed_model).strip():
                raise ValueError("Stray suggestions with embeddings need a local embedding model, e.g. nomic-embed-text.")
            check_endpoint(self.endpoint)
        if self.identical not in ("consolidate", "trash", "permanent"):
            raise ValueError("Identical files: choose consolidate (default), trash or permanent.")
        if not self.dup_folder or "/" in self.dup_folder or self.dup_folder.startswith("."):
            raise ValueError("The duplicates folder must be one plain folder name, e.g. _Duplicates.")
        if self.titles and self.chat_model:
            check_endpoint(self.endpoint)
        if not 0.0 <= float(self.sensitive_min) <= 1.0:
            raise ValueError("The sensitive-file confidence must be between 0 and 1, e.g. 0.6.")
        if not 0.0 <= float(self.sensitive_ai_min) <= 1.0:
            raise ValueError("The sensitive-file classifier confidence must be between 0 and 1, e.g. 0.8.")
        if self.sensitive_ai:
            if not self.sensitive:
                raise ValueError("The sensitive-file classifier needs sensitive-file detection on (drop --no-sensitive).")
            if not str(self.sensitive_model).strip():
                raise ValueError("The sensitive-file classifier needs a local chat model, e.g. phi4-mini.")
            check_endpoint(self.endpoint)
        if not 1536 <= int(self.num_ctx) <= 131072:
            raise ValueError("The context must be between 1536 and 131072 tokens, e.g. 2048.")


@dataclass
class _Entry:
    rel: str
    name: str
    parent: str
    size: int = 0
    mtime_ns: int = 0
    is_dir: bool = False


def is_junk(name: str) -> bool:
    low = name.lower()
    return (low in JUNK_NAMES or name.startswith(("~$", "._")) or low.endswith((".tmp", ".crdownload", ".part"))
            or (name.startswith(".~lock.") and name.endswith("#")))


def _in_scope(rel: str, only: list[str]) -> bool:
    if not only:
        return True
    low = rel.lower()
    return any(low == o.lower() or low.startswith(o.lower() + "/") for o in only)


def _leads_to_scope(rel: str, only: list[str]) -> bool:
    if not only:
        return True
    low = rel.lower()
    return any(o.lower() == low or o.lower().startswith(low + "/") or low.startswith(o.lower() + "/") for o in only)


def _depth(rel: str) -> int:
    return 0 if rel in ("", ".") else rel.count("/") + 1


def _keeper_key(e: _Entry):
    """Which copy of an exact-duplicate group stays: a clean name first ("Report" over "Report (1)" / "Report copy"), then a
    good name, then a name without a trailing Finder-style number ("Report" over "Report 2"), then the shortest path,
    the oldest, the name."""
    stem = split_ext(e.name)[0].lower()
    marked = bool(re.search(r"(\(\d+\)|\[\d+\]|\bcopy\b|\bkopie\b|\bcopie\b)", stem))
    weak = bool(re.search(r" \d$", stem))
    return (marked, check_name(e.name).bad, weak, e.rel.count("/"), e.mtime_ns or 0, e.rel.lower())


# ---------------------------------------------------------------- stray files (names only, TF-IDF; no model needed)
def _tokens(text: str) -> list[str]:
    from .cluster import tokens
    return tokens(re.sub(r"[_\-.]+", " ", text))


def stray_suggestions(files: list[_Entry], folders: list[str], threshold: float, margin: float) -> list[tuple[_Entry, str, float, str]]:
    """(entry, sibling folder, score, reason) for files whose NAME fits an existing sibling folder clearly better than
    where they are. Siblings: the subfolders of the file's parent (for loose files) or of its grandparent."""
    children: dict[str, list[str]] = defaultdict(list)
    for d in folders:
        children[d.rpartition("/")[0] if "/" in d else ""].append(d)
    profile_docs: dict[str, list[str]] = {}
    by_folder: dict[str, list[_Entry]] = defaultdict(list)
    for f in files:
        by_folder[f.parent].append(f)
    for d in folders:
        toks = _tokens(d.rpartition("/")[2]) * 3
        n = 0
        for sub, ents in by_folder.items():
            if sub == d or sub.startswith(d + "/"):
                for e in ents:
                    toks += _tokens(split_ext(e.name)[0])
                    n += 1
                    if n >= 300:
                        break
        profile_docs[d] = toks
    df: Counter[str] = Counter()
    for t in profile_docs.values():
        df.update(set(t))
    n_docs = max(1, len(profile_docs))

    def vec(toks: list[str]) -> dict[str, float]:
        tf = Counter(toks)
        v = {t: (1 + math.log(c)) * (math.log((1 + n_docs) / (1 + df.get(t, 0))) + 1) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}
    pvec = {d: vec(t) for d, t in profile_docs.items()}
    out = []
    for f in files:
        own = _tokens(split_ext(f.name)[0])
        if len(own) < 1:
            continue
        loose_parent = f.parent
        cands = list(children.get(loose_parent, []))           # loose file: its folder's subfolders
        here = 0.0
        if f.parent:
            gp = f.parent.rpartition("/")[0] if "/" in f.parent else ""
            cands += [c for c in children.get(gp, []) if c != f.parent]
            fv = vec(own)
            here = sum(x * pvec.get(f.parent, {}).get(t, 0.0) for t, x in fv.items())
        if not cands:
            continue
        fv = vec(own)
        scored = sorted(((sum(x * pvec[c].get(t, 0.0) for t, x in fv.items()), c) for c in cands), reverse=True)
        best, folder = scored[0]
        if best >= threshold and best - here >= margin:
            shared = [t for t in dict.fromkeys(own) if t in profile_docs[folder]][:4]
            out.append((f, folder, round(min(best, 1.0), 2),
                        f"name shares {', '.join(repr(t) for t in shared) or 'words'} with {folder.rpartition('/')[2]!r} "
                        f"(score {best:.2f}, here {here:.2f})"))
    return out


def _cos(a: list[float], b: list[float]) -> float:
    num = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return num / (na * nb)


def folder_profile_text(folder: str, member_names: list[str]) -> str:
    stems = [split_ext(n)[0] for n in member_names[:40]]
    return f"Folder: {folder.rpartition('/')[2]}\nContains: " + "; ".join(stems)


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def stray_suggestions_embed(files: list[_Entry], folders: list[str], all_files: list[_Entry], file_text, embed_fn,
                            threshold: float, margin: float, op: Operation | None = None) -> list[tuple[_Entry, str, float, str]]:
    """Local-AI stray pass. Every candidate file is embedded (name + start of its text). A folder is represented by its
    profile (folder name + the names inside it) blended with the mean embedding of the files in it (leaving the file being
    judged out). A move into an EXISTING sibling folder is suggested only when that folder is >= threshold similar AND
    clearly closer (margin) than the file's current folder. embed_fn(list[str]) -> list[vector]; every request passes the
    swap guard."""
    children: dict[str, list[str]] = defaultdict(list)
    for d in folders:
        children[d.rpartition("/")[0] if "/" in d else ""].append(d)
    names_under: dict[str, list[str]] = defaultdict(list)
    for f in all_files:
        parts = f.parent.split("/") if f.parent else []
        for i in range(1, len(parts) + 1):
            m = names_under["/".join(parts[:i])]
            if len(m) < 40:
                m.append(f.name)
    jobs: list[tuple[_Entry, list[str]]] = []
    need: set[str] = set()
    for f in files:
        cands = list(children.get(f.parent, []))
        if f.parent:
            gp = f.parent.rpartition("/")[0] if "/" in f.parent else ""
            cands += [c for c in children.get(gp, []) if c != f.parent]
        if not cands:
            continue
        jobs.append((f, cands))
        need.update(cands)
        if f.parent:
            need.add(f.parent)
    if not jobs:
        return []
    fold = sorted(need)
    prof = {d: _unit(list(v)) for d, v in zip(fold, embed_fn([folder_profile_text(d, names_under.get(d, [])) for d in fold]),
                                              strict=True)}
    # embed every file that sits in (or below) a folder we compare against, plus the candidates themselves
    members = [f for f in files if any(f.parent == d or f.parent.startswith(d + "/") for d in need)]
    todo = list({f.rel: f for f in [j[0] for j in jobs] + members}.values())
    vec: dict[str, list[float]] = {}
    for i in range(0, len(todo), 32):
        if op is not None:
            op.check()
        chunk = todo[i:i + 32]
        for f, v in zip(chunk, embed_fn([file_text(f) for f in chunk]), strict=True):
            vec[f.rel] = _unit(list(v))
    dim = len(next(iter(vec.values())))
    sums: dict[str, list[float]] = {d: [0.0] * dim for d in fold}
    count: dict[str, int] = dict.fromkeys(fold, 0)
    for f in todo:
        for d in fold:
            if f.parent == d or f.parent.startswith(d + "/"):
                sums[d] = [a + b for a, b in zip(sums[d], vec[f.rel], strict=True)]
                count[d] += 1

    def folder_vec(d: str, exclude: _Entry | None) -> list[float]:
        n, sm = count[d], sums[d]
        if exclude is not None and exclude.rel in vec and (exclude.parent == d or exclude.parent.startswith(d + "/")):
            n, sm = n - 1, [a - b for a, b in zip(sm, vec[exclude.rel], strict=True)]
        if n <= 0:
            return prof[d]
        mean = _unit([x / n for x in sm])
        return _unit([a + b for a, b in zip(prof[d], mean, strict=True)])
    out = []
    for f, cands in jobs:
        v = vec[f.rel]
        here = _cos(v, folder_vec(f.parent, f)) if f.parent and f.parent in prof else 0.0
        scored = sorted(((_cos(v, folder_vec(c, f)), c) for c in cands), reverse=True)
        best, folder = scored[0]
        if best >= threshold and best - here >= margin:
            second = f"; next best {scored[1][1].rpartition('/')[2]!r} {scored[1][0]:.2f}" if len(scored) > 1 else ""
            where = f"current folder {here:.2f}" if f.parent else "loose file"
            out.append((f, folder, round(min(best, 1.0), 2),
                        f"content is closest to {folder.rpartition('/')[2]!r} (similarity {best:.2f}; {where}{second})"))
    return out


# ---------------------------------------------------------------- optional model titles
def _ask_title(cfg: TidyConfig, name: str, text: str) -> tuple[str, float]:
    url = check_endpoint(cfg.endpoint.rstrip("/").removesuffix("/v1") + "/api/chat", "model server")
    body = {"model": cfg.chat_model, "stream": False, "format": "json", "think": False, "keep_alive": "10m",
            "options": {"num_ctx": int(cfg.num_ctx), "temperature": 0.1, "num_predict": 80},
            "messages": [{"role": "system", "content": TITLE_SYSTEM},
                         {"role": "user", "content": f"Current name: {name}\nText:\n{text[: int(cfg.max_text)]}"}]}
    data = _post_json(url, body, float(cfg.timeout))
    content = str((data.get("message") or {}).get("content") or data.get("response") or "")
    from .llm import extract_json
    try:
        row = extract_json(content)
    except Exception:
        return "", 0.0
    try:
        conf = max(0.0, min(1.0, float(row.get("confidence", 0.6))))
    except (TypeError, ValueError):
        conf = 0.6
    return str(row.get("title") or "")[:120], conf


# ---------------------------------------------------------------- the scan
def _sensitive_in_units(root: Path, units: dict, only: list[str], cfg: TidyConfig, op: Operation) -> Counter:
    """1.6: sensitive files inside project folders are REPORT-ONLY (never moved): counts per category, bounded walk.
    1.6.2: every hit there is weak with reason in_project; vendor folders, lockfiles and minified files are skipped."""
    from . import sensitive as sensmod
    from .projects import SKIP_IN_UNIT
    out: Counter[str] = Counter()
    seen = 0
    for rel in sorted(units):
        if only and not _in_scope(rel, only) and not any(o.lower().startswith(rel.lower() + "/") for o in only):
            continue
        per = 0
        for dirpath, dirnames, filenames in os.walk(root / rel):
            op.check()
            dirnames[:] = [d for d in dirnames if d not in SKIP_IN_UNIT and d not in sensmod.VENDOR_DIRS
                           and d not in (".git", ".hg", ".svn", STATE_DIR) and not (Path(dirpath) / d).is_symlink()]
            for n in filenames:
                if per >= 2000 or seen >= 20000:
                    break
                if sensmod.context_of(n) == "skip":
                    continue
                per += 1
                seen += 1
                h = sensmod.detect(Path(dirpath) / n, n, in_project=True)
                if h is not None and h.confidence >= float(cfg.sensitive_min):
                    out[h.category] += 1
    return out


def tidy_scan(root: str | Path, cfg: TidyConfig | None = None, tracker: Tracker | None = None, op: Operation | None = None,
              ask_title=None, extract_text=None, embed_fn=None, ask_sensitive=None) -> ReviewPlan:
    """Build a tidy ReviewPlan for root (nothing on disk changes except root/.dirlume)."""
    cfg = cfg or TidyConfig()
    cfg.validate()
    root_p = check_path(root, "root", must_exist=True)
    assert root_p is not None
    root = root_p
    tracker = tracker or Tracker()
    own_op = op is None
    op = op or tracker.start("tidy")
    t0 = time.monotonic()
    from . import extract as extractmod
    logged = extractmod.WARNINGS_LOGGED
    only = ["/".join(p for p in o.replace("\\", "/").split("/") if p and p != ".") for o in cfg.only]
    only = [o for o in only if o]
    for o in only:
        if not (root / o).is_dir():
            raise FileNotFoundError(f"--only {o!r} is not a folder inside {root.name}. Use a subfolder name, e.g. --only Books.")
    cache: DeepCache | None = None
    try:
        tracker.phase(op, "tidy · walk")
        units = {u.rel: u for u in detect_units(root)}
        files: list[_Entry] = []
        dirs: list[_Entry] = []
        folders: list[str] = []                 # every existing folder (targets)
        junk: list[str] = []
        skipped: list[dict] = []
        nonempty: set[str] = set()
        all_dirs: list[str] = []
        names_in: dict[str, set[str]] = defaultdict(set)
        dot_files: list[_Entry] = []            # 1.6: hidden files are only looked at for sensitive names (.env, .netrc …)
        from . import sensitive as sensmod
        for dirpath, dirnames, filenames in os.walk(root):
            op.check()
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            rel_dir = "" if rel_dir == "." else rel_dir
            pre = f"{rel_dir}/" if rel_dir else ""
            names_in[rel_dir] = {n.lower() for n in dirnames + filenames}
            keep = []
            for d in sorted(dirnames):
                rel = pre + d
                p = Path(dirpath) / d
                if d == STATE_DIR or p.is_symlink():
                    continue
                if d.startswith("."):
                    nonempty.add(rel_dir)
                    continue
                if not rel_dir and d in (cfg.dup_folder, sensmod.FOLDER):
                    nonempty.add(rel_dir)
                    continue
                folders.append(rel)
                ext = d.rpartition(".")[2].lower() if "." in d else ""
                if rel in units or ext in BUNDLE_EXT:
                    nonempty.add(rel_dir)
                    nonempty.add(rel)
                    if _in_scope(rel, only) and (not cfg.depth or _depth(rel) <= cfg.depth):
                        dirs.append(_Entry(rel, d, rel_dir, is_dir=True))
                    continue
                if not _leads_to_scope(rel, only):
                    nonempty.add(rel_dir)
                    continue
                all_dirs.append(rel)
                if _in_scope(rel, only) and (not cfg.depth or _depth(rel) <= cfg.depth):
                    dirs.append(_Entry(rel, d, rel_dir, is_dir=True))
                if cfg.depth and _depth(rel) >= cfg.depth:
                    nonempty.add(rel)          # not walked: never reported as empty
                    continue
                keep.append(d)
            dirnames[:] = keep
            for n in sorted(filenames):
                rel = pre + n
                p = Path(dirpath) / n
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if is_junk(n):
                    if _in_scope(rel, only):
                        junk.append(rel)
                    continue
                nonempty.add(rel_dir)
                if not _in_scope(rel, only) or stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                    continue
                why = placeholder_reason(n, st)
                if why:
                    skipped.append({"src": rel, "reason": why})
                    continue
                if n.startswith("."):
                    if cfg.sensitive and sensmod.name_hits(n):
                        dot_files.append(_Entry(rel, n, rel_dir, st.st_size, st.st_mtime_ns))
                    continue
                files.append(_Entry(rel, n, rel_dir, st.st_size, st.st_mtime_ns))
        # folders that hold no files anywhere below them (junk does not count)
        has_files = set(nonempty)
        for rel in list(nonempty):
            parts = rel.split("/") if rel else []
            for i in range(len(parts)):
                has_files.add("/".join(parts[:i]))
        empty = sorted(d for d in all_dirs if d not in has_files and _in_scope(d, only))
        all_files = list(files)                 # every file in scope (stray profiles and names use them)
        if cfg.files is not None:               # 1.4 partitioning: one part = an explicit slice of files
            want = set(cfg.files)
            files = [e for e in files if e.rel in want]
            dot_files = [e for e in dot_files if e.rel in want]
        if cfg.dirs is not None:
            want_d = set(cfg.dirs)
            dirs = [e for e in dirs if e.rel in want_d]
        op.total, op.done = len(files) + len(dirs), 0

        items: list[PlanItem] = []
        if cfg.files is not None:            # a slice of a folder's files: its junk/empty lists belong to the folder's own part
            junk = [j for j in junk if j in set(cfg.files)]
            empty = []
        report: dict = {"junk": junk, "empty": empty, "unfixable": [], "name_taken": [], "dup_groups": 0,
                        "scope": {"only": only, "depth": int(cfg.depth)}}
        issues: Counter[str] = Counter()
        good = 0
        claimed: dict[str, set[str]] = defaultdict(set)    # folder -> lower-case names already proposed there
        moved_out: set[str] = set()
        cache = DeepCache(root)

        def sha_of(e: _Entry) -> str:
            k = DeepCache.key(f"path:{e.rel}:{e.size}:{e.mtime_ns}", "sha256", "", "1")
            hit = cache.get(k)
            if isinstance(hit, str) and len(hit) == 64:
                return hit
            h = sha256_file(root / e.rel)
            cache.put(k, h)
            return h

        def add(e: _Entry, folder: str, name: str, change: str, why: str, source: str = "rules", conf: float = 1.0,
                why_para: str = "", action: str = "", keeper: str = "", group: str = "", sha: str = "", sensitive: str = "") -> bool:
            # 1.6.7: no proposer (rules, model titles, identical / stray moves) ever proposes a name that STARTS with a date:
            # the date moves to the end (Title-Date), or - with 'Move a leading date to the end' off - nothing is proposed
            # and the file is listed report-only with the reason. A sensitive file keeps its own name (it is never renamed).
            if not action and not sensitive and leading_date(split_ext(name, e.is_dir)[0]) is not None:
                fixed = move_date_to_end(name, e.is_dir) if cfg.move_dates else name
                if leading_date(split_ext(fixed, e.is_dir)[0]) is not None:
                    report["unfixable"].append({"src": e.rel, "issues": ["leading-date"],
                                                "why": f"{change}: the name would start with a date and 'Move a leading date to "
                                                       "the end' is off (report-only)"})
                    return False
                name, why = fixed, f"{why}; leading date moved to the end"
                why_para = f"{why_para}; leading date moved to the end" if why_para else why_para
            if e.is_dir:
                sha, files_n, size = unit_digest(root / e.rel)
            else:
                sha, files_n, size = sha or sha_of(e), 0, e.size
            ext = "" if e.is_dir else split_ext(e.name)[1]
            items.append(PlanItem(id=f"t{len(items) + 1:04d}", src=e.rel, sha256=sha, size=size, ext=ext, old_name=e.name,
                                  para=folder, subfolder="", name=name, conf_para=conf if change == "stray" else 1.0,
                                  conf_subfolder=1.0, conf_name=conf if change != "stray" else 1.0, why_para=why_para,
                                  why_name=why, source=source, kind="dir" if e.is_dir else "file", files=files_n, change=change,
                                  action=action, keeper=keeper, group=group, sensitive=sensitive))
            if not action:
                claimed[folder].add(name.lower())
            return True

        # ---- 1.6 sensitive files (PII, private keys, credentials) -> _Sensitive_Data/<category>/<old folder>/ — before
        # everything else: a sensitive match wins over identical-file handling, renames, titles and stray suggestions.
        # Only the category, the rule id and the confidence are kept; matched text never leaves sensitive.detect().
        sens: dict[str, sensmod.Hit] = {}
        weak: dict[str, sensmod.Hit] = {}       # 1.6.2: weak hits -> report-only (counted with their reason, never moved)
        sens_dirs: set[str] = set()
        warnings: list[str] = []
        sens_rep: dict = {}

        def add_sensitive(e: _Entry, h, why: str = "") -> None:
            folder = "/".join(p for p in (sensmod.FOLDER, h.category, e.parent) if p)
            sens_dirs.update("/".join(folder.split("/")[: i + 1]) for i in range(folder.count("/") + 1))
            reason = why or h.why()
            add(e, folder, e.name, "sensitive", reason, conf=h.confidence, sensitive=h.category,
                why_para=reason + f"; moved into {sensmod.FOLDER}/{h.category} (undoable; never deleted)")
            sens[e.rel] = h
            moved_out.add(e.rel)

        if cfg.sensitive:
            tracker.phase(op, "tidy · sensitive files", len(files) + len(dot_files))
            ai_n = ai_hits = ai_cached = 0
            ai_ro: Counter = Counter()          # 1.6.1: classifier-only hits that are counted but never proposed
            ai_ro_reason: Counter = Counter()   # 1.6.2: … and why (ai_other / ai_low_confidence)
            for e in files + dot_files:
                op.check()
                h = sensmod.detect(root / e.rel, e.name, rel=e.rel)
                if h is not None and h.confidence >= float(cfg.sensitive_min):
                    if h.strong:
                        add_sensitive(e, h)
                    else:
                        weak[e.rel] = h
            ai_model = cfg.sensitive_model
            if cfg.sensitive_ai and ask_sensitive is None and cfg.sensitive_model:
                from . import modelpick  # 1.6.2: installed-model check + fallback (never pulls)
                picked, note = modelpick.pick(cfg.sensitive_model, cfg.endpoint)
                if picked != cfg.sensitive_model:
                    warnings.append(f"sensitive classifier: {note}")
                ai_model = picked or ""
            if cfg.sensitive_ai and (ai_model or ask_sensitive):
                from .extract import extract
                get_text3 = extract_text or (lambda p, ext, size: extract(p, ext, size)[0])
                cand_ai = [e for e in files if e.rel not in sens and e.rel not in weak
                           and split_ext(e.name)[1].lower() in sensmod.AI_EXT
                           and 0 < e.size <= 50 * 1024 * 1024][: max(0, int(cfg.sensitive_ai_max))]
                tracker.phase(op, f"tidy · sensitive classifier ({ai_model}, local)", len(cand_ai))
                fails = 0
                with memguard.guarded("tidy sensitive classifier", warn_mb=cfg.swap_warn_mb, stop_mb=cfg.swap_stop_mb,
                                      recycle_every=int(cfg.recycle_every)) as arun:
                    for e in cand_ai:
                        op.check()
                        k = DeepCache.key(sha_of(e), "sensitive-ai", ai_model, sensmod.AI_VERSION)
                        hit = cache.get(k)
                        h = None
                        fresh = True
                        # 1.6.2: classifier answers (and "none") are reused as they are: the key is the file's SHA-256 + model
                        # + AI_VERSION, never the Dirlume version. Entries a RULE produced (1.6.0/1.6.1 rules on extracted
                        # text) are re-checked with today's rules; the model is asked only if the rules no longer decide.
                        if isinstance(hit, list) and len(hit) in (2, 3, 4):
                            rule = str(hit[2]) if len(hit) >= 3 else "local-classifier"
                            if rule == "local-classifier" or hit[0] not in sensmod.CATEGORIES:
                                ai_cached += 1
                                fresh = False
                                h = (sensmod.Hit(str(hit[0]), rule, float(hit[1]), "ai_classifier")
                                     if hit[0] in sensmod.CATEGORIES else None)
                        if fresh:
                            try:
                                text = get_text3(root / e.rel, split_ext(e.name)[1].lower(), e.size) or ""
                            except Exception:
                                text = ""
                            if len(text.strip()) < 80:
                                continue
                            hits_rules = sensmod.contextualize(sensmod.text_hits(text, split_ext(e.name)[1].lower(), e.name),
                                                               e.name, e.rel)     # extracted text (PDF, Word …): rules first
                            h = sensmod.best(hits_rules)
                            if h is not None and not h.strong:
                                if h.confidence >= float(cfg.sensitive_min):
                                    weak[e.rel] = h
                                del text
                                continue
                            if h is None or h.confidence < float(cfg.sensitive_min):
                                try:
                                    if ask_sensitive is not None:
                                        arun.before_request(ai_model, cfg.endpoint)
                                        h = ask_sensitive(text)
                                    else:
                                        h = sensmod.classify_ai(text, ai_model, cfg.endpoint, float(cfg.timeout),
                                                                int(cfg.num_ctx))
                                    ai_n += 1
                                except ModelError as exc:
                                    fails += 1
                                    if fails == 1:
                                        warnings.append(f"sensitive classifier: {exc}")
                                    if fails >= 3 and ai_n == 0:
                                        warnings.append("Stopped asking the sensitive-file classifier (it did not answer).")
                                        break
                                    continue
                            del text
                            cache.put(k, [h.category, h.confidence, h.rule] if h is not None else ["none", 0.0])
                        if h is not None and h.confidence >= float(cfg.sensitive_min):
                            if h.rule == "local-classifier" and h.category == "Other" and not cfg.sensitive_ai_other:
                                ai_ro[h.category] += 1      # 1.6.1: report-only — counted, never proposed for moving
                                ai_ro_reason["ai_other"] += 1
                                continue
                            if h.rule == "local-classifier" and h.confidence < float(cfg.sensitive_ai_min):
                                ai_ro[h.category] += 1
                                ai_ro_reason["ai_low_confidence"] += 1
                                continue
                            if h.rule == "local-classifier":
                                ai_hits += 1
                            add_sensitive(e, h)
                if ask_sensitive is None and ai_model:
                    sensmod.unload(ai_model, cfg.endpoint)
            proj = _sensitive_in_units(root, units, only, cfg, op) if units else Counter()
            sens_rep = {"folder": sensmod.FOLDER, "files": sorted(sens), "report_only": dict(proj), "duplicates": 0,
                        "ai": {"asked": ai_n, "cached": ai_cached, "found": ai_hits, "report_only": sum(ai_ro.values()),
                               "min": float(cfg.sensitive_ai_min), "other": bool(cfg.sensitive_ai_other), "model": ai_model}
                        if cfg.sensitive_ai else {},
                        "ai_report_only": dict(ai_ro), "_ai_ro_reason": dict(ai_ro_reason)}
            folders += sorted(d for d in sens_dirs if d not in folders)

        # ---- 1.5 identical files by content (size -> head/tail -> full SHA-256) over the WHOLE scope, never by name
        if cfg.duplicates:
            tracker.phase(op, "tidy · identical files")
            from . import identical as identmod

            def sha_ident(x) -> str:
                return sha_of(_Entry(x.rel, x.name, x.parent, x.size, x.mtime_ns))
            res = identmod.scan(root, only, int(cfg.depth), cfg.dup_folder, sha_of=sha_ident, op=op, units=set(units))
            dup_dirs: set[str] = set()
            sens_groups: list[str] = []
            for g in res.groups:
                hot = [m for m in g.members if m in sens]
                if hot:     # 1.6: a group holding a sensitive file: EVERY copy goes under _Sensitive_Data, none is deleted
                    sens_groups.append(g.id)
                    h0 = sens[hot[0]]
                    for rel in g.members:
                        if rel in sens or rel in g.project:
                            continue
                        parent = rel.rpartition("/")[0] if "/" in rel else ""
                        try:
                            st = (root / rel).lstat()
                        except OSError:
                            continue
                        weak.pop(rel, None)
                        add_sensitive(_Entry(rel, rel.rpartition("/")[2], parent, st.st_size, st.st_mtime_ns),
                                      sensmod.Hit(h0.category, "identical-copy", h0.confidence),
                                      f"sensitive ({h0.category}): identical copy of a sensitive file; never deleted")
                        sens_rep["duplicates"] = int(sens_rep.get("duplicates", 0)) + 1
                    continue
                if g.report_only:
                    continue
                if any(m in weak for m in g.members):     # 1.6.2: a possible sensitive file: leave the whole group alone
                    sens_rep["weak_groups"] = int(sens_rep.get("weak_groups", 0)) + 1
                    sens_groups.append(g.id)
                    continue
                report["dup_groups"] += 1
                byrel = {}
                for rel in g.extras:
                    parent = rel.rpartition("/")[0] if "/" in rel else ""
                    try:
                        st = (root / rel).lstat()
                    except OSError:
                        continue
                    byrel[rel] = _Entry(rel, rel.rpartition("/")[2], parent, st.st_size, st.st_mtime_ns)
                for rel, e in byrel.items():
                    why = f"identical (SHA-256) to {g.keeper}; keeper: {g.reason}"
                    if cfg.identical == "consolidate":
                        folder = "/".join(p for p in (cfg.dup_folder, e.parent) if p)
                        if not add(e, folder, e.name, "identical", why, why_para=why + f"; moved into {cfg.dup_folder}",
                                   keeper=g.keeper, group=g.id, sha=g.sha256):
                            continue        # 1.6.7: listed report-only (leading date kept); its name is not moved_out
                        dup_dirs.update("/".join(folder.split("/")[: i + 1]) for i in range(folder.count("/") + 1))
                    else:
                        act = "trash" if cfg.identical == "trash" else "delete"
                        add(e, "", e.name, "identical", why, keeper=g.keeper, group=g.id, sha=g.sha256, action=act,
                            why_para=why + ("; sent to the Trash (restorable)" if act == "trash" else "; PERMANENTLY deleted (no undo)"))
                    moved_out.add(rel)
            folders += sorted(d for d in dup_dirs | sens_dirs if d not in folders)
            tot = res.totals()
            if sens_groups:     # totals count what this plan handles as identical copies (sensitive groups are not)
                kept = [g for g in res.groups if g.id not in sens_groups and not g.report_only]
                tot.update(groups=len(kept), extras=sum(len(g.extras) for g in kept), bytes=sum(g.reclaim for g in kept),
                           sensitive_groups=len(sens_groups))
            report["identical"] = {"mode": cfg.identical, "folder": cfg.dup_folder, "totals": tot, "projects": sorted(units),
                                   "groups": [{**asdict(g), **({"sensitive": True} if g.id in sens_groups else {})} for g in res.groups]}
            if cfg.files is None:
                report["zero_byte"] = list(res.zero_byte)
            if not cfg.part or cfg.part == "dupes" or (not only and cfg.files is None):
                identmod.save_index(root, res, {"only": only, "depth": int(cfg.depth)})

        # ---- bad names (files, then folders)
        tracker.phase(op, "tidy · names")
        need_title: list[tuple[_Entry, object]] = []

        def consider(e: _Entry) -> None:
            nonlocal good
            op.done += 1
            if e.rel in moved_out:
                return
            chk = check_name(e.name, e.is_dir, cfg.move_dates)
            if not chk.bad:
                good += 1
                return
            issues.update(chk.issues)
            if chk.needs_title:
                if e.rel in weak:      # 1.6.2: a possible sensitive file never goes to a title model
                    report["unfixable"].append({"src": e.rel, "issues": chk.issues, "why": "possible sensitive file (report-only)"})
                    return
                need_title.append((e, chk))
                return
            if not chk.new:
                report["unfixable"].append({"src": e.rel, "issues": chk.issues})
                return
            low = chk.new.lower()
            taken = (names_in.get(e.parent, set()) - {e.name.lower()}) | claimed[e.parent]
            if low in taken and low != e.name.lower():
                report["name_taken"].append({"src": e.rel, "wanted": chk.new})
                return
            add(e, e.parent, chk.new, "folder" if e.is_dir else "rename", chk.reason())

        if cfg.rename_files:
            for e in files:
                consider(e)
        if cfg.rename_folders:
            for e in dirs:
                consider(e)

        # ---- optional: model titles for camera/default names
        passes = {"names": f"ran ({good} good names left alone)",
                  "sensitive": (f"ran ({len(sens)} files" + (", local classifier" if cfg.sensitive_ai else "") + ")") if cfg.sensitive else "off",
                  "identical": f"ran ({cfg.identical})" if cfg.duplicates else "off"}
        if cfg.sensitive:
            # 1.6.2: weak rule hits (report-only) per category and per reason; the file list stays inside .dirlume
            ro_reason = Counter(h.code for h in weak.values()) + Counter(sens_rep.pop("_ai_ro_reason", {}) or {})
            if sens_rep.get("report_only"):
                ro_reason["in_project"] += sum(int(v) for v in sens_rep["report_only"].values())
            sens_rep.update({"weak": dict(Counter(h.category for h in weak.values())),
                             "weak_files": [{"src": r, "category": h.category, "reason": h.code} for r, h in sorted(weak.items())],
                             "proposed_by_reason": dict(Counter(h.code for h in sens.values())),
                             "report_only_by_reason": dict(ro_reason)})
            report["sensitive"] = sens_rep
        safe_files = [x for x in all_files if x.rel not in sens and x.rel not in weak]   # 1.6/1.6.2: never to a model
        titled = 0
        if need_title and cfg.titles and cfg.chat_model and ask_title is None:
            from . import modelpick  # 1.6.2: installed-model check + fallback (never pulls)
            picked, note = modelpick.pick(cfg.chat_model, cfg.endpoint)
            if picked != cfg.chat_model:
                warnings.append(f"titles: {note}")
            import dataclasses
            cfg = dataclasses.replace(cfg, chat_model=picked or "")     # the caller's config is left as it was
        if need_title and cfg.titles and (cfg.chat_model or ask_title):
            tracker.phase(op, f"tidy · titles ({cfg.chat_model or 'model'})", len(need_title))
            asker = ask_title or (lambda name, text: _ask_title(cfg, name, text))
            from .extract import extract
            get_text = extract_text or (lambda p, ext, size: extract(p, ext, size)[0])
            failures = 0
            with memguard.guarded("tidy titles", warn_mb=cfg.swap_warn_mb, stop_mb=cfg.swap_stop_mb,
                                  recycle_every=int(cfg.recycle_every)) as run:
                for e, chk in need_title:
                    op.check()
                    if e.is_dir:   # a folder is titled from the names inside it
                        inside = sorted(x.name for x in safe_files if x.parent == e.rel or x.parent.startswith(e.rel + "/"))[:40]
                        text = ("This is a FOLDER. Name it after what it holds. It contains: " + "; ".join(inside)) if inside else ""
                        sha = unit_digest(root / e.rel)[0] if inside else ""
                    else:
                        sha = sha_of(e)
                        k = DeepCache.key(sha, "text", "", TEXT_VERSION)
                        text = cache.get(k)
                        if not isinstance(text, str):
                            text = get_text(root / e.rel, split_ext(e.name)[1].lower(), e.size) or ""
                            cache.put(k, text)
                    if len(text.strip()) < 40:
                        report["unfixable"].append({"src": e.rel, "issues": chk.issues, "why": "no text to title from"})  # type: ignore[attr-defined]
                        continue
                    kt = DeepCache.key(sha, "title", cfg.chat_model or "model", TITLE_VERSION)
                    hit = cache.get(kt)
                    try:
                        if isinstance(hit, list) and len(hit) == 2:
                            title, conf = str(hit[0]), float(hit[1])
                        else:
                            if ask_title is not None:   # an injected asker still passes the swap guard before each request
                                run.before_request(cfg.chat_model, cfg.endpoint)
                            title, conf = asker(e.name, text)
                            cache.put(kt, [title, conf])
                    except ModelError as exc:
                        failures += 1
                        if failures == 1:
                            warnings.append(f"title model: {exc}")
                        report["unfixable"].append({"src": e.rel, "issues": chk.issues})  # type: ignore[attr-defined]
                        if failures >= 3 and titled == 0:
                            warnings.append("Stopped asking the model for titles (it did not answer); the rest are listed as unfixable.")
                            break
                        continue
                    name = titled_name(title, chk, "" if e.is_dir else split_ext(e.name)[1], cfg.separator,  # type: ignore[arg-type]
                                       is_dir=e.is_dir)
                    low = name.lower()
                    if not name or low in (names_in.get(e.parent, set()) | claimed[e.parent]):
                        report["unfixable"].append({"src": e.rel, "issues": chk.issues})  # type: ignore[attr-defined]
                        continue
                    add(e, e.parent, name, "folder" if e.is_dir else "rename",
                        f"{chk.reason()}; title suggested by {cfg.chat_model or 'model'}",  # type: ignore[attr-defined]
                        source="model", conf=conf)
                    titled += 1
                passes["titles"] = f"ran ({titled} titles, {run.requests} requests, {run.recycles} runner recycles)"
        else:
            for e, chk in need_title:
                report["unfixable"].append({"src": e.rel, "issues": chk.issues})  # type: ignore[attr-defined]
            passes["titles"] = "off (camera/default names are listed)" if need_title else "not needed"

        # ---- optional: stray files
        if cfg.stray:
            by_src = {i.src: i for i in items}
            cand = [e for e in files if e.rel not in moved_out and e.rel not in weak and (e.rel not in by_src or by_src[e.rel].change == "rename")]
            targets_f = [f for f in folders if not any(f == x or f.startswith(x + "/") for x in (cfg.dup_folder, sensmod.FOLDER))]
            if cfg.stray_method == "embed":
                tracker.phase(op, f"tidy · stray files ({cfg.embed_model}, local)", len(cand))
                from . import cluster
                base = cfg.endpoint.rstrip("/").removesuffix("/v1") + "/v1"
                embedder = embed_fn or (lambda texts: cluster.embed(base, cfg.embed_model, texts, timeout=float(cfg.timeout), batch=32))
                from .extract import extract
                get_text2 = extract_text or (lambda p, ext, size: extract(p, ext, size)[0])
                vec_hits = 0

                def file_text(e: _Entry) -> str:
                    sha = sha_of(e)
                    k = DeepCache.key(sha, "text", "", TEXT_VERSION)
                    text = cache.get(k)
                    if not isinstance(text, str):
                        try:
                            text = get_text2(root / e.rel, split_ext(e.name)[1].lower(), e.size) or ""
                        except Exception:
                            text = ""
                        cache.put(k, text)
                    return f"File: {split_ext(e.name)[0]}\n{text[:600]}"

                def cached_embed(texts: list[str]) -> list[list[float]]:
                    nonlocal vec_hits
                    keys = [DeepCache.key(sha256_text(t), "embed", cfg.embed_model, "stray-1") for t in texts]
                    got: list = [cache.get(k) for k in keys]
                    todo = [i for i, g in enumerate(got) if not isinstance(g, list)]
                    vec_hits += len(texts) - len(todo)
                    if todo:
                        fresh = embedder([texts[i] for i in todo])
                        if len(fresh) != len(todo):
                            raise ModelError("json", "The embedding model returned the wrong number of vectors.")
                        for i, v in zip(todo, fresh, strict=True):
                            got[i] = list(v)
                            cache.put(keys[i], list(v))
                    return got
                with memguard.guarded("tidy stray suggestions (embeddings)", warn_mb=cfg.swap_warn_mb, stop_mb=cfg.swap_stop_mb,
                                      recycle_every=int(cfg.recycle_every)) as srun:
                    try:
                        found = stray_suggestions_embed(cand, targets_f, safe_files, file_text, cached_embed,
                                                        float(cfg.stray_embed_threshold), float(cfg.stray_embed_margin), op)
                    except (ModelError, OSError, RuntimeError, KeyError, ValueError) as exc:
                        warnings.append(f"stray embeddings ({cfg.embed_model}): {exc}; no stray suggestions this run.")
                        found = []
                    thr_txt = f"{cfg.stray_embed_threshold:g} similarity, {cfg.embed_model}, {srun.requests} requests, {vec_hits} cached"
            else:
                tracker.phase(op, "tidy · stray files")
                # names-only TF-IDF (no model); it still runs inside the swap guard like every suggestion pass
                with memguard.guarded("tidy stray suggestions", warn_mb=cfg.swap_warn_mb, stop_mb=cfg.swap_stop_mb):
                    found = stray_suggestions(cand, targets_f, float(cfg.stray_threshold), float(cfg.stray_margin))
                thr_txt = f"{cfg.stray_threshold:g}"
            nstray = 0
            for e, folder, score, why in found:
                prev = by_src.get(e.rel)
                name = prev.name if prev is not None else e.name
                if name.lower() in (names_in.get(folder, set()) | claimed[folder]):
                    continue
                if prev is not None:      # a bad name that also belongs elsewhere: one item renames AND moves it
                    claimed[prev.para].discard(prev.name.lower())
                    prev.para, prev.change, prev.why_para, prev.conf_para = folder, "stray", why, score
                    claimed[folder].add(name.lower())
                else:
                    if not add(e, folder, e.name, "stray", "name kept", source="stray", conf=score, why_para=why):
                        continue
                nstray += 1
            passes["stray"] = f"ran ({nstray} suggestions at or above {thr_txt})"
        else:
            passes["stray"] = "off"
        cache.close()

        targets = ParaTargets(["", *sorted(set(folders))], {}, "tidy", "")
        thr = float(cfg.stray_embed_threshold if cfg.stray and cfg.stray_method == "embed" else cfg.stray_threshold)
        plan = ReviewPlan(root=str(root), targets=targets, threshold=thr, items=items, skipped=skipped,
                          models={**({"chat": cfg.chat_model} if cfg.titles and cfg.chat_model else {}),
                                  **({"embed": cfg.embed_model} if cfg.stray and cfg.stray_method == "embed" else {})}, passes=passes,
                          stats={"files": len(files), "dirs": len(dirs), "good_names": good, "issues": dict(issues),
                                 "seconds": round(time.monotonic() - t0, 1),
                                 "extract_warnings": extractmod.WARNINGS_LOGGED - logged},
                          created=time.strftime("%Y-%m-%d %H:%M:%S"), warnings=warnings, mode="tidy", report=report,
                          identical=cfg.identical if cfg.duplicates else "")
        if cfg.part:
            report["partition"] = cfg.part
        if own_op:
            tracker.finish(op, "done", f"{len(items)} proposals")
        return plan
    except BaseException:
        if cache is not None:
            cache.close()   # answers so far stay cached (a swap stop resumes from here)
        if own_op:
            tracker.finish(op, "failed", "")
        raise
