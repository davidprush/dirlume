"""1.6.4: dense layout — one-row buttons / inputs / selects, one action row per dialog, dialogs sized to their content,
checkbox state readable without colour, risky checkboxes off by default; colours still identical to 1.6.2."""
from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path

import pytest
import test_v163 as v163
from textual.app import App
from textual.widgets import Button, Checkbox, Input, Select

from dirlume import __version__, layout
from dirlume.layout import ButtonRow, Check, FitBody
from dirlume.tidy import TidyConfig
from dirlume.tui import ScanSettings, StrategyScreen
from dirlume.tui_tidy import SwapSettingsDialog, TidyDialog

ROOT = Path(__file__).resolve().parents[1]
tree = v163.tree
app_for, wait_for = v163.app_for, v163.wait_for
FRAME = 2 * layout.BORDER_W + 2 * layout.PAD_Y
RISKY_TIDY = ("t-trash", "t-perm", "t-sens-ai", "t-sens-ai-other", "t-titles", "t-stray")


def test_version():
    assert __version__.startswith(("1.6.", "1.7.", "2.0."))
    assert "version = \"2.0.0-a4\"" in (ROOT / "pyproject.toml").read_text()


def test_one_row_tokens():
    assert layout.BTN_H == 3 and layout.INPUT_H == 1   # 1.6.8: bordered buttons are 3 rows; and layout.SECTION_GAP == 0
    v = layout.tcss_variables()
    assert "$btn-h: 3;" in v and "$input-h: 1;" in v


def test_no_token_shadows_a_theme_variable():
    """1.6.4 dev finding: a token named BORDER became `$border` and shadowed the theme colour."""
    theme = set(App().get_css_variables())
    names = set(re.findall(r"^\$([a-z0-9-]+):", layout.tcss_variables(), re.M))
    assert not names & theme, names & theme


def test_colours_still_identical_vs_1_6_2():
    v163.test_colour_declarations_unchanged_vs_1_6_2()
    v163.test_theme_variables_identical_vs_1_6_2()
    v163.test_layout_tcss_uses_tokens_and_holds_no_colours()


# ---------------------------------------------------------------- checkboxes
@pytest.mark.asyncio
async def test_check_glyphs_readable_without_colour():
    assert (layout.CHECK_ON, layout.CHECK_OFF) == ("■", "□")   # 2.0.0-a3 template glyphs

    class A(App):
        def compose(self):
            yield Check("a", True, id="on")
            yield Check("b", False, id="off")

    app = A()
    async with app.run_test() as pilot:
        on, off = app.query_one("#on", Check), app.query_one("#off", Check)
        assert on._button.plain == "■" and off._button.plain == "□"
        on.value = False
        await pilot.pause()
        assert on._button.plain == "□"
        assert "▐" not in str(app.export_screenshot())


def test_every_dialog_checkbox_is_a_check():
    for p in (ROOT / "dirlume").glob("*.py"):
        if p.name != "layout.py":
            assert not re.search(r"(?<![\w.])Checkbox\(", p.read_text()), p.name


def test_tidy_config_risky_defaults_are_off():
    c = TidyConfig()
    assert (c.titles, c.stray, c.sensitive_ai, c.sensitive_ai_other) == (False, False, False, False)
    assert c.identical == "consolidate"
    assert c.stray_method == "names"            # no embedding model unless chosen


# ---------------------------------------------------------------- live dialogs
async def _open(app, pilot, opener, cls):
    opener()
    await wait_for(pilot, lambda: isinstance(app.screen, cls))
    await pilot.pause(0.4)
    return app.screen


def _action_rows_one_row(scr):
    rows = [r for r in scr.query(ButtonRow) if r.display and r.query(Button)]
    assert rows
    last = rows[-1]
    for r in rows:
        for b in r.query(Button):
            assert b.region.height == layout.BTN_H, (type(scr).__name__, b.id)   # 1.6.8: bordered, 3 rows
    btns = [b for b in last.query(Button) if b.display]
    assert len({b.region.y for b in btns}) == 1, "footer is one row"
    assert last.region.height == layout.BTN_H
    return last, btns


def _fits_content(scr):
    dlg = scr.query_one(".dialog")
    kids = [c for c in dlg.children if c.display]
    assert dlg.region.height == sum(c.outer_size.height for c in kids) + FRAME, type(scr).__name__
    for a, b in pairwise(kids):       # no blank row anywhere, incl. before the action row
        assert b.region.y == a.region.bottom, (type(scr).__name__, a, b)
    assert dlg.region.bottom <= scr.size.height - layout.MARGIN


@pytest.mark.asyncio
async def test_scan_settings_dense(tree):
    app = app_for(tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        scr = await _open(app, pilot, app.action_scan_settings, ScanSettings)
        last, _btns = _action_rows_one_row(scr)
        ok, cancel = scr.query_one("#ok", Button), scr.query_one("#cancel", Button)
        assert ok.region.y == cancel.region.y and cancel.region.right == last.content_region.right
        for i in scr.query(Input):
            assert i.region.height == 1
            lab = i.parent.query(".form-label")
            if lab:
                assert lab.first().region.y == i.region.y      # label in the left column, same row
        _fits_content(scr)
        assert scr.query_one(".dialog").region.height <= 21      # 1.6.8: +2 for the bordered button row
        assert scr.query_one("#hidden", Checkbox).value is False


@pytest.mark.asyncio
async def test_swap_settings_one_footer(tree):
    app = app_for(tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        scr = await _open(app, pilot, app.action_swap_settings, SwapSettingsDialog)
        _last, btns = _action_rows_one_row(scr)
        assert {b.id for b in btns} >= {"ok", "cancel"}
        _fits_content(scr)


@pytest.mark.asyncio
async def test_tidy_dense_one_row_select_and_risky_defaults(tree):
    app = app_for(tree)
    app.settings.data["tidy"] = {"identical": "permanent"}       # a remembered delete mode is never honoured
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        scr = await _open(app, pilot, app.action_tidy, TidyDialog)
        _last, btns = _action_rows_one_row(scr)
        assert btns[0].id == "ok" and btns[-1].id == "cancel" and btns[-1].region.x > btns[0].region.x
        for sel in scr.query(Select):
            if sel.display and sel.region.height:
                assert sel.region.height == 1
        for cid in RISKY_TIDY:
            assert scr.query_one(f"#{cid}", Checkbox).value is False, cid
        for cb in scr.query(Checkbox):
            assert isinstance(cb, Check) and cb._button.plain in ("■", "□")
        _fits_content(scr)
        assert scr.query_one(".dialog").region.height <= 25      # 1.6.8: +2 for the bordered button row


@pytest.mark.asyncio
async def test_strategies_table_does_not_stretch(tree):
    app = app_for(tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.press("k")
        await wait_for(pilot, lambda: isinstance(app.screen, StrategyScreen))
        await pilot.pause(0.5)
        scr = app.screen
        assert isinstance(scr, FitBody)
        table = scr.query_one("#strat")
        assert table.region.height <= table.row_count + 2       # header + rows (+ a scrollbar row at most)
        _action_rows_one_row(scr)
        _fits_content(scr)


@pytest.mark.asyncio
async def test_fit_body_caps_at_small_screens(tree):
    app = app_for(tree)
    async with app.run_test(size=(100, 24)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.press("k")
        await wait_for(pilot, lambda: isinstance(app.screen, StrategyScreen))
        await pilot.pause(0.5)
        scr = app.screen
        dlg = scr.query_one(".dialog")
        assert dlg.region.y >= layout.MARGIN and dlg.region.bottom <= 24 - layout.MARGIN
        _last, btns = _action_rows_one_row(scr)
        assert all(dlg.region.y < b.region.y < dlg.region.bottom for b in btns)   # the action row stays visible


@pytest.mark.asyncio
async def test_buttons_stay_visible_and_keep_theme_states(tree):
    app = app_for(tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        scr = await _open(app, pilot, app.action_scan_settings, ScanSettings)
        v = app.get_css_variables()
        ok, cancel = scr.query_one("#ok", Button), scr.query_one("#cancel", Button)
        # 1.7.0: outline buttons — theme background (transparent), role-coloured rounded border; hover changes the border
        assert ok.styles.background.a == 0 and cancel.styles.background.a == 0
        assert ok.styles.border_top[0] == "round" and ok.styles.border_top[1].hex.lower() == v["btn-primary-border"].lower()[:7]
        assert cancel.styles.border_top[1].hex.lower() == v["btn-dismiss-border"].lower()[:7]
        await pilot.hover("#cancel")
        await pilot.pause(0.2)
        assert cancel.styles.border_top[1].hex.lower() != v["btn-dismiss-border"].lower()[:7]      # hover visible
        cancel.focus()
        await pilot.pause(0.2)
        # 2.0.0-a3 (template Decision 3): focus is shown by the $primary border only, never bold
        assert "bold" not in str(cancel.styles.text_style)
        assert cancel.styles.border_top[1].hex.lower() == v["btn-dismiss-focus"].lower()[:7]
