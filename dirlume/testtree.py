"""Generate a realistic messy test tree (used by tests, QA and `dirlume demo-tree`)."""

from __future__ import annotations

import os
import random
from pathlib import Path


def minimal_pdf(text: str) -> bytes:
    """A tiny valid PDF with one page of text (no external libraries)."""
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def write_docx(path: Path, text: str) -> bool:
    try:
        import docx
    except Exception:
        return False
    d = docx.Document()
    d.core_properties.title = text[:40]
    d.add_paragraph(text)
    d.save(str(path))
    return True


def write_xlsx(path: Path, rows: list[list]) -> bool:
    try:
        import openpyxl
    except Exception:
        return False
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(str(path))
    return True


def write_pptx(path: Path, title: str) -> bool:
    try:
        from pptx import Presentation
    except Exception:
        return False
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = title
    p.save(str(path))
    return True


def tiny_png(w: int = 4, h: int = 3) -> bytes:
    """A valid grey RGB PNG built with zlib only (no Pillow needed)."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_jpg(path: Path, date: str | None, seed: int) -> bool:
    try:
        from PIL import Image
    except Exception:
        return False
    im = Image.new("RGB", (32, 24), ((seed * 37) % 255, (seed * 91) % 255, (seed * 13) % 255))
    exif = Image.Exif()
    if date:
        exif[0x0132] = date.replace("-", ":") + " 10:00:00"  # DateTime
        exif[0x010F] = "Canon"
        exif[0x0110] = "EOS R6"
    im.save(str(path), "JPEG", exif=exif.tobytes())
    return True


TOPICS = [
    ("Acme Website", "Statement of work for the Acme client website relaunch. Deadline 2026-12-02. Deliverables: CMS, launch checklist."),
    ("Taxes", "Filed federal tax return 1040 for tax year 2023. Closed."),
    ("Home", "Apartment lease renewal. Rent and landlord contact. Term through 2027."),
    ("Health", "Annual physical checkup lab result summary from the doctor."),
    ("Recipes", "Sourdough recipe: 75% hydration, baking at 250C."),
    ("Meetings", "Board meeting minutes and agenda for the weekly standup."),
    ("Travel", "Trip itinerary: flight to Reykjavik, hotel booking, 2024-09-12."),
    ("Research", "Research notes and a reading list on personal knowledge management."),
    ("Invoices", "Invoice #2041 for consulting services, payment due 2026-03-15."),
    ("Career", "Resume and cover letter for the senior engineer role."),
]

ODD = ["Final FINAL v2 (copy).txt", "  leading spaces.md", "résumé – Ünïcödé.txt", "日本語のメモ.txt",
       "UPPER CASE NOTES.TXT", "no_extension", "multi.dots.in.name.tar.gz", "emoji 🎉 party.md",
       "Screenshot 2025-03-04 at 10.22.11.png"]


def make_tree(root_path: Path | str, n: int = 300, seed: int = 7) -> Path:
    rnd = random.Random(seed)
    root = Path(root_path)
    root.mkdir(parents=True, exist_ok=True)
    dirs = ["Downloads", "Desktop", "Documents/Old Stuff", "Documents/work/Clients/Acme",
            "Documents/personal", "Pictures/Iceland 2024", "Pictures/Phone Dump", "misc/new folder",
            "Projects/website-relaunch", "Projects/website-relaunch/assets", "Archive/2021", "Music",
            "Ünïcödé Folder/子フォルダ", "deep/a/b/c/d/e"]
    for d in dirs:
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "empty-dir").mkdir(exist_ok=True)
    # skipped noise
    (root / "node_modules/pkg").mkdir(parents=True, exist_ok=True)
    (root / "node_modules/pkg/index.js").write_text("module.exports = 1")
    (root / ".git").mkdir(exist_ok=True)
    (root / ".git/HEAD").write_text("ref: refs/heads/main")
    (root / ".hidden-note.txt").write_text("hidden")
    kinds = ["txt", "md", "pdf", "docx", "xlsx", "pptx", "jpg", "csv", "py", "dmg", "zip", "mp3"]
    made = 0
    i = 0
    while made < n:
        i += 1
        topic, text = TOPICS[i % len(TOPICS)]
        ext = kinds[i % len(kinds)]
        where = root / rnd.choice(dirs)
        year = rnd.choice(["2019", "2021", "2023", "2024", "2025", "2026"])
        date = f"{year}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
        stem = rnd.choice([
            f"{topic} {i}", f"{topic.lower().replace(' ', '_')}_{date}", f"IMG_{1000 + i}", f"Scan {i}",
            f"Document ({i})", f"{topic}-notes-v{i % 3}", f"untitled {i}",
        ])
        body = f"{text} Reference {i}. Dated {date}."
        p = where / f"{stem}.{ext}"
        if p.exists():
            continue
        ok = True
        if ext == "pdf":
            p.write_bytes(minimal_pdf(body))
        elif ext == "docx":
            ok = write_docx(p, body)
        elif ext == "xlsx":
            ok = write_xlsx(p, [["Item", "Amount", "Date"], [topic, i * 10, date]])
        elif ext == "pptx":
            ok = write_pptx(p, f"{topic} review {date}")
        elif ext == "jpg":
            ok = write_jpg(p, date if i % 2 else None, i)
        elif ext in ("dmg", "zip", "mp3"):
            p.write_bytes(os.urandom(64))
        else:
            p.write_text(body, encoding="utf-8")
        if not ok:
            p.write_text(body)
        made += 1
    for name in ODD:
        if name.lower().endswith(".png"):       # 1.6.6: a real (tiny) PNG, so a clean demo scan logs no extract warning
            (root / "misc" / name).write_bytes(tiny_png())
        else:
            (root / "misc" / name).write_text(f"odd name file {name}", encoding="utf-8")
    # exact duplicates and same-name-different-folder
    for d in ("Downloads", "Desktop", "Documents/personal"):
        (root / d / "notes.txt").write_text("same name in three folders", encoding="utf-8")
        (root / d / "Notes.TXT").write_text("case variant", encoding="utf-8") if d == "Desktop" else None
    (root / "deep/a/b/c/d/e/deep-file.md").write_text("deeply nested research notes")
    return root


# ---------------------------------------------------------------- 2.0.0-a2: the published rules corpus
# docs/RULES_CORPUS.md describes it. 200 synthetic files, every byte made up here (no real names or contents):
# 154 typed files (8 type buckets), 4 sensitive-name files, 32 files of unmatched types, and 8 planted exact-duplicate
# groups (10 surplus copies; one group is of an unmatched type). Expected with the default pack: 169 of 200 files
# (84.5%) get a rules/dupes proposal (154 type moves incl. 7 group keepers, 4 sensitive moves, 10 surplus copies to
# the Trash, 1 keeper that stays); 31 leftovers.
RULES_CORPUS_FOLDERS = ("Downloads", "Inbox", "misc", "old stuff", "scans/batch-a", "work/notes", "phone-export", "shared/from-team")
RULES_CORPUS_TYPED = (
    ("invoice-{n:03d}.pdf", 15), ("letter-{n:03d}.docx", 10), ("notes-{n:03d}.txt", 10), ("report-{n:03d}.md", 8),
    ("manual-{n:03d}.rtf", 4), ("ebook-{n:03d}.epub", 3),                                    # 50 documents
    ("budget-{n:03d}.xlsx", 10), ("export-{n:03d}.csv", 10),                                    # 20 spreadsheets
    ("deck-{n:03d}.pptx", 7), ("keynote-{n:03d}.key", 3),                                       # 10 presentations
    ("IMG_{n:04d}.jpg", 20), ("screenshot-{n:03d}.png", 7), ("photo-{n:03d}.heic", 3),          # 30 images
    ("track-{n:03d}.mp3", 6), ("memo-{n:03d}.m4a", 4),                                          # 10 audio
    ("clip-{n:03d}.mp4", 5), ("movie-{n:03d}.mov", 3),                                          # 8 video
    ("backup-{n:03d}.zip", 6), ("installer-{n:03d}.dmg", 4),                                    # 10 archives
    ("script-{n:03d}.py", 8), ("app-{n:03d}.js", 4), ("build-{n:03d}.sh", 4),                    # 16 code
)
RULES_CORPUS_SENSITIVE = ("id_rsa-demo", "vault-demo.kdbx", "passport-scan-001.pdf", "w2-tax-2025.pdf")
RULES_CORPUS_OTHER = (("data-{n:03d}.dat", 10), ("blob-{n:03d}.bin", 8), ("README-{n:03d}", 6), ("cache-{n:03d}.tmp", 4),
                      ("thing-{n:03d}.xyz", 4))                                                 # 32 unmatched
# (source file, copy rel path): 8 groups, 10 surplus copies
RULES_CORPUS_DUPES = (
    ("invoice-003.pdf", "shared/from-team/invoice-003 copy.pdf"),
    ("letter-002.docx", "Inbox/letter-002 (1).docx"),
    ("IMG_0004.jpg", "phone-export/IMG_0004 (1).jpg"), ("IMG_0004.jpg", "misc/IMG_0004 copy.jpg"),
    ("budget-005.xlsx", "old stuff/budget-005 copy.xlsx"),
    ("track-001.mp3", "misc/track-001 (2).mp3"),
    ("backup-002.zip", "old stuff/backup-002 copy.zip"), ("backup-002.zip", "scans/batch-a/backup-002 (1).zip"),
    ("script-004.py", "work/notes/script-004 copy.py"),
    ("data-007.dat", "old stuff/data-007 copy.dat"),
)
RULES_CORPUS_EXPECTED = {"files": 200, "claimed": 169, "leftovers": 31, "dupe_groups": 8, "surplus": 10, "sensitive": 4}


def make_rules_corpus(root_path: Path | str) -> Path:
    """2.0.0-a2: write the published synthetic rules corpus (deterministic: same names, bytes and mtimes every time)."""
    root = Path(root_path)
    root.mkdir(parents=True, exist_ok=True)
    for d in RULES_CORPUS_FOLDERS:
        (root / d).mkdir(parents=True, exist_ok=True)
    base = 1736942400               # 2025-01-15 12:00 UTC; each file is 2 days later than the one before
    placed: dict[str, Path] = {}
    k = 0

    def put(rel_dir: str, name: str, body: bytes) -> Path:
        nonlocal k
        p = root / rel_dir / name if rel_dir else root / name
        p.write_bytes(body)
        t = base + k * 2 * 86400
        os.utime(p, (t, t))
        k += 1
        return p

    for group in (RULES_CORPUS_TYPED, RULES_CORPUS_OTHER):
        for pattern, count in group:
            for n in range(1, count + 1):
                name = pattern.format(n=n)
                where = RULES_CORPUS_FOLDERS[k % len(RULES_CORPUS_FOLDERS)]
                body = (f"synthetic rules-corpus file {name} number {k}\n" * (1 + k % 5)).encode("utf-8")
                placed[name] = put(where, name, body)
    for i, name in enumerate(RULES_CORPUS_SENSITIVE):
        placed[name] = put(RULES_CORPUS_FOLDERS[i], name, f"synthetic sensitive-name stand-in {i}\n".encode())
    for src, copy_rel in RULES_CORPUS_DUPES:
        d, _, name = copy_rel.rpartition("/")
        put(d, name, placed[src].read_bytes())
    return root


if __name__ == "__main__":
    import sys
    print(make_tree(sys.argv[1] if len(sys.argv) > 1 else "demo-tree", int(sys.argv[2]) if len(sys.argv) > 2 else 300))
