"""1.4 regressions: naming style (Title-Version-Date, folder titles), stray suggestions with a local embedding model,
partitioning (small reviewable, resumable parts), opt-in PARA, quiet PDF warnings, swap protection on the new model
paths, the TUI flows for all of them, idempotency and a large synthetic tree. Synthetic fixtures only."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import snapshot
from fakellm import FakeLLM
from textual.widgets import Checkbox, DataTable, Input, Select, Static

from dirlume import __version__, cli, memguard, review
from dirlume import partition as partmod
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tidy import TidyConfig, tidy_scan
from dirlume.tidyname import check_name, titled_name
from dirlume.tui import DirlumeApp
from dirlume.workspace import Workspace

BRAILLE = Graphics("braille", "test", None, (10, 20))
KW = ("antenna", "dipole", "radio", "coax", "recipe", "cake", "flour", "oven")


def kw_embed(texts):
    return [[t.lower().count(k) + 0.0 for k in KW] + [0.05] for t in texts]


def w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def stray_tree(tmp_path):
    root = tmp_path / "Resources"
    for i in range(6):
        w(root, f"Radio/Antenna build {i}.txt", f"antenna dipole radio coax antenna, build {i}")
        w(root, f"Kitchen/Recipe {i}.txt", f"recipe cake flour oven recipe number {i}")
    w(root, "Kitchen/Weekend project.txt", "antenna dipole radio coax mast for the weekend")
    w(root, "Field notes.txt", "dipole antenna radio notes from the field day")
    w(root, "Groceries.txt", "flour sugar eggs")
    return root


def big_folder(root: Path, n_loose: int = 260, n_sub: int = 90) -> Path:
    for i in range(n_loose):
        w(root, f"Library/Novel {i:04d}.txt", f"synthetic novel {i}")
    for i in range(n_sub):
        w(root, f"Library/Poetry/Poem {i:03d}.txt", f"synthetic poem {i}")
    for i in range(60):
        w(root, f"Radio/Antenna {i:03d}.txt", f"synthetic antenna {i}")
    for i in range(30):
        w(root, f"Tips/Tip {i:03d}.txt", f"synthetic tip {i}")
    w(root, "Library/Novel 0007 copy.txt", "synthetic novel 7")
    w(root, "Radio/2024-02-02 Contest Log.txt", "synthetic log")
    w(root, "loose notes.txt", "synthetic loose")
    (root / "Untitled folder").mkdir()
    return root


def accept_apply(ws: Workspace, plan) -> Path | None:
    if not plan.items:
        return None
    plan.accept_all()
    h = plan.finalize()
    plan.save()
    return ws.apply_reviewed(h)


# ---------------------------------------------------------------- 1) version + naming style
def test_version_is_140(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert "2.0.0-a4" in capsys.readouterr().out and __version__ == "2.0.0-a4"
    assert 'version = "2.0.0-a4"' in (Path(__file__).parents[1] / "pyproject.toml").read_text()


@pytest.mark.parametrize("name,want", [
    ("Report 2024-03-01 v2.pdf", "Report v2 2024-03-01.pdf"),
    ("Report-2024-03-v1.2.docx", "Report-v1.2-2024-03.docx"),
    ("budget_2023-11_rev3.xlsx", "budget_rev3_2023-11.xlsx"),
    ("Plan 2024-03 r2.txt", "Plan r2 2024-03.txt"),
    ("2024-03-01 Notes v2.pdf", "Notes v2 2024-03-01.pdf"),
])
def test_title_version_date_order(name, want):
    chk = check_name(name)
    assert chk.new == want and chk.bad
    assert not check_name(chk.new).bad          # idempotent: a cleaned name is a good name


@pytest.mark.parametrize("name", ["Report v2 2024-03-01.pdf", "Q3 2024 v2.pdf", "Manual rev 4.pdf", "iPhone Setup Notes.txt",
                                  "HAM-radio-log-2024-05.txt", "My_Report.txt", "Windows 11 Tips.md", "1984 Novel.epub",
                                  "Tax Notes 2024-03-01.pdf", "Field Guide-v3-2024.pdf", "README.md", "_Archive", "Mk II v2"])
def test_good_names_untouched_14(name):
    assert not check_name(name).bad, check_name(name).issues


def test_keep_leading_dates_also_keeps_order():
    assert not check_name("Report 2024-03-01 v2.pdf", move_dates=False).bad


def test_folder_titles_from_a_local_model(tmp_path):
    root = tmp_path / "R"
    w(root, "Untitled folder/antenna notes.txt", "x")
    w(root, "Untitled folder/dipole plans.txt", "y")
    w(root, "Untitled folder/coax list.txt", "z")
    asked = []

    def ask(name, text):
        asked.append((name, text))
        return "2024-01-01 Radio Antenna Plans", 0.8
    plan = tidy_scan(root, TidyConfig(titles=True, chat_model="mock"), ask_title=ask)
    folder = [i for i in plan.items if i.kind == "dir"]
    assert len(folder) == 1 and folder[0].change == "folder" and folder[0].source == "model"
    assert folder[0].name == "Radio Antenna Plans" and "FOLDER" in asked[0][1]   # never a leading date; casing kept
    assert titled_name("2024-05-06 Trip Notes", check_name("IMG_2001.jpg"), "jpg") == "Trip Notes.jpg"


# ---------------------------------------------------------------- 2) stray suggestions (local embeddings)
def test_stray_embed_suggests_only_existing_siblings_with_reason(stray_tree):
    plan = tidy_scan(stray_tree, TidyConfig(stray=True, stray_method="embed", embed_model="kw"), embed_fn=kw_embed)
    stray = {i.src: i for i in plan.items if i.change == "stray"}
    assert set(stray) == {"Kitchen/Weekend project.txt", "Field notes.txt"}
    for it in stray.values():
        assert it.para == "Radio" and it.name == it.old_name
        assert "content is closest to 'Radio'" in it.why_para and 0.6 <= it.conf_para <= 1.0
    assert plan.threshold == 0.6 and plan.models.get("embed") == "kw"
    assert all(i.para in plan.targets.buckets for i in plan.items)   # only existing folders


def test_stray_is_off_by_default_and_threshold_respected(stray_tree):
    calls = []

    def emb(texts):
        calls.append(len(texts))
        return kw_embed(texts)
    assert not [i for i in tidy_scan(stray_tree, embed_fn=emb).items if i.change == "stray"] and not calls
    plan = tidy_scan(stray_tree, TidyConfig(stray=True, stray_method="embed", embed_model="kw", stray_embed_threshold=0.99),
                     embed_fn=emb)
    assert not [i for i in plan.items if i.change == "stray"]


def test_stray_embed_vectors_cached(stray_tree):
    calls = []

    def emb(texts):
        calls.append(len(texts))
        return kw_embed(texts)
    cfg = TidyConfig(stray=True, stray_method="embed", embed_model="kw")
    tidy_scan(stray_tree, cfg, embed_fn=emb)
    first = sum(calls)
    tidy_scan(stray_tree, cfg, embed_fn=emb)
    assert first > 0 and sum(calls) == first        # second run: every vector from the SHA-256 cache


def test_bad_name_and_stray_combine_into_one_item(stray_tree):
    w(stray_tree, "Kitchen/Copy of dipole coax antenna radio.txt", "antenna dipole radio coax notes")
    plan = tidy_scan(stray_tree, TidyConfig(stray=True, stray_method="embed", embed_model="kw"), embed_fn=kw_embed)
    it = next(i for i in plan.items if i.src == "Kitchen/Copy of dipole coax antenna radio.txt")
    assert it.change == "stray" and it.para == "Radio" and it.name == "dipole coax antenna radio.txt"


def test_stray_apply_and_undo(stray_tree):
    orig = snapshot(stray_tree)
    ws = Workspace(str(stray_tree))
    plan = tidy_scan(stray_tree, TidyConfig(stray=True, stray_method="embed", embed_model="kw"), embed_fn=kw_embed)
    plan.save()
    ws.review = plan
    accept_apply(ws, plan)
    assert (stray_tree / "Radio" / "Weekend project.txt").is_file() and not (stray_tree / "Field notes.txt").exists()
    again = tidy_scan(stray_tree, TidyConfig(stray=True, stray_method="embed", embed_model="kw"), embed_fn=kw_embed)
    assert not again.items                                   # idempotent
    ws.undo()
    assert snapshot(stray_tree) == orig


def test_stray_embed_over_http_and_swap_stop(stray_tree):
    fake = FakeLLM()
    try:
        cfg = TidyConfig(stray=True, stray_method="embed", embed_model="kw-embed", endpoint=fake.url)
        plan = tidy_scan(stray_tree, cfg)
        assert {i.src for i in plan.items if i.change == "stray"} == {"Kitchen/Weekend project.txt", "Field notes.txt"}
        assert any(p.endswith("/embeddings") or p == "/api/embed" for _m, p in fake.calls)
        import shutil
        shutil.rmtree(stray_tree / ".dirlume")
        n = {"i": 0}

        def reader():
            n["i"] += 1
            return 100.0 if n["i"] <= 1 else 6000.0
        memguard.configure(enabled=True, reader=reader, every=0.0)
        try:
            with pytest.raises(memguard.SwapStop):
                Workspace(str(stray_tree)).tidy(cfg)
        finally:
            memguard.PROTECTION.reader = None
        assert not review.plan_path(stray_tree).exists()       # nothing partial written
    finally:
        fake.close()


def test_stray_embed_refuses_cloud_and_survives_a_dead_server(stray_tree):
    with pytest.raises(ValueError, match="local-only"):
        TidyConfig(stray=True, stray_method="embed", embed_model="x", endpoint="https://api.x.ai/v1").validate()
    plan = tidy_scan(stray_tree, TidyConfig(stray=True, stray_method="embed", embed_model="x", endpoint="http://127.0.0.1:9",
                                            timeout=2))
    assert any("stray embeddings" in x for x in plan.warnings) and not [i for i in plan.items if i.change == "stray"]


def test_cli_stray_embed_flags(stray_tree, capsys):
    fake = FakeLLM()
    try:
        assert cli.main(["tidy", str(stray_tree), "--stray", "--stray-method", "embed", "--embed-model", "kw-embed",
                         "--endpoint", fake.url, "--json"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["stray"] == 2
    finally:
        fake.close()


# ---------------------------------------------------------------- 3) partitioning
@pytest.mark.parametrize("by", ["subfolder", "count", "both"])
def test_partition_build_covers_every_file_once(tmp_path, by):
    root = big_folder(tmp_path / "R")
    p = partmod.build(root, by, 100)
    assert p.parts[0].id == partmod.DUPES_ID and p.parts[-1].id == partmod.FINAL_ID
    every = {f.relative_to(root).as_posix() for f in root.rglob("*") if f.is_file()}
    covered: dict[str, str] = {}
    for x in p.parts[1:-1]:
        if x.files is not None:
            for f in x.files:
                assert f not in covered
                covered[f] = x.id
        else:
            for f in every:
                if any(f.startswith(o + "/") for o in x.only):
                    assert f not in covered, (f, x.id, covered.get(f))
                    covered[f] = x.id
        if by != "subfolder":
            assert x.count <= 100
    assert set(covered) == every


def test_partition_runs_resumes_undo_and_stays_idempotent(tmp_path):
    root = big_folder(tmp_path / "R")
    orig = snapshot(root)
    partmod.build(root, "both", 100).save()
    done = 0
    while True:
        p = partmod.Partition.load(root)           # a fresh load each time = a new process resuming
        x = p.next_part()
        if x is None:
            break
        if x.id == partmod.FINAL_ID:
            assert p.others_finished()
        ws = Workspace(str(root))
        accept_apply(ws, ws.tidy(p.tidy_config(x.id, TidyConfig())))
        done += 1
        assert partmod.Partition.load(root).part(x.id).status in ("applied", "done")
    p = partmod.Partition.load(root)
    assert p.progress()["finished"] == len(p.parts) == done
    assert (root / "_Duplicates" / "Library" / "Novel 0007 copy.txt").is_file()
    assert (root / "Radio" / "Contest Log 2024-02-02.txt").is_file()
    assert len(snapshot(root)) == len(orig)                         # nothing lost
    assert not Workspace(str(root)).tidy(TidyConfig()).items       # idempotent afterwards
    ws = Workspace(str(root))
    ws.undo()
    assert partmod.Partition.load(root).progress()["pending"] == 1   # the undone part is pending again
    while True:
        try:
            ws.undo()
        except FileNotFoundError:
            break
    assert snapshot(root) == orig


def test_partition_final_waits_skip_reset_rebuild(tmp_path):
    root = big_folder(tmp_path / "R")
    p = partmod.build(root, "both", 100)
    p.save()
    assert p.next_part().id == partmod.DUPES_ID
    for x in p.parts[:-1]:
        p.mark(x.id, "skipped")
    assert p.next_part().id == partmod.FINAL_ID
    p.mark(p.parts[1].id, "pending")
    p.save()
    assert partmod.Partition.load(root).next_part().id == p.parts[1].id
    p2 = partmod.rebuild(root)
    assert [x.status for x in p2.parts[:-1]] == [x.status for x in p.parts[:-1]]    # same scope keeps its status


def test_partition_tidy_config_forces_part_limits(tmp_path):
    root = big_folder(tmp_path / "R")
    p = partmod.build(root, "both", 100)
    base = TidyConfig(stray=True, rename_files=True)
    d = p.tidy_config(partmod.DUPES_ID, base)
    assert not d.rename_files and not d.rename_folders and d.duplicates and not d.stray and d.part == "dupes"
    f = p.tidy_config(partmod.FINAL_ID, base)
    assert not f.rename_files and not f.duplicates and f.dirs == ["Library"]
    # the last slice of a folder also takes files that appeared since the build
    w(root, "Library/Zz new arrival (1).txt", "new")
    last = [x for x in p.parts if x.kind == "slice" and x.only == ["Library"]][-1]
    assert "Library/Zz new arrival (1).txt" in p.tidy_config(last.id, base).files


def test_partition_swap_stop_leaves_part_pending(tmp_path):
    root = big_folder(tmp_path / "R", 30, 10)
    w(root, "Radio/scan0001.txt", "A synthetic survey of antennas, dipoles and masts for the field day, long enough to title.")
    partmod.build(root, "both", 50).save()
    p = partmod.Partition.load(root)
    x = next(x for x in p.parts if x.only == ["Radio"] and (x.files is None or "Radio/scan0001.txt" in x.files))
    n = {"i": 0}

    def reader():
        n["i"] += 1
        return 100.0 if n["i"] <= 1 else 6000.0
    memguard.configure(enabled=True, reader=reader, every=0.0)
    try:
        with pytest.raises(memguard.SwapStop):
            Workspace(str(root)).tidy(p.tidy_config(x.id, TidyConfig(titles=True, chat_model="m")),
                                      ask_title=lambda n_, t: ("Survey", 0.9))
    finally:
        memguard.PROTECTION.reader = None
    assert partmod.Partition.load(root).part(x.id).status == "pending"


def test_cli_partition_and_tidy_part(tmp_path, capsys):
    root = big_folder(tmp_path / "R")
    capsys.readouterr()
    assert cli.main(["partition", str(root), "--max-files", "100", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["progress"]["total"] >= 5 and all("label" not in r for r in out["parts"])     # counts only
    assert cli.main(["tidy", str(root), "--part", "next", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] >= 1
    assert partmod.Partition.load(root).part("dupes").status == "planned"
    assert cli.main(["partition", str(root), "--skip", "dupes"]) == 0
    assert "skipped" in capsys.readouterr().out
    assert cli.main(["partition", str(root), "--reset", "dupes", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["parts"][0]["status"] == "pending"


def test_cli_tidy_part_without_partition_says_what_to_do(tmp_path, capsys):
    root = big_folder(tmp_path / "R", 5, 5)
    rc = cli.main(["tidy", str(root), "--part", "next"])
    assert rc != 0 and "dirlume partition" in capsys.readouterr().err


# ---------------------------------------------------------------- 4) quiet PDF / font warnings
BROKEN_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
              b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
              b"4 0 obj<</Length 44>>stream\nBT /F1 12 Tf 10 10 Td (Synthetic text) Tj ET\nendstream endobj\n"
              b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Bogus/Encoding/Nope>>endobj\nxref\n0 6\n0000000000 65535 f \n"
              + b"0000000999 00000 n \n" * 5 + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n9999\n%%EOF\n")


def test_pdf_warnings_go_to_the_log_only(tmp_path):
    root = tmp_path / "Docs"
    root.mkdir()
    for i in range(3):
        (root / f"scan{i:04d}.pdf").write_bytes(BROKEN_PDF)
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path / "cache"), "XDG_CONFIG_HOME": str(tmp_path / "cfg")}
    r = subprocess.run([sys.executable, "-m", "dirlume", "deep-scan", "--para", str(root), "--rules-only", "--no-ocr"],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr
    for noisy in ("startxref", "pypdf", "fontTools", "not implemented"):
        assert noisy not in r.stdout and noisy not in r.stderr
    log = tmp_path / "cache" / "dirlume" / "extract-warnings.log"
    assert log.is_file() and "startxref" in log.read_text()
    assert "extraction warnings:" in r.stdout


def test_python_warnings_are_logged_not_printed(tmp_path, monkeypatch, capsys):
    import warnings

    from dirlume import extract
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "c"))
    before = extract.WARNINGS_LOGGED

    def noisy(path, ext=None, size=None):
        warnings.warn("synthetic library warning", UserWarning, stacklevel=1)
        return "text", {}
    monkeypatch.setattr(extract, "_extract", noisy)
    assert extract.extract(tmp_path / "x.txt")[0] == "text"
    assert before + 1 == extract.WARNINGS_LOGGED and "synthetic library warning" in extract.warnings_log().read_text()
    cap = capsys.readouterr()
    assert "synthetic" not in cap.out + cap.err


# ---------------------------------------------------------------- 5) large synthetic tree (performance)
def test_large_tree_tidy_and_partition_are_fast(tmp_path):
    root = tmp_path / "Big"
    for d in range(40):
        for i in range(250):
            p = root / f"Folder {d:02d}" / (f"IMG_{i:04d}.jpg" if i % 50 == 0 else f"Item {i:04d}{' (1)' if i % 97 == 0 else ''}.txt")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"synthetic {d} {i}")
    t0 = time.monotonic()
    plan = tidy_scan(root, TidyConfig())
    t_tidy = time.monotonic() - t0
    t0 = time.monotonic()
    p = partmod.build(root, "both", 500)
    t_part = time.monotonic() - t0
    assert plan.stats["files"] == 10000 and t_tidy < 60 and t_part < 20, (t_tidy, t_part)
    assert len(p.parts) == 42


# ---------------------------------------------------------------- 6) TUI (Textual pilot)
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


def test_menus_offer_partition_and_para_opt_in(tmp_path):
    app = app_for(big_folder(tmp_path / "R", 5, 5))
    organize = next(m for m in app.menus if m.title == "Organize")
    labels = [i.label for i in organize.items() if not i.is_separator]
    assert labels[0].startswith("Tidy this folder") and labels[1].startswith("Partition")
    assert any("PARA" in lbl and "opt-in" in lbl for lbl in labels)


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 44)])
async def test_tui_partition_flow(tmp_path, size):
    from dirlume.tui_partition import PartitionDialog, PartitionScreen
    from dirlume.tui_review import ReviewScreen
    from dirlume.tui_tidy import TidyDialog
    root = big_folder(tmp_path / "R")
    orig = snapshot(root)
    app = app_for(root)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        await pilot.press("W")
        await wait_for(pilot, lambda: isinstance(app.screen, PartitionDialog))
        app.screen.query_one("#pt-max", Input).value = "5"
        app.screen._ok()
        await pilot.pause(0.1)
        assert isinstance(app.screen, PartitionDialog) and "20 to 100000" in str(app.screen.query_one("#pt-msg", Static).render())
        app.screen.query_one("#pt-max", Input).value = "100"
        app.screen._ok()
        await wait_for(pilot, lambda: isinstance(app.screen, PartitionScreen))
        assert app.settings.get("partition.max_files") == 100
        table = app.screen.query_one("#pt-table", DataTable)
        n_parts = table.row_count
        assert n_parts >= 6 and str(table.get_row_at(0)[0]) == "dupes"
        # the last part refuses to run before the others are finished
        table.move_cursor(row=n_parts - 1)
        app.screen.action_tidy()
        await pilot.pause(0.1)
        assert isinstance(app.screen, PartitionScreen)
        await pilot.press("n")                                    # resume = next part (dupes)
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        assert "Part dupes" in str(app.screen.query_one("#t-part").render())
        app.screen.query_one("#t-files", Checkbox).value = True  # the part's limits win over the dialog
        app.screen._start()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=20)
        assert all(i.change == "identical" for i in app.ws.review.items) and app.ws.review.report["partition"] == "dupes"
        await pilot.press("A")
        await pilot.pause(0.1)
        await pilot.press("escape")
        await wait_for(pilot, lambda: not isinstance(app.screen, ReviewScreen))
        app.action_plan_hash()
        await pilot.pause(0.2)
        await pilot.press("escape")
        app.run_apply_plan(app.ws.review.hash, "in-place", "")
        await wait_for(pilot, lambda: partmod.Partition.load(root).part("dupes").status == "applied", timeout=20)
        await pilot.pause(0.2)
        await pilot.press("W")
        await wait_for(pilot, lambda: isinstance(app.screen, PartitionScreen))
        table = app.screen.query_one("#pt-table", DataTable)
        assert "applied" in str(table.get_row_at(0)[1]) and table.cursor_row == 1     # cursor on the next part
        await pilot.press("s")
        await pilot.pause(0.1)
        assert partmod.Partition.load(root).parts[1].status == "skipped"
        await pilot.press("r")
        await pilot.pause(0.1)
        assert partmod.Partition.load(root).parts[1].status == "pending"
        await pilot.press("b")
        await wait_for(pilot, lambda: isinstance(app.screen, PartitionDialog))
        await pilot.press("escape")
        await wait_for(pilot, lambda: not isinstance(app.screen, PartitionDialog))
        app.ws.undo()
        assert snapshot(root) == orig and partmod.Partition.load(root).part("dupes").status == "pending"


@pytest.mark.asyncio
async def test_tui_review_filter_naming_review(tmp_path):
    from dirlume.tui_review import ReviewScreen
    root = tmp_path / "R"
    w(root, "A/2024-01-01 Notes.txt", "n")
    w(root, "A/Report (1).txt", "r")
    w(root, "A/same.txt", "dup")
    w(root, "B/same copy.txt", "dup")
    app = app_for(root)
    async with app.run_test(size=(120, 36)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.ws.tidy(TidyConfig())
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        t = app.screen.query_one("#rv-table", DataTable)
        assert t.row_count == 3
        await pilot.press("f")                                   # names = the naming review
        await pilot.pause(0.1)
        assert t.row_count == 2 and "naming review" in str(app.screen.query_one("#rv-title", Static).render())
        await pilot.press("A")
        await pilot.pause(0.1)
        c = app.ws.review.counts()
        assert c["accepted"] == 2 and c["pending"] == 1          # only the shown rows
        await pilot.press("f")                                   # duplicates
        await pilot.pause(0.1)
        assert t.row_count == 1
        await pilot.press("f")                                   # stray (none)
        await pilot.pause(0.1)
        assert t.row_count == 0 and "No stray" in str(app.screen.query_one("#rv-detail", Static).render())
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_tui_tidy_dialog_stray_ai_runs_with_local_embeddings(stray_tree):
    from dirlume.tui_review import ReviewScreen
    from dirlume.tui_tidy import TidyDialog
    fake = FakeLLM()
    try:
        app = app_for(stray_tree)
        async with app.run_test(size=(140, 44)) as pilot:
            await wait_for(pilot, lambda: app.ws.tree is not None)
            await pilot.press("z")
            await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
            dlg = app.screen
            dlg.query_one("#t-stray", Checkbox).value = True
            dlg.query_one("#t-smethod", Select).value = "embed"
            await pilot.pause(0.1)
            assert dlg.query_one("#t-thr", Input).value == "0.6"     # the AI threshold, not the names one
            dlg.query_one("#t-embed", Input).value = ""
            dlg._start()
            await pilot.pause(0.1)
            assert isinstance(app.screen, TidyDialog) and "embedding model" in str(dlg.query_one("#tidy-msg", Static).render())
            dlg.query_one("#t-embed", Input).value = "kw-embed"
            dlg.cfg.endpoint = fake.url
            dlg._start()
            await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=20)
            assert {i.src for i in app.ws.review.items if i.change == "stray"} == {"Kitchen/Weekend project.txt", "Field notes.txt"}
            assert app.settings.get("tidy.stray_method") == "embed" and app.settings.get("tidy.embed_model") == "kw-embed"
            await pilot.press("escape")
    finally:
        fake.close()


@pytest.mark.asyncio
async def test_tui_swap_stop_during_stray_is_reported(stray_tree):
    fake = FakeLLM()
    n = {"i": 0}

    def reader():
        n["i"] += 1
        return 100.0 if n["i"] <= 1 else 6000.0
    try:
        app = app_for(stray_tree)
        async with app.run_test(size=(120, 36)) as pilot:
            await wait_for(pilot, lambda: app.ws.tree is not None)
            memguard.configure(enabled=True, reader=reader, every=0.0)
            try:
                app.run_tidy(TidyConfig(stray=True, stray_method="embed", embed_model="kw-embed", endpoint=fake.url))
                await wait_for(pilot, lambda: any("swap protection" in e.line().lower() for e in app.ws.ops.tail(10)), timeout=20)
            finally:
                memguard.PROTECTION.reader = None
            assert not review.plan_path(stray_tree).exists()
    finally:
        fake.close()


# ---------------------------------------------------------------- 1.4 BotMachine findings (macOS)
def test_local_http_server_skips_reverse_dns(monkeypatch):
    """http.server's getfqdn() blocked 5+ s on BotMachine (mDNS); our servers must never call it."""
    import socket

    from dirlume.web import LocalHTTPServer

    def boom(*_a, **_k):
        raise AssertionError("getfqdn called")

    monkeypatch.setattr(socket, "getfqdn", boom)
    from http.server import BaseHTTPRequestHandler
    srv = LocalHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    try:
        assert srv.server_port == srv.server_address[1] and srv.server_name == "127.0.0.1"
    finally:
        srv.server_close()


def test_qualify_helper_python_strips_shebang_flags(tmp_path):
    """pipx writes '#!/path/python -E'; qualify must take only the interpreter (else every helper snippet fails)."""
    import subprocess
    from pathlib import Path
    q = (Path(__file__).resolve().parent.parent / "tools" / "qualify_1_6.sh").read_text()
    line = next(x for x in q.splitlines() if x.startswith("DPY=$(head -1"))
    dl = tmp_path / "dirlume"
    dl.write_text("#!/opt/x/venv/bin/python -E\nprint()\n")
    out = subprocess.run(["sh", "-c", f'DL="{dl}"; {line}; printf %s "$DPY"'], capture_output=True, text=True, check=True)
    assert out.stdout == "/opt/x/venv/bin/python"


def test_tui_web_port_zero_and_busy_port_fallback(tmp_path):
    """--port 0 means any free port (was ignored: 0 fell back to 8765); a busy fixed port falls back to a free one."""
    import socket

    from dirlume.tui import DirlumeApp
    from dirlume.workspace import Workspace
    root = tmp_path / "t"
    (root / "a").mkdir(parents=True)
    (root / "a" / "n.txt").write_text("x")
    ws = Workspace(str(root))
    ws.scan()
    app = DirlumeApp(ws, web_port=0)
    assert app.web_port == 0
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen(1)
    try:
        app.web_port = busy.getsockname()[1]
        msgs: list[str] = []
        app.log_msg = lambda m, *a, **k: msgs.append(str(m))   # type: ignore[method-assign]
        app.action_web()
        assert app.web is not None and app.web.httpd.server_address[1] != app.web_port
        assert any("in use" in m for m in msgs)
        app.web.stop()
    finally:
        busy.close()
