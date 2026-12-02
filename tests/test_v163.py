"""1.6.3: layout-only pass — one tokens module, no literal spacing elsewhere, colours identical to 1.6.2."""
from __future__ import annotations

import json
import re
from itertools import pairwise
from pathlib import Path

import cssaudit
import pytest
from textual.app import App
from textual.widgets import Button, Checkbox, Input

from dirlume import __version__, layout
from dirlume.layout import ButtonRow, Section
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tui import DirlumeApp, ScanSettings
from dirlume.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "tests" / "data" / "colours_1_6_2.json").read_text())
BRAILLE = Graphics("braille", "test", None, (10, 20))
ALLOWED_LITERAL = re.compile(r"^(\$[a-z][a-z0-9-]*|0|auto|1fr|100%)$")


async def wait_for(pilot, cond, timeout=10):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return True
    raise AssertionError("condition not met")


def app_for(root):
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.data["theme"] = "github-dark"
    st.save()
    return DirlumeApp(Workspace(str(root)), graphics=BRAILLE, settings=st)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "t"
    for rel in ("Notes/Kickoff Notes 2024-03-01.md", "Photos/IMG_0001.jpg", "Docs/a b.txt", "Docs/c.txt"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x" * 20)
    return root


def test_version():
    assert __version__.startswith(("1.6.", "1.7.", "2.0."))
    assert "version = \"2.0.0-a4\"" in (ROOT / "pyproject.toml").read_text()


# ---------------------------------------------------------------- one tokens module
def test_tokens_are_named_and_exported_as_tcss_variables():
    for name in ("GAP", "PAD_X", "BTN_H", "SIDEBAR_W", "MARGIN", "ROW", "INPUT_H", "LABEL_W", "VALUE_W", "BTN_PAD"):
        assert isinstance(layout.TOKENS[name], int)
    assert (layout.GAP, layout.PAD_X, layout.BTN_H, layout.MARGIN, layout.ROW, layout.BTN_PAD) == (1, 1, layout.BTN_H, 1, 1, 1)       # BTN_H 3 in 1.6.3, 1 since 1.6.4
    assert 22 <= layout.SIDEBAR_W <= 26
    v = layout.tcss_variables()
    assert "$gap: 1;" in v and f"$btn-h: {layout.BTN_H};" in v and "$tree-w: 38%;" in v
    assert DirlumeApp.CSS.startswith(layout.tcss())       # every screen gets its sizes from the module


def test_no_literal_spacing_outside_the_layout_module():
    blocks = cssaudit.css_blocks()
    app_css = blocks.pop("tui:DirlumeApp.CSS")
    blocks["tui:DirlumeApp.CSS(colours)"] = app_css[len(layout.tcss()):]
    for where, css in blocks.items():
        for sel, prop, val in cssaudit.rules(css):
            assert not cssaudit.LAYOUT_PROPS.match(prop), f"{where}: {sel} {{ {prop}: {val} }} belongs in dirlume/layout.py"
            assert prop not in ("dock", "align", "content-align", "layout"), f"{where}: {sel} {prop}"


def test_layout_tcss_uses_tokens_and_holds_no_colours():
    css = layout.tcss()
    for sel, prop, val in cssaudit.rules(layout.GENERIC_TCSS + layout.app_tcss()):
        if cssaudit.LAYOUT_PROPS.match(prop):
            for part in val.split():
                assert ALLOWED_LITERAL.match(part), f"{sel} {{ {prop}: {val} }}: use a token, not {part}"
        if cssaudit.COLOUR_PROPS.match(prop):
            assert prop in ("border", "border-top", "border-bottom") and val == "none", f"layout TCSS must not colour anything: {sel} {prop}: {val}"
    assert "$" in css and "#" not in "".join(v for _s, _p, v in cssaudit.rules(css))   # no hex colours


def test_no_inline_literal_sizes_in_python():
    pat = re.compile(r"styles\.(width|height|padding|margin|min_width|max_width|min_height|max_height)\s*=\s*['\"]?\d")
    for f in (ROOT / "dirlume").glob("*.py"):
        if f.name == "layout.py":
            continue
        for n, line in enumerate(f.read_text().splitlines(), 1):
            assert not pat.search(line), f"{f.name}:{n}: {line.strip()}"


def test_dialog_screens_listed_in_layout_exist():
    import dirlume.tui as t
    import dirlume.tui_partition as tp
    import dirlume.tui_review as tr
    import dirlume.tui_tidy as tt
    names = {n for m in (t, tp, tr, tt) for n, o in vars(m).items() if isinstance(o, type) and o.__module__ == m.__name__
             and "Screen" in [b.__name__ for b in o.__mro__] and n not in ("MainScreen",)}
    assert names == set(layout.DIALOG_SCREENS)


# ---------------------------------------------------------------- colours unchanged vs 1.6.2
def test_colour_declarations_unchanged_vs_1_6_2():
    now = [tuple(x) for x in cssaudit.colour_decls(buttons=False)]   # 1.6.7: button roles/states are the one exception
    before = [tuple(x) for x in BASE["colour_decls"]]
    missing = [d for d in before if d not in now]
    assert not missing, f"1.6.2 colour declarations lost or changed: {missing}"
    used = {(p.split("-")[0], c) for _s, p, c in before}
    for sel, prop, colour in now:
        if (sel, prop, colour) not in before:     # a new pane may only reuse an existing colour of the same kind
            if colour == "$pane-fallback":         # 2.0.0-a3: template §6.4 256/16-colour pane border (App.-cfb only)
                continue
            assert (prop.split("-")[0], colour) in used, f"new colour {sel} {prop}: {colour}"


A3_CHANGED = {"github-dark", "huddy"}   # 2.0.0-a3: GitHub Dark unified, HUDdy new (both checked in test_v200a3)


def test_theme_variables_identical_vs_1_6_2():
    now = {k: v for k, v in cssaudit.theme_variables().items() if k not in A3_CHANGED}
    assert now == {k: v for k, v in BASE["themes"].items() if k not in A3_CHANGED}
    from dirlume import themes
    for tid, resolved in BASE["resolved"].items():
        if tid not in A3_CHANGED:
            now_css, base_css = cssaudit.resolved_theme_css(tid), dict(resolved)
            p = themes.BY_ID[tid]
            if p.dark and themes.contrast(p.background, p.primary) >= 4.5:   # 2.0.0-a4 §2.5: explicit selection colours
                now_css = {k: v for k, v in now_css.items() if not k.startswith("block-cursor-")}
                base_css = {k: v for k, v in base_css.items() if not k.startswith("block-cursor-")}
            assert now_css == base_css, tid


# ---------------------------------------------------------------- reusable widgets
class Bar(App):
    CSS = layout.tcss()

    def compose(self):
        with ButtonRow(id="bar"):
            for label in ("Save", "Save and rescan", "Rules only (n)", "Add server… (a)", "Cancel"):
                yield Button(label)
        with ButtonRow(id="foot", classes="-end"):
            yield Button("Close")
        yield Section("Options", Checkbox("one", id="c1"), Checkbox("two", id="c2"), id="sec")


@pytest.mark.asyncio
async def test_button_row_wraps_like_a_toolbar_with_one_gap_and_one_height():
    app = Bar()
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.pause()
        bs = list(app.query_one("#bar").query(Button))
        assert {b.region.height for b in bs} == {layout.BTN_H}
        assert len({b.region.y for b in bs}) >= 2                     # wrapped
        row0 = [b for b in bs if b.region.y == bs[0].region.y]
        for a, b in pairwise(row0):
            assert b.region.x - a.region.right == layout.GAP
        save = bs[0]
        assert save.region.width == len("Save") + 2 * layout.BTN_PAD   # compact: 1 cell each side
        close = app.query_one("#foot").query_one(Button)
        assert close.region.right == app.query_one("#foot").region.right   # footer row is right-aligned
        sec = app.query_one("#sec", Section)
        assert app.query_one("#c1").region.height == layout.ROW
        sec.action_toggle_section()       # 1.6.5: the header is the section box's own top border (SectionHeader = Section)
        await pilot.pause()
        assert sec.collapsed and (not app.query_one("#c1").display or app.query_one("#c1").region.height == 0)
        assert "▸ Options" in str(sec.border_title)


# ---------------------------------------------------------------- screens
@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 45)])
async def test_dialogs_keep_a_one_cell_outer_margin(tree, size):
    from dirlume.tui_tidy import TidyDialog
    app = app_for(tree)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.press("z")
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        await pilot.pause(0.2)
        box = app.screen.query_one(".dialog").region
        assert box.x >= layout.MARGIN and box.right <= size[0] - layout.MARGIN     # 1.6.8: DIALOG_MARGIN_X (2) left/right
        assert box.y >= layout.MARGIN and box.bottom <= size[1] - layout.MARGIN
        if size[0] < layout.DIALOG_W + 2:
            assert box.x == layout.DIALOG_MARGIN_X and box.right == size[0] - layout.DIALOG_MARGIN_X
        content = app.screen.query_one(".dialog").scrollable_content_region
        assert app.screen.query_one("#cancel", Button).region.right == content.right    # right-aligned footer


@pytest.mark.asyncio
async def test_settings_form_rows_label_and_value_on_one_line(tree):
    app = app_for(tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_scan_settings()
        await wait_for(pilot, lambda: isinstance(app.screen, ScanSettings))
        await pilot.pause(0.2)
        scr = app.screen
        maxf = scr.query_one("#maxf", Input)
        label = maxf.parent.query_one(".form-label")
        assert label.region.y == maxf.region.y and label.region.width == layout.LABEL_W
        assert maxf.region.width == layout.VALUE_W and maxf.region.height == layout.INPUT_H
        boxes = [scr.query_one(f"#{i}", Checkbox) for i in ("hidden", "content", "cache")]
        assert [b.region.height for b in boxes] == [layout.ROW] * 3
        assert [b.region.y for b in boxes] == list(range(boxes[0].region.y, boxes[0].region.y + 3))   # tightly stacked
        ok, cancel = scr.query_one("#ok", Button), scr.query_one("#cancel", Button)
        assert scr.query_one("#scan-msg").region.y < ok.region.y == cancel.region.y      # 1.6.4: status, then ONE action row
        assert cancel.region.x > ok.region.x


@pytest.mark.asyncio
async def test_main_panes_titled_with_badges_and_gap(tree):
    app = app_for(tree)
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        left, right = app.main.query_one("#left"), app.main.query_one("#right")
        await wait_for(pilot, lambda: bool(left.border_subtitle))
        assert left.border_title == "Folder" and right.border_title == "View"
        assert left.border_subtitle.endswith("files") and right.border_subtitle
        assert right.region.x - left.region.right == layout.GAP
        assert left.region.width >= layout.SIDEBAR_W


@pytest.mark.asyncio
@pytest.mark.parametrize("width", [80, 100, 120, 160, 200])
async def test_menus_fit_every_width_without_wrap_or_return_glyph(tree, width):
    app = app_for(tree)
    async with app.run_test(size=(width, 40)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        bar = app.main.query_one("MenuBar").render()
        assert bar.plain.rstrip().endswith("Help") and bar.cell_len <= width     # every title fits (the brand gives way first)
        for i in range(len(app.menus)):
            app.open_menu(i)
            await pilot.pause(0.1)
            scr = app.screen
            box, ol = scr.query_one("#dropdown").region, scr.query_one("#menu-list")
            rows = scr.rows()
            assert box.right <= width
            assert max(r.cell_len for r in rows if r is not None) <= ol.content_region.width
            assert ol.virtual_size.height == len(rows)            # one line per row: nothing wrapped
            assert not any(r is None for r in (rows[0], rows[-1]))
            assert all(not (a is None and b is None) for a, b in pairwise(rows))
            text = "".join(str(r) for r in rows if r is not None)
            assert "\u23ce" not in text and "\u21b5" not in text
            await pilot.press("escape")
            await pilot.pause(0.05)
