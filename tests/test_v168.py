"""1.6.8: a dry run changes nothing on disk (TUI and CLI), and no stray Enter after it applies the plan;
PDF extraction (encrypted files, Dirlume's own folders). Synthetic data only."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import test_v163 as v163

from dirlume import __version__
from dirlume import apply as applymod
from dirlume.tidy import TidyConfig, tidy_scan
from dirlume.tui import ApplyChangesDialog
from dirlume.tui_review import Confirm

ROOT = Path(__file__).resolve().parents[1]
wait_for = v163.wait_for
app_for = v163.app_for


def test_version():
    assert __version__.startswith(("1.6.", "1.7.", "2.0."))
    assert f'version = "{__version__}"' in (ROOT / "pyproject.toml").read_text()


FILES = {"A/one.txt": "same synthetic body", "B/one copy.txt": "same synthetic body", "C/x  y.txt": "z",
         "D/note.txt": "Routing number " + "0110" + "00015" + " Account " + "1234567" + "8901\n"}


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "t"
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    plan = tidy_scan(root, TidyConfig())
    plan.accept_all()
    plan.finalize()
    plan.save()
    assert {i.change for i in plan.items} >= {"identical", "sensitive", "rename"}
    return root


def snapshot(root: Path) -> dict[str, tuple[int, int, int]]:
    """Every path except .dirlume/: size, mtime (ns), mode."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if rel.split("/")[0] == ".dirlume":
            continue
        st = p.lstat()
        out[rel] = (st.st_size, st.st_mtime_ns, st.st_mode)
    return out


def test_cli_apply_plan_dry_run_changes_nothing(tmp_path):
    from dirlume.review import ReviewPlan
    root = _tree(tmp_path)
    before = snapshot(root)
    h = ReviewPlan.load(root).hash
    r = subprocess.run([sys.executable, "-m", "dirlume", "apply-plan", str(root), "--hash", h, "--mode", "in-place", "--dry-run"],
                       cwd=str(ROOT), capture_output=True, text=True, env={**os.environ, "OLLAMA_URL": "http://127.0.0.1:9"})
    assert r.returncode == 0 and "Nothing changed" in r.stdout
    assert snapshot(root) == before
    assert not (root / "_Duplicates").exists() and not (root / "_Sensitive_Data").exists()


@pytest.mark.asyncio
async def test_tui_dry_run_changes_nothing_and_enter_after_it_does_not_apply(tmp_path):
    root = _tree(tmp_path)
    before = snapshot(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_apply_changes()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        dlg = app.screen
        assert dlg.focused.id == "dry"
        await pilot.press("enter")                       # Dry run
        await wait_for(pilot, lambda: dlg.dry_ok, timeout=20)
        await pilot.pause(0.3)
        assert snapshot(root) == before                  # the dry run wrote nothing
        assert dlg.focused.id == "cancel"                # 1.6.7 focused Apply here
        await pilot.press("enter")                       # the second Enter only closes the dialog
        await pilot.pause(1.0)
        assert snapshot(root) == before
        assert not (root / "_Duplicates").exists()


@pytest.mark.asyncio
async def test_apply_needs_an_explicit_confirm_with_cancel_focused(tmp_path):
    root = _tree(tmp_path)
    before = snapshot(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_apply_changes()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        await pilot.click("#dry")
        await wait_for(pilot, lambda: app.screen.dry_ok, timeout=20)
        await pilot.click("#apply")
        await wait_for(pilot, lambda: isinstance(app.screen, Confirm))
        assert app.screen.focused.id == "cancel"
        await pilot.press("enter")                       # Cancel
        await pilot.pause(0.8)
        assert snapshot(root) == before
        app.action_apply_changes()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        await pilot.click("#dry")
        await wait_for(pilot, lambda: app.screen.dry_ok, timeout=20)
        await pilot.click("#apply")
        await wait_for(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.click("#ok")                         # explicit "Apply now"
        await wait_for(pilot, lambda: (root / "_Duplicates").exists(), timeout=20)


@pytest.mark.asyncio
async def test_organize_dry_run_menu_action_changes_nothing(tmp_path):
    root = _tree(tmp_path)
    before = snapshot(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_dry_run_plan()
        await pilot.pause(0.5)
        await pilot.press("enter")
        await pilot.pause(0.5)
        assert snapshot(root) == before


# ---------------------------------------------------------------- 4) PDF extraction: crypto dependency, encrypted files, own folders
def _pdf(path: Path, user: str | None, owner: str = "owner-pw", text: str = "Synthetic Invoice Body") -> Path:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    w = PdfWriter()
    page = w.add_blank_page(200, 200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = w._add_object(stream)
    if user is not None:
        w.encrypt(user_password=user, owner_password=owner, algorithm="AES-256")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        w.write(fh)
    return path


def test_pdf_crypto_dependency_is_declared_and_importable():
    assert '"pypdf[crypto]' in (ROOT / "pyproject.toml").read_text()
    import cryptography  # noqa: F401
    assert "PDF crypto" in (ROOT / "tools" / "qualify_1_6.sh").read_text()


def test_aes_pdf_with_an_owner_lock_only_is_read(tmp_path):
    from dirlume.extract import extract
    text, meta = extract(_pdf(tmp_path / "locked.pdf", user=""))
    assert "Synthetic Invoice Body" in text and "error" not in meta and "encrypted" not in meta


def test_password_protected_pdf_is_info_not_a_failure(tmp_path):
    from dirlume.extract import extract
    text, meta = extract(_pdf(tmp_path / "secret.pdf", user="user-pw"))
    assert text == "" and meta.get("encrypted") and "error" not in meta


def test_scan_logs_encrypted_as_info_and_skips_dirlume_output_folders(tmp_path):
    from dirlume.ops import Tracker
    from dirlume.scan import ScanConfig, scan
    root = tmp_path / "s"
    _pdf(root / "Docs" / "Invoice 2024-03-01.pdf", user="user-pw")
    _pdf(root / "Docs" / "Plain.pdf", user=None)
    for d in ("_Duplicates/Docs", "_Sensitive_Data/Financial", ".dirlume/review"):
        (root / d).mkdir(parents=True)
        (root / d / "copy.txt").write_text("synthetic")
    tr = Tracker()
    tree = scan(root, ScanConfig(skip_dirs=[".git"]), tracker=tr)     # an older saved skip list without the new names
    rels = {f.rel for f in tree.files}
    assert rels == {"Docs/Invoice 2024-03-01.pdf", "Docs/Plain.pdf"}
    assert tr.warnings == 0
    assert any(e.level == "info" and "encrypted, content skipped" in e.msg for e in tr.log_entries)
    assert {f.rel for f in scan(root, ScanConfig(skip_dirs=[".git"], include_own=True)).files} >= {"_Duplicates/Docs/copy.txt"}


# ---------------------------------------------------------------- 3) Reviewed plan hash dialog
def test_short_path_keeps_the_end_and_uses_home():
    from dirlume.tui import short_path
    home = str(Path.home())
    assert short_path(home + "/Docs") == "~/Docs"
    s = short_path("/Volumes/Work/Temp/Some Very Long Folder Name/Another Long Part/Leaf", 30)
    assert s.startswith("…/") and s.endswith("/Leaf") and len(s) <= 30


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", ["accept", "edit", "copy"])
async def test_plan_hash_dialog_buttons(tmp_path, choice):
    from textual.widgets import Label

    from dirlume.layout import Button
    from dirlume.tui import PlanHashDialog
    from dirlume.tui_review import ReviewScreen
    root = tmp_path / "t"
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    plan = tidy_scan(root, TidyConfig())
    plan.accept_all()
    plan.save()
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_plan_hash()
        await wait_for(pilot, lambda: isinstance(app.screen, PlanHashDialog))
        dlg = app.screen
        roles = {b.id: b.role for b in dlg.query(Button)}
        assert roles == {"accept": "primary", "edit": "neutral", "copy": "neutral", "cancel": "dismiss"}
        h = dlg.query_one("#ph-hash", Label)
        assert str(h.render()).strip() == dlg.plan_hash and h.region.height == 1         # the hash alone on its row
        assert dlg.query_one("#ph-cmd", Label).region.height == 1                        # the command does not wrap
        box = dlg.query_one(".dialog")
        inner = sum(w.region.height for w in box.children if w.display)
        assert box.region.height <= inner + 2                                             # no blank rows
        await pilot.click(f"#{choice}")
        await pilot.pause(0.4)
        if choice == "accept":
            assert isinstance(app.screen, ApplyChangesDialog)
        elif choice == "edit":
            assert isinstance(app.screen, ReviewScreen)
        else:
            assert isinstance(app.screen, PlanHashDialog) and "Copied" in str(dlg.query_one("#ph-status").render())


# ---------------------------------------------------------------- 2) progress in the Status pane
def _activity_text(app) -> str:
    from textual.widgets import Static
    app._render_activity()
    return str(app.main.query_one("#activity", Static).render())


def _plan_tree(tmp_path):
    root = tmp_path / "t"
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    plan = tidy_scan(root, TidyConfig())
    plan.accept_all()
    plan.save()
    return root, plan


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["finalise + hash", "dry run", "undo"])
async def test_status_pane_shows_the_step_before_it_completes(tmp_path, monkeypatch, step):
    import threading

    from dirlume import review as reviewmod
    from dirlume.tui import SPINNER
    gate = threading.Event()
    root, plan = _plan_tree(tmp_path)
    if step == "dry run":
        plan.finalize()
        plan.save()
    app = app_for(root)

    def slow(real):
        def f(*a, **k):
            assert gate.wait(10)
            return real(*a, **k)
        return f
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        if step == "finalise + hash":
            monkeypatch.setattr(reviewmod.ReviewPlan, "finalize", slow(reviewmod.ReviewPlan.finalize))
            app.action_plan_hash()
        elif step == "dry run":
            monkeypatch.setattr(reviewmod, "dry_run_counts", slow(reviewmod.dry_run_counts))
            app.action_apply_changes()
            await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
            await pilot.click("#dry")
        else:
            monkeypatch.setattr(type(app.ws), "undo", slow(lambda self, j=None: "Nothing to undo."))
            app.action_undo()
        await wait_for(pilot, lambda: app.ws.ops.snapshot()["running"])
        s = app.ws.ops.snapshot()
        assert s["name"] == step and s["running"]
        txt = _activity_text(app)
        assert "RUNNING" in txt and step in txt and "elapsed" in txt and any(c in txt for c in SPINNER)
        gate.set()
        await wait_for(pilot, lambda: not app.ws.ops.snapshot()["running"])
        assert app.ws.ops.snapshot()["status"] == "done" and "DONE" in _activity_text(app)


@pytest.mark.asyncio
async def test_finalise_runs_in_a_worker_and_still_opens_the_hash_dialog(tmp_path):
    from dirlume.tui import PlanHashDialog
    root, _plan = _plan_tree(tmp_path)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_plan_hash()
        await wait_for(pilot, lambda: isinstance(app.screen, PlanHashDialog))
        names = [op.name for op in app.ws.ops.history]
        assert "finalise + hash" in names


# ---------------------------------------------------------------- 1) bordered buttons, no white faces



# ---------------------------------------------------------------- 6) Actions tab
def _act_state(app, n) -> str:
    from textual.widgets import Label
    return str(app.main.query_one(f"#act-{n}-state", Label).render())


@pytest.mark.asyncio
async def test_actions_tab_is_the_landing_tab_and_guides_each_step(tmp_path):
    from textual.widgets import TabbedContent

    from dirlume import layout
    from dirlume.tui import TABS, PlanHashDialog
    assert TABS[0] == ("tab-actions", "Actions")
    root = tmp_path / "t"
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await wait_for(pilot, lambda: str(app.main.query_one("#right", TabbedContent).active) == "tab-actions")
        await pilot.pause(0.6)
        btn = {n: app.main.query_one(f"#act-{n}", layout.Button) for n in range(1, 7)}
        assert not btn[1].disabled and btn[1].role == "primary"                  # step 1 is next
        for n in (2, 3, 4, 5, 6):
            assert btn[n].disabled and _act_state(app, n).startswith("disabled: ")   # the reason is shown
        assert "run step 1" in _act_state(app, 2) and "Next: step 1" in str(app.main.query_one("#act-next").render())
        plan = tidy_scan(root, TidyConfig())
        plan.accept_all()
        plan.save()
        app.ws.review = None
        await pilot.pause(0.7)
        assert not btn[2].disabled and "0 pending" in _act_state(app, 2) and "0 problems" in _act_state(app, 2)
        assert not btn[3].disabled and btn[3].role == "primary" and "not finalised" in _act_state(app, 3)
        assert btn[4].disabled and "Finalise the plan first" in _act_state(app, 4)
        await pilot.click("#act-3")
        await wait_for(pilot, lambda: isinstance(app.screen, PlanHashDialog))
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.screen is app.main)
        await pilot.pause(0.7)
        assert "finalised · hash" in _act_state(app, 3) and not btn[4].disabled and btn[4].role == "primary"
        assert btn[5].disabled and "dry run for this hash first" in _act_state(app, 5)
        await pilot.click("#act-4")
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        await pilot.click("#dry")
        await wait_for(pilot, lambda: getattr(app, "_dry_ok_hash", "") == app.ws.review.hash)
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.screen is app.main)
        await pilot.pause(0.7)
        assert not btn[5].disabled and btn[5].role == "primary" and "dry run OK" in _act_state(app, 4)
        assert not applymod.list_journals(root)                                  # nothing applied by the steps so far
        items = {i.action for m in app._menus() for i in m.items()}                # the menus keep their items
        assert {"tidy", "review", "plan_hash", "apply_changes", "undo_pick"} <= items
        assert {"tidy", "review", "plan_hash"} <= items


# ---------------------------------------------------------------- 7) self-review: disabled menu items say why
@pytest.mark.asyncio
async def test_disabled_menu_items_show_the_reason_in_the_menu(tmp_path):
    """1.7.2: independent of test order — conftest resets the process-wide state (env, swap-guard runs, caches); this
    test waits on state, not on time, with room for a loaded machine, and closes the menu before checking the rest."""
    from textual.widgets import Static

    from dirlume.menubar import MenuScreen
    root = tmp_path / "t"
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main and not app.ws.ops.current, 30)
        menus = app._menus()
        hist = next(i for i, m in enumerate(menus) if m.title == "History")
        org = next(m for m in menus if m.title == "Organize")
        undo = next(i for i in org.items() if i.action == "undo")
        assert undo.enabled is not None and not undo.enabled()                     # 1.6.8: nothing applied → disabled
        assert app.menu_disabled_reason(undo) == "nothing applied yet"
        app.action_open_menu(hist)
        await wait_for(pilot, lambda: isinstance(app.screen, MenuScreen) and bool(app.screen.query("#menu-why")), 30)
        foot = str(app.screen.query_one("#menu-why", Static).render())
        assert "✗" in foot and "nothing applied yet" in foot, foot
        app.screen.dismiss(None)
        await wait_for(pilot, lambda: app.screen is app.main, 30)
        for m in menus:                                                             # every disabled item has a reason
            for it in m.items():
                if not it.is_separator and it.enabled is not None and not it.enabled():
                    assert it.why or app.menu_disabled_reason(it), (m.title, it.label)


def test_self_review_tool_exists_and_frame_scan_overlays():
    import sys
    tools = Path(__file__).resolve().parent.parent / "tools"
    sys.path.insert(0, str(tools))
    import frame_scan
    assert (tools / "self_review.py").is_file()
    flush = "╭──────────╮\n│  ╭──────╮│\n│  ╰──────╯│\n╰──────────╯\n"                  # a button flush inside its box
    assert any("doubled" in p for p in frame_scan.scan_text(flush))
    overlay = "╭──╮ \n│ ╭┴──╮\n│ │dlg│\n╰─╰───╯\n"
    assert not [p for p in frame_scan.scan_text(overlay) if p.startswith("doubled")]


@pytest.mark.asyncio
async def test_actions_is_key_0_and_1_to_9_keep_their_tabs(tmp_path):
    from textual.widgets import TabbedContent
    root = tmp_path / "t"
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        tabs = app.main.query_one("#right", TabbedContent)
        await wait_for(pilot, lambda: str(tabs.active) == "tab-actions")
        app.main.query_one("#tree").focus()
        await pilot.press("1")
        await wait_for(pilot, lambda: str(tabs.active) == "tab-3d")
        app.main.query_one("#tree").focus()
        await pilot.press("9")
        await wait_for(pilot, lambda: str(tabs.active) == "tab-log")
        app.main.query_one("#tree").focus()
        await pilot.press("0")
        await wait_for(pilot, lambda: str(tabs.active) == "tab-actions")
