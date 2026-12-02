"""TUI: menubar, HUD, activity panel, first-run model picker, strategies after scan, naming screen with live
preview, duplicates, search, cancel, and settings persistence."""
import pytest
from fakellm import FakeLLM
from textual.widgets import Button, DataTable, Input, OptionList, Select, Static

from dirlume.menubar import MenuBar, MenuScreen
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tui import DirlumeApp, DupesScreen, ModelPicker, NamingScreen, StrategyScreen
from dirlume.workspace import Workspace

pytestmark = pytest.mark.asyncio
BRAILLE = Graphics("braille", "test", None, (10, 20))


async def wait_for(pilot, cond, timeout=15):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return True
    raise AssertionError("condition not met")


def settings(first_run=False, strategies=False) -> Settings:
    st = Settings()
    st.data["model_chosen"] = not first_run
    st.data["view"]["strategies_after_scan"] = strategies
    st.data["view"]["actions_after_scan"] = False   # 1.6.8: these tests start on the 3D tab
    st.save()
    return st


def app_for(root, **kw):
    st = kw.pop("settings", None) or settings()
    return DirlumeApp(Workspace(root), graphics=BRAILLE, settings=st, **kw)


async def scanned(pilot, app):
    await wait_for(pilot, lambda: app.ws.tree is not None and app.ws.strategies)
    await pilot.pause(0.2)


async def test_menubar_every_menu_opens_and_runs(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        bar = app.main.query_one(MenuBar)
        titles = [m.title for m in bar.menus]
        assert titles == ["File", "Edit", "View", "Organize", "Naming", "Tools", "History", "Models", "Themes", "Help"]
        assert len({m.hotkey for m in bar.menus}) == len(bar.menus)  # unique alt+letter
        for i, m in enumerate(bar.menus):
            await pilot.press(f"alt+{m.hotkey}")
            await pilot.pause(0.1)
            assert isinstance(app.screen, MenuScreen) and app.screen.index == i
            assert app.screen.query_one(OptionList).option_count > 0
            await pilot.press("escape")
            await pilot.pause(0.05)
            assert app.screen is app.main
        # F10 opens the first menu, right arrow moves to the next one
        await pilot.press("f10")
        await pilot.pause(0.1)
        await pilot.press("right")
        await pilot.pause(0.2)
        assert isinstance(app.screen, MenuScreen) and app.screen.index == 1
        await pilot.press("escape")
        # click on the menubar title opens it; choosing an item runs its action
        await pilot.pause(0.1)
        x = bar.spans[8][0] + 1  # Themes
        await pilot.click(MenuBar, offset=(x, 0))
        await pilot.pause(0.2)
        assert isinstance(app.screen, MenuScreen) and app.screen.index == 8
        ol = app.screen.query_one(OptionList)
        idx = next(i for i, it in enumerate(app.screen.items) if it.action == "set_theme('nord')")
        ol.highlighted = sum(1 for it in app.screen.items[:idx] if not it.is_separator)
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.theme == "nord")
        assert Settings().get("theme") == "nord"


async def test_hud_and_activity(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        await pilot.press("p")
        await wait_for(pilot, lambda: app.ws.proposals)
        await pilot.pause(0.6)
        hud = str(app.main.query_one("#hud", Static).render())
        for label in ("SERVER", "MODEL", "RAM", "METHOD", "NAMING", "THEME", "APPLY", "PROPOSAL", "PENDING", "OP"):
            assert label in hud, label
        f = app.hud_fields()
        assert f["model"] == "rules only" and f["theme"] == "HUDdy" and "changes" in f["pending"]
        act = str(app.main.query_one("#activity", Static).render())
        assert "scan" in act.lower() or "propos" in act.lower()
        assert app.main.query_one("#activity").display
        await pilot.press("A")
        await pilot.pause(0.1)
        assert not app.main.query_one("#activity").display
        assert Settings().get("view.activity") is False
        assert not app.main.query("Footer")  # euporie style: menubar + HUD, no footer


async def test_first_run_model_picker_with_fake_server(small_tree, monkeypatch):
    fake = FakeLLM()
    monkeypatch.setenv("OLLAMA_HOST", fake.url)
    try:
        st = settings(first_run=True)
        app = app_for(small_tree, settings=st)
        async with app.run_test(size=(160, 48)) as pilot:
            await wait_for(pilot, lambda: isinstance(app.screen, ModelPicker))
            assert app.ws.tree is None  # picker comes before scanning
            picker = app.screen
            await wait_for(pilot, lambda: picker.found)
            table = picker.query_one("#models", DataTable)
            assert table.row_count == 3
            rec = next(m for m in picker.found if m.recommended)
            assert rec.id == "qwen2.5:7b-instruct"
            assert picker.found[table.cursor_row].id == rec.id
            await pilot.click("#use")
            await wait_for(pilot, lambda: app.ws.tree is not None)
            assert app.ws.llm.model == "qwen2.5:7b-instruct" and app.ws.llm.active
            saved = Settings()
            assert saved.get("model_chosen") and saved.get("llm.model") == "qwen2.5:7b-instruct"
            assert "fits" in app.hud_fields()["ram"]
    finally:
        fake.close()


async def test_first_run_rules_only(small_tree):
    app = app_for(small_tree, settings=settings(first_run=True))
    async with app.run_test(size=(160, 48)) as pilot:
        await wait_for(pilot, lambda: isinstance(app.screen, ModelPicker))
        await wait_for(pilot, lambda: "Servers" in str(app.screen.query_one("#servers", Static).render()))
        await pilot.click("#rules")
        await wait_for(pilot, lambda: app.ws.tree is not None)
        assert not app.ws.llm.active and Settings().get("llm.rules_only") is True


async def test_strategies_shown_after_scan_and_used(small_tree):
    app = app_for(small_tree, settings=settings(strategies=True))
    async with app.run_test(size=(160, 48)) as pilot:
        await wait_for(pilot, lambda: isinstance(app.screen, StrategyScreen))
        t = app.screen.query_one("#strat", DataTable)
        assert t.row_count == len(app.ws.strategies) >= 10
        first = app.ws.strategies[0]
        await pilot.click("#use")
        await wait_for(pilot, lambda: app.ws.proposals)
        from dirlume.proposal import Spec
        assert app.ws.get().spec == Spec.parse(first.spec)


async def test_naming_screen_live_preview_and_apply(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 50)) as pilot:
        await scanned(pilot, app)
        await pilot.press("p")
        await wait_for(pilot, lambda: app.ws.proposals)
        await pilot.press("c")
        await wait_for(pilot, lambda: isinstance(app.screen, NamingScreen))
        scr = app.screen
        scr.query_one("#preset", Select).value = "name-version-date"
        await pilot.pause(0.2)
        scr.query_one("#version", Select).value = "v001"
        await pilot.pause(0.2)
        prev = scr.query_one("#naming-preview", DataTable)
        cells = " ".join(str(prev.get_row_at(i)) for i in range(prev.row_count))
        assert "meeting-minutes_2026-09-01.md" in cells
        scr.query_one("#template", Input).value = "{date}_{name}"
        await pilot.pause(0.2)
        await pilot.click("#ok")
        await wait_for(pilot, lambda: app.ws.naming.template == "{name}_{date}")   # 1.3: a typed date prefix becomes a suffix
        assert not app.ws.naming_auto
        assert Settings().get("naming.template") == "{name}_{date}"


async def test_dupes_search_and_cancel(small_tree):
    (small_tree / "dup.txt").write_text("random notes")
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        await pilot.press("D")
        await wait_for(pilot, lambda: isinstance(app.screen, DupesScreen))
        assert app.screen.query_one("#dupes", DataTable).row_count == 1
        assert not app.screen.query_one("#merge", Button).disabled
        await pilot.press("escape")
        await pilot.pause(0.1)
        await pilot.press("slash")
        await pilot.pause(0.1)
        inp = app.main.query_one("#search-input", Input)
        inp.value = "ext:md"
        inp.focus()
        await pilot.press("enter")
        await pilot.pause(0.2)
        assert app.main.query_one("#search-results", DataTable).row_count == 2
        # cancel with nothing running is harmless
        app.main.query_one("#view3d").focus()
        await pilot.press("ctrl+g")
        await pilot.pause(0.1)
        assert app._exception is None
