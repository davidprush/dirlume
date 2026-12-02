"""1.5 identical files: content detection (never names), the keeper rule, consolidate into _Duplicates (undoable), delete to
the Trash (restorable) and PERMANENT delete (typed confirmation, no undo), re-verify before every delete, journal +
manifest, project folders, partitions, the plan hash covering the mode, and the TUI flows. Synthetic fixtures only."""
import csv
import json
import os
import time
from pathlib import Path

import pytest
from conftest import snapshot
from textual.widgets import Checkbox, DataTable, Static

from dirlume import apply as applymod
from dirlume import cli, identical, review
from dirlume import partition as partmod
from dirlume import trash as trashmod
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tidy import TidyConfig, tidy_scan
from dirlume.tui import DirlumeApp
from dirlume.workspace import Workspace

BRAILLE = Graphics("braille", "test", None, (10, 20))
BIG = 300 * 1024


def w(root: Path, rel: str, data, mtime: float | None = None) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


@pytest.fixture
def trash_dir(tmp_path, monkeypatch):
    d = tmp_path / "TrashBin"
    d.mkdir()
    monkeypatch.setenv("DIRLUME_TRASH_DIR", str(d))
    return d


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "Docs"
    now = time.time()
    w(root, "Letters/Harbour Report.txt", "lantern harbour bytes", now - 300)
    w(root, "Letters/Old/Harbour Report (1).txt", "lantern harbour bytes", now - 900)     # renamed + nested copy
    w(root, "Archive/x/y/totally different name.txt", "lantern harbour bytes", now - 50)  # third copy (triplicate)
    w(root, "Letters/Same Size A.txt", "abcdefghij")
    w(root, "Letters/Same Size B.txt", "abcdefghiJ")          # same size, different bytes
    w(root, "Notes.txt", "unique")
    return root


def accept_hash(plan):
    plan.accept_all()
    plan.finalize()
    plan.save()
    return plan.hash


def items(plan, change="identical"):
    return [i for i in plan.items if i.change == change]


# ---------------------------------------------------------------- detection
def test_renamed_nested_triplicates_found_by_content_not_name(tree):
    res = identical.scan(tree)
    assert len(res.groups) == 1
    g = res.groups[0]
    assert sorted(g.members) == ["Archive/x/y/totally different name.txt", "Letters/Harbour Report.txt",
                                 "Letters/Old/Harbour Report (1).txt"]
    assert g.keeper == "Letters/Harbour Report.txt" and g.reason == "shallowest path"
    assert len(g.extras) == 2 and g.reclaim == 2 * len("lantern harbour bytes")


def test_same_size_and_same_head_tail_but_different_middle_is_not_identical(tmp_path):
    root = tmp_path / "R"
    a = bytearray(b"x" * BIG)
    b = bytearray(a)
    b[BIG // 2] = ord("y")                     # head and tail equal: only the full SHA-256 tells them apart
    w(root, "a.bin", bytes(a))
    w(root, "b.bin", bytes(b))
    w(root, "c.bin", bytes(a))
    res = identical.scan(root)
    assert [sorted(g.members) for g in res.groups] == [["a.bin", "c.bin"]]
    assert res.groups[0].sha256 == identical.sha256_file(root / "a.bin")


def test_zero_byte_files_are_listed_not_copies(tmp_path):
    root = tmp_path / "R"
    for n in ("A/empty one.txt", "B/empty two.txt", "c.txt"):
        w(root, n, b"")
    res = identical.scan(root)
    assert res.groups == [] and sorted(res.zero_byte) == ["A/empty one.txt", "B/empty two.txt", "c.txt"]
    plan = tidy_scan(root)
    assert not items(plan) and len(plan.report["zero_byte"]) == 3
    assert review.tidy_summary(plan)["zero_byte"] == 3


def test_hard_links_and_symlinks_are_skipped_and_counted(tmp_path):
    root = tmp_path / "R"
    a = w(root, "A/data.txt", "linked bytes")
    os.link(a, root / "B-data.txt")
    (root / "link.txt").symlink_to(a)
    w(root, "C/copy.txt", "linked bytes")
    res = identical.scan(root)
    assert res.groups == []                    # the one real copy has no partner left once hard links are set aside
    assert res.counts["hardlinks"] == 2 and res.counts["symlinks"] == 1


def test_dataless_and_icloud_placeholders_are_never_read(tmp_path, monkeypatch):
    root = tmp_path / "R"
    w(root, "A/cloud copy.txt", "same bytes here")
    w(root, "A/local.txt", "same bytes here")
    w(root, "B/.Report.pdf.icloud", "stub")
    real = identical.placeholder_reason
    monkeypatch.setattr(identical, "placeholder_reason",
                        lambda n, st: "dataless" if n.startswith("cloud") else real(n, st))
    opened = []
    real_ht = identical.head_tail
    monkeypatch.setattr(identical, "head_tail", lambda p, s: opened.append(p.name) or real_ht(p, s))
    res = identical.scan(root)
    assert res.groups == [] and res.counts["placeholders"] == 2 and "cloud copy.txt" not in opened


def test_sf_dataless_flag_is_a_placeholder():
    class St:
        st_flags = 0x40000000
        st_size = 10
        st_blocks = 8
    from dirlume.scan import placeholder_reason
    assert placeholder_reason("x.txt", St()) == "dataless"


def test_project_copy_is_the_keeper_and_is_never_moved(tmp_path):
    root = tmp_path / "R"
    w(root, "Tool/pyproject.toml", "[project]\nname='x'\n")
    w(root, "Tool/docs/manual.txt", "manual bytes")
    w(root, "Loose/manual.txt", "manual bytes")
    w(root, "Repo/.git/HEAD", "ref")
    w(root, "Repo/a.txt", "only in projects")
    w(root, "Tool/b.txt", "only in projects")
    plan = tidy_scan(root)
    it = items(plan)
    assert [i.src for i in it] == ["Loose/manual.txt"] and it[0].keeper == "Tool/docs/manual.txt"
    assert "project folder" in it[0].why_name
    groups = plan.report["identical"]["groups"]
    assert sum(1 for g in groups if g["report_only"]) == 1
    assert review.identical_summary(plan)["identical_report_only"] == 1
    assert not any(i.src.startswith(("Tool/", "Repo/")) for i in plan.items if i.change == "identical")


def test_keeper_rule_order():
    E = identical.Entry
    pairs = [
        ([E("a/Report copy.txt", "Report copy.txt", "a", 1, 1), E("a/b/Report.txt", "Report.txt", "a/b", 1, 5)], "a/b/Report.txt", "cleanest name"),
        ([E("a/b/Report.txt", "Report.txt", "a/b", 1, 1), E("a/Report.txt", "Report.txt", "a", 1, 9)], "a/Report.txt", "shallowest path"),
        ([E("a/Report.txt", "Report.txt", "a", 1, 9), E("b/Report.txt", "Report.txt", "b", 1, 2)], "b/Report.txt", "oldest"),
        ([E("b/Report.txt", "Report.txt", "b", 1, 2), E("a/Report.txt", "Report.txt", "a", 1, 2)], "a/Report.txt", "first by path"),
        ([E("a/Report.txt", "Report.txt", "a", 1, 2), E("p/x/c (1).txt", "c (1).txt", "p/x", 1, 9, project="p")], "p/x/c (1).txt",
         "inside a project folder (never moved, so it stays)"),
    ]
    for members, want, reason in pairs:
        k, why = identical.choose_keeper(members)
        assert (k.rel, why) == (want, reason)


def test_identical_across_partitions_found_by_the_dupes_part_only(tmp_path):
    root = tmp_path / "R"
    for i in range(40):
        w(root, f"Alpha/Note {i:03d}.txt", f"alpha {i}")
        w(root, f"Beta/Item {i:03d}.txt", f"beta {i}")
    w(root, "Beta/Alpha note copy.txt", "alpha 7")
    p = partmod.build(root, "both", 20)
    p.save()
    assert p.parts[0].id == "dupes"
    cfg = p.tidy_config("dupes", TidyConfig())
    plan = tidy_scan(root, cfg)
    assert [i.src for i in items(plan)] == ["Beta/Alpha note copy.txt"]
    assert identical.load_index(root)["totals"]["groups"] == 1
    for x in p.parts[1:-1]:
        assert p.tidy_config(x.id, TidyConfig()).duplicates is False


# ---------------------------------------------------------------- consolidate (default)
def test_consolidate_moves_to_duplicates_undo_byte_for_byte_and_second_run_is_zero(tree):
    snap0 = snapshot(tree)
    plan = tidy_scan(tree)
    assert plan.identical == "consolidate"
    assert {i.folder for i in items(plan)} == {"_Duplicates/Letters/Old", "_Duplicates/Archive/x/y"}
    h = accept_hash(plan)
    review.apply_reviewed(plan, h)
    assert (tree / "_Duplicates/Letters/Old/Harbour Report (1).txt").is_file()
    again = tidy_scan(tree)
    assert again.items == [] and review.identical_summary(again)["identical_groups"] == 0
    applymod.undo(tree)
    assert snapshot(tree) == snap0 and not (tree / "_Duplicates").exists()


def test_duplicates_folder_is_excluded_from_scans(tree):
    w(tree, "_Duplicates/Letters/Harbour Report.txt", "lantern harbour bytes")
    w(tree, "_Duplicates/2024-01-01 bad name.txt", "x")
    plan = tidy_scan(tree)
    assert not any(i.src.startswith("_Duplicates/") for i in plan.items)
    assert len(identical.scan(tree).groups[0].members) == 3


# ---------------------------------------------------------------- delete to the Trash
def test_trash_mode_journal_manifest_and_undo_from_the_trash(tree, trash_dir):
    snap0 = snapshot(tree)
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    assert {i.action for i in items(plan)} == {"trash"} and all(i.dest == "" for i in items(plan))
    h = accept_hash(plan)
    assert "Trash" in review.dry_run(plan, h) and "Trash" in review.delete_warning(plan)
    j = review.apply_reviewed(plan, h)
    assert applymod.journal_result(j) == {"trashed": 2, "deleted": 0, "skipped": 0}
    assert len(list(trash_dir.iterdir())) == 2 and not (tree / "Letters/Old/Harbour Report (1).txt").exists()
    rows = [json.loads(x) for x in j.read_text().splitlines()]
    tr = [r for r in rows if r["kind"] == "trash"]
    assert len(tr) == 2 and all(r["size"] == 21 and len(r["sha256"]) == 64 and Path(r["location"]).is_file() for r in tr)
    man = sorted((tree / ".dirlume/identical").glob("deleted-*.json"))
    data = json.loads(man[0].read_text())["rows"]
    assert {r["result"] for r in data} == {"trashed"} and all(r["keeper"] == "Letters/Harbour Report.txt" for r in data)
    with open(next((tree / ".dirlume/identical").glob("deleted-*.csv")), newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 2
    assert tidy_scan(tree, TidyConfig(identical="trash")).items == []
    msg = applymod.undo(tree)
    assert "Restored 2 identical copies from the Trash" in msg and snapshot(tree) == snap0


def test_undo_reports_copies_already_emptied_from_the_trash(tree, trash_dir):
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    review.apply_reviewed(plan, accept_hash(plan))
    victim = next(trash_dir.iterdir())
    victim.unlink()                                    # the user emptied the Trash (for this test)
    msg = applymod.undo(tree)
    assert "1 were already emptied from the Trash" in msg and "Restored 1" in msg


def test_trash_reverify_skips_when_keeper_changed_or_missing(tree, trash_dir):
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    h = accept_hash(plan)
    (tree / "Letters/Harbour Report.txt").write_text("lantern harbour BYTES")   # keeper changed after the review
    j = review.apply_reviewed(plan, h)
    assert applymod.journal_result(j) == {"trashed": 0, "deleted": 0, "skipped": 2}
    assert (tree / "Letters/Old/Harbour Report (1).txt").is_file() and not list(trash_dir.iterdir())
    skips = [json.loads(x) for x in j.read_text().splitlines() if '"delete-skip"' in x]
    assert {s["reason"] for s in skips} == {"keeper differs from the copy"}
    applymod.undo(tree)
    (tree / "Letters/Harbour Report.txt").write_text("lantern harbour bytes")
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    h = accept_hash(plan)
    os.rename(tree / "Letters/Harbour Report.txt", tree / "moved away.txt")    # keeper missing
    j = review.apply_reviewed(plan, h)
    assert applymod.journal_result(j)["skipped"] == 2


def test_trash_send_fallback_folder_and_never_unlinks(tmp_path, monkeypatch):
    monkeypatch.delenv("DIRLUME_TRASH_DIR", raising=False)
    monkeypatch.setattr(trashmod.sys, "platform", "linux")
    root = tmp_path / "R"
    p = w(root, "a.txt", "x")
    loc = trashmod.send(p, root)
    assert Path(loc).is_file() and ".dirlume/trash/" in loc and not p.exists()
    trashmod.restore(loc, p)
    assert p.read_text() == "x"


def _fake_mac(monkeypatch, tmp_path, crash):
    """macOS as seen on BotMachine: the Trash call moves the file, then fails before it reports where (JXA exit 139)."""
    monkeypatch.delenv("DIRLUME_TRASH_DIR", raising=False)
    monkeypatch.setattr(trashmod.sys, "platform", "darwin")
    home = tmp_path / "home"
    (home / ".Trash").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(trashmod, "_pyobjc", lambda p: None)

    def moved_then_crashed(p):
        dst = (home / ".Trash" / p.name) if crash == "in-trash" else (tmp_path / "elsewhere" / p.name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst = dst.with_name(dst.stem + " 2" + dst.suffix)
        os.rename(p, dst)
        raise RuntimeError("osascript exit 139")
    monkeypatch.setattr(trashmod, "_ctypes_objc", moved_then_crashed)
    return home / ".Trash"


def test_mac_trash_moved_but_unreported_is_found_by_name_and_undo_restores(tree, tmp_path, monkeypatch):
    """1.5 BotMachine bug: the copy left its folder but was journaled as 'skipped' with no location. Now it is found in the
    Trash by name (and size) and journaled as trashed, so undo puts it back."""
    bin_ = _fake_mac(monkeypatch, tmp_path, "in-trash")
    snap0 = snapshot(tree)
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    j = review.apply_reviewed(plan, accept_hash(plan))
    assert applymod.journal_result(j) == {"trashed": 2, "deleted": 0, "skipped": 0}
    locs = [json.loads(x)["location"] for x in j.read_text().splitlines() if '"kind": "trash"' in x]
    assert len(locs) == 2 and all(Path(x).parent == bin_ and Path(x).is_file() for x in locs)
    assert "Restored 2 identical copies" in applymod.undo(tree)
    assert snapshot(tree) == snap0


def test_mac_trash_location_unknown_is_journaled_as_trashed_never_skipped(tree, tmp_path, monkeypatch):
    _fake_mac(monkeypatch, tmp_path, "elsewhere")
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    j = review.apply_reviewed(plan, accept_hash(plan))
    assert applymod.journal_result(j) == {"trashed": 2, "deleted": 0, "skipped": 0}
    man = json.loads(sorted((tree / ".dirlume/identical").glob("deleted-*.json"))[-1].read_text())["rows"]
    assert {r["result"] for r in man} == {"trashed"} and all("Put Back" in r["reason"] for r in man)
    msg = applymod.undo(tree)
    assert "2 are in the Trash at a place macOS did not report" in msg and "Put Back" in msg


def test_mac_trash_refusal_with_the_file_in_place_is_a_skip(tree, tmp_path, monkeypatch):
    _fake_mac(monkeypatch, tmp_path, "in-trash")

    def refuse(p):
        raise trashmod.TrashError("macOS refused to move the file to the Trash: test")
    monkeypatch.setattr(trashmod, "_ctypes_objc", refuse)
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    j = review.apply_reviewed(plan, accept_hash(plan))
    assert applymod.journal_result(j) == {"trashed": 0, "deleted": 0, "skipped": 2}
    assert (tree / "Letters/Old/Harbour Report (1).txt").is_file()


def test_no_osascript_route_left():
    import inspect
    assert "osascript" not in inspect.getsource(trashmod).split('"""', 2)[2]


def test_rescan_of_an_applied_part_keeps_it_applied_and_undo_reopens_it(tmp_path):
    """1.5 bug (found by the overnight script, FINAL_TESTING 13.4 -> 14.2): the idempotency re-run of an applied part
    proposed 0 and turned the part into "done", so undo left it "done" instead of pending."""
    root = tmp_path / "Docs"
    w(root, "A/2024-03-01 Notes.txt", "a")
    w(root, "A/Plan.txt", "p")
    w(root, "B/Plan copy.txt", "p")
    w(root, "B/Good.txt", "g")
    partmod.build(root, by="subfolder", max_files=500).save()
    st = lambda: {x.id: x.status for x in partmod.Partition.load(root).parts}   # noqa: E731
    applied = []
    for pid in ("dupes", "p001"):
        plan = tidy_scan(root, partmod.Partition.load(root).tidy_config(pid, TidyConfig()))
        plan.report["partition"] = pid
        assert plan.items, pid
        j = review.apply_reviewed(plan, accept_hash(plan))
        partmod.on_applied(root, pid, plan.hash, j.name)
        applied.append(pid)
    assert st()["dupes"] == st()["p001"] == "applied"
    for pid in applied:                      # the idempotency re-run proposes nothing ...
        partmod.on_scanned(root, pid, 0)
    assert st()["dupes"] == st()["p001"] == "applied"   # ... and the parts stay applied
    applymod.undo(root)
    applymod.undo(root)
    partmod.refresh_after_undo(root)
    assert st()["dupes"] == st()["p001"] == "pending"


# ---------------------------------------------------------------- PERMANENT delete
def test_permanent_needs_the_exact_typed_confirmation(tree):
    snap0 = snapshot(tree)
    plan = tidy_scan(tree, TidyConfig(identical="permanent"))
    assert {i.action for i in items(plan)} == {"delete"}
    h = accept_hash(plan)
    assert review.permanent_confirm_text(plan) == "PERMANENTLY DELETE 2 FILES"
    assert "UNDO IS IMPOSSIBLE" in review.delete_warning(plan)
    for bad in (None, "", "permanently delete 2 files", "PERMANENTLY DELETE 3 FILES", "yes"):
        with pytest.raises(review.PlanMismatch, match="PERMANENTLY DELETE 2 FILES"):
            review.apply_reviewed(plan, h, confirm=bad)
    assert snapshot(tree) == snap0


def test_permanent_delete_journal_manifest_and_undo_impossible(tree):
    plan = tidy_scan(tree, TidyConfig(identical="permanent"))
    h = accept_hash(plan)
    j = review.apply_reviewed(plan, h, confirm="PERMANENTLY DELETE 2 FILES")
    assert applymod.journal_result(j) == {"trashed": 0, "deleted": 2, "skipped": 0}
    assert not (tree / "Letters/Old/Harbour Report (1).txt").exists() and (tree / "Letters/Harbour Report.txt").is_file()
    rows = [json.loads(x) for x in j.read_text().splitlines()]
    dl = [r for r in rows if r["kind"] == "delete"]
    assert sorted(r["src"] for r in dl) == ["Archive/x/y/totally different name.txt", "Letters/Old/Harbour Report (1).txt"]
    assert all(r["size"] == 21 and r["sha256"] == identical.sha256_file(tree / "Letters/Harbour Report.txt") for r in dl)
    data = json.loads(next((tree / ".dirlume/identical").glob("deleted-*.json")).read_text())["rows"]
    assert {(r["result"], r["action"]) for r in data} == {("deleted", "permanent")}
    msg = applymod.undo(tree)
    assert "UNDO IMPOSSIBLE for 2 permanently deleted" in msg
    assert not (tree / "Letters/Old/Harbour Report (1).txt").exists()


def test_permanent_reverify_skips_on_mismatch(tree):
    plan = tidy_scan(tree, TidyConfig(identical="permanent"))
    h = accept_hash(plan)
    (tree / "Letters/Harbour Report.txt").unlink()            # keeper missing right before the unlink
    j = review.apply_reviewed(plan, h, confirm="PERMANENTLY DELETE 2 FILES")
    assert applymod.journal_result(j) == {"trashed": 0, "deleted": 0, "skipped": 2}
    assert (tree / "Letters/Old/Harbour Report (1).txt").is_file()


def test_deletes_and_moves_inside_project_folders_are_refused(tmp_path):
    root = tmp_path / "R"
    w(root, "Proj/package.json", "{}")
    w(root, "Proj/data.txt", "same")
    w(root, "Loose/data.txt", "same")
    plan = tidy_scan(root, TidyConfig(identical="permanent"))
    it = items(plan)[0]
    assert it.src == "Loose/data.txt" and it.keeper == "Proj/data.txt"
    # a tampered plan that points the delete at the project copy is refused before anything happens
    it.src, it.keeper = "Proj/data.txt", "Loose/data.txt"
    h = accept_hash(plan)
    with pytest.raises(review.PlanMismatch, match="project folders"):
        review.apply_reviewed(plan, h, confirm="PERMANENTLY DELETE 1 FILES")
    # and the apply layer itself skips a delete inside a project folder
    j = applymod.rename_sequence(root, [], "t", deletes=[{"src": "Proj/data.txt", "size": 4, "keeper": "Loose/data.txt",
                                                          "sha256": identical.sha256_file(root / "Loose/data.txt"), "action": "delete"}])
    assert applymod.journal_result(j)["skipped"] == 1 and (root / "Proj/data.txt").is_file()


# ---------------------------------------------------------------- plan hash, keeper override, CLI
def test_plan_hash_covers_the_identical_mode(tree):
    hashes = {}
    for mode in ("consolidate", "trash", "permanent"):
        plan = tidy_scan(tree, TidyConfig(identical=mode))
        hashes[mode] = accept_hash(plan)
    assert len(set(hashes.values())) == 3
    plan = review.ReviewPlan.load(tree)          # the permanent plan; switch its mode on disk -> refused
    d = plan.to_dict()
    d["identical"] = "trash"
    tampered = review.ReviewPlan.from_dict(d)
    with pytest.raises(review.PlanMismatch):
        review.verify(tampered, hashes["permanent"])


def test_keeper_override_swaps_the_moving_copy(tree):
    plan = tidy_scan(tree)
    it = next(i for i in items(plan) if i.src == "Letters/Old/Harbour Report (1).txt")
    new = plan.next_keeper(it.id)
    assert new != "Letters/Harbour Report.txt"
    srcs = sorted(i.src for i in items(plan))
    assert "Letters/Harbour Report.txt" in srcs and new not in srcs and len(srcs) == 2
    assert all(i.keeper == new and "chosen by you" in i.why_name for i in items(plan))
    h = accept_hash(plan)
    review.apply_reviewed(plan, h)
    assert (tree / new).is_file() and (tree / "_Duplicates/Letters/Harbour Report.txt").is_file()


def test_keeper_override_stays_inside_project_copies(tmp_path):
    root = tmp_path / "R"
    w(root, "Proj/package.json", "{}")
    w(root, "Proj/data.txt", "same")
    w(root, "Loose/data.txt", "same")
    plan = tidy_scan(root)
    with pytest.raises(ValueError, match="project"):
        plan.next_keeper(items(plan)[0].id)


def test_cli_delete_flags_and_confirm(tree, capsys):
    assert cli.main(["tidy", str(tree), "--delete-identical=permanent", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["identical_mode"] == "permanent" and out["permanent"] == 2 and out["identical_extras"] == 2
    cli.main(["review", str(tree), "--accept-all"])
    cli.main(["plan-hash", str(tree)])
    h = capsys.readouterr().out.strip().splitlines()[-1]
    assert cli.main(["apply-plan", str(tree), "--hash", h, "-y"]) != 0
    assert (tree / "Letters/Old/Harbour Report (1).txt").is_file()
    assert cli.main(["apply-plan", str(tree), "--hash", h, "--confirm", "PERMANENTLY DELETE 2 FILES"]) == 0
    assert not (tree / "Letters/Old/Harbour Report (1).txt").exists()
    capsys.readouterr()
    assert cli.main(["tidy", str(tree), "--delete-identical", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["identical_mode"] == "trash"
    assert cli.main(["tidy", str(tree), "--identical", "consolidate", "--delete-identical", "trash"]) != 0


# ---------------------------------------------------------------- TUI (Textual pilot)
async def wait_for(pilot, cond, timeout=15):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return True
    raise AssertionError("condition not met")


def app_for(root):
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.save()
    return DirlumeApp(Workspace(str(root)), graphics=BRAILLE, settings=st)


@pytest.mark.asyncio
async def test_tui_tidy_dialog_delete_options_warn_and_are_not_remembered(tree, trash_dir):
    from dirlume.tui_review import ReviewScreen
    from dirlume.tui_tidy import TidyDialog
    app = app_for(tree)
    async with app.run_test(size=(130, 46)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.action_tidy()
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        dlg = app.screen
        trash, perm = dlg.query_one("#t-trash", Checkbox), dlg.query_one("#t-perm", Checkbox)
        assert trash.value is False and perm.value is False
        perm.value = True
        await pilot.pause(0.1)
        assert "UNDO IS IMPOSSIBLE" in str(dlg.query_one("#t-del-warn", Static).render())
        trash.value = True
        await pilot.pause(0.1)
        assert perm.value is False and "TRASH" in str(dlg.query_one("#t-del-warn", Static).render())
        dlg._start()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), 30)
        assert app.ws.review.identical == "trash"
        assert "TRASH" in app.identical_field() and "2 extra" in app.identical_field()
        await pilot.press("escape")
        await pilot.pause(0.1)
        assert app.settings.get("tidy").get("identical", "consolidate") == "consolidate"
        assert app._tidy_cfg().identical == "consolidate"


@pytest.mark.asyncio
async def test_tui_review_identical_filter_and_k_keeper(tree):
    from dirlume.tui_review import ReviewScreen
    w(tree, "2024-02-02 Plan.txt", "a bad name")
    app = app_for(tree)
    async with app.run_test(size=(130, 40)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.ws.tidy(TidyConfig())
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        t = app.screen.query_one("#rv-table", DataTable)
        assert t.row_count == 3
        await pilot.press("f", "f")                     # all -> names -> identical
        await pilot.pause(0.1)
        assert t.row_count == 2 and "identical files" in str(app.screen.query_one("#rv-title", Static).render())
        detail = str(app.screen.query_one("#rv-detail", Static).render())
        assert "keeper: shallowest path" in detail and "keeper stays" in detail
        await pilot.press("k")
        await pilot.pause(0.1)
        assert all("chosen by you" in i.why_name for i in items(app.ws.review))
        assert "Letters/Harbour Report.txt" in {i.src for i in items(app.ws.review)}
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_tui_permanent_apply_refuses_wrong_typed_text(tree):
    from dirlume.tui import Prompt
    app = app_for(tree)
    async with app.run_test(size=(130, 40)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        plan = app.ws.tidy(TidyConfig(identical="permanent"))
        accept_hash(plan)
        app.action_apply_plan()
        await wait_for(pilot, lambda: isinstance(app.screen, Prompt))
        assert "UNDO IS IMPOSSIBLE" in str(app.screen.query_one("#prompt-warn", Static).render())
        await pilot.press("enter")                       # the hash is prefilled
        await wait_for(pilot, lambda: isinstance(app.screen, Prompt) and "type exactly" in app.screen.title_text)
        for ch in "PERMANENTLY DELETE 9 FILES":
            await pilot.press("space" if ch == " " else ch)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert (tree / "Letters/Old/Harbour Report (1).txt").is_file()
        app.action_apply_plan()
        await wait_for(pilot, lambda: isinstance(app.screen, Prompt))
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen, Prompt) and "type exactly" in app.screen.title_text)
        for ch in "PERMANENTLY DELETE 2 FILES":
            await pilot.press("space" if ch == " " else ch)
        await pilot.press("enter")
        await wait_for(pilot, lambda: not (tree / "Letters/Old/Harbour Report (1).txt").exists(), 20)
