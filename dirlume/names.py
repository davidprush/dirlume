"""Name standardisation: optional ISO date, 2-6 kebab-case words, real extension."""

from __future__ import annotations

import re
import unicodedata

_PHOTO = re.compile(r"^(img|dsc|dscn|pxl|screenshot|photo|vid|mvimg)[-_ ]?\d+", re.I)
MAX_STEM = 80


def ascii_fold(text: str) -> str:
    """Strip accents from Latin letters (é -> e) but keep other scripts intact (ダ stays ダ)."""
    out = []
    for ch in unicodedata.normalize("NFC", text):
        base = unicodedata.normalize("NFKD", ch)
        stripped = "".join(c for c in base if not unicodedata.combining(c))
        out.append(stripped if stripped.isascii() else ch)
    return "".join(out)


def slugify(text: str, max_words: int = 6, keep_digits: bool = False) -> str:
    text = ascii_fold(text).lower().replace("_", "-").replace(".", "-")
    text = re.sub(r"[^\w]+|_", "-", text)  # keeps non-Latin scripts (e.g. 日本語) intact
    text = re.sub(r"-{2,}", "-", text).strip("-")
    words = [w for w in text.split("-") if w and (keep_digits or not w.isdigit())]
    return "-".join(words[:max_words])


def find_date(text: str) -> str | None:
    """Return YYYY-MM-DD, YYYY-MM or YYYY found in text, or None."""
    m = re.search(r"(?<!\d)((?:19|20)\d{2})[-_/.]?(\d{2})[-_/.]?(\d{2})(?!\d)", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"(?<!\d)((?:19|20)\d{2})[-_/.](\d{1,2})(?!\d)", text)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    m = re.search(r"(?<!\d)(20\d{2})(?!\d)", text)
    if m:
        return m.group(1)
    return None


def split_ext(name: str) -> tuple[str, str]:
    if name.startswith(".") and name.count(".") == 1:
        return name, ""
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or " " in ext or len(ext) > 8:
        return name, ""
    return stem, ext


def standardize_name(proposal: str, ext: str, fallback: str) -> str:
    """Force one portable filename: kebab-case, then an optional date suffix, then the real extension."""
    raw = (proposal or "").strip().replace("\\", "/").split("/")[-1]
    raw = raw.replace("\x00", "").replace("\n", "").replace("\r", "")
    if raw in ("", ".", ".."):
        raw = fallback
    stem, proposed_ext = split_ext(raw)
    if stem.lower().endswith(".tar") and (ext or proposed_ext).lower() in ("gz", "bz2", "xz", "zst"):
        stem, ext = stem[:-4], "tar." + (ext or proposed_ext)
    ext = (ext if ext is not None else proposed_ext or "").lower().lstrip(".")
    date = find_date(stem) or None
    slug = slugify(stem, max_words=8, keep_digits=True)
    if date:
        dslug = slugify(date, keep_digits=True)
        # remove the date wherever it sits (also compact forms like 20250221)
        compact = date.replace("-", "")
        for cand in (dslug, compact):
            slug = re.sub(r"(^|-)" + re.escape(cand) + r"(?=-|$)", "", slug)
        slug = re.sub(r"-{2,}", "-", slug).strip("-")
    slug = "-".join(slug.split("-")[:6])
    if not slug:
        fstem, _ = split_ext(fallback)
        slug = slugify(fstem) or ("file" if not date else "")
    stem = f"{slug}-{date}" if date and slug else (date or slug or "file")   # 1.3: a date only ever as a suffix
    stem = stem[:MAX_STEM].strip("-") or "file"
    return f"{stem}.{ext}" if ext else stem


def standardize_folder(name: str) -> str:
    """Folders: kebab-case, keep leading number codes such as '11' or '10-19'."""
    raw = ascii_fold(name).strip()
    m = re.match(r"^(\d{2}(?:-\d{2})?|\d{2}\.\d{2}|\d{4}(?:-\d{2})?)\s*[-_ ]?\s*(.*)$", raw)
    if m:
        code, rest = m.group(1), m.group(2)
        rest_slug = slugify(rest, max_words=6, keep_digits=True)
        return f"{code}-{rest_slug}" if rest_slug else code
    return slugify(raw, max_words=6, keep_digits=True) or "folder"


def is_camera_name(stem: str) -> bool:
    return bool(_PHOTO.match(stem))


GENERIC = re.compile(r"^(document|doc|scan|scanned|untitled|img|image|file|new|copy|download|"
                     r"screenshot|screen-shot|photo|dsc|dscn|pxl|vid|mvimg|notes?|unnamed|export|output|final)"
                     r"(-(document|copy|final|v?\d+|at|of|\d+))*$")
STOP = set(["a", "an", "and", "the", "of", "for", "to", "in", "on", "at", "by", "with", "from", "is", "are", "was", "be", "this", "that", "it", "as", "or", "our", "your", "ref", "reference", "dated", "page", "file", "document", "item", "amount", "date"])


def is_generic(stem: str) -> bool:
    return bool(GENERIC.match(slugify(stem, keep_digits=True))) or is_camera_name(stem)


def content_words(text: str, n: int = 5) -> str:
    words = [w for w in slugify(text, max_words=40).split("-") if w not in STOP and len(w) > 1]
    seen: list[str] = []
    for w in words:
        if w not in seen:
            seen.append(w)
        if len(seen) == n:
            break
    return "-".join(seen)


def propose_rule_name(name: str, ext: str, topic: str, date: str | None, text: str = "") -> str:
    """Standardise a name; generic names (Scan 12, IMG_0042, untitled) are rebuilt from content."""
    stem, _ = split_ext(name)
    own_date = find_date(stem)
    use_date = own_date or date
    if is_generic(stem):
        words = content_words(text) if text else ""
        t = slugify(topic) if topic and topic.lower() not in ("general", "misc", "other") else ""
        base = words or t or ("photo" if is_camera_name(stem) else "file")
        if is_camera_name(stem):
            base = "screenshot" if stem.lower().startswith("screen") else (t or "photo")
        tail = re.sub(r"\D", "", stem)[-4:] if is_camera_name(stem) else ""
        parts = [p for p in (use_date, base, tail) if p]
        return standardize_name("-".join(parts) + (f".{ext}" if ext else ""), ext, name)
    return standardize_name(name, ext, name)


def dedupe(name: str, taken: set[str]) -> str:
    """Return name, or name-2, name-3 ... so that name.lower() is not in taken."""
    if name.lower() not in taken:
        return name
    stem, ext = split_ext(name)
    i = 2
    while True:
        cand = f"{stem}-{i}.{ext}" if ext else f"{stem}-{i}"
        if cand.lower() not in taken:
            return cand
        i += 1


def safe_relative(path: str) -> str | None:
    if not path or "\x00" in path or "\n" in path or "\r" in path:
        return None
    if path.startswith("/"):
        return None
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)
