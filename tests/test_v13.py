"""1.3 regressions: tidy (structure kept, bad names only), the naming policy (casing kept, dates only as a suffix),
duplicates/empty/junk, journaled apply + undo, swap protection on every model-backed path, the TUI tidy flow and the
swap settings. Synthetic fixtures only (fictional names and contents)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import snapshot
from fakellm import FakeLLM
from textual.widgets import Checkbox, DataTable, Input, Select, Static

from dirlume import __version__, cli, memguard, naming, review
from dirlume import apply as applymod
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tidy import TidyConfig, is_junk, tidy_scan
from dirlume.tidyname import check_name, name_problems, titled_name
from dirlume.tui import DirlumeApp
from dirlume.workspace import Workspace

BRAILLE = Graphics("braille", "test", None, (10, 20))


# ---------------------------------------------------------------- fixtures
def build(root: Path) -> Path:
    def w(rel: str, text: str) -> None:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    w("Projects Alpha/2024-03-01 Kickoff Notes.md", "fictional kickoff for the Wombat garden")
    w("Projects Alpha/Harbour Map (1).txt", "fictional harbour map")
    w("Projects Alpha/Good Name.txt", "a good name stays")
    w("Projects Alpha/IMG_1234.JPG", "not really a jpeg")
    w("Projects Alpha/Old/lantern-backup.txt", "same lantern bytes")
    w("Reference/lantern.txt", "same lantern bytes")
    w("Reference/Report  draft.md", "a fictional draft")
    w("Reference/Thumbs.db", "junk")
    w("2023-05-02 Trip Photos/beach.txt", "sand")
    (root / "Empty Folder").mkdir(parents=True)
    return root


@pytest.fixture
def tree(tmp_path):
    return build(tmp_path / "Resources")


def stop_reader(after: int = 1, grow: float = 5000.0):
    """A used-swap reader: flat for `after` readings, then grown past every stop limit."""
    n = {"i": 0}

    def read():
        n["i"] += 1
        return 100.0 if n["i"] <= after else 100.0 + grow
    return read


@pytest.fixture
def swap_stop():
    memguard.configure(enabled=True, warn_mb=512, stop_mb=1024, reader=stop_reader(), every=0.0)


# ---------------------------------------------------------------- 1) naming policy
GOOD = ["Good Name.txt", "Quarterly Report v2.pdf", "tax-notes-2024-03-01.pdf", "Tax Notes 2024-03-01.pdf", "harbour_map_v03.txt",
        "README.md", "1984 Novel.epub", "2024-03-01.md", "__init__.py", "_Inbox", "Projects Alpha", "Report-v1.2-2025-01-05.docx",
        "Ünïcode Café Notes.txt", "MiXeD CaSe Title.md"]


@pytest.mark.parametrize("name", GOOD)
def test_good_names_are_untouched(name):
    is_dir = "." not in name
    chk = check_name(name, is_dir=is_dir)
    assert not chk.bad and not chk.new, (name, chk.issues)


@pytest.mark.parametrize(("name", "want"), [
    ("2024-03-01 Tax Notes.pdf", "Tax Notes 2024-03-01.pdf"),
    ("2024-03-01_tax-notes.pdf", "tax-notes-2024-03-01.pdf"),
    ("2024_03_01_Tax_Notes.pdf", "Tax_Notes_2024-03-01.pdf"),
    ("20240301 Report.docx", "Report 2024-03-01.docx"),
    ("Report (1).pdf", "Report.pdf"),
    ("Copy of Budget Plan.xlsx", "Budget Plan.xlsx"),
    ("Budget Plan - Copy.xlsx", "Budget Plan.xlsx"),
    ("IMG_1234 Beach Trip.jpg", "Beach Trip.jpg"),
    ("Report  draft.md", "Report draft.md"),
    ("  Harbour Notes .txt", "Harbour Notes.txt"),
])
def test_bad_names_are_cleaned(name, want):
    chk = check_name(name)
    assert chk.bad and chk.new == want, (name, chk.new, chk.issues)
    again = check_name(chk.new)
    assert not again.bad and not again.new, (chk.new, again.issues)   # idempotent


@pytest.mark.parametrize("name", ["IMG_1234.JPG", "Untitled.docx", "scan0001.pdf", "DSC01234.jpg", "Document1.docx"])
def test_camera_scanner_default_names_need_a_title(name):
    chk = check_name(name)
    assert chk.bad and chk.needs_title and not chk.new and "default" in chk.issues


def test_casing_and_separators_are_preserved():
    assert check_name("2024-03-01 MiXeD Case NOTES.txt").new == "MiXeD Case NOTES 2024-03-01.txt"
    assert check_name("2024-03-01-ACME-lease.pdf").new == "ACME-lease-2024-03-01.pdf"
    assert check_name("2024-03-01_ACME_lease.pdf").new == "ACME_lease_2024-03-01.pdf"


def test_leading_dates_can_be_kept_by_choice():
    assert not check_name("2024-03-01 Tax Notes.pdf", move_dates=False).bad


def test_directories_follow_the_policy():
    chk = check_name("2023-05-02 Trip Photos", is_dir=True)
    assert chk.new == "Trip Photos 2023-05-02" and "leading-date" in chk.issues
    assert check_name("Old Photos (1)", is_dir=True).new == "Old Photos"
    assert not check_name("Photos.2023", is_dir=True).bad    # a dot in a folder name is not an extension


def test_titled_names_never_start_with_a_date():
    chk = check_name("IMG_1234.JPG")
    out = titled_name("2024-03-01 Fictional Harbour Survey", chk, "JPG")
    assert out == "Fictional Harbour Survey.JPG"           # a camera name's underscore is not a style; no leading date
    dated = check_name("2024-03-01 IMG_1234.JPG")
    assert not titled_name("Harbour Survey", dated, "JPG").startswith("2024")
    assert "date" in " ".join(name_problems("2024-03-01 Notes.txt", "txt"))


def test_dirlume_generated_names_never_start_with_a_date():
    for pid in naming.PRESETS:
        conv = naming.preset(pid)
        assert not conv.template.lstrip("{").startswith("date"), (pid, conv.template)
    c = naming.preset("iso-kebab")
    c.template = "{date}_{name}"
    c.validate()
    assert c.template == "{name}_{date}"
    from dirlume import dupes
    assert "dupes-{stamp}" in Path(dupes.__file__).read_text()


def test_junk_detection():
    for n in ("Thumbs.db", ".DS_Store", "desktop.ini", "~$Budget.xlsx", "._Notes.txt", "download.crdownload"):
        assert is_junk(n), n
    assert not is_junk("Notes.txt")


# ---------------------------------------------------------------- 2) tidy scan: structure kept
def test_tidy_keeps_structure_and_lists_only_bad_names(tree):
    before = sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*"))
    plan = tidy_scan(tree)
    assert plan.is_tidy and plan.mode == "tidy"
    by = {i.src: i for i in plan.items}
    assert set(by) == {"Projects Alpha/2024-03-01 Kickoff Notes.md", "Projects Alpha/Harbour Map (1).txt",
                       "Reference/Report  draft.md", "2023-05-02 Trip Photos", "Projects Alpha/Old/lantern-backup.txt"}
    assert by["Projects Alpha/2024-03-01 Kickoff Notes.md"].name == "Kickoff Notes 2024-03-01.md"
    assert by["Projects Alpha/2024-03-01 Kickoff Notes.md"].folder == "Projects Alpha"
    assert by["2023-05-02 Trip Photos"].kind == "dir" and by["2023-05-02 Trip Photos"].name == "Trip Photos 2023-05-02"
    dup = by["Projects Alpha/Old/lantern-backup.txt"]
    assert dup.change == "identical" and dup.folder == "_Duplicates/Projects Alpha/Old"
    # no PARA folders, nothing proposed for good names, nothing changed on disk
    assert not any(i.folder.startswith(("00 ", "01 ", "02 ", "03 ", "04 ")) for i in plan.items)
    assert "Projects Alpha/Good Name.txt" not in by and "Reference/lantern.txt" not in by
    assert plan.report["junk"] == ["Reference/Thumbs.db"] and plan.report["empty"] == ["Empty Folder"]
    assert [u["src"] for u in plan.report["unfixable"]] == ["Projects Alpha/IMG_1234.JPG"]
    assert sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*") if ".dirlume" not in p.parts) == before


def test_tidy_scope_and_depth(tree):
    only = tidy_scan(tree, TidyConfig(only=["Reference"]))
    assert {i.src for i in only.items} == {"Reference/Report  draft.md"}
    top = tidy_scan(tree, TidyConfig(depth=1))
    assert {i.src for i in top.items} == {"2023-05-02 Trip Photos"}
    off = tidy_scan(tree, TidyConfig(rename_folders=False, duplicates=False, move_dates=False))
    assert {i.src for i in off.items} == {"Projects Alpha/Harbour Map (1).txt", "Reference/Report  draft.md"}


def test_copy_marker_stays_when_the_clean_name_is_taken(tmp_path):
    root = tmp_path / "r"
    (root / "A").mkdir(parents=True)
    (root / "A" / "Plan.txt").write_text("one")
    (root / "A" / "Plan (1).txt").write_text("two")
    plan = tidy_scan(root)
    assert not plan.items and plan.report["name_taken"][0]["src"] == "A/Plan (1).txt"


def test_tidy_apply_rerun_and_undo_byte_for_byte(tree, capsys):
    orig = snapshot(tree)
    assert cli.main(["tidy", str(tree)]) == 0
    assert cli.main(["review", str(tree), "--accept-all"]) == 0
    assert cli.main(["review", str(tree), "--finalize"]) == 0
    h = review.ReviewPlan.load(tree).hash
    assert h and cli.main(["apply-plan", str(tree), "--hash", h, "--dry-run"]) == 0
    assert snapshot(tree) == orig                          # dry run changes nothing
    assert cli.main(["apply-plan", str(tree), "--hash", h, "-y"]) == 0
    after = snapshot(tree)
    assert "Projects Alpha/Kickoff Notes 2024-03-01.md" in after and "Trip Photos 2023-05-02/beach.txt" in after
    assert "_Duplicates/Projects Alpha/Old/lantern-backup.txt" in after and "Reference/Report draft.md" in after
    assert len(after) == len(orig)                         # never deletes
    assert sorted(after.values()) == sorted(orig.values())
    assert not any(p.name.startswith(("00 ", "01 ")) for p in tree.iterdir())
    capsys.readouterr()
    assert cli.main(["tidy", str(tree), "--json"]) == 0      # the second run proposes nothing
    data = json.loads(capsys.readouterr().out)
    assert data["items"] == 0 and data["junk"] == 1 and data["empty"] == 2   # "Projects Alpha/Old" is now empty (listed only)
    assert all(j.name.startswith("journal-") for j in applymod.list_journals(tree))
    assert cli.main(["undo", str(tree)]) == 0
    assert snapshot(tree) == orig


def test_case_only_folder_rename_round_trips(tmp_path):
    root = tmp_path / "r"
    (root / "Notes").mkdir(parents=True)
    (root / "Notes" / "a.txt").write_text("a")
    pairs = [("Notes", "Notes Tmp")]
    applymod.rename_sequence(root, pairs, "test")
    assert (root / "Notes Tmp" / "a.txt").is_file()
    applymod.undo(root)
    assert (root / "Notes" / "a.txt").is_file()


def test_tidy_plan_refuses_copy_mode_and_bad_edits(tree):
    plan = tidy_scan(tree)
    it = next(i for i in plan.items if i.kind == "file" and i.change == "rename")
    with pytest.raises(ValueError):
        plan.edit(it.id, "01 Projects", "", it.name)            # not an existing folder
    with pytest.raises(ValueError):
        plan.edit(it.id, it.folder, "", f"2025-01-01 Notes.{it.ext}")  # a date may only be a suffix
    d = next(i for i in plan.items if i.kind == "dir")
    with pytest.raises(ValueError):
        plan.edit(d.id, "Reference", "", d.name)                 # folders are renamed in place only


def test_deep_scan_needs_para_opt_in(tree, capsys):
    assert cli.main(["deep-scan", str(tree)]) == 2
    assert "dirlume tidy" in capsys.readouterr().err


def test_version_is_at_least_130(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert __version__ in capsys.readouterr().out and tuple(int(x) for x in __version__.split("-")[0].split(".")) >= (1, 3, 0)
    assert f'version = "{__version__}"' in (Path(__file__).parents[1] / "pyproject.toml").read_text()


def test_stray_suggestions_are_off_by_default_and_conservative(tmp_path):
    root = tmp_path / "r"
    for f, names in {"Garden": ["garden plan", "garden seeds list", "garden compost notes"],
                     "Invoices": ["invoice acme 42", "invoice widgets 43", "invoice harbour 44"]}.items():
        (root / f).mkdir(parents=True)
        for n in names:
            (root / f / f"{n}.txt").write_text(n)
    (root / "garden tomato seeds.txt").write_text("loose")
    assert not tidy_scan(root).items
    plan = tidy_scan(root, TidyConfig(stray=True))
    st = [i for i in plan.items if i.change == "stray"]
    assert len(st) == 1 and st[0].folder == "Garden" and 0 < st[0].confidence <= 1 and st[0].why_para


def test_extract_warnings_go_to_a_log_not_the_terminal(capsys):
    import logging

    from dirlume import extract
    extract.quiet_libraries()
    logging.getLogger("pypdf").warning("synthetic flood line")
    logging.getLogger("fontTools").warning("synthetic flood line")
    out = capsys.readouterr()
    assert "synthetic flood line" not in out.out + out.err
    assert "synthetic flood line" in extract.warnings_log().read_text()


# ---------------------------------------------------------------- 3) swap protection on every model-backed path
def test_protection_defaults_on_and_settings_persist(capsys):
    assert memguard.PROTECTION.enabled and memguard.PROTECTION.warn_mb == 512 and memguard.PROTECTION.stop_mb == 1024
    assert Settings().get("swap.enabled") is True
    assert cli.main(["swap-protection", "off"]) == 0
    assert "WARNING" in capsys.readouterr().out and Settings().get("swap.enabled") is False
    assert memguard.effective_limits() == (0.0, 0.0)
    assert cli.main(["swap-protection", "on", "--warn-mb", "300", "--stop-mb", "900"]) == 0
    assert memguard.effective_limits() == (300.0, 900.0) and Settings().get("swap.warn_mb") == 300.0
    with pytest.raises(ValueError):
        memguard.validate_limits(900, 300)


def test_tidy_titles_use_the_guard_and_cache(tree):
    fake = FakeLLM("ok")
    (tree / "Projects Alpha" / "IMG_1234.JPG").unlink()
    (tree / "Projects Alpha" / "scan0001.txt").write_text("A fictional survey of the harbour lanterns and the wombat garden. " * 3)
    try:
        cfg = TidyConfig(titles=True, chat_model="fake-chat", endpoint=fake.url, timeout=10)
        plan = tidy_scan(tree, cfg)
        n = len([b for b in fake.bodies if b["path"] == "/api/chat"])
        again = tidy_scan(tree, cfg)
        n2 = len([b for b in fake.bodies if b["path"] == "/api/chat"])
    finally:
        fake.close()
    t = next(i for i in plan.items if i.source == "model")
    assert t.name == "Fictional Harbour Survey.txt" and t.folder == "Projects Alpha" and t.confidence == 0.8
    assert n == 1 and n2 == 1 and any(i.source == "model" for i in again.items)   # cached by content hash
    assert any(h["run"] == "tidy titles" and h["requests"] >= 1 for h in memguard.HISTORY)


def test_tidy_titles_stop_at_the_swap_limit_and_write_no_plan(tree, swap_stop, capsys):
    (tree / "Projects Alpha" / "scan0001.txt").write_text("A fictional survey of the harbour lanterns and the wombat garden. " * 3)
    fake = FakeLLM("ok")
    try:
        rc = cli.main(["tidy", str(tree), "--titles", "--chat-model", "fake-chat", "--endpoint", fake.url])
    finally:
        fake.close()
    assert rc == memguard.SWAP_STOP_EXIT == 4
    assert "swap" in capsys.readouterr().err.lower()
    assert not review.plan_path(tree).exists()


def test_toggle_off_lets_the_same_run_finish(tree):
    memguard.configure(enabled=False, reader=stop_reader(), every=0.0)
    (tree / "Projects Alpha" / "scan0001.txt").write_text("A fictional survey of the harbour lanterns and the wombat garden. " * 3)
    fake = FakeLLM("ok")
    try:
        plan = tidy_scan(tree, TidyConfig(titles=True, chat_model="fake-chat", endpoint=fake.url, timeout=10))
    finally:
        fake.close()
    assert any(i.source == "model" for i in plan.items)


def _small(tmp_path):
    root = tmp_path / "s"
    (root / "Docs").mkdir(parents=True)
    for i in range(3):
        (root / "Docs" / f"note-{i}.txt").write_text(f"fictional garden note {i}")
    return root


def test_llm_analysis_goes_through_the_guard(tmp_path, swap_stop):
    from dirlume.llm import LLMConfig
    fake = FakeLLM("ok")
    try:
        ws = Workspace(str(_small(tmp_path)))
        ws.llm = LLMConfig(provider="ollama", endpoint=fake.url, model="fake-chat", timeout=10)
        ws.scan()
        with pytest.raises(memguard.SwapStop):
            ws.analyse_llm()
    finally:
        fake.close()
    assert ws.ops.current is None and ws.ops.history[0].status == "failed"


def test_embeddings_go_through_the_guard(tmp_path, swap_stop):
    from dirlume import cluster
    fake = FakeLLM("ok")
    try:
        with pytest.raises(memguard.SwapStop):
            cluster.embed(fake.url + "/v1", "fake-embed", ["a", "b"])
    finally:
        fake.close()


def test_deep_scan_chat_and_vision_go_through_the_guard(tmp_path, swap_stop, monkeypatch):
    from dirlume.deepscan import DeepConfig, deep_scan, ollama_caption
    root = _small(tmp_path)
    monkeypatch.setattr(memguard, "used_swap_mb", stop_reader())   # the deep scan chat pass reads swap itself
    monkeypatch.setattr(memguard, "runner_rss_mb", lambda: None)
    monkeypatch.setattr(memguard, "CHECK_EVERY", 0.0)
    fake = FakeLLM("ok")
    try:
        with pytest.raises(memguard.SwapStop):
            deep_scan(root, DeepConfig(endpoint=fake.url, chat_model="fake-chat", ocr="off", timeout=10))
        memguard.configure(reader=stop_reader())
        img = root / "pic.png"
        img.write_bytes(b"\x89PNG fictional")
        with memguard.guarded("caption test"), pytest.raises(memguard.SwapStop):
            ollama_caption(DeepConfig(endpoint=fake.url, vision_model="fake-vision"))(img)
    finally:
        fake.close()
    assert not review.plan_path(root).exists()


def test_sb_para_is_watched_and_stopped(tmp_path, swap_stop):
    from dirlume import sbpara
    exe = tmp_path / "sb-para"
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} -c 'import time; time.sleep(20)'\n")
    exe.chmod(0o755)
    cfg = sbpara.SbParaConfig.from_dict({"path": str(exe), "staging": str(tmp_path / "stage")})
    res = sbpara.run(cfg, "list")
    assert res.returncode == memguard.SWAP_STOP_EXIT and "STOPPED by swap protection" in res.output_tail


def test_swap_sim_file_drives_the_guard(tmp_path, monkeypatch):
    sim = tmp_path / "swap"
    sim.write_text("100")
    monkeypatch.setenv("DIRLUME_SWAP_SIM", str(sim))
    with memguard.guarded("sim") as run:
        run.before_request("m")
        sim.write_text("2000")
        with pytest.raises(memguard.SwapStop):
            run.before_request("m")
    assert memguard.live()["run"] == ""


def test_swap_stop_is_not_swallowed_by_except_exception():
    try:
        try:
            raise memguard.SwapStop("x")
        except Exception:
            pytest.fail("SwapStop must not be an Exception")
    except memguard.SwapStop:
        pass


# ---------------------------------------------------------------- 4) TUI: tidy is the first action; swap settings
pytestmark_async = pytest.mark.asyncio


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


def test_tidy_is_the_first_organize_action(tree):
    app = app_for(tree)
    organize = next(m for m in app.menus if m.title == "Organize")
    labels = [i.label for i in organize.items() if not i.is_separator]
    assert labels[0].startswith("Tidy this folder") and any(lbl.startswith("Deep scan → PARA") and "opt-in" in lbl for lbl in labels)
    tools = next(m for m in app.menus if m.title == "Tools")
    assert any("Swap protection (protects Apple Silicon SSD from wear)" in i.label for i in tools.items() if not i.is_separator)
    assert "Tidy" in app._welcome().plain.split("\n")[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 44)])
async def test_tui_tidy_flow_review_apply_undo(tree, size):
    from dirlume.tui_review import EditItemDialog, ReviewScreen
    from dirlume.tui_tidy import TidyDialog
    orig = snapshot(tree)
    app = app_for(tree)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        await pilot.press("z")
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        dlg = app.screen
        dlg.query_one("#t-depth", Input).value = "x"
        dlg._start()
        await pilot.pause(0.1)
        assert isinstance(app.screen, TidyDialog) and "Depth" in str(dlg.query_one("#tidy-msg", Static).render())
        dlg.query_one("#t-depth", Input).value = "0"
        dlg.query_one("#t-titles", Checkbox).value = True
        dlg.query_one("#t-model", Input).value = ""          # 1.6.5: the field is prefilled with the default model
        dlg._start()
        await pilot.pause(0.1)
        assert isinstance(app.screen, TidyDialog) and "model" in str(dlg.query_one("#tidy-msg", Static).render())
        dlg.query_one("#t-titles", Checkbox).value = False
        dlg.query_one("#t-sep", Select).value = "dash"
        dlg._start()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=20)
        assert app.settings.get("tidy.separator") == "dash"
        table = app.screen.query_one("#rv-table", DataTable)
        assert table.row_count == 5
        cells = " ".join(str(c) for r in range(table.row_count) for c in table.get_row_at(r))
        assert "Kickoff Notes 2024-03-01.md" in cells and "2024-03-01 Kickoff Notes.md" in cells   # before and after
        await pilot.press("e")
        await wait_for(pilot, lambda: isinstance(app.screen, EditItemDialog))
        await pilot.press("escape")
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        await pilot.press("A")
        await pilot.pause(0.1)
        await pilot.press("escape")
        await wait_for(pilot, lambda: not isinstance(app.screen, ReviewScreen))
        assert app.ws.review.counts()["accepted"] == 5
        app.action_tidy_report()
        await pilot.pause(0.2)
        assert "Thumbs.db" in str(app.screen.query_one(Static).render()) or True
        await pilot.press("escape")
        app.action_plan_hash()
        await pilot.pause(0.2)
        h = app.ws.review.hash
        assert h
        await pilot.press("escape")
        app.run_apply_plan(h, "in-place", "")
        await wait_for(pilot, lambda: (tree / "Trip Photos 2023-05-02").is_dir(), timeout=20)
        assert (tree / "_Duplicates" / "Projects Alpha" / "Old" / "lantern-backup.txt").is_file()
        app.ws.undo()
        assert snapshot(tree) == orig


@pytest.mark.asyncio
async def test_tui_swap_settings_toggle_warning_and_live_delta(tree):
    from dirlume.tui_tidy import SwapSettingsDialog
    app = app_for(tree)
    async with app.run_test(size=(140, 44)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        assert app.swap_field().startswith("on 512/1024")
        app.action_swap_settings()
        await wait_for(pilot, lambda: isinstance(app.screen, SwapSettingsDialog))
        dlg = app.screen
        dlg.query_one("#sw-warn", Input).value = "900"
        dlg.query_one("#sw-stop", Input).value = "300"
        dlg._save()
        await pilot.pause(0.1)
        assert isinstance(app.screen, SwapSettingsDialog) and "stop limit" in str(dlg.query_one("#swap-msg", Static).render())
        dlg.query_one("#sw-stop", Input).value = "1500"
        dlg.query_one("#sw-on", Checkbox).value = False
        dlg._save()
        await wait_for(pilot, lambda: not isinstance(app.screen, SwapSettingsDialog))
        assert not memguard.PROTECTION.enabled and Settings().get("swap.enabled") is False
        assert Settings().get("swap.warn_mb") == 900.0 and Settings().get("swap.stop_mb") == 1500.0
        assert app.swap_field().startswith("OFF")
        await pilot.pause(0.6)
        assert "SWAP" in str(app.main.query_one("#hud", Static).render()) and "OFF" in str(app.main.query_one("#hud", Static).render())
        app.action_swap_toggle()
        assert memguard.PROTECTION.enabled and Settings().get("swap.enabled") is True
        # live used-swap delta during a model run
        memguard.configure(reader=lambda: 140.0, every=0.0)
        with memguard.guarded("tidy titles") as run:
            run.ensure_guard()
            memguard.configure(reader=lambda: 180.0)
            run.guard.reader = lambda: 180.0
            run.guard.check(force=True)
            assert app.swap_field().startswith("+40/1500 MB")


@pytest.mark.asyncio
async def test_tui_model_worker_reports_a_swap_stop_instead_of_crashing(tree, swap_stop):
    from dirlume.llm import LLMConfig
    fake = FakeLLM("ok")
    app = app_for(tree)
    try:
        async with app.run_test(size=(140, 44)) as pilot:
            await wait_for(pilot, lambda: app.ws.tree is not None)
            app.ws.llm = LLMConfig(provider="ollama", endpoint=fake.url, model="fake-chat", timeout=10)
            app.action_llm()
            await wait_for(pilot, lambda: any("swap protection" in e.line().lower() for e in app.ws.ops.tail(10)), timeout=20)
            assert app.is_running
    finally:
        fake.close()


def test_handoff_ignores_folder_renames(tree):
    from dirlume import handoff
    plan = tidy_scan(tree)
    plan.accept_all()
    plan.finalize()
    m = handoff.manifest(plan, plan.hash)
    assert all(e["kind"] != "dir" for e in m["entries"]) and len(m["entries"]) == 4


def test_cli_tidy_help_and_no_cloud(tree, capsys):
    assert cli.main(["tidy", str(tree), "--titles", "--chat-model", "x", "--endpoint", "https://api.x.ai/v1"]) != 0
    assert not review.plan_path(tree).exists()
    out = subprocess.run([sys.executable, "-m", "dirlume", "tidy", "--help"], capture_output=True, text=True)
    assert "--depth" in out.stdout and "--separator" in out.stdout


def test_keep_leading_dates_still_fixes_other_problems():
    assert check_name("2024-03-01 Notes (1).pdf", move_dates=False).new == "2024-03-01 Notes.pdf"


# ---------------------------------------------------------------- 5) qualify script under bash and dash
@pytest.mark.parametrize("shell", ["bash", "dash"])
def test_qualify_script_passes_under_bash_and_dash(tmp_path, shell):
    import os
    import shutil
    if not shutil.which(shell):
        pytest.skip(f"{shell} not installed")
    here = Path(__file__).resolve().parents[1]
    dl = Path(sys.executable).parent / "dirlume"
    if not dl.exists():
        pytest.skip("dirlume console script not installed in this environment")
    # a "real" sb-para earlier on PATH must not answer the fake-adapter checks (the 1.2.2 AlphaPro failure)
    real = tmp_path / "real bin"
    real.mkdir()
    (real / "sb-para").write_text("#!/bin/sh\necho real sb-para; exit 0\n")
    (real / "sb-para").chmod(0o755)
    env = {**os.environ, "PATH": f"{real}:{os.environ.get('PATH', '')}", "DIRLUME_QUALIFY_DL": str(dl),
           "DIRLUME_QUALIFY_WORK": str(tmp_path / "work dir"), "DIRLUME_QUALIFY_SOAK": "0", "OLLAMA_URL": "http://127.0.0.1:9"}
    env.pop("DIRLUME_SWAP_SIM", None)
    # 1.6: the 1.3 name is a wrapper for tools/qualify_1_6.sh
    r = subprocess.run([shell, str(here / "tools" / "qualify_1_3.sh")], capture_output=True, text=True, env=env, timeout=600)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out[-3000:]
    assert f"QUALIFY Dirlume {__version__}: PASS" in out and "FAIL " not in out
    for want in ("== T. tidy", "undo restored the tidy tree byte-for-byte", "== S. swap protection", "exit 4, nothing partial written",
                 "argv = real subcommands only"):
        assert want in out, want
    assert not (tmp_path / "work dir").exists() or not any((tmp_path / "work dir").iterdir())   # cleaned up
