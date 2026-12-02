"""1.7.5 change 1 (method + Review). Synthetic data only.

Blocker 2: a method picked with the mouse (Strategies tab row), then the Review button clicked with the mouse, must
review THAT method's plan (its destinations), not the Tidy plan of an earlier run."""
from __future__ import annotations

import shutil

import pytest
from rich.cells import cell_len
from test_v163 import app_for, wait_for

from dirlume.tidy import tidy_scan

METHODS = ["keep", "hierarchy", "flatten", "chrono", "type"]


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "t"
    for rel in ("Work/Kickoff Notes 2024-03-01.md", "Work/budget 2023.xlsx", "Photos/IMG_0001.jpg",
                "Photos/trip/IMG_0002.jpg", "Docs/a b.txt", "Docs/c.txt", "Docs/old/report 2021.pdf", "loose note.txt"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"synthetic {rel}\n" * 3)
    tidy_scan(root).save()            # David had run Scan / Tidy before choosing another method
    return root


@pytest.mark.parametrize("sid", METHODS)
async def test_mouse_method_then_mouse_review_reviews_that_method(tree, sid):
    app = app_for(tree)
    async with app.run_test(size=(200, 50)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main and bool(app.ws.strategies), 30)
        await pilot.click("#--content-tab-tab-strategies")                 # mouse: the Strategies tab
        st = app.main.query_one("#strategies")
        await wait_for(pilot, lambda: st.row_count > 0 and app._active_tab() == "tab-strategies", 10)
        await pilot.pause(0.3)
        row = st.get_row_index(sid)
        await pilot.click("#strategies", offset=(12, 1 + row - int(st.scroll_y)))   # mouse: the method's row
        await wait_for(pilot, lambda: app.current_prop() is not None
                       and app.ws.strategy_id_of(app.current_prop()) == sid and not app._pending_strategy, 30)
        prop = app.current_prop()
        await pilot.click("#--content-tab-tab-actions")                    # mouse: the Actions tab
        await wait_for(pilot, lambda: app._active_tab() == "tab-actions", 10)
        await pilot.pause(0.3)
        await wait_for(pilot, lambda: not app.main.query_one("#act-2").disabled, 10)
        await pilot.click("#act-2")                                        # mouse: "2 Review (V)"
        await wait_for(pilot, lambda: type(app.screen).__name__ == "ReviewScreen", 15)
        plan = app.screen.plan
        want = {f.rel: prop.targets[f.id] for f in app.ws.tree.files if prop.targets.get(f.id, f.rel) != f.rel}
        got = {i.src: i.target for i in plan.items if i.kind == "file" and i.target != i.src}
        assert want, f"{sid}: the method moves nothing on this tree"
        assert got == want, f"{sid}: Review shows a different plan than the chosen method\n got={got}\nwant={want}"


# Testing's path (harness scripts/mouse_method_review.py): Organize ▸ "Add proposal: <method>", then "2 Review (V)",
# all by mouse; judged by plan.json's method field, the Review header and the destinations, never the badge.
def _text_at(app, needle, within=None):
    rows, _ = overlay_rows(app)
    for y, r in enumerate(rows):
        line = "".join(c[0][:1] or " " for c in r)
        x = line.find(needle)
        while x >= 0 and within is not None and not within.contains(x, y):
            x = line.find(needle, x + 1)
        if x >= 0:
            return x, y
    return None


async def _click_text(pilot, app, needle, within=None):
    at = _text_at(app, needle, within)
    assert at is not None, f"{needle!r} not on screen"
    w, reg = app.screen.get_widget_at(at[0] + 1, at[1])            # the widget the mouse is over, as a real click
    await pilot.click(w, offset=(at[0] + 1 - reg.x, at[1] - reg.y))


@pytest.mark.parametrize("tidy_first", [False, True])
@pytest.mark.parametrize("sid", list(__import__("dirlume.methods", fromlist=["METHODS"]).METHODS))
async def test_organize_add_proposal_then_review_button_reviews_that_method(tmp_path, sid, tidy_first):
    import json

    from textual.widgets import OptionList

    from dirlume.methods import METHODS
    root = tmp_path / "t"
    for rel in ("Work/Kickoff Notes 2024-03-01.md", "Work/budget 2023.xlsx", "Photos/IMG_0001.jpg",
                "Photos/trip/IMG_0002.jpg", "Docs/a b.txt", "Docs/c.txt", "Docs/old/report 2021.pdf", "loose note.txt"):
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"synthetic {rel}\n" * 3)
    if tidy_first:
        tidy_scan(root).save()
    plan_json = root / ".dirlume" / "review" / "plan.json"
    name = METHODS[sid].name
    app = app_for(root)
    async with app.run_test(size=(140, 40)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main and bool(app.ws.strategies), 30)
        await pilot.pause(0.5)
        await _click_text(pilot, app, "Organize")                                   # mouse: the Organize menu
        await wait_for(pilot, lambda: type(app.screen).__name__ == "MenuScreen", 5)
        label = f"Add proposal: {name}"
        ol = app.screen.query_one(OptionList)
        idx = next(i for i in range(ol.option_count) if label in str(ol.get_option_at_index(i).prompt))
        ol.scroll_to(y=max(0, idx - 3), animate=False)                             # (the wheel, when the menu is long)
        await pilot.pause(0.2)
        await _click_text(pilot, app, label)                                        # mouse: "Add proposal: <method>"
        await wait_for(pilot, lambda: app.current_prop() is not None
                       and app.ws.strategy_id_of(app.current_prop()) == sid and app.screen is app.main, 30)
        prop = app.current_prop()
        await pilot.click("#--content-tab-tab-actions")                             # mouse: the Actions tab
        await wait_for(pilot, lambda: not app.main.query_one("#act-2").disabled, 5)
        await pilot.pause(0.3)
        await _click_text(pilot, app, "2 Review (V)", app.main.query_one("#act-2").region)   # mouse: the Review button
        await wait_for(pilot, lambda: type(app.screen).__name__ == "ReviewScreen", 10)
        await pilot.pause(0.3)
        assert plan_json.is_file(), sid
        saved = json.loads(plan_json.read_text())
        assert saved.get("method") == sid, (sid, saved.get("method"), saved.get("mode"))
        header = str(app.screen.query_one("#rv-title").render())
        assert "tidy" not in header.lower(), header
        want = {f.rel: prop.targets[f.id] for f in app.ws.tree.files if prop.targets.get(f.id, f.rel) != f.rel}
        got = {it["src"]: "/".join(p for p in (it.get("para"), it.get("subfolder"), it.get("name")) if p)
               for it in saved["items"]}
        assert got == want, sid


@pytest.mark.parametrize("sid", ["flatten", "hierarchy", "keep"])
def test_method_plan_hashes_dry_runs_and_applies_to_that_methods_layout(tree, sid):
    from dirlume import review as reviewmod
    from dirlume.workspace import Workspace
    ws = Workspace(str(tree))
    ws.scan()
    prop = ws.proposal_for(sid)
    assert prop is not None and ws.strategy_id_of(prop) == sid
    plan = reviewmod.from_proposal(ws.root, ws.tree, prop, sid, sid)
    want = {f.rel: prop.targets[f.id] for f in ws.tree.files if prop.targets.get(f.id, f.rel) != f.rel}
    assert {i.src: i.target for i in plan.items} == want
    for i in plan.items:
        i.status = "accepted"
    h = plan.finalize()
    assert "refused" not in reviewmod.dry_run(plan, h).lower()
    reviewmod.apply_reviewed(plan, h)
    for src, dst in want.items():
        assert (tree / dst).is_file() and (tree / dst).read_text().startswith(f"synthetic {src}"), (src, dst)


async def test_tidy_plan_still_reviewed_when_no_method_was_picked(tree):
    app = app_for(tree)
    async with app.run_test(size=(200, 50)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main and bool(app.ws.strategies), 30)
        tidy_items = {i.src for i in app._plan().items}
        app.action_review()
        await wait_for(pilot, lambda: app.screen.__class__.__name__ == "ReviewScreen", 10)
        assert {i.src for i in app.screen.plan.items} == tidy_items and app.screen.plan.is_tidy


def overlay_rows(app):
    """The screen as the terminal gets it, the screens beneath included (rows of (cell text, fg colour)), plus every
    segment's text (to catch a combining mark cut off from its cell)."""
    rows, segs = [], []
    for line in app.screen._compositor.render_update(full=True, screen_stack=app._background_screens).strips:
        row: list[list] = []
        for seg in (s for chop in line for s in chop):
            if seg.control:
                continue
            segs.append(seg.text)
            for ch in seg.text:
                w = cell_len(ch)
                if w == 0 and row:
                    row[-1][0] += ch
                elif w:
                    row.append([ch, seg.style.color if seg.style else None])
                    if w == 2:
                        row.append(["", None])
        rows.append(row)
    return rows, segs


# ---------------------------------------------------------------- change 2: the 3D pane is Braille only (1.6.4 style)
PH = chr(0x10EEEE)
SIZES = [(80, 24), (140, 40), (200, 50)]


@pytest.mark.parametrize("force", ["kitty", "tgp", "sixel", "auto"])
def test_graphics_are_always_braille(force, monkeypatch):
    from dirlume import termgfx
    monkeypatch.setenv("TERM", "xterm-kitty")                 # a Kitty-graphics terminal
    monkeypatch.setenv("KITTY_WINDOW_ID", "1")
    monkeypatch.setattr(termgfx, "_stdout_tty", lambda: True)
    monkeypatch.setattr(termgfx, "_CACHE", None)
    from dirlume.view3d import View3D
    v = View3D(termgfx.detect(None if force == "auto" else force))   # whatever the terminal offers
    assert v.mode == "braille" and v.graphics.widget is None and not v.graphics.pixels, v.graphics


def _kitty_app(tree):
    from textual_image.widget import TGPImage

    from dirlume.termgfx import Graphics
    app = app_for(tree)
    app.graphics = Graphics("kitty", "test", TGPImage, (10, 20))   # even if pixel graphics are handed in
    return app


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
async def test_3d_pane_never_emits_kitty_placeholders(tree, size, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = _kitty_app(tree)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main, 20)
        app.action_tab("tab-3d")
        await pilot.pause(1.0)
        rows, segs = overlay_rows(app)
        assert not any(PH in t for t in segs), size                       # no U+10EEEE, ever
        canvas = app.main.query_one("#v3d-canvas")
        assert canvas.display and not app.main.query("#v3d-image"), size  # the Braille canvas draws the pane
        r = canvas.region
        cells = "".join(c[0] for y, row in enumerate(rows) for x, c in enumerate(row) if r.contains(x, y))
        assert any("\u2800" < ch <= "\u28ff" for ch in cells), size        # Braille dots drawn


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
async def test_plan_hash_dialog_over_3d_has_no_return_arrows(tree, size, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = _kitty_app(tree)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main, 20)
        await wait_for(pilot, lambda: bool(app.ws.strategies) and not app.ws.ops.snapshot()["running"], 30)
        app.action_tab("tab-3d")
        await pilot.pause(0.8)
        from dirlume import review as reviewmod
        plan = app._plan()                                                 # one accepted rename, to finalise
        src = tree / "loose note.txt"
        plan.items = [reviewmod.PlanItem(id="t0001", src="loose note.txt", sha256=reviewmod.sha256_file(src),
                                         size=src.stat().st_size, ext=".txt", old_name="loose note.txt", para="",
                                         subfolder="", name="loose-note.txt", conf_para=1.0, conf_subfolder=1.0,
                                         conf_name=1.0, why_para="synthetic", why_name="synthetic", status="accepted")]
        plan.save()
        await app.run_action("plan_hash")
        await wait_for(pilot, lambda: type(app.screen).__name__ in ("PlanHashDialog", "ApplyChangesDialog"), 10)
        await pilot.pause(0.5)
        rows, segs = overlay_rows(app)
        assert not any(PH in t for t in segs), size
        # the "return arrows": combining marks (from placeholder cells) drawn on the dialog's cells
        assert not [c[0] for row in rows for c in row if len(c[0]) > 1 and cell_len(c[0][1:]) == 0], size


# ---------------------------------------------------------------- change 3: a disabled reason never wraps
@pytest.mark.parametrize("planned", [False, True], ids=["no-plan", "tidy-plan"])
@pytest.mark.parametrize("size", [(60, 24), (62, 24), (64, 24), (66, 24), (80, 24), (140, 40), (200, 50)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
async def test_file_menu_disabled_reasons_are_one_row_each(tree, size, planned):
    # screenshot 011 ("menu)" left on a row of its own) and the Apply-changes reason ("accept" / "changes in Review
    # first (V)"): every File-menu reason is one ✗ row, and the reason itself is shown whole
    if not planned:
        shutil.rmtree(tree / ".dirlume", ignore_errors=True)
    app = app_for(tree)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main, 20)
        await pilot.pause(0.5)
        app.action_open_menu(0)                                             # File
        await wait_for(pilot, lambda: type(app.screen).__name__ == "MenuScreen", 5)
        await pilot.pause(0.3)
        why = app.screen.query_one("#menu-why")
        rows, _ = overlay_rows(app)
        r = why.region
        text = ["".join(c[0] for c in rows[y][r.x:r.right]).rstrip() for y in range(r.y, r.bottom)]
        assert text and all(t.lstrip().startswith("✗") for t in text), (size, text)
        for phrase in ("make a proposal first (Organize menu)", "accept changes in Review first (V)"):
            assert all(phrase in t for t in text if phrase.split(":")[0][:12] in t or t.endswith(": accept")), (size, text)
        assert any("Apply changes" in t and t.endswith("accept changes in Review first (V)") for t in text), (size, text)
