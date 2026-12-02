import json

import pytest
from conftest import snapshot

from dirlume import apply as ap
from dirlume.proposal import Spec, build
from dirlume.rules import analyse
from dirlume.scan import scan
from dirlume.workspace import Workspace


def setup(root, spec="para"):
    t = scan(root)
    return t, build(t, analyse(t), Spec.parse(spec))


def test_dry_run_changes_nothing(fresh_big):
    before = snapshot(fresh_big)
    t, p = setup(fresh_big)
    text = ap.preview(ap.plan(t, p), 5)
    assert "->" in text and "more" in text
    assert snapshot(fresh_big) == before


@pytest.mark.parametrize("spec", ["para", "johnny", "chrono", "keep", "para>johnny", "access"])
def test_apply_in_place_then_undo_restores_exactly(fresh_big, spec):
    before = snapshot(fresh_big)
    dirs_before = sorted(p.relative_to(fresh_big).as_posix() for p in fresh_big.rglob("*") if p.is_dir() and ".dirlume" not in p.parts)
    t, p = setup(fresh_big, spec)
    j = ap.apply_in_place(t, p)
    after = scan(fresh_big)
    assert sorted(f.rel.lower() for f in after.files) == sorted(x.lower() for x in p.targets.values())
    # content preserved (multiset of bytes)
    assert sorted(snapshot(fresh_big).values()) == sorted(before.values())
    # skipped dirs and hidden files untouched
    assert (fresh_big / ".git/HEAD").exists() and (fresh_big / "node_modules/pkg/index.js").exists()
    ap.undo(fresh_big, j)
    assert snapshot(fresh_big) == before
    dirs_after = sorted(p.relative_to(fresh_big).as_posix() for p in fresh_big.rglob("*") if p.is_dir() and ".dirlume" not in p.parts)
    assert dirs_after == dirs_before


def test_case_only_rename(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "Report.TXT").write_text("x")
    t, p = setup(root, "keep")
    assert p.targets["f1"] == "report.txt"
    ap.apply_in_place(t, p)
    assert [x.name for x in root.iterdir() if x.name != ".dirlume"] == ["report.txt"]


def test_swap_chain(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.txt").write_text("A")
    (root / "b.txt").write_text("B")
    t, p = setup(root, "keep")
    p.targets = {"f1": "b.txt", "f2": "a.txt"}
    ap.apply_in_place(t, p)
    assert (root / "a.txt").read_text() == "B" and (root / "b.txt").read_text() == "A"


def test_refuses_unsafe_targets(small_tree):
    t, p = setup(small_tree)
    p.targets["f1"] = "../escape.txt"
    with pytest.raises(ap.SafetyError):
        ap.apply_in_place(t, p)
    p.targets["f1"] = "/abs.txt"
    with pytest.raises(ap.SafetyError):
        ap.plan(t, p)


def test_refuses_duplicate_targets(small_tree):
    t, p = setup(small_tree)
    p.targets["f1"] = p.targets["f2"].upper()
    with pytest.raises(ap.SafetyError):
        ap.plan(t, p)


def test_stale_scan_refused(small_tree):
    before_files = snapshot(small_tree)
    t, p = setup(small_tree)
    (small_tree / t.files[0].rel).unlink()
    with pytest.raises(ap.SafetyError):
        ap.apply_in_place(t, p)
    assert len(snapshot(small_tree)) == len(before_files) - 1


def test_failure_mid_apply_rolls_back(small_tree, monkeypatch):
    before = snapshot(small_tree)
    t, p = setup(small_tree)
    real = ap.os.rename
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] == len(t.files) + 2:  # fail during phase 2
            raise OSError("disk on fire")
        return real(a, b)
    monkeypatch.setattr(ap.os, "rename", flaky)
    with pytest.raises(OSError):
        ap.apply_in_place(t, p)
    monkeypatch.setattr(ap.os, "rename", real)
    assert snapshot(small_tree) == before


def test_blocking_file_never_overwritten(small_tree):
    t, p = setup(small_tree)
    # a file that appears after the scan exactly where a target goes
    target = next(iter(p.targets.values()))
    blocker = small_tree / target
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text("precious")
    before = snapshot(small_tree)
    with pytest.raises(ap.SafetyError):
        ap.apply_in_place(t, p)
    assert snapshot(small_tree) == before


def test_apply_copy_and_undo(fresh_big, tmp_path):
    before = snapshot(fresh_big)
    t, p = setup(fresh_big, "type")
    dest = tmp_path / "out"
    j = ap.apply_copy(t, p, dest)
    assert snapshot(fresh_big) == before  # source untouched
    copied = snapshot(dest)
    assert sorted(copied) == sorted(p.targets.values())
    assert sorted(copied.values()) == sorted(before[f.rel] for f in t.files)
    msg = ap.undo(fresh_big, j)
    assert "Removed" in msg and not dest.exists()


def test_copy_destination_rules(small_tree, tmp_path):
    t, p = setup(small_tree)
    with pytest.raises(ap.SafetyError):
        ap.apply_copy(t, p, small_tree / "inside")
    with pytest.raises(ap.SafetyError):
        ap.apply_copy(t, p, small_tree.parent)
    full = tmp_path / "full"
    full.mkdir()
    (full / "x").write_text("x")
    with pytest.raises(ap.SafetyError):
        ap.apply_copy(t, p, full)


def test_journal_is_jsonl_and_undo_latest(small_tree):
    before = snapshot(small_tree)
    t, p = setup(small_tree)
    j = ap.apply_in_place(t, p)
    lines = [json.loads(x) for x in j.read_text().splitlines()]
    assert lines[0]["kind"] == "header" and lines[-1]["kind"] == "done"
    assert ap.list_journals(small_tree)
    ap.undo(small_tree)
    assert snapshot(small_tree) == before
    with pytest.raises(FileNotFoundError):
        ap.undo(small_tree)


def test_two_applies_undo_in_order(small_tree):
    before = snapshot(small_tree)
    ws = Workspace(small_tree)
    ws.scan()
    ws.propose([Spec("para")])
    ws.apply(None, "in-place")
    mid = snapshot(small_tree)
    ws.propose([Spec("chrono")])
    ws.apply(None, "in-place")
    ws.undo()
    assert snapshot(small_tree) == mid
    ws.undo()
    assert snapshot(small_tree) == before


def test_workspace_model_updates_after_apply(small_tree):
    ws = Workspace(small_tree)
    ws.scan()
    p = ws.propose([Spec("para")])[0]
    targets = set(p.targets.values())
    ws.apply(p.id, "in-place")
    assert {f.rel for f in ws.tree.files} == targets


def test_journal_stamps_strictly_increase(small_tree, monkeypatch):
    """Regression: stamps used milliseconds modulo 1000 from a second clock read, so two applies in
    the same second could sort out of order and undo would revert the older one (flaky failure)."""
    import time as _t

    from dirlume import apply as ap
    root = small_tree.resolve()
    (root / ".dirlume" / "journal").mkdir(parents=True)
    (root / ".dirlume" / "journal" / "20990101-000000-999999.jsonl").write_text("")
    monkeypatch.setattr(_t, "time", lambda: 1_700_000_000.5)
    s1 = ap._stamp(root)
    assert s1 > "20990101-000000-999999"
    (root / ".dirlume" / "journal" / f"{s1}.jsonl").write_text("")
    assert ap._stamp(root) > s1
