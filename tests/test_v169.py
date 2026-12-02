"""1.6.9: fixes from the 1.6.8 BotMachine regression (synthetic data only)."""
from __future__ import annotations

from pathlib import Path

import pytest
import test_v163 as v163
from textual.widgets import TabbedContent

from dirlume import __version__

wait_for = v163.wait_for
app_for = v163.app_for
FILES = {"A/one.txt": "same synthetic body", "B/one copy.txt": "same synthetic body", "C/x  y.txt": "z",
         "D/notes 2024-01-02.md": "fictional"}


def make(root: Path) -> Path:
    for rel, body in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    return root


def test_version():
    assert __version__ == "2.0.0-a4"


# ---------------------------------------------------------------- 1) 0 returns to Actions from 3D; Home resets
@pytest.mark.asyncio
async def test_key_0_from_the_focused_3d_view_goes_to_actions_and_home_resets(tmp_path):
    from dirlume.view3d import View3D
    app = app_for(make(tmp_path / "t"))
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        tabs = app.main.query_one("#right", TabbedContent)
        await wait_for(pilot, lambda: str(tabs.active) == "tab-actions")
        app.main.query_one("#tree").focus()
        await pilot.press("1")
        await wait_for(pilot, lambda: str(tabs.active) == "tab-3d")
        v = app.main.query_one(View3D)
        v.focus()
        await pilot.pause(0.2)
        await pilot.press("plus", "plus")
        await pilot.pause(0.2)
        zoomed = v.cam.zoom
        assert zoomed != pytest.approx(1.0)
        await pilot.press("0")
        await wait_for(pilot, lambda: str(tabs.active) == "tab-actions")
        assert v.cam.zoom == pytest.approx(zoomed)                     # 0 no longer resets the camera
        app.main.query_one("#tree").focus()
        await pilot.press("1")
        await wait_for(pilot, lambda: str(tabs.active) == "tab-3d")
        v.focus()
        await pilot.press("home")
        await pilot.pause(0.2)
        assert v.cam.zoom == pytest.approx(1.0)                        # Home resets
    from dirlume import tui, view3d
    assert "Home reset" in tui.MOUSE_3D and "Home reset" in (view3d.View3D.__doc__ or "")


# ---------------------------------------------------------------- 2) Actions at 80x24: all six steps, next in view
@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 45)])
async def test_actions_tab_shows_every_step_at_small_and_large_sizes(tmp_path, size):
    from dirlume import layout
    app = app_for(make(tmp_path / "t"))
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        tabs = app.main.query_one("#right", TabbedContent)
        await wait_for(pilot, lambda: str(tabs.active) == "tab-actions")
        await pilot.pause(1.2)
        box = app.main.query_one("#actions")
        assert box.has_class("-compact") == (size == (80, 24))
        view = box.region
        for n in range(1, 7):
            b = app.main.query_one(f"#act-{n}", layout.Button)
            assert view.contains_region(b.region), (size, n, b.region, view)        # every step visible, none clipped
        if size == (80, 24):
            assert {app.main.query_one(f"#act-{n}").region.height for n in range(1, 7)} == {1}


# ---------------------------------------------------------------- 3) Tidy dialog at 80x24 starts at the top, buttons visible
@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 45)])
async def test_tidy_dialog_fits_and_starts_at_the_names_header(tmp_path, size):
    from dirlume.layout import Section
    from dirlume.tui_tidy import TidyDialog
    app = app_for(make(tmp_path / "t"))
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_tidy()
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        await pilot.pause(0.6)
        scr = app.screen
        dlg = scr.query_one(".dialog")
        assert dlg.region.y >= 1 and dlg.region.bottom <= size[1] - 1                 # the whole frame is on screen
        body = scr.query_one("#t-body")
        assert body.scroll_y == 0
        names = next(s for s in scr.query(Section) if "Names" in str(getattr(s, "border_title", "")))
        assert body.region.contains_region(names.region.intersection(body.region)) and names.region.y >= body.region.y
        for bid in ("ok", "cancel"):
            b = scr.query_one(f"#{bid}")
            assert dlg.region.contains_region(b.region)                                 # the action row is visible
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
        import frame_scan
        import tui_capture
        assert frame_scan.scan_text(tui_capture.screen_text(app)) == [], (body.size, body.virtual_size)  # no cut box


# ---------------------------------------------------------------- 4) .obsidian is never scanned
def test_obsidian_vault_settings_are_never_scanned_even_with_hidden_on(tmp_path):
    from dirlume.ops import Tracker
    from dirlume.scan import DEFAULT_SKIP_DIRS, NEVER_SCAN, ScanConfig, scan
    root = make(tmp_path / "vault")
    (root / ".obsidian" / "plugins").mkdir(parents=True)
    (root / ".obsidian" / "workspace.json").write_text('{"synthetic": true}')
    (root / ".obsidian" / "plugins" / "p.md").write_text("synthetic plugin note")
    (root / ".hidden-notes").mkdir()
    (root / ".hidden-notes" / "n.md").write_text("synthetic")
    assert ".obsidian" in DEFAULT_SKIP_DIRS and ".obsidian" in NEVER_SCAN
    for cfg in (ScanConfig(), ScanConfig(include_hidden=True), ScanConfig(include_hidden=True, skip_dirs=[".git"]),
                ScanConfig(include_hidden=True, skip_dirs=[], include_own=True)):
        tr = Tracker()
        rels = {f.rel for f in scan(root, cfg, tracker=tr).files}
        assert not any(r.startswith(".obsidian") for r in rels), (cfg, rels)
        assert not any(".obsidian" in e.msg for e in tr.log_entries)               # never extracted either
        if cfg.include_hidden:
            assert ".hidden-notes/n.md" in rels                                     # other hidden folders still scan


# ---------------------------------------------------------------- 5) Edit dialog never flush against the Review buttons
@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(140, 40), (140, 45), (80, 24), (200, 50)])
async def test_edit_dialog_over_review_leaves_the_button_rows_alone(tmp_path, size):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import frame_scan
    import tui_capture

    from dirlume.tidy import TidyConfig, tidy_scan
    from dirlume.tui_review import EditItemDialog, ReviewScreen
    root = make(tmp_path / "t")
    tidy_scan(root, TidyConfig()).save()
    app = app_for(root)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        await pilot.pause(0.3)
        rv = app.screen
        await pilot.press("e")
        await wait_for(pilot, lambda: isinstance(app.screen, EditItemDialog))
        await pilot.pause(0.4)
        dlg = app.screen.query_one(".dialog")
        rows = [r for r in rv.query("ButtonRow") if r.display]
        assert (rows and dlg.region.bottom <= min(r.region.y for r in rows)) or size == (80, 24)
        assert frame_scan.scan_text(tui_capture.screen_text(app)) == []


# ---------------------------------------------------------------- 6) every View tab label is whole and visible
@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 40), (200, 50)])
async def test_every_view_tab_label_is_visible(tmp_path, size):
    from textual.widgets import Tabs

    from dirlume.tui import TAB_SHORT, TABS
    app = app_for(make(tmp_path / "t"))
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.pause(1.0)
        tabbed = app.main.query_one("#right", TabbedContent)
        bar = tabbed.query_one(Tabs).region
        labels = []
        for tid, name in TABS:
            tab = tabbed.get_tab(tid)
            assert bar.contains_region(tab.region), (size, tid, tab.region, bar)        # whole tab on screen
            labels.append(str(tab.label))
            assert str(tab.label) in (name, TAB_SHORT[tid])
        if size[0] >= 140:
            assert labels == [n for _t, n in TABS]                                       # full names at 140+
        assert len(set(labels)) == len(TABS)
