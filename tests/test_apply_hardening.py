"""Data-safety edge cases: cancel, concurrent modification, crash + recovery, disk full, torn journal,
symlinks, permission errors, ignore patterns."""
import errno
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from conftest import snapshot

from dirlume import apply as applymod
from dirlume.ops import Cancelled, Tracker
from dirlume.proposal import Spec
from dirlume.scan import ScanConfig, scan
from dirlume.workspace import Workspace

REPO = Path(__file__).resolve().parents[1]


def prepared(root, spec="para"):
    ws = Workspace(root)
    ws.scan()
    ws.propose([Spec.parse(spec)])
    return ws


def test_cancel_mid_apply_rolls_back(fresh_big):
    before = snapshot(fresh_big)
    ws = prepared(fresh_big)
    tr = Tracker()
    op = tr.start("apply", 10)
    calls = {"n": 0}
    real = op.check

    def check():
        calls["n"] += 1
        if calls["n"] == 40:
            op.cancel_event.set()
        real()
    op.check = check  # type: ignore[method-assign]
    with pytest.raises(Cancelled):
        applymod.apply_in_place(ws.tree, ws.get(), op=op)
    assert snapshot(fresh_big) == before
    kinds = [json.loads(ln)["kind"] for j in applymod.list_journals(fresh_big) for ln in j.read_text().splitlines() if ln.strip()]
    assert "cancelled" in kinds
    assert not applymod.incomplete_journals(fresh_big)


def test_concurrent_modification_detected_and_rolled_back(small_tree, monkeypatch):
    before = snapshot(small_tree)
    ws = prepared(small_tree)
    target = small_tree / "notes.txt"
    real = os.rename
    state = {"n": 0}

    def rename(a, b):
        state["n"] += 1
        if state["n"] == 2:  # someone edits a file while we work
            target.write_text("edited by another program, longer than before")
            before["notes.txt"] = target.read_bytes()
        return real(a, b)
    monkeypatch.setattr(applymod.os, "rename", rename)
    with pytest.raises(applymod.ChangedError):
        applymod.apply_in_place(ws.tree, ws.get())
    monkeypatch.setattr(applymod.os, "rename", real)
    assert snapshot(small_tree) == before


def test_vanished_source_refused_before_any_move(small_tree):
    before_ws = prepared(small_tree)
    (small_tree / "notes.txt").unlink()
    snap = snapshot(small_tree)
    with pytest.raises(applymod.ChangedError):
        applymod.apply_in_place(before_ws.tree, before_ws.get())
    assert snapshot(small_tree) == snap


CRASH = textwrap.dedent("""
    import os, sys
    sys.path.insert(0, {repo!r})
    from dirlume import apply as a
    from dirlume.proposal import Spec
    from dirlume.workspace import Workspace
    ws = Workspace({root!r}); ws.scan(); ws.propose([Spec.parse("para")])
    real = os.rename; n = [0]
    def boom(x, y):
        n[0] += 1
        if n[0] == {at}:
            os._exit(9)          # simulated power loss: no cleanup, no journal footer
        real(x, y)
    a.os.rename = boom
    a.apply_in_place(ws.tree, ws.get())
""")


@pytest.mark.parametrize("at", [3, 150, 260])
def test_crash_mid_apply_is_recoverable(fresh_big, at):
    before = snapshot(fresh_big)
    r = subprocess.run([sys.executable, "-c", CRASH.format(repo=str(REPO), root=str(fresh_big), at=at)], timeout=120)
    assert r.returncode == 9
    assert snapshot(fresh_big) != before or at <= 1
    inc = applymod.incomplete_journals(fresh_big)
    assert len(inc) == 1
    out = applymod.recover(fresh_big)
    assert out and snapshot(fresh_big) == before
    assert not applymod.incomplete_journals(fresh_big)


def test_torn_journal_last_line(fresh_big):
    before = snapshot(fresh_big)
    ws = prepared(fresh_big)
    path = applymod.apply_in_place(ws.tree, ws.get())
    text = path.read_text()
    path.write_text(text + '{"kind": "move", "src": "x", "dst')  # torn write at power loss
    applymod.undo(fresh_big, path)
    assert snapshot(fresh_big) == before


def test_disk_full_during_copy_cleans_up(small_tree, tmp_path, monkeypatch):
    ws = prepared(small_tree)
    real = applymod.shutil.copy2
    n = {"i": 0}

    def copy2(a, b):
        n["i"] += 1
        if n["i"] == 3:
            Path(b).write_bytes(b"partial")
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(a, b)
    monkeypatch.setattr(applymod.shutil, "copy2", copy2)
    dest = tmp_path / "out"
    with pytest.raises(applymod.SafetyError, match="Disk full"):
        applymod.apply_copy(ws.tree, ws.get(), dest)
    assert not dest.exists() or not any(p.is_file() for p in dest.rglob("*"))


def test_not_enough_space_refused_up_front(small_tree, tmp_path, monkeypatch):
    ws = prepared(small_tree)
    monkeypatch.setattr(applymod.shutil, "disk_usage", lambda p: type("U", (), {"free": 1})())
    with pytest.raises(applymod.SafetyError, match="free space"):
        applymod.apply_copy(ws.tree, ws.get(), tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_symlinks_and_broken_links_left_alone(small_tree):
    (small_tree / "link-to-notes").symlink_to(small_tree / "notes.txt")
    (small_tree / "dangling").symlink_to(small_tree / "nope.txt")
    (small_tree / "outside").symlink_to("/etc")
    before = snapshot(small_tree)
    ws = prepared(small_tree)
    rels = {f.rel for f in ws.tree.files}
    assert "link-to-notes" not in rels and "dangling" not in rels and not any(r.startswith("outside/") for r in rels)
    assert ws.tree.stats.get("symlinks", 0) >= 3
    applymod.apply_in_place(ws.tree, ws.get())
    assert os.path.islink(small_tree / "dangling") and os.path.islink(small_tree / "outside")
    applymod.undo(small_tree)
    assert snapshot(small_tree) == before


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unreadable_folder_is_skipped_with_warning(small_tree):
    locked = small_tree / "locked"
    locked.mkdir()
    (locked / "secret.txt").write_text("x")
    locked.chmod(0)
    try:
        tr = Tracker()
        tree = scan(small_tree, ScanConfig(), tracker=tr)
        assert not any(f.rel.startswith("locked/") for f in tree.files)
        assert any("locked" in e.msg for e in tr.tail(100))
    finally:
        locked.chmod(0o755)


def test_ignore_patterns_and_dirlumeignore(small_tree):
    (small_tree / ".dirlumeignore").write_text("# comment\n*.md\nPictures/\n")
    cfg = ScanConfig(ignore=["notes.txt"])
    tree = scan(small_tree, cfg)
    rels = {f.rel for f in tree.files}
    assert not any(r.endswith(".md") for r in rels)
    assert not any(r.startswith("Pictures/") for r in rels)
    assert "notes.txt" not in rels and "Downloads/tax_return_2024.txt" in rels
    assert tree.stats.get("ignored", 0) >= 3


def test_incremental_rescan_reuses_unchanged(fresh_big):
    ws = Workspace(fresh_big)
    ws.scan()
    first = ws.tree.stats
    (fresh_big / "new-file.txt").write_text("brand new")
    ws.scan()
    st = ws.tree.stats
    assert st["reused"] >= len(ws.tree.files) - 2 and any(f.rel == "new-file.txt" for f in ws.tree.files)
    assert first["extracted"] + first.get("cached", 0) >= len(ws.tree.files) - 1
