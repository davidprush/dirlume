"""2.0.0-a3: App Design Template 1.0 adoption (visual only). HUDdy default, the gods-eye-hud alias, the one-time
theme_migrated_200a3 switch, unified GitHub Dark, the 256/16-colour maps, template glyphs and border-only focus,
force_truecolor() before the App, and the ACCEPTANCE test: the status-bar THEME label and every chip follow the active
theme (SSHush 1.0.1 shipped with THEME HUDdy stuck in GitHub Dark). Synthetic data only."""
from __future__ import annotations

import json

import pytest
from rich.color import Color, ColorSystem
from rich.style import Style
from test_v163 import BRAILLE, wait_for

from dirlume import __version__, layout, remote, themes, tui
from dirlume.settings import Settings, settings_path
from dirlume.tui import DirlumeApp
from dirlume.workspace import Workspace

# 2.0.0-a4: HUDdy Soft Contrast (template 1.1) background/surface/panel/foreground; the rest unchanged
HUD = dict(background="#080e19", surface="#0d192c", panel="#112138", foreground="#c2cfdc", muted="#7d93ad",
           primary="#5ee1ff", accent="#5ee1ff", secondary="#93a8bf", success="#3dffa8", warning="#ffb547", error="#ff5470")
HUD_BRANCHES = ("#5ee1ff", "#3dffa8", "#ffb547", "#ff5470", "#93a8bf", "#7d93ad", "#3ef0ff", "#64d2ff")
GHD = dict(background="#0d1117", surface="#161b22", panel="#21262d", primary="#4493f8", muted="#8b949e", accent="#39c5cf",
           foreground="#e6edf3", success="#3fb950", warning="#d29922", error="#f85149")
REAL_FORCE = remote.force_truecolor   # captured before any monkeypatch
ROLES = ("primary", "secondary", "accent", "success", "warning", "error")


def test_version_is_2_0_0_a3():
    assert __version__ == "2.0.0-a4"


# ---------------------------------------------------------------- HUDdy default + exact tokens
def test_huddy_is_the_default_with_template_tokens(tmp_path):
    assert themes.DEFAULT == "huddy"
    p = themes.get(None)
    assert (p.id, p.name, p.dark) == ("huddy", "HUDdy", True)
    for role, value in HUD.items():
        assert getattr(p, role) == value, role
    assert p.branches == HUD_BRANCHES
    assert Settings(tmp_path / "fresh.json").get("theme") == "huddy"
    assert themes.get("nope").id == "huddy"
    assert len(themes.PALETTES) == 23 and themes.NAMES[-1] == "huddy"   # every older theme kept, HUDdy added


def test_github_dark_is_unified_on_template_values():
    p = themes.get("github-dark")
    for role, value in GHD.items():
        assert getattr(p, role) == value, role
    assert "#58a6ff" not in (p.primary, *p.branches) and p.muted != "#7d8590" and p.panel != "#30363d"


@pytest.mark.parametrize("tid", ["huddy", "github-dark"])
def test_template_themes_keep_wcag_4_5(tid):
    p = themes.get(tid)
    for role in ROLES:                                   # status-bar badges: background text on the role colour
        assert layout.contrast(p.background, getattr(p, role)) >= 4.5, role
    assert layout.contrast(p.foreground, p.surface) >= 4.5      # badge values / pills
    assert layout.contrast(p.foreground, p.background) >= 4.5   # active tab label
    assert layout.contrast(p.accent, p.background) >= 4.5       # active tab underline / titles
    tok = layout.button_tokens(p)
    for k, v in tok.items():
        if k.endswith(("-text", "-text-hover")):   # includes disabled controls
            assert layout.contrast(v, p.background) >= 4.5 and layout.contrast(v, p.surface) >= 4.5, k


# ---------------------------------------------------------------- alias
def test_gods_eye_hud_alias_resolves_everywhere(tmp_path):
    assert themes.canonical("gods-eye-hud") == "huddy" and themes.get("gods-eye-hud").id == "huddy"
    assert themes.canonical("nord") == "nord" and themes.canonical("bogus") == "bogus"
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"theme": "gods-eye-hud", "theme_migrated_200a3": True}))
    st = Settings(p)
    assert st.get("theme") == "huddy" and not st.theme_migrated
    settings_path().parent.mkdir(parents=True, exist_ok=True)
    settings_path().write_text(json.dumps({"theme": "gods-eye-hud", "theme_migrated_200a3": True}))
    assert themes.load_theme() == "huddy"
    themes.save_theme("gods-eye-hud")
    assert json.loads(settings_path().read_text())["theme"] == "huddy"   # the canonical id is what is saved


# ---------------------------------------------------------------- one-time migration
def test_migration_runs_once_and_later_choices_are_kept(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"theme": "powerlevel10k", "naming": {"preset": "keep"}}))   # a 2.0.0-a2 file
    st = Settings(p)
    assert st.theme_migrated and st.get("theme") == "huddy"
    saved = json.loads(p.read_text())
    assert saved["theme"] == "huddy" and saved["theme_migrated_200a3"] is True
    st.set("theme", "nord")
    again = Settings(p)
    assert not again.theme_migrated and again.get("theme") == "nord"          # strictly preserved from now on
    again.set("theme", "github-dark")
    assert Settings(p).get("theme") == "github-dark"
    fresh = tmp_path / "none.json"
    st = Settings(fresh)
    assert not st.theme_migrated and st.get("theme") == "huddy" and not fresh.exists()   # fresh install: nothing written
    st.save()
    assert json.loads(fresh.read_text())["theme_migrated_200a3"] is True


def test_migration_from_gods_eye_hud_is_quiet(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"theme": "gods-eye-hud"}))
    st = Settings(p)
    assert st.get("theme") == "huddy" and not st.theme_migrated     # already HUDdy: no note needed


async def test_tui_migration_lands_on_huddy_once_with_one_note(small_tree, monkeypatch):
    settings_path().parent.mkdir(parents=True, exist_ok=True)
    settings_path().write_text(json.dumps({"theme": "powerlevel10k", "model_chosen": True,
                                           "view": {"strategies_after_scan": False}}))
    seen: list[str] = []
    orig = DirlumeApp.log_msg
    monkeypatch.setattr(DirlumeApp, "log_msg", lambda self, msg: (seen.append(msg), orig(self, msg))[1])
    app = DirlumeApp(Workspace(str(small_tree)), graphics=BRAILLE, settings=Settings())
    async with app.run_test(size=(140, 40)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main, 20)
        await pilot.pause(0.2)
        assert app.theme == "huddy"
        assert seen.count(themes.MIGRATED_NOTE) == 1
        app.action_set_theme("nord")
        await pilot.pause()
    assert json.loads(settings_path().read_text())["theme"] == "nord"
    seen.clear()
    app2 = DirlumeApp(Workspace(str(small_tree)), graphics=BRAILLE, settings=Settings())
    async with app2.run_test(size=(140, 40)) as pilot:
        await wait_for(pilot, lambda: app2.screen is app2.main, 20)
        await pilot.pause(0.2)
        assert app2.theme == "nord" and themes.MIGRATED_NOTE not in seen     # never again


# ---------------------------------------------------------------- 256 / 16 colour maps
@pytest.mark.parametrize("tid", ["huddy", "github-dark"])
def test_fallback_maps_land_on_the_mapped_indexes_and_stay_distinct(tid):
    p = themes.get(tid)
    want = themes.FALLBACK_256[tid]
    f = themes.fallback_palette(p, "256")
    for role, attr in (("bg", "background"), ("surface", "surface"), ("panel", "panel"), ("focus", "primary"),
                       ("text", "foreground"), ("muted", "muted"), ("up", "success"), ("warn", "warning"), ("down", "error")):
        assert Color.parse(getattr(f, attr)).downgrade(ColorSystem.EIGHT_BIT).number == want[role], (tid, role)
    assert len({f.background, f.surface, f.panel}) == 3
    s = themes.fallback_palette(p, "standard")
    names = {"background": "black", "surface": "blue", "panel": "bright_black", "primary": "bright_cyan",
             "foreground": "bright_white", "muted": "white"}
    from rich.color import ANSI_COLOR_NAMES
    for attr, name in names.items():
        assert Color.parse(getattr(s, attr)).downgrade(ColorSystem.STANDARD).number == ANSI_COLOR_NAMES[name], attr
    assert len({s.background, s.surface, s.panel}) == 3
    assert themes.fallback_palette(p, "truecolor") is p
    assert themes.fallback_palette(themes.get("nord"), "256") is themes.get("nord")   # only the template themes map


# ---------------------------------------------------------------- glyphs, focus, truecolor
def test_template_glyphs_and_border_only_focus():
    assert (layout.CHECK_ON, layout.CHECK_OFF, layout.RADIO_ON, layout.RADIO_OFF) == ("■", "□", "◆", "◇")
    assert layout.BTN_FOCUS_STYLE == "none"
    css = layout.button_tcss()
    assert "text-style: bold" not in css


def test_force_truecolor_still_runs_before_the_app(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(tui.remote, "force_truecolor", lambda *a, **k: calls.append("force") or True)
    monkeypatch.setattr(tui, "detect", lambda: BRAILLE)

    class FakeApp:
        def __init__(self, *a, **k):
            calls.append("app")

        def run(self):
            calls.append("run")

    monkeypatch.setattr(tui, "DirlumeApp", FakeApp)
    tui.run()
    assert calls == ["force", "app", "run"]
    env = {"TERM_PROGRAM": "ghostty", "TERM": "xterm-ghostty"}
    assert REAL_FORCE(env) and env["COLORTERM"] == "truecolor"
    plain = {"TERM": "xterm-256color"}
    assert not REAL_FORCE(plain) and "COLORTERM" not in plain     # never forced without a signal


# ---------------------------------------------------------------- ACCEPTANCE: status bar follows the active theme
def _colours(text) -> set[str]:
    out = set()
    for span in text.spans:
        st = span.style if isinstance(span.style, Style) else Style.parse(str(span.style))
        for c in (st.color, st.bgcolor):
            if c is not None and c.triplet is not None:
                out.add(c.triplet.hex)
    return out


def _chip(text, label: str):
    """(label background, value background, value text) colours of the ``label`` segment."""
    plain = text.plain
    i = plain.index(f" {label} ")
    j = i + len(label) + 2

    def at(pos):
        st = Style()
        for span in text.spans:
            if span.start <= pos < span.end:
                st += span.style if isinstance(span.style, Style) else Style.parse(str(span.style))
        return st
    lab, val = at(i + 1), at(j + 1)
    return lab.bgcolor.triplet.hex, val.bgcolor.triplet.hex, val.color.triplet.hex


def _check_hud(app, tid: str) -> None:
    p = themes.get(tid)
    hud = app._last_hud
    assert hud is not None
    plain = hud.plain
    assert f" THEME  {p.name} " in plain, plain
    other = {"huddy": "HUDdy", "github-dark": "GitHub Dark"}
    for k, name in other.items():
        if k != tid:
            assert f"THEME  {name}" not in plain
    tokens = {p.background, p.surface, p.panel, p.foreground, p.muted, p.primary, p.secondary, p.accent, p.success,
              p.warning, p.error}
    cols = _colours(hud)
    assert cols and cols <= tokens, cols - tokens                 # every chip / label colour is the active theme's
    if tid != "huddy":
        assert "#5ee1ff" not in cols                               # no leftover HUDdy cyan
    assert _chip(hud, "THEME") == (p.accent, p.surface, p.foreground)
    assert _chip(hud, "SERVER")[0] == p.primary and _chip(hud, "SWAP")[0] in (p.success, p.warning, p.error)
    shown = app.main.query_one("#hud").render()
    assert f"THEME  {p.name}" in str(getattr(shown, "plain", shown))   # and the widget really shows it


async def test_acceptance_status_bar_theme_label_and_chips_follow_the_active_theme(small_tree):
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.save()
    app = DirlumeApp(Workspace(str(small_tree)), graphics=BRAILLE, settings=st)
    async with app.run_test(size=(240, 40)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main and app.ws.tree is not None, 20)
        await pilot.pause(0.6)
        assert app.theme == "huddy"
        _check_hud(app, "huddy")
        app.action_set_theme("github-dark")             # HUDdy -> GitHub Dark (menu / picker path)
        await pilot.pause()
        assert app.theme == "github-dark"
        _check_hud(app, "github-dark")
        assert app.current_theme.background.lower() == "#0d1117"
        app.action_set_theme("huddy")                   # and the reverse
        await pilot.pause()
        _check_hud(app, "huddy")
        app.action_set_theme("github-dark")
        await pilot.pause()
        app.action_set_theme("gods-eye-hud")            # the alias does not bounce
        await pilot.pause()
        assert app.theme == "huddy" and app.settings.get("theme") == "huddy"
        _check_hud(app, "huddy")
        app.theme = "github-dark"                       # a change from elsewhere (web view): watch_theme refreshes the HUD
        await pilot.pause()
        _check_hud(app, "github-dark")
        await pilot.press("t")                          # the t cycle wraps GitHub Dark -> GitHub Light
        await pilot.pause()
        _check_hud(app, app.theme)
        app.action_open_menu([m.title for m in app.menus].index("Themes"))
        await pilot.pause(0.3)
        rows = "\n".join(r.plain for r in app.screen.rows() if r is not None)
        assert f"◆ {themes.get(app.theme).name}" in rows and "◇ HUDdy" in rows
