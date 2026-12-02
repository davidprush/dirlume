from pathlib import Path

import pytest

from dirlume import extract
from dirlume.scan import ScanConfig, Tree, scan
from dirlume.testtree import minimal_pdf, write_docx, write_jpg, write_pptx, write_xlsx


def test_scan_recursive_and_skips(big_tree):
    tree = scan(big_tree)
    rels = {f.rel for f in tree.files}
    assert len(tree.files) > 300
    assert not any(r.startswith(("node_modules", ".git", ".")) or "/." in r for r in rels)
    assert "deep/a/b/c/d/e/deep-file.md" in rels
    assert "empty-dir" in tree.dirs
    assert [f.id for f in tree.files] == [f"f{i}" for i in range(1, len(tree.files) + 1)]


def test_scan_no_cap_and_configurable_cap(big_tree):
    assert len(scan(big_tree).files) > 300
    t = scan(big_tree, ScanConfig(max_files=10))
    assert len(t.files) == 10 and t.skipped > 0 and "max_files" in t.note


def test_scan_hidden_and_skip_config(big_tree):
    t = scan(big_tree, ScanConfig(include_hidden=True, skip_dirs=[], extract_content=False))
    rels = {f.rel for f in t.files}
    assert ".hidden-note.txt" in rels and "node_modules/pkg/index.js" in rels and ".git/HEAD" in rels
    t2 = scan(big_tree, ScanConfig(skip_dirs=["Pictures", "node_modules"]))
    assert not any(f.rel.startswith("Pictures/") for f in t2.files)


def test_symlinks_not_followed(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.txt").write_text("a")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    (root / "link").symlink_to(outside)
    (root / "flink.txt").symlink_to(outside / "secret.txt")
    assert [f.rel for f in scan(root).files] == ["a.txt"]


def test_tree_roundtrip(small_tree):
    t = scan(small_tree)
    t2 = Tree.from_dict(t.to_dict())
    assert t2.to_dict() == t.to_dict()


def test_extract_pdf(tmp_path):
    pytest.importorskip("pypdf")
    p = tmp_path / "a.pdf"
    p.write_bytes(minimal_pdf("Invoice for consulting 2026"))
    text, meta = extract.extract(p)
    assert "Invoice" in text and meta["pages"] == 1


def test_extract_office(tmp_path):
    for mod in ("docx", "openpyxl", "pptx"):
        pytest.importorskip(mod)
    assert write_docx(tmp_path / "a.docx", "Lease renewal letter")
    assert "Lease renewal" in extract.extract(tmp_path / "a.docx")[0]
    assert write_xlsx(tmp_path / "a.xlsx", [["Budget", 12]])
    t, m = extract.extract(tmp_path / "a.xlsx")
    assert "Budget" in t and m["sheets"]
    assert write_pptx(tmp_path / "a.pptx", "Quarterly review")
    assert "Quarterly review" in extract.extract(tmp_path / "a.pptx")[0]


def test_extract_image_exif(tmp_path):
    pytest.importorskip("PIL")
    assert write_jpg(tmp_path / "a.jpg", "2024-09-12", 3)
    _text, meta = extract.extract(tmp_path / "a.jpg")
    assert meta["date"] == "2024-09-12" and meta["Make"] == "Canon"


def test_extract_corrupt_never_raises(tmp_path):
    for ext in ("pdf", "docx", "xlsx", "pptx", "jpg"):
        p = tmp_path / f"bad.{ext}"
        p.write_bytes(b"garbage" * 10)
        text, meta = extract.extract(p)
        assert text == "" and ("error" in meta or "degraded" in meta)


def test_extract_degrades_without_library(tmp_path, monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **k):
        if name in ("pypdf", "PIL"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake)
    p = tmp_path / "a.pdf"
    p.write_bytes(minimal_pdf("hello"))
    assert extract.extract(p) == ("", {"degraded": "pypdf not installed"})
    assert extract.available()["PIL"] is False


def test_binary_and_empty(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"\x00\x01" * 100)
    (tmp_path / "e.txt").write_text("")
    assert extract.extract(tmp_path / "b.bin")[0] == ""
    assert extract.extract(Path(tmp_path / "e.txt"))[0] == ""
