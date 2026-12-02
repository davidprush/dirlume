"""2.0.0-a1 (rules-first step 1): the content-hash SQLite index. Synthetic trees only, real temp paths, real bytes."""

from __future__ import annotations

import builtins
import hashlib
import io
import os
import sqlite3
import threading
from pathlib import Path

import pytest

from dirlume import __version__, cli, indexdb, paths, review, scan
from dirlume.indexdb import IndexLimit, build_index, index_path_for, kind_for
from dirlume.paths import PathRefused


def _rows(summ) -> dict[str, dict]:
    db = sqlite3.connect(summ.index)
    db.row_factory = sqlite3.Row
    try:
        return {r["rel"]: dict(r) for r in db.execute("SELECT * FROM files")}
    finally:
        db.close()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def tree(tmp_path) -> Path:
    """A small synthetic tree with every case step 1 must handle."""
    root = tmp_path / "Synthetic Root"
    (root / "Invoices" / "Archive").mkdir(parents=True)
    (root / "Photos").mkdir()
    (root / "Invoices" / "invoice-001.pdf").write_bytes(b"%PDF synthetic invoice 001")
    (root / "Invoices" / "Archive" / "invoice-002.pdf").write_bytes(b"%PDF synthetic invoice 002")
    (root / "Photos" / "IMG_1001.jpg").write_bytes(b"\xff\xd8 synthetic jpeg")
    (root / "budget-2026.xlsx").write_bytes(b"PK synthetic sheet")
    (root / "slides.pptx").write_bytes(b"PK synthetic deck")
    (root / "empty.txt").write_bytes(b"")
    (root / "Résumé-café-ü.md").write_text("synthetic non-ascii", encoding="utf-8")
    (root / "no-extension").write_bytes(b"x")
    (root / "mystery.zzq").write_bytes(b"y")
    (root / "passport-scan.png").write_bytes(b"synthetic, name-only hint")
    (root / ".obsidian").mkdir()
    (root / ".obsidian" / "workspace.json").write_text("{}")
    (root / "_Sensitive_Data" / "Keys").mkdir(parents=True)
    (root / "_Sensitive_Data" / "Keys" / "old.key").write_text("synthetic")
    (root / ".dirlume" / "review").mkdir(parents=True)
    (root / ".dirlume" / "review" / "plan.json").write_text("{}")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside the root")
    os.symlink(outside, root / "link-to-outside.txt")
    os.symlink(root / "does-not-exist", root / "broken-link")
    return root


# ---------------------------------------------------------------- version + schema contract (Steps 2-4 depend on it)
def test_version_is_200a1(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.strip() == "dirlume 2.0.0-a4" and __version__ == "2.0.0-a4"


def test_schema_user_version_meta_and_columns(tree):
    summ = build_index(tree)
    db = sqlite3.connect(summ.index)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    cols = [r[1] for r in db.execute("PRAGMA table_info(files)")]
    assert tuple(cols) == indexdb.COLUMNS
    meta = dict(db.execute("SELECT key, value FROM meta"))
    assert set(indexdb.REQUIRED_META) <= set(meta)
    assert meta["schema_version"] == "1" and meta["hash_algo"] == "sha256" and meta["root"] == str(tree.resolve())
    assert meta["completed_at"] and meta["tool_version"] == "2.0.0-a4"
    assert int(meta["files"]) == summ.files and int(meta["hashed"]) == summ.hashed
    idx = {r[1] for r in db.execute("PRAGMA index_list(files)")}
    assert {"files_sha256", "files_kind", "files_ext"} <= idx
    db.close()


def test_index_location_default_override_env_and_never_inside_root(tree, tmp_path, monkeypatch):
    want = Path(os.environ["XDG_CACHE_HOME"]) / "dirlume" / "indexes" / (
        hashlib.sha256(str(tree.resolve()).encode()).hexdigest() + ".sqlite")
    summ = build_index(tree)
    assert Path(summ.index) == want and want.is_file()
    pointer = (want.parent / "last-root.txt").read_text().splitlines()
    assert pointer == [str(tree.resolve()), str(want)]
    other = tmp_path / "elsewhere" / "x.sqlite"
    assert Path(build_index(tree, index=other).index) == other.resolve()
    monkeypatch.setenv("DIRLUME_INDEX", str(tmp_path / "env.sqlite"))
    assert index_path_for(tree) == (tmp_path / "env.sqlite").resolve()
    with pytest.raises(PathRefused, match="outside the folder"):
        index_path_for(tree, tree / "inside.sqlite")


def test_nothing_is_written_under_root(tree):
    before = sorted((p.relative_to(tree).as_posix(), p.lstat().st_mtime_ns) for p in tree.rglob("*"))
    build_index(tree)
    build_index(tree)
    after = sorted((p.relative_to(tree).as_posix(), p.lstat().st_mtime_ns) for p in tree.rglob("*"))
    assert before == after


# ---------------------------------------------------------------- the step 1 cases
def test_rows_hashes_kinds_dates_and_skips(tree):
    summ = build_index(tree)
    rows = _rows(summ)
    root = rows[""]
    assert root["is_dir"] == 1 and root["kind"] == "dir" and root["sha256"] is None
    assert rows["Invoices/Archive"]["is_dir"] == 1 and rows["Invoices/Archive"]["sha256"] is None
    inv = rows["Invoices/invoice-001.pdf"]
    assert inv["sha256"] == _sha(b"%PDF synthetic invoice 001") and inv["kind"] == "document" and inv["ext"] == "pdf"
    st = (tree / "Invoices" / "invoice-001.pdf").lstat()
    assert (inv["size"], inv["mtime_ns"], inv["dev"], inv["ino"], inv["mode"]) == (
        st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino, st.st_mode)
    bt = getattr(st, "st_birthtime", None)
    assert inv["birthtime_ns"] == (int(bt * 1_000_000_000) if bt else 0)
    assert rows["empty.txt"]["sha256"] == _sha(b"") and rows["empty.txt"]["size"] == 0
    assert rows["Résumé-café-ü.md"]["sha256"] == _sha(b"synthetic non-ascii")
    assert rows["Photos/IMG_1001.jpg"]["kind"] == "image"
    assert rows["budget-2026.xlsx"]["kind"] == "spreadsheet" and rows["slides.pptx"]["kind"] == "presentation"
    assert rows["no-extension"]["ext"] == "" and rows["no-extension"]["kind"] == "other"
    assert rows["mystery.zzq"]["kind"] == "other"
    # symlinks: recorded, never followed, no hash
    assert rows["link-to-outside.txt"]["skip_reason"] == "symlink" and rows["link-to-outside.txt"]["sha256"] is None
    assert rows["broken-link"]["skip_reason"] == "broken-symlink" and rows["broken-link"]["sha256"] is None
    # .obsidian never descended into; Dirlume's own folders skipped; nothing below them indexed
    assert not any(r.startswith((".obsidian", "_Sensitive_Data", ".dirlume")) for r in rows)
    assert summ.skipped["never-scan"] == 1 and summ.skipped["dirlume-own"] == 2
    # name/extension-only sensitive hint
    assert rows["passport-scan.png"]["sensitive_hint"] == "Identity"
    assert rows["Invoices/invoice-001.pdf"]["sensitive_hint"] == ""
    assert summ.files == 10 and summ.hashed == 10 and summ.errors == 0


def test_obsidian_never_indexed_even_with_hidden(tree):
    cfg = scan.ScanConfig(include_hidden=True)
    rows = _rows(build_index(tree, cfg))
    assert not any(r.startswith(".obsidian") for r in rows)


def test_empty_root(tmp_path):
    (tmp_path / "empty").mkdir()
    summ = build_index(tmp_path / "empty")
    assert list(_rows(summ)) == [""] and summ.files == 0 and summ.dirs == 0


def test_large_file_hashed_in_chunks(tmp_path, monkeypatch):
    root = tmp_path / "big"
    root.mkdir()
    blob = os.urandom(1 << 16) * 144          # 9 MiB, > 8 MiB
    (root / "video-001.mp4").write_bytes(blob)
    reads: list[int] = []
    real_open = builtins.open

    class Spy:
        def __init__(self, fh):
            self.fh = fh

        def read(self, n=-1):
            reads.append(n)
            return self.fh.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()

    def spy_open(file, mode="r", *a, **k):
        fh = real_open(file, mode, *a, **k)
        if "b" in mode and "r" in mode and str(file).endswith("video-001.mp4"):
            return Spy(fh)
        return fh

    monkeypatch.setattr(builtins, "open", spy_open)
    summ = build_index(root)
    rows = _rows(summ)
    assert rows["video-001.mp4"]["sha256"] == _sha(blob) and rows["video-001.mp4"]["kind"] == "video"
    assert reads and max(reads) == 1 << 20 and len(reads) >= 10     # streamed in 1 MiB chunks, never whole


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read anything")
def test_unreadable_file_is_skipped_not_fatal(tree):
    bad = tree / "locked.docx"
    bad.write_bytes(b"synthetic")
    bad.chmod(0)
    try:
        summ = build_index(tree)
    finally:
        bad.chmod(0o644)
    row = _rows(summ)["locked.docx"]
    assert row["skip_reason"] == "unreadable" and row["sha256"] is None
    assert summ.skipped["unreadable"] == 1 and summ.files == 10


def test_dataless_stand_in_is_never_read(tmp_path, monkeypatch):
    """A non-empty file with no allocated blocks is what `placeholder_reason` calls dataless: a sparse file stands in."""
    root = tmp_path / "cloud"
    root.mkdir()
    sparse = root / "report-001.pdf"
    with open(sparse, "wb") as fh:
        fh.truncate(1 << 20)
    if sparse.lstat().st_blocks != 0:
        pytest.skip("this filesystem allocates blocks for sparse files")
    opened: list[str] = []
    monkeypatch.setattr(indexdb, "sha256_file", lambda p, *a: opened.append(str(p)) or "0" * 64)
    row = _rows(build_index(root))["report-001.pdf"]
    assert row["skip_reason"] == "dataless" and row["sha256"] is None and opened == []


def test_dataless_flag_double_and_icloud_stub(tmp_path, monkeypatch):
    """Test double: an st_flags SF_DATALESS stat; its real-path sibling is test_dataless_stand_in_is_never_read."""
    root = tmp_path / "cloud2"
    root.mkdir()
    (root / "notes-001.txt").write_text("synthetic")
    (root / ".notes-002.txt.icloud").write_text("stub")
    real_lstat = Path.lstat

    class St:
        def __init__(self, st):
            self._st = st

        def __getattr__(self, k):
            return getattr(self._st, k)

        st_flags = scan.SF_DATALESS

    def fake_lstat(self):
        st = real_lstat(self)
        return St(st) if self.name == "notes-001.txt" else st

    monkeypatch.setattr(Path, "lstat", fake_lstat)
    rows = _rows(build_index(root))
    assert rows["notes-001.txt"]["skip_reason"] == "dataless" and rows["notes-001.txt"]["sha256"] is None
    assert rows[".notes-002.txt.icloud"]["skip_reason"] == "icloud-stub"


def _mk(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def test_desktop_refused(tmp_path, monkeypatch):
    desk = tmp_path / "home" / "Desktop"
    (desk / "sub").mkdir(parents=True)
    monkeypatch.setattr(paths, "desktop", lambda: desk.resolve())
    with pytest.raises(PathRefused, match="Desktop"):
        build_index(desk / "sub")
    with pytest.raises(PathRefused, match="Desktop"):
        build_index(_mk(tmp_path / "work"), index=desk / "x.sqlite")


def test_max_files_is_a_hard_cap(tree):
    with pytest.raises(IndexLimit, match="more than 3 files"):
        build_index(tree, max_files=3)
    meta = indexdb.read_meta(index_path_for(tree))
    assert meta["completed_at"] == ""
    assert cli.main(["index", str(tree), "--max-files", "3"]) == 2


# ---------------------------------------------------------------- incremental
def test_incremental_reuse_and_single_file_invalidation(tree):
    first = _rows(build_index(tree))
    second = build_index(tree)
    assert second.mode == "incremental" and second.hashed == 0 and second.reused == 10 and second.bytes_hashed == 0
    assert {k: v["sha256"] for k, v in _rows(second).items()} == {k: v["sha256"] for k, v in first.items()}
    target = tree / "Invoices" / "invoice-001.pdf"
    target.write_bytes(b"%PDF synthetic invoice 001, edited")
    third = build_index(tree)
    rows = _rows(third)
    assert third.hashed == 1 and third.reused == 9
    assert rows["Invoices/invoice-001.pdf"]["sha256"] == _sha(b"%PDF synthetic invoice 001, edited")
    changed = {k for k in rows if rows[k]["sha256"] != first[k]["sha256"]}
    assert changed == {"Invoices/invoice-001.pdf"}
    assert rows["Invoices/invoice-001.pdf"]["first_seen"] == first["Invoices/invoice-001.pdf"]["first_seen"]


def test_incremental_does_not_reread_bytes(tree, monkeypatch):
    build_index(tree)
    calls: list[str] = []
    real = indexdb.sha256_file
    monkeypatch.setattr(indexdb, "sha256_file", lambda p, *a: calls.append(str(p)) or real(p))
    build_index(tree)
    assert calls == []


def test_rename_is_a_new_rel_and_is_hashed(tree):
    build_index(tree)
    os.rename(tree / "slides.pptx", tree / "slides-v2.pptx")     # same dev/ino/size/mtime, new rel
    summ = build_index(tree)
    rows = _rows(summ)
    assert "slides.pptx" not in rows and rows["slides-v2.pptx"]["sha256"] == _sha(b"PK synthetic deck")
    assert summ.hashed == 1 and summ.removed == 1


def test_unfinished_scan_is_resumed_and_says_so(tree, monkeypatch):
    real = indexdb.sha256_file
    n = {"i": 0}

    def crash_after_two(p, *a):
        n["i"] += 1
        if n["i"] > 2:
            raise KeyboardInterrupt
        return real(p)

    monkeypatch.setattr(indexdb, "BATCH", 1)
    monkeypatch.setattr(indexdb, "sha256_file", crash_after_two)
    with pytest.raises(KeyboardInterrupt):
        build_index(tree, workers=1)
    assert indexdb.read_meta(index_path_for(tree))["completed_at"] == ""
    monkeypatch.setattr(indexdb, "sha256_file", real)
    summ = build_index(tree)
    assert summ.mode == "resumed" and summ.reused == 2 and summ.hashed == 8
    assert any("resumed" in line for line in summ.lines())
    assert indexdb.read_meta(index_path_for(tree))["completed_at"]


def test_index_readable_while_another_process_writes(tree):
    summ = build_index(tree)
    writer = sqlite3.connect(summ.index, timeout=5)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("UPDATE meta SET value='' WHERE key='completed_at'")
    reader = indexdb.connect(Path(summ.index), timeout=5)
    assert reader.execute("SELECT count(*) FROM files").fetchone()[0] == len(_rows(summ))
    assert dict(reader.execute("SELECT key, value FROM meta"))["completed_at"]   # sees the last committed state
    writer.rollback()
    writer.close()
    reader.close()


# ---------------------------------------------------------------- bytes only through the hasher
def test_file_bytes_are_read_only_by_the_hasher(tree, monkeypatch):
    """Fails the build if the index path opens a file under ROOT outside the hasher (lstat / listing are fine)."""
    root = str(tree.resolve())
    local = threading.local()
    bad: list[str] = []
    real_hash = indexdb.sha256_file
    real_open, real_os_open, real_io_open = builtins.open, os.open, io.open

    def hasher(p, *a):
        local.inside = True
        try:
            return real_hash(p, *a)
        finally:
            local.inside = False

    def check(path):
        s = os.fspath(path) if isinstance(path, (str, os.PathLike)) else ""
        if s.startswith(root) and not getattr(local, "inside", False) and not s.endswith("/.dirlumeignore"):
            bad.append(s)

    monkeypatch.setattr(indexdb, "sha256_file", hasher)
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (check(f), real_open(f, *a, **k))[1])
    monkeypatch.setattr(io, "open", lambda f, *a, **k: (check(f), real_io_open(f, *a, **k))[1])
    monkeypatch.setattr(os, "open", lambda f, *a, **k: (check(f), real_os_open(f, *a, **k))[1])
    import dirlume.extract as extract_mod
    import dirlume.llm as llm_mod
    for mod, name in ((extract_mod, "extract"), (llm_mod, "chat")):
        if hasattr(mod, name):
            monkeypatch.setattr(mod, name, lambda *a, **k: pytest.fail("extraction / model called on the index path"))
    monkeypatch.setattr(scan.ExtractCache, "put_many", lambda *a, **k: pytest.fail("ExtractCache written"))
    summ = build_index(tree)
    assert summ.hashed == 10 and bad == []
    assert not (Path(os.environ["XDG_CACHE_HOME"]) / "dirlume" / "extract.sqlite").exists()


def test_hasher_is_review_sha256_file_on_real_bytes(tree):
    """Real-path sibling of the hasher double above: same digests as review.sha256_file on the real files."""
    rows = _rows(build_index(tree))
    for rel in ("Invoices/invoice-001.pdf", "Photos/IMG_1001.jpg", "Résumé-café-ü.md"):
        assert rows[rel]["sha256"] == review.sha256_file(tree / rel)
    assert indexdb.sha256_file is review.sha256_file


# ---------------------------------------------------------------- kinds table
@pytest.mark.parametrize("ext,kind", [
    ("pdf", "document"), ("DOCX", "document"), ("txt", "document"), ("md", "document"), ("xlsx", "spreadsheet"),
    ("csv", "spreadsheet"), ("pptx", "presentation"), ("key", "presentation"), ("jpg", "image"), ("HEIC", "image"),
    ("mp3", "audio"), ("flac", "audio"), ("mov", "video"), ("mkv", "video"), ("zip", "archive"), ("dmg", "archive"),
    ("py", "code"), ("json", "code"), ("", "other"), ("zzq", "other")])
def test_kind_map(ext, kind):
    assert kind_for(ext) == kind


def test_kinds_are_the_allowed_set():
    assert set(indexdb.KIND_MAP.values()) <= set(indexdb.KINDS)
    assert kind_for("pdf", is_dir=True) == "dir"


# ---------------------------------------------------------------- CLI: counts only
def test_cli_index_prints_counts_only(tree, capsys):
    assert cli.main(["index", str(tree)]) == 0
    out = capsys.readouterr().out
    assert "10 files" in out and "10 hashed" in out and "new index" in out
    for name in ("invoice", "IMG_1001", "passport", "Résumé", "budget", "slides", "link-to-outside"):
        assert name not in out
    assert "synthetic" not in out                      # no file contents
    assert cli.main(["index", str(tree)]) == 0
    out = capsys.readouterr().out
    assert "0 hashed" in out and "10 reused" in out and "incremental" in out


def test_cli_verbose_prints_relative_paths(tree, capsys):
    assert cli.main(["index", str(tree), "--verbose"]) == 0
    out = capsys.readouterr().out
    assert "Invoices/invoice-001.pdf" in out and "synthetic" not in out.replace("Synthetic Root", "")


def test_cli_refuses_index_inside_root(tree, capsys):
    assert cli.main(["index", str(tree), "--index", str(tree / "x.sqlite")]) == 2
    assert "outside the folder" in capsys.readouterr().err
    assert not (tree / "x.sqlite").exists()


def test_cli_scan_unchanged_and_index_subcommand_listed():
    assert "index" in cli.SUBCOMMANDS and "scan" in cli.SUBCOMMANDS


def test_demo_tree_real_path_end_to_end(tmp_path, capsys):
    """The whole command on a generated synthetic messy tree (real files, real bytes)."""
    assert cli.main(["demo-tree", str(tmp_path / "demo"), "--files", "60"]) == 0
    assert cli.main(["index", str(tmp_path / "demo")]) == 0
    db = sqlite3.connect(index_path_for(tmp_path / "demo"))
    n, hashed = db.execute("SELECT count(*), count(sha256) FROM files WHERE is_dir=0 AND skip_reason IS NULL").fetchone()
    assert n > 0 and n == hashed
    for (rel, digest) in db.execute("SELECT rel, sha256 FROM files WHERE sha256 IS NOT NULL LIMIT 20"):
        assert digest == review.sha256_file(tmp_path / "demo" / rel)
    db.close()


def test_menu_bar_brand_keeps_the_175_width():
    """The longer prerelease string must not move the menu titles or drop-downs (1.7.5 look unchanged)."""
    from dirlume import tui
    assert tui.brand_version("2.0.0-a1") == "2.0a1" and len(tui.brand_version()) == len("1.7.5")
    assert tui.brand_version("2.0.0") == "2.0.0" and tui.brand_version("1.7.x") == "1.7.x"
