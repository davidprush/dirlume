"""2.0.0-a4 + HUDdy Slate (Ops Brief S24 §2, approved by David): an OPT-IN alternate theme (id ``slate``), hidden until active
exactly as in SSHush 1.1.3. HUDdy stays the default; the 23 default palettes and every list they appear in are identical to
2.0.0-a4: the golden table (``tests/fixtures/golden_a4_palettes.json``) was computed from the 2.0.0-a4 code (a fingerprint of each
palette's to_dict, Textual theme, variables, button tokens and 256/16-colour roles). Synthetic data only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from test_snapshots import _ready, snap_tree  # noqa: F401  (snap_tree is a fixture)
from test_v163 import BRAILLE, app_for, wait_for
from test_v200a3 import _chip, _colours
from textual.app import App, ComposeResult
from textual.widgets import DataTable, OptionList, Tab, Tabs

from dirlume import __version__, cli, layout, themes
from dirlume.menubar import MenuBar, MenuScreen
from dirlume.settings import Settings
from dirlume.tui import Choose, DirlumeApp
from dirlume.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "golden_a4_palettes.json").read_text())

SLATE = dict(background="#090e18", surface="#10192b", panel="#16233c", foreground="#d9e4f1", muted="#7d93ad",
             primary="#78c8dc", secondary="#93a8bf", accent="#78c8dc", success="#3dffa8", warning="#ffb547", error="#ff5470")
SLATE_BRANCHES = ("#78c8dc", "#3dffa8", "#ffb547", "#ff5470", "#93a8bf", "#7d93ad", "#a0d8e6", "#64d2ff")
# Ops Brief S24 §2 pairs (text, on, minimum): body / ink-high / text-on-accent AAA, the rest AA
PAIRS = [
    ("#d9e4f1", "#090e18", 7.0), ("#d9e4f1", "#10192b", 7.0), ("#d9e4f1", "#16233c", 7.0), ("#e2ebf6", "#090e18", 7.0),
    ("#7d93ad", "#090e18", 4.5), ("#7d93ad", "#10192b", 4.5), ("#7d93ad", "#16233c", 4.5), ("#93a8bf", "#090e18", 4.5),
    ("#78c8dc", "#090e18", 7.0), ("#78c8dc", "#10192b", 4.5), ("#78c8dc", "#16233c", 4.5), ("#a0d8e6", "#090e18", 7.0),
    ("#3dffa8", "#10192b", 7.0), ("#ffb547", "#10192b", 7.0), ("#ff5470", "#10192b", 4.5),
    ("#090e18", "#78c8dc", 7.0), ("#d9e4f1", "#1a2a3d", 7.0),
]


def _fp(p: themes.Palette) -> str:
    t = p.textual()
    d = {
        "palette": p.to_dict(),
        "textual": {k: str(v) for k, v in vars(t).items() if isinstance(v, (str, bool, type(None)))},
        "variables": {k: str(v) for k, v in sorted(t.variables.items())},
        "buttons": layout.button_tokens(p),
        "fb256": themes.fallback_colours(p.id, "256"),
        "fb16": themes.fallback_colours(p.id, "standard"),
        "pane_fallback": themes.pane_fallback(p),
    }
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- the palette
def test_version_unchanged_by_slate():
    assert __version__ == "2.0.0-a4" and 'version = "2.0.0-a4"' in (ROOT / "pyproject.toml").read_text()


def test_slate_tokens_are_the_brief_values():
    p = themes.ALL_BY_ID["slate"]
    assert (p.id, p.name, p.dark) == ("slate", "HUDdy Slate", True)
    for role, value in SLATE.items():
        assert getattr(p, role) == value, role
    assert p.branches == SLATE_BRANCHES
    assert themes.get("slate") is p and themes.canonical("slate") == "slate" and (p,) == themes.OPT_IN and themes.OPT_IN_IDS == ("slate",)


def test_slate_is_hidden_never_default_and_the_default_lists_are_the_a4_ones():
    assert len(themes.PALETTES) == 23 and len(themes.NAMES) == 23 and themes.NAMES[-1] == "huddy" and len(themes.BY_ID) == 23
    assert "slate" not in themes.NAMES and "slate" not in themes.BY_ID and all(p.id != "slate" for p in themes.PALETTES)
    assert themes.visible(None) == themes.PALETTES == themes.visible("huddy") == themes.visible("github-dark")
    assert themes.visible("slate") == (*themes.PALETTES, themes.SLATE) and themes.visible("huddy", include_all=True)[-1].id == "slate"
    assert themes.DEFAULT == "huddy" and themes.get(None).id == "huddy" and themes.get("").id == "huddy" and themes.get("nope").id == "huddy"
    assert Settings(Path("/nonexistent/dirlume-slate/settings.json")).get("theme") == "huddy"


def test_the_23_default_palettes_are_byte_identical_to_a4():
    assert GOLDEN["count"] == 23 and GOLDEN["meta"] == {"aliases": {"gods-eye-hud": "huddy"}, "default": "huddy", "ink_high": "#d6e4f2"}
    assert (themes.ALIASES, themes.DEFAULT, themes.INK_HIGH) == ({"gods-eye-hud": "huddy"}, "huddy", "#d6e4f2")
    assert sorted(p.id for p in themes.PALETTES) == sorted(GOLDEN["palettes"])
    for p in themes.PALETTES:
        assert _fp(p) == GOLDEN["palettes"][p.id], p.id


@pytest.mark.parametrize("fg,bg,minimum", PAIRS)
def test_slate_contrast_pairs(fg, bg, minimum):
    assert themes.contrast(fg, bg) >= minimum, (fg, bg, themes.contrast(fg, bg))


def test_slate_has_no_pure_white_anywhere():
    p = themes.SLATE
    t = p.textual()
    values = [str(v).lower() for v in (*p.to_dict().values(), *t.variables.values(), *layout.button_tokens(p).values()) if isinstance(v, str)]
    values += [str(c).lower() for c in p.branches]
    values += [v.lower() for v in (themes.fallback_colours("slate", "256") or {}).values()]
    assert not [v for v in values if v in ("#ffffff", "#fff", "white", "bright_white")]
    src = (ROOT / "dirlume" / "themes.py").read_text()
    block = src[src.index('SLATE = Palette("slate"'):src.index("ALL_PALETTES:")]
    assert "ffffff" not in block.lower() and "#fff" not in block.lower()
    top = (ROOT / "CHANGELOG.md").read_text().split("## 2.0.0-a4 —")[0]
    assert "ffffff" not in top.lower()
    docs = (ROOT / "docs" / "THEMES.md").read_text()
    assert "ffffff" not in docs[docs.index("## HUDdy Slate"):docs.index("## HUDdy (default")].lower()


def test_slate_selection_is_dark_text_on_the_accent():
    p = themes.SLATE
    v = p.textual().variables
    assert v["block-cursor-foreground"] == "#090e18" and v["block-cursor-background"] == "#78c8dc"
    for k, val in layout.button_tokens(p).items():
        if k.endswith(("-text", "-text-hover")):
            assert min(themes.contrast(val, p.background), themes.contrast(val, p.surface)) >= 4.5, (k, val)


def test_slate_256_colour_map_and_no_effect_on_huddy():
    c = themes.fallback_colours("slate", "256")
    h = themes.fallback_colours("huddy", "256")
    assert themes.FALLBACK_256["slate"] == dict(bg=16, surface=234, panel=236, pane=24, focus=116, text=189, muted=103, up=85, warn=215, down=203)
    assert c and h and c["focus"] != h["focus"] and {k: v for k, v in c.items() if k != "focus"} == {k: v for k, v in h.items() if k != "focus"}
    assert themes.FALLBACK_256["huddy"]["focus"] == 81
    fb = themes.fallback_palette(themes.SLATE, "256")
    assert fb.id == "slate" and fb.primary == c["focus"] and fb.background == c["bg"]


class Sel(App):
    def compose(self) -> ComposeResult:
        yield Tabs(Tab("One", id="a"), Tab("Two", id="b"))
        yield DataTable(id="t")
        yield OptionList("alpha", "beta", id="o")

    def on_mount(self):
        self.register_theme(themes.SLATE.textual())
        self.theme = "slate"
        t = self.query_one(DataTable)
        t.add_columns("x", "y")
        t.add_rows([("1", "2"), ("3", "4")])


def _hex(c) -> str:
    return "#{:02x}{:02x}{:02x}".format(*c.triplet)


async def test_selected_text_dark_on_accent_in_slate():
    app = Sel()
    async with app.run_test(size=(80, 24)) as pilot:
        app.query_one(Tabs).focus()
        await pilot.pause(0.1)
        s = app.query_one("#a", Tab).rich_style
        assert (_hex(s.color), _hex(s.bgcolor)) == ("#090e18", "#78c8dc")
        t = app.query_one(DataTable)
        t.focus()
        await pilot.pause(0.1)
        s = t.get_component_rich_style("datatable--cursor")
        assert (_hex(s.color), _hex(s.bgcolor)) == ("#090e18", "#78c8dc")
        o = app.query_one(OptionList)
        o.focus()
        o.highlighted = 0
        await pilot.pause(0.1)
        s = o.get_component_rich_style("option-list--option-highlighted")
        assert (_hex(s.color), _hex(s.bgcolor)) == ("#090e18", "#78c8dc")


# ---------------------------------------------------------------- settings persistence and CLI (the documented way to turn it on)
def test_slate_is_saved_and_loaded_like_any_theme():
    themes.save_theme("slate")
    assert themes.load_theme() == "slate" and Settings().get("theme") == "slate"
    themes.save_theme("huddy")
    assert themes.load_theme() == "huddy"


def test_a_saved_slate_survives_a_reload_and_the_older_file_migration_still_lands_on_huddy(tmp_path):
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"theme": "slate", "theme_migrated_200a3": True}))
    assert Settings(f).get("theme") == "slate"                     # a saved theme is never overwritten
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"theme": "nord"}))                  # a 2.0.0-a2 file: one-time switch to HUDdy, unchanged
    assert Settings(old).get("theme") == "huddy"


def test_cli_themes_hides_slate_until_it_is_turned_on(capsys):
    assert cli.main(["themes"]) == 0
    out = capsys.readouterr().out
    rows = [ln for ln in out.splitlines() if ln[:1] in ("●", " ") and "bg #" in ln]
    assert len(rows) == 23 and "slate" not in out and "Slate" not in out and "● huddy" in out   # exactly the a4 listing
    assert cli.main(["themes", "--all"]) == 0                       # --all lists it without turning it on
    out = capsys.readouterr().out
    assert "  slate" in out and "HUDdy Slate" in out and "(opt-in)" in out and "● huddy" in out and themes.load_theme() == "huddy"
    assert cli.main(["themes", "--set", "slate"]) == 0               # turn it on
    out = capsys.readouterr().out
    assert themes.load_theme() == "slate" and Settings().get("theme") == "slate" and "Theme set to HUDdy Slate." in out
    assert cli.main(["themes"]) == 0                                # while it is in use it is listed, marked active
    out = capsys.readouterr().out
    assert "● slate" in out and "← active" in out and "(opt-in)" in out and "● huddy" not in out
    assert cli.main(["themes", "--set", "huddy"]) == 0              # and back: hidden again
    capsys.readouterr()
    assert cli.main(["themes"]) == 0
    assert "slate" not in capsys.readouterr().out and themes.load_theme() == "huddy"


# ---------------------------------------------------------------- the TUI
async def _app(small_tree, theme=None):
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    if theme:
        st.data["theme"] = theme
    st.save()
    return DirlumeApp(Workspace(str(small_tree)), graphics=BRAILLE, settings=st)


async def _open_themes_menu(pilot, app):
    bar = app.main.query_one(MenuBar)
    await pilot.click(MenuBar, offset=(bar.spans[8][0] + 1, 0))
    await pilot.pause(0.2)
    assert isinstance(app.screen, MenuScreen) and app.screen.index == 8
    return [it for it in app.screen.items if not it.is_separator]


async def test_default_menu_picker_and_cycle_do_not_offer_slate_and_activation_makes_it_appear(small_tree):
    app = await _app(small_tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main and app.ws.tree is not None, 20)
        await pilot.pause(0.6)
        assert app.theme == "huddy" and set(app.available_themes) == set(themes.NAMES) and "slate" not in app.available_themes
        items = await _open_themes_menu(pilot, app)                  # default: the 23 a4 entries, no Slate
        assert [it.label for it in items][-1] == "HUDdy" and len(items) == 2 + 23 and not any("Slate" in it.label for it in items)
        await pilot.press("escape")
        await pilot.pause(0.1)
        await pilot.press("T")
        await pilot.pause()
        assert isinstance(app.screen, Choose) and [k for k, _ in app.screen.options] == themes.NAMES
        await pilot.press("escape")
        await pilot.pause(0.1)
        for _ in range(len(themes.NAMES)):                           # the t cycle never reaches Slate
            await pilot.press("t")
            await pilot.pause()
            assert app.theme != "slate"
        assert app.theme == "huddy"
        # activation (what `dirlume themes --set slate` / settings.json do on the next start, or the set_theme action)
        app.action_set_theme("slate")
        await pilot.pause(0.3)
        assert app.theme == "slate" and Settings().get("theme") == "slate" and app.ws.theme == "slate" and "slate" in app.available_themes
        assert app.current_theme.background.lower() == "#090e18" and app.current_theme.primary.lower() == "#78c8dc"
        hud = app._last_hud                                           # the status bar follows the theme
        assert hud is not None and " THEME  HUDdy Slate " in hud.plain
        p = themes.SLATE
        cols = _colours(hud)
        assert cols and cols <= {p.background, p.surface, p.panel, p.foreground, p.muted, p.primary, p.secondary, p.accent,
                                 p.success, p.warning, p.error}, cols
        assert "#5ee1ff" not in cols and _chip(hud, "THEME") == (p.accent, p.surface, p.foreground)
        items = await _open_themes_menu(pilot, app)                  # now offered, checked, right after HUDdy
        labels = [it.label for it in items]
        assert labels[-2:] == ["HUDdy", "HUDdy Slate"] and len(items) == 2 + 24
        radios = {it.action: it.checked for it in items if getattr(it, "radio", False)}
        assert radios["set_theme('slate')"] is True and sum(radios.values()) == 1
        await pilot.press("escape")
        await pilot.pause(0.1)
        await pilot.press("T")
        await pilot.pause()
        assert isinstance(app.screen, Choose) and [k for k, _ in app.screen.options] == [*themes.NAMES, "slate"] and app.screen.highlight == "slate"
        await pilot.press("escape")
        await pilot.pause(0.1)
        await pilot.press("t")                                        # t leaves Slate (wraps to the first theme) and it disappears again
        await pilot.pause(0.3)
        assert app.theme == themes.NAMES[0] and "slate" not in app.available_themes
        assert len(await _open_themes_menu(pilot, app)) == 2 + 23


async def test_slate_saved_in_settings_starts_in_slate_and_default_starts_in_huddy(small_tree):
    app = await _app(small_tree, "slate")
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main and app.ws.tree is not None, 20)
        assert app.theme == "slate" and app.palette().id == "slate" and "slate" in app.available_themes
    app = await _app(small_tree, "huddy")
    async with app.run_test(size=(120, 40)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main and app.ws.tree is not None, 20)
        assert app.theme == "huddy" and "slate" not in app.available_themes


def test_web_theme_list_hides_slate_until_active():
    assert [p.id for p in themes.visible("huddy")] == themes.NAMES
    assert [p.id for p in themes.visible("slate")] == [*themes.NAMES, "slate"]
    d = themes.get("slate").to_dict()
    assert d["id"] == "slate" and d["accent"] == "#78c8dc" and d["background"] == "#090e18"


# ---------------------------------------------------------------- Slate snapshots (new baselines; no a4 baseline is touched here)
SLATE_SHOTS = [("tab", "tab-actions", (80, 24)), ("tab", "tab-actions", (140, 40)), ("tab", "tab-details", (140, 40)),
               ("tab", "tab-log", (80, 24)), ("menu", "Themes", (140, 40)), ("menu", "File", (200, 50)),
               ("dialog", "theme_pick", (140, 40)), ("dialog", "about", (80, 24)), ("dialog", "quit", (140, 40))]
MENUS = ["File", "Edit", "View", "Organize", "Naming", "Tools", "History", "Models", "Themes", "Help"]


def _slate_shot(kind: str, what: str):
    async def run_before(pilot):
        app = pilot.app
        app.animation_level = "none"
        await _ready(pilot)
        if kind == "tab":
            app.action_tab(what)
        elif kind == "menu":
            app.action_open_menu(MENUS.index(what))
        else:
            await app.run_action(what)
            await pilot.pause(0.6)
        if hasattr(app.screen, "fit_body"):
            app.screen.fit_body()
        for w in app.screen.query("Input, TextArea"):
            w.cursor_blink = False
        await pilot.pause(0.8)
    return run_before


@pytest.mark.parametrize("kind,what,size", SLATE_SHOTS, ids=[f"slate-{k}-{w}-{s[0]}x{s[1]}" for k, w, s in SLATE_SHOTS])
def test_slate_snapshot(snap_compare, snap_tree, kind, what, size):  # noqa: F811
    app = app_for(snap_tree)
    app.settings.data["theme"] = "slate"
    app.settings.save()
    assert Settings().get("theme") == "slate"
    assert snap_compare(app, terminal_size=size, run_before=_slate_shot(kind, what))
