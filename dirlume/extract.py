"""Content extraction with graceful degradation when optional libraries are missing."""

from __future__ import annotations

import logging
import os
import warnings
from pathlib import Path

READ_CAP = 8000
MAX_BYTES = 25_000_000

TEXT_EXT = {
    "md", "txt", "csv", "tsv", "json", "ts", "tsx", "js", "jsx", "py", "rs", "go", "sh",
    "zsh", "css", "html", "htm", "log", "yml", "yaml", "toml", "rtf", "org", "tex", "xml",
    "ini", "cfg", "c", "h", "cpp", "java", "rb", "php", "sql", "swift", "kt",
}
IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "webp", "heic", "tif", "tiff", "bmp"}


def available() -> dict[str, bool]:
    out = {}
    for mod in ("pypdf", "docx", "openpyxl", "pptx", "PIL"):
        try:
            __import__(mod)
            out[mod] = True
        except Exception:
            out[mod] = False
    return out


def _compact(text: str, cap: int = READ_CAP) -> str:
    return " ".join(text.split())[:cap]


def _text(path: Path) -> str:
    data = path.read_bytes()[:READ_CAP * 2]
    if b"\x00" in data[:1024]:
        return ""
    return _compact(data.decode("utf-8", errors="replace"))


def _pdf(path: Path) -> tuple[str, dict]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    meta: dict[str, str | int] = {}
    if reader.is_encrypted:     # 1.6.8: AES needs `cryptography` (pypdf[crypto]); an owner-only lock opens with ""
        try:
            opened = bool(reader.decrypt(""))
        except Exception:
            opened = False
        if not opened:
            return "", {"encrypted": 1}
    try:
        info: dict = reader.metadata or {}
        for key in ("/Title", "/Author", "/CreationDate"):
            if info.get(key):
                meta[key.strip("/").lower()] = str(info.get(key))
    except Exception:
        pass
    meta["pages"] = len(reader.pages)
    chunks = []
    for page in reader.pages[:5]:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            continue
        if sum(len(c) for c in chunks) > READ_CAP:
            break
    return _compact(" ".join(chunks)), meta


def _docx(path: Path) -> tuple[str, dict]:
    import docx

    doc = docx.Document(str(path))
    meta = {}
    cp = doc.core_properties
    if cp.title:
        meta["title"] = cp.title
    if cp.author:
        meta["author"] = cp.author
    if cp.created:
        meta["created"] = cp.created.strftime("%Y-%m-%d")
    text = " ".join(p.text for p in doc.paragraphs[:400])
    return _compact(text), meta


def _xlsx(path: Path) -> tuple[str, dict]:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    parts: list[str] = []
    meta = {"sheets": wb.sheetnames}
    for ws in wb.worksheets[:3]:
        parts.append(f"[{ws.title}]")
        for row in ws.iter_rows(max_row=40, values_only=True):
            parts.append(" ".join(str(v) for v in row if v is not None))
    wb.close()
    return _compact(" ".join(parts)), meta


def _pptx(path: Path) -> tuple[str, dict]:
    from pptx import Presentation

    prs = Presentation(str(path))
    parts = []
    for slide in list(prs.slides)[:30]:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                parts.append(shape.text_frame.text)
    return _compact(" ".join(parts)), {"slides": len(prs.slides)}


def _image(path: Path) -> tuple[str, dict]:
    from PIL import ExifTags, Image

    meta: dict = {}
    with Image.open(str(path)) as im:
        meta["width"], meta["height"] = im.size
        try:
            exif = im.getexif()
        except Exception:
            exif = {}  # type: ignore[assignment]
        tags = {ExifTags.TAGS.get(k, k): v for k, v in dict(exif).items()}
        try:
            sub = exif.get_ifd(0x8769)
            tags.update({ExifTags.TAGS.get(k, k): v for k, v in dict(sub).items()})
        except Exception:
            pass
    for key in ("DateTimeOriginal", "DateTime", "Make", "Model", "ImageDescription"):
        if tags.get(key):
            meta[key] = str(tags[key]).strip("\x00 ")
    when = meta.get("DateTimeOriginal") or meta.get("DateTime")
    if when and len(when) >= 10:
        meta["date"] = when[:10].replace(":", "-")
    desc = " ".join(str(meta[k]) for k in ("ImageDescription", "Make", "Model") if k in meta)
    text = f"Image {meta['width']}x{meta['height']}. {desc}".strip()
    if "date" in meta:
        text += f" Taken {meta['date']}."
    return text, meta


HANDLERS = {
    "pdf": ("pypdf", _pdf),
    "docx": ("docx", _docx),
    "xlsx": ("openpyxl", _xlsx),
    "xlsm": ("openpyxl", _xlsx),
    "pptx": ("pptx", _pptx),
}


# 1.3: PDF/font libraries (pypdf, fontTools, Pillow) log a warning for every odd font or broken xref. On a few
# thousand real PDFs that floods the terminal (and the TUI). Their records go to a log file instead:
#   $XDG_CACHE_HOME/dirlume/extract-warnings.log  (default ~/.cache/dirlume/extract-warnings.log)
QUIET_LOGGERS = ("pypdf", "PyPDF2", "fontTools", "PIL", "pdfminer", "openpyxl", "docx", "pptx")
_quiet_done = False
WARNINGS_LOGGED = 0          # 1.4: records sent to the log file in this process (shown as a count, never on the terminal)


def _write_log(line: str) -> None:
    global WARNINGS_LOGGED
    try:
        p = warnings_log()
        p.parent.mkdir(parents=True, exist_ok=True)
        if WARNINGS_LOGGED % 500 == 0 and p.is_file() and p.stat().st_size > 5_000_000:   # keep it small: one old copy
            os.replace(p, p.with_suffix(".log.old"))
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(line[:500].rstrip("\n") + "\n")
        WARNINGS_LOGGED += 1
    except Exception:
        pass


def warnings_log() -> Path:
    from .settings import cache_dir
    return cache_dir() / "extract-warnings.log"


class _LogFileHandler(logging.Handler):
    """Appends to warnings_log() (path resolved per record, folder created on demand); never raises."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            _write_log(f"{record.name} {record.levelname} {record.getMessage()}")
        except Exception:
            pass


def quiet_libraries() -> None:
    """Route the extraction libraries' log records to warnings_log() instead of the terminal."""
    global _quiet_done
    if _quiet_done:
        return
    _quiet_done = True
    handler = _LogFileHandler(logging.WARNING)
    for name in QUIET_LOGGERS:
        lg = logging.getLogger(name)
        lg.propagate = False
        lg.addHandler(handler)


def extract(path: Path, ext: str | None = None, size: int | None = None) -> tuple[str, dict]:
    """Return (text excerpt, metadata). Never raises; library warnings go to warnings_log(), not the terminal."""
    quiet_libraries()
    with warnings.catch_warnings(record=True) as caught:      # Python warnings (pypdf, openpyxl …) → the log file too
        warnings.simplefilter("always")
        out = _extract(path, ext, size)
    for w in caught[:50]:
        _write_log(f"{getattr(w.category, '__name__', 'Warning')} {w.message}")
    return out


def _extract(path: Path, ext: str | None = None, size: int | None = None) -> tuple[str, dict]:
    ext = (ext if ext is not None else path.suffix.lstrip(".")).lower()
    try:
        size = path.stat().st_size if size is None else size
    except OSError:
        return "", {"error": "unreadable"}
    if size <= 0 or size > MAX_BYTES:
        return "", {}
    try:
        if ext in TEXT_EXT:
            return _text(path), {}
        if ext in HANDLERS:
            mod, fn = HANDLERS[ext]
            try:
                __import__(mod)
            except Exception:
                return "", {"degraded": f"{mod} not installed"}
            return fn(path)
        if ext in IMAGE_EXT:
            try:
                __import__("PIL")
            except Exception:
                return "", {"degraded": "Pillow not installed"}
            return _image(path)
        if size < 200_000:
            return _text(path), {}
    except Exception as exc:  # corrupt files must never break a scan
        if type(exc).__name__ == "FileNotDecryptedError":      # 1.6.8: encrypted = INFO, not a failure
            return "", {"encrypted": 1}
        return "", {"error": type(exc).__name__}
    return "", {}
