"""PARA destinations and name validation for the 1.2 deep scan.

Targets come from a *read-only* listing of an existing vault's PARA folders (top level plus one
level of subfolders; nothing is created, opened or written there). Without a vault the built-in
skeleton is used. A destination may only be a known PARA folder or one new subfolder under a
known folder; `00 Inbox` always exists and receives everything below the confidence threshold.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

INBOX = "00 Inbox"
SKELETON = (INBOX, "01 Projects", "02 Areas", "03 Resources", "04 Archives")
CATEGORIES = ("Inbox", "Projects", "Areas", "Resources", "Archives")
DEFAULT_THRESHOLD = 0.7
MAX_NAME = 120           # characters, incl. extension (well below the 255-byte limit of APFS/ext4)
MAX_FOLDER = 60
MAX_SUB_DEPTH = 2        # bucket/sub/sub at most
_ALLOWED = re.compile(r"^[\w .,()&+'@#-]+$", re.UNICODE)
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_SKIP_VAULT_DIRS = {".obsidian", ".trash", ".git", ".dirlume", "Files", "attachments", "Attachments", "templates", "Templates"}


def category_of(folder: str) -> str:
    """'01 Projects' -> 'Projects', '00 Inbox' -> 'Inbox', 'Areas' -> 'Areas', unknown -> ''."""
    low = folder.lower()
    for cat in CATEGORIES:
        if cat.lower().rstrip("s") in low:
            return cat
    return ""


@dataclass
class ParaTargets:
    buckets: list[str]                                   # top-level PARA folders, inbox first
    subfolders: dict[str, list[str]] = field(default_factory=dict)  # bucket -> existing subfolders
    source: str = "skeleton"                             # skeleton | vault
    vault: str = ""

    @property
    def inbox(self) -> str:
        return next((b for b in self.buckets if category_of(b) == "Inbox"), INBOX)

    def known(self) -> set[str]:
        out = set(self.buckets)
        for b, subs in self.subfolders.items():
            out.update(f"{b}/{s}" for s in subs)
        return out

    def bucket_for(self, value: str) -> str | None:
        """Match a model/user answer to a bucket: exact, case-insensitive, or by PARA category."""
        v = (value or "").strip().strip("/")
        if not v:
            return None
        for b in self.buckets:
            if b == v or b.lower() == v.lower():
                return b
        cat = category_of(v)
        return next((b for b in self.buckets if cat and category_of(b) == cat), None)

    def fingerprint(self) -> str:
        import hashlib
        return hashlib.sha256("\n".join(sorted(self.known())).encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {"buckets": self.buckets, "subfolders": self.subfolders, "source": self.source, "vault": self.vault}

    @classmethod
    def from_dict(cls, d: dict) -> ParaTargets:
        return cls(list(d.get("buckets") or SKELETON), {k: list(v) for k, v in (d.get("subfolders") or {}).items()},
                   str(d.get("source") or "skeleton"), str(d.get("vault") or ""))


def skeleton() -> ParaTargets:
    return ParaTargets(list(SKELETON), {b: [] for b in SKELETON}, "skeleton", "")


def load_targets(vault: str | Path | None) -> ParaTargets:
    """Read-only: list the vault's top-level PARA folders and their direct subfolders.
    Falls back to the skeleton when the vault is unset; raises when it is set but unusable."""
    if not vault:
        return skeleton()
    root = Path(vault).expanduser()
    if not root.is_dir():
        raise FileNotFoundError(f"PARA vault folder not found: {root}. Set deep.vault to an existing folder or leave it empty.")
    buckets: list[str] = []
    subs: dict[str, list[str]] = {}
    with os.scandir(root) as it:
        tops = sorted(e.name for e in it if e.is_dir(follow_symlinks=False) and not e.name.startswith("."))
    for name in tops:
        if name in _SKIP_VAULT_DIRS or not category_of(name):
            continue
        buckets.append(name)
        try:
            with os.scandir(root / name) as it:
                subs[name] = sorted(e.name for e in it if e.is_dir(follow_symlinks=False)
                                    and not e.name.startswith(".") and e.name not in _SKIP_VAULT_DIRS)
        except OSError:
            subs[name] = []
    if not any(category_of(b) == "Inbox" for b in buckets):
        buckets.insert(0, INBOX)  # virtual: the low-confidence fallback always exists
        subs[INBOX] = []
    if len(buckets) < 2:
        raise ValueError(f"No PARA folders (Projects / Areas / Resources / Archives) found in {root}.")
    buckets.sort(key=lambda b: (category_of(b) != "Inbox", b.lower()))
    return ParaTargets(buckets, subs, "vault", str(root))


# ---------------------------------------------------------------- names
def name_issues(name: str, ext: str = "") -> list[str]:
    """Problems with a proposed file name; empty list = valid."""
    out: list[str] = []
    if not name or not name.strip():
        return ["empty name"]
    if "/" in name or "\\" in name or ":" in name:
        out.append("no path separators (/ \\ :)")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        out.append("no control characters")
    if len(name) > MAX_NAME:
        out.append(f"at most {MAX_NAME} characters")
    if len(name.encode("utf-8")) > 255:
        out.append("at most 255 bytes")
    if name.startswith((".", " ", "-")) or name.endswith((" ", ".")):
        out.append("must not start with '.', ' ' or '-' or end with ' ' or '.'")
    stem = name.rsplit(".", 1)[0] if "." in name else name
    if stem.lower() in _RESERVED:
        out.append("reserved device name")
    if not out and not _ALLOWED.match(name):
        out.append("use letters, digits, space and - _ . , ( ) & + ' @ #")
    if ext and not name.lower().endswith("." + ext.lower()):
        out.append(f"keep the extension .{ext}")
    return out


def folder_issues(name: str) -> list[str]:
    out: list[str] = []
    if not name or not name.strip():
        return ["empty folder name"]
    if "/" in name or "\\" in name or ":" in name or name in (".", ".."):
        out.append("one folder level, no path separators")
    if len(name) > MAX_FOLDER:
        out.append(f"at most {MAX_FOLDER} characters")
    if name.startswith((".", " ")) or name.endswith((" ", ".")):
        out.append("must not start with '.' or ' ' or end with ' ' or '.'")
    if not out and not _ALLOWED.match(name):
        out.append("use letters, digits, space and - _ . , ( ) & + ' @ #")
    return out


def clean_name(text: str, ext: str, max_len: int = MAX_NAME) -> str:
    """Best-effort repair of a model-proposed name; may still be invalid for exotic input."""
    t = unicodedata.normalize("NFC", text or "").strip()
    if ext and t.lower().endswith("." + ext.lower()):
        t = t[: -len(ext) - 1]
    t = re.sub(r"[/\\:]+", "-", t)
    t = "".join(c for c in t if c.isprintable())
    t = re.sub(r"[^\w .,()&+'@#-]+", "-", t, flags=re.UNICODE)
    t = re.sub(r"-{2,}", "-", t).strip(" .-")
    tail = f".{ext}" if ext else ""
    t = t[: max(1, max_len - len(tail))].rstrip(" .-")
    return (t or "file") + tail


def clean_folder(text: str) -> str:
    t = re.sub(r"[/\\:]+", " ", unicodedata.normalize("NFC", text or ""))
    t = re.sub(r"[^\w .,()&+'@#-]+", " ", t, flags=re.UNICODE)
    return " ".join(t.split()).strip(" .")[:MAX_FOLDER].rstrip(" .")


def validate_destination(targets: ParaTargets, bucket: str, subfolder: str = "") -> tuple[str, str]:
    """Return (bucket, subfolder) or raise ValueError saying exactly what is allowed.

    Allowed: a known bucket; a known bucket/subfolder; or ONE new folder level under any known folder."""
    b = targets.bucket_for(bucket)
    if b is None:
        raise ValueError(f"Unknown PARA folder {bucket!r}. Use one of: {', '.join(targets.buckets)}.")
    sub = "/".join(p for p in (subfolder or "").replace("\\", "/").split("/") if p.strip())
    if not sub:
        return b, ""
    parts = sub.split("/")
    if len(parts) > MAX_SUB_DEPTH:
        raise ValueError(f"At most {MAX_SUB_DEPTH} folder levels under {b}.")
    for p in parts:
        bad = folder_issues(p)
        if bad:
            raise ValueError(f"Folder {p!r}: {'; '.join(bad)}.")
    known = targets.known()
    parent = "/".join([b, *parts[:-1]])
    if f"{b}/{sub}" not in known and parent not in known:
        raise ValueError(f"{b}/{sub} is more than one new folder level; {parent} does not exist in the PARA targets.")
    return b, sub
