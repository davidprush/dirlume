"""End-to-end TUI tests driven through Textual's pilot: every key on the main screen, every dialog,
the 3D view (keys, mouse, selection -> edit), themes, sessions, apply/undo and the web toggle."""
import json
import urllib.request

import pytest
from textual.widgets import DataTable, DirectoryTree, Input, OptionList, TabbedContent

from dirlume import themes
from dirlume.proposal import Spec
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tui import ApplyDialog, Choose, DirlumeApp, OpenFolder, Prompt, ScanSettings, TextDialog
from dirlume.view3d import View3D
from dirlume.workspace import Workspace

pytestmark = pytest.mark.asyncio
BRAILLE = Graphics("braille", "test", None, (10, 20))


@pytest.fixture(autouse=True)
def cfg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir(exist_ok=True)
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.data["view"]["actions_after_scan"] = False   # 1.6.8: these tests start on the 3D tab
    st.save()


async def wait_for(pilot, cond, timeout=10):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return True
    raise AssertionError("condition not met")


def make_app(ws, **kw):
    return DirlumeApp(ws, graphics=kw.pop("graphics", BRAILLE), **kw)


async def ready(pilot, app):
    await wait_for(pilot, lambda: app.main is not None and app.main.is_mounted and app.screen is app.main)
    await pilot.pause()


def prepared(tree, specs=None):
    ws = Workspace(tree)
    ws.scan()
    ws.propose(specs)
    return ws


async def test_scan_propose_navigate(small_tree):
    ws = Workspace(small_tree)
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await wait_for(pilot, lambda: ws.tree is not None)
        assert app.theme == "huddy"   # 2.0.0-a3 default
        await pilot.press("p")
        assert len(ws.proposals) == 11 and app.view == "proposal"
        first = ws.selected
        await pilot.press("n")
        assert ws.selected != first
        await pilot.press("N")
        assert ws.selected == first
        await pilot.press("v")
        assert app.view == "current"
        await pilot.press("v")
        assert app.view == "proposal"
        old_ids = [p.id for p in ws.proposals]
        await pilot.press("s")
        await wait_for(pilot, lambda: ws.proposals and [p.id for p in ws.proposals] != old_ids)
        assert app.view == "proposal"
        assert app._exception is None


async def test_tab_keys_and_help(small_tree):
    app = make_app(prepared(small_tree))
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        tabs = app.main.query_one("#right", TabbedContent)
        for key, tab in zip("123456789", ["tab-3d", "tab-graph", "tab-details", "tab-compare", "tab-preview", "tab-strategies",
                                         "tab-insights", "tab-search", "tab-log"], strict=True):
            app.main.query_one(View3D).focus()
            await pilot.press(key)
            await pilot.pause()
            assert tabs.active == tab, key
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, TextDialog)
        # main-screen keys must not fire inside a dialog
        before = app.theme
        await pilot.press("t")
        assert app.theme == before
        await pilot.press("escape")
        await pilot.pause()
        assert app.screen is app.main


async def test_every_theme_applies_everywhere(small_tree):
    ws = prepared(small_tree)
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        assert set(app.available_themes) == set(themes.NAMES) and len(themes.NAMES) == 23
        seen = []
        for _ in range(len(themes.NAMES)):
            await pilot.press("t")
            await pilot.pause()
            seen.append(app.theme)
            v = app.main.query_one(View3D)
            assert v.palette.id == app.theme
            assert ws.theme == app.theme
            assert app.current_theme.name == app.theme
            assert app.current_theme.background.lower() == themes.get(app.theme).background.lower()
        assert sorted(seen) == sorted(themes.NAMES)
        assert app.theme == "huddy"  # cycled all the way round (2.0.0-a3 default)
        await pilot.press("T")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        app.screen.dismiss("solarized-light")
        await pilot.pause()
        assert app.theme == "solarized-light" and themes.load_theme() == "solarized-light"
        # palette command offers only Dirlume themes
        titles = [c.title for c in app.get_system_commands(app.screen)]
        assert "Change theme" in titles


async def test_rename_via_modal(small_tree):
    ws = prepared(small_tree, [Spec("para")])
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        app.view = "proposal"
        app.refresh_all()
        await pilot.pause()
        tree = app.main.query_one("#tree")
        tree.focus()
        node = next(n for n in tree.root.children if n.data and n.data[0] == "dir")
        tree.move_cursor(node)
        await pilot.pause()
        old = node.data[1]
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, Prompt)
        app.screen.query_one(Input).value = "Renamed"
        await pilot.press("enter")
        await pilot.pause()
        assert any(t.startswith("Renamed/") for t in ws.get().targets.values())
        assert not any(t.startswith(old + "/") for t in ws.get().targets.values())


async def test_3d_keys_mouse_and_edit_from_3d(small_tree):
    ws = prepared(small_tree, [Spec("para")])
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        app.view = "proposal"
        app.refresh_all()
        await pilot.press("1")
        v = app.main.query_one(View3D)
        await wait_for(pilot, lambda: v.render_count > 0)
        cam0 = (v.cam.yaw, v.cam.pitch, v.cam.zoom)
        for key in ("left", "right", "up", "down", "shift+left", "shift+up", "plus", "minus", "equals_sign", "underscore"):
            await pilot.press(key)
        await pilot.pause()
        assert (v.cam.yaw, v.cam.pitch) != cam0[:2] or v.cam.pan_x or v.cam.pan_y
        await pilot.press("home")   # 1.6.9: reset moved from 0 to Home
        await pilot.pause()
        assert v.cam.zoom == pytest.approx(1.0)
        n0 = v.render_count
        await pilot.press("space")
        await pilot.pause(0.4)
        await pilot.press("space")
        assert v.render_count > n0 and v._spin is None
        # keyboard selection walks nodes; backspace goes to the parent
        await pilot.press("right_square_bracket")
        await pilot.press("right_square_bracket")
        await pilot.pause()
        assert app.selection is not None
        await pilot.press("backspace")
        await pilot.pause()
        # select a folder in 3D and expand it
        dir_i = next(i for i, n in enumerate(v.scene.nodes) if n.kind == "dir")
        v._select(dir_i)
        await pilot.pause()
        assert app.selection == ("dir", v.scene.nodes[dir_i].key)
        await pilot.press("enter")
        await pilot.pause()
        assert v.scene.nodes[v.selected].key in v.expanded
        # rename the 3D selection
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, Prompt)
        app.screen.query_one(Input).value = "From3D"
        await pilot.press("enter")
        await pilot.pause()
        assert any(t.startswith("From3D/") or "/From3D/" in t for t in ws.get().targets.values())
        # select a file in 3D and move it
        app.view = "proposal"
        app.refresh_all()
        await pilot.pause()
        f_i = next(i for i, n in enumerate(v.scene.nodes) if n.kind == "file") if any(
            n.kind == "file" for n in v.scene.nodes) else None
        assert f_i is not None
        v._select(f_i)
        await pilot.pause()
        fid = app.selection[1]
        await pilot.press("m")
        await pilot.pause()
        app.screen.query_one(Input).value = "Moved/Here"
        await pilot.press("enter")
        await pilot.pause()
        assert ws.get().targets[fid].startswith("Moved/Here/")
        # re-bucket the same file
        await pilot.press("b")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        app.screen.dismiss("Archives")
        await pilot.pause()
        assert ws.get().targets[fid].startswith("Archives/")
        # mouse: drag rotates, wheel zooms, click picks
        yaw = v.cam.yaw
        await pilot.mouse_down(v, offset=(40, 10))
        await pilot.hover(v, offset=(50, 12))
        await pilot.mouse_up(v, offset=(50, 12))
        assert v.cam.yaw != yaw
        z = v.cam.zoom
        from textual.events import MouseScrollUp
        v.post_message(MouseScrollUp(v, 40, 10, 0, 0, 0, False, False, False))
        await pilot.pause()
        assert v.cam.zoom != z
        await pilot.press("home")
        await pilot.pause()
        v.redraw()
        px, py, _ = v.scene._proj[0]
        W, H = v.scene._wh
        w, h = v.size.width, v.size.height - 1
        v.selected = None
        await pilot.click(v, offset=(int(px / W * w), int(py / H * h)))
        await pilot.pause()
        assert v.selected is not None
        await pilot.press("g")  # no pixel graphics here: warns, stays braille
        await pilot.pause()
        assert v.mode == "braille" and app._exception is None


async def test_3d_pixel_graphics_are_drawn_in_braille(small_tree):
    # 1.7.5: no pixel images in the 3D pane: a Kitty-capable terminal still gets the Braille cells (as in 1.6.4)
    pytest.importorskip("textual_image")
    from textual_image.widget import HalfcellImage
    ws = prepared(small_tree)
    app = make_app(ws, graphics=Graphics("kitty", "test", HalfcellImage, (10, 20)))
    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app)
        await pilot.press("1")
        v = app.main.query_one(View3D)
        await wait_for(pilot, lambda: v.render_count > 0)
        assert v.mode == "braille" and not app.main.query("#v3d-image")
        await pilot.press("g")
        await pilot.pause()
        assert v.mode == "braille"


async def test_apply_dialog_inplace_and_undo(small_tree):
    ws = prepared(small_tree, [Spec("type")])
    before = sorted(f.rel for f in ws.tree.files)
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("a")
        await pilot.pause()
        assert isinstance(app.screen, ApplyDialog)
        await pilot.click("#inplace")
        await wait_for(pilot, lambda: any(f.rel.startswith("Documents/") for f in (ws.tree.files if ws.tree else [])))
        await pilot.press("u")
        await wait_for(pilot, lambda: sorted(f.rel for f in ws.tree.files) == before)


async def test_apply_copy_and_undo_pick(small_tree, tmp_path):
    ws = prepared(small_tree, [Spec("type")])
    before = sorted(f.rel for f in ws.tree.files)
    app = make_app(ws)
    dest = tmp_path / "copy-out"
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("a")
        await pilot.pause()
        app.screen.query_one("#dest", Input).value = str(dest)
        await pilot.click("#copy")
        await wait_for(pilot, lambda: dest.exists() and any(dest.rglob("*.txt")))
        assert sorted(f.rel for f in ws.tree.files) == before  # source untouched
        # now apply in place and undo via the picker
        await pilot.press("a")
        await pilot.pause()
        await pilot.click("#inplace")
        await wait_for(pilot, lambda: any(f.rel.startswith("Documents/") for f in (ws.tree.files if ws.tree else [])))
        await pilot.press("U")
        await pilot.pause()
        assert isinstance(app.screen, Choose)
        app.screen.query_one(OptionList).highlighted = 0
        await pilot.press("enter")
        await wait_for(pilot, lambda: sorted(f.rel for f in ws.tree.files) == before)


async def test_hybrid_builder_and_duplicate(small_tree):
    ws = prepared(small_tree)
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("h")
        await pilot.pause()
        app.screen.dismiss("para")
        await pilot.pause()
        app.screen.dismiss("johnny")
        await pilot.pause()
        app.screen.dismiss("Archives=chrono")
        await pilot.pause()
        assert ws.get().spec.method == "para" and ws.get().spec.inner == "johnny"
        assert ws.get().spec.overrides == {"Archives": "chrono"}
        n = len(ws.proposals)
        await pilot.press("d")
        await pilot.pause()
        assert len(ws.proposals) == n + 1 and ws.get().spec.method == "para"


async def test_compare_table_selects(small_tree):
    ws = prepared(small_tree)
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("4")
        table = app.main.query_one("#compare", DataTable)
        assert table.row_count == len(ws.proposals)
        table.focus()
        table.move_cursor(row=3)
        await pilot.press("enter")
        await pilot.pause()
        assert ws.selected == ws.proposals[3].id


async def test_scan_settings_dialog(small_tree):
    ws = prepared(small_tree)
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("S")
        await pilot.pause()
        assert isinstance(app.screen, ScanSettings)
        app.screen.query_one("#skip", Input).value = "Pictures"
        app.screen.query_one("#maxf", Input).value = "100"
        await pilot.click("#ok")
        await wait_for(pilot, lambda: ws.tree and not any(f.rel.startswith("Pictures/") for f in ws.tree.files))
        assert ws.scan_config.max_files == 100


async def test_llm_down_falls_back_to_rules(small_tree):
    from dirlume.llm import LLMConfig
    ws = prepared(small_tree)
    ws.llm = LLMConfig(provider="ollama", endpoint="http://127.0.0.1:9/v1", model="m")
    ws.llm.timeout = 1
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("l")  # server down -> rules fill the gaps, no crash
        await wait_for(pilot, lambda: any("LLM analysis" in e.msg or "reach" in e.msg for e in ws.ops.tail(50)), 20)
        assert app._exception is None
        assert all(fa.engine == "rules" for fa in ws.facts.values())


async def test_web_toggle_save_load(small_tree, tmp_path):
    ws = prepared(small_tree)
    app = make_app(ws, web_port=0)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("w")
        assert app.web is not None
        url = app.web.url
        # web theme change is picked up by the TUI
        req = urllib.request.Request(url + "api/theme", data=json.dumps({"theme": "nord"}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).close()
        await wait_for(pilot, lambda: app.theme == "nord")
        await pilot.press("w")
        assert app.web is None
        await pilot.press("ctrl+s")
        await pilot.pause()
        app.screen.query_one(Input).value = str(tmp_path / "s.json")
        await pilot.press("enter")
        await pilot.pause()
        assert (tmp_path / "s.json").exists()
        loaded = Workspace.load(tmp_path / "s.json")
        assert len(loaded.proposals) == len(ws.proposals) and loaded.theme == "nord"
        await pilot.press("ctrl+o")
        await pilot.pause()
        app.screen.query_one(Input).value = str(tmp_path / "s.json")
        await pilot.press("enter")
        await pilot.pause()
        assert app.ws is not ws and len(app.ws.proposals) == len(ws.proposals)


async def test_screenshot(small_tree, tmp_path):
    app = make_app(prepared(small_tree))
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        app.view = "proposal"
        app.refresh_all()
        await pilot.pause()
        path = app.save_screenshot(str(tmp_path / "shot.svg"))
        with open(path) as fh:
            assert fh.read().startswith("<svg")


async def test_open_folder_picker(small_tree, tmp_path):
    ws = Workspace(small_tree)
    app = make_app(ws)
    other = tmp_path / "other"
    (other / "x").mkdir(parents=True)
    (other / "x" / "a.txt").write_text("hello")
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await wait_for(pilot, lambda: ws.tree is not None)
        await pilot.press("o")
        await pilot.pause(0.5)
        assert isinstance(app.screen, OpenFolder)
        dt = app.screen.query_one(DirectoryTree)
        dt.focus()
        for key in ("down", "down", "up", "down"):
            await pilot.press(key)
            await pilot.pause(0.1)
        assert app._exception is None
        app.screen.query_one(Input).value = str(other)
        app.screen.query_one(Input).focus()
        await pilot.press("enter")
        await wait_for(pilot, lambda: ws.root == str(other.resolve()) and ws.tree and ws.tree.root == str(other.resolve()))
        assert [f.name for f in ws.tree.files] == ["a.txt"]


async def test_quit_key(small_tree):
    app = make_app(prepared(small_tree))
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        await pilot.press("q")
        await pilot.pause()
    assert app._exception is None


async def test_last_used_theme_is_remembered(small_tree):
    themes.save_theme("gruvbox")
    app = make_app(prepared(small_tree))
    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app)
        assert app.theme == "gruvbox"
    ws = prepared(small_tree)
    ws.theme = "catppuccin"  # a session's theme wins
    app = make_app(ws)
    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app)
        assert app.theme == "catppuccin"


async def test_3d_selection_moves_tree_cursor(small_tree):
    ws = prepared(small_tree, [Spec("para")])
    app = make_app(ws)
    async with app.run_test(size=(140, 45)) as pilot:
        await ready(pilot, app)
        app.view = "proposal"
        app.refresh_all()
        await pilot.pause()
        v = app.main.query_one(View3D)
        f_i = next(i for i, n in enumerate(v.scene.nodes) if n.kind == "file")
        v._select(f_i)
        await pilot.pause()
        tree = app.main.query_one("#tree")
        assert tree.cursor_node is not None and tree.cursor_node.data == ("file", v.scene.nodes[f_i].key[1:])
        assert app.selection == ("file", v.scene.nodes[f_i].key[1:])
