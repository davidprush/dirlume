"""2.0.0-a4: HUDdy Soft Contrast (App Design Template 1.1 §2.1.1 / §2.5, HUDdy-Soft-Contrast-Spec-1.0). Visual only:
softer HUDdy background/surface/panel/foreground with no hue change, and the theme background as the text colour on
solid accent selections (focused tab, table cursor, list item) in every dark theme that passes 4.5:1."""
from __future__ import annotations

import colorsys
from pathlib import Path

import pytest
from textual.app import App, ComposeResult
from textual.widgets import DataTable, OptionList, Tab, Tabs

from dirlume import __version__, themes

ROOT = Path(__file__).resolve().parents[1]
A3 = dict(background="#03060b", surface="#0a1322", panel="#0f1c30", foreground="#d6e4f2")
A4 = dict(background="#080e19", surface="#0d192c", panel="#112138", foreground="#c2cfdc")
FROZEN = dict(muted="#7d93ad", primary="#5ee1ff", secondary="#93a8bf", accent="#5ee1ff", success="#3dffa8",
              warning="#ffb547", error="#ff5470")
BRANCHES = ("#5ee1ff", "#3dffa8", "#ffb547", "#ff5470", "#93a8bf", "#7d93ad", "#3ef0ff", "#64d2ff")
# Spec §2 pairs: (text/mark, on, minimum or None for the deliberately subtle marks, the spec's "After" ratio)
PAIRS = [
    ("#c2cfdc", "#080e19", 4.5, 12.19), ("#c2cfdc", "#0d192c", 4.5, 11.11), ("#c2cfdc", "#112138", 4.5, 10.21),
    ("#d6e4f2", "#080e19", 4.5, 14.94),
    ("#7d93ad", "#080e19", 4.5, 6.12), ("#7d93ad", "#0d192c", 4.5, 5.58), ("#7d93ad", "#112138", 4.5, 5.12),
    ("#93a8bf", "#080e19", 4.5, 7.90), ("#93a8bf", "#112138", 4.5, 6.62),
    ("#5ee1ff", "#080e19", 4.5, 12.59), ("#5ee1ff", "#0d192c", 4.5, 11.48), ("#5ee1ff", "#112138", 4.5, 10.54),
    ("#3dffa8", "#0d192c", 4.5, 13.47), ("#ffb547", "#0d192c", 4.5, 10.02), ("#ff5470", "#0d192c", 4.5, 5.66),
    ("#3ef0ff", "#080e19", 4.5, 13.90), ("#64d2ff", "#080e19", 4.5, 11.23),
    ("#c2cfdc", "#142c3d", 4.5, 9.09),
    ("#080e19", "#5ee1ff", 4.5, 12.59),
    ("#080e19", "#3dffa8", 4.5, 14.78), ("#080e19", "#ffb547", 4.5, 10.99), ("#080e19", "#ff5470", 4.5, 6.21),
    ("#47aac2", "#080e19", 3.0, 7.17),
    ("#1b2e41", "#0d192c", None, 1.27), ("#275e6d", "#080e19", None, 2.67), ("#2e3744", "#080e19", None, 1.61),
    ("#0d1117", "#4493f8", 4.5, 6.11),
]


def hue(c: str) -> float:
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)[0] * 360


def test_version():
    assert __version__ == "2.0.0-a4"
    assert 'version = "2.0.0-a4"' in (ROOT / "pyproject.toml").read_text()


def test_huddy_soft_tokens():
    p = themes.BY_ID["huddy"]
    assert {k: getattr(p, k) for k in A4} == A4
    assert {k: getattr(p, k) for k in FROZEN} == FROZEN and tuple(p.branches) == BRANCHES
    assert themes.DEFAULT == "huddy" and themes.ALIASES == {"gods-eye-hud": "huddy"}
    assert themes.MIGRATION_FLAG == "theme_migrated_200a3"          # no new migration flag (theme id unchanged)


def test_huddy_soft_hue_guard():
    for k in A4:
        d = abs(hue(A4[k]) - hue(A3[k]))
        assert min(d, 360 - d) <= 2.0, (k, A3[k], A4[k], d)
    from dirlume.layout import _lum
    for k in ("background", "surface", "panel"):
        assert _lum(A4[k]) > _lum(A3[k]), k                           # backgrounds only get lighter
    assert _lum(A4["foreground"]) < _lum(A3["foreground"])            # text only gets darker
    p = themes.BY_ID["huddy"]
    for k, v in FROZEN.items():
        assert getattr(p, k) == v, k                                    # accent / status byte-identical to a3
    assert tuple(p.branches) == BRANCHES


@pytest.mark.parametrize("fg,bg,minimum,after", PAIRS)
def test_huddy_soft_contrast(fg, bg, minimum, after):
    c = themes.contrast(fg, bg)
    if minimum is not None:
        assert c >= minimum, (fg, bg, c)
    assert abs(c - after) <= 0.02, (fg, bg, round(c, 3), after)       # matches the spec's measured value


def test_no_white_in_huddy():
    p = themes.BY_ID["huddy"]
    t = p.textual()
    vals = [str(v).lower() for v in (*p.to_dict().values(), *t.variables.values()) if isinstance(v, str)]
    assert not [v for v in vals if v in ("#ffffff", "#fff", "white", "bright_white")]
    assert themes.INK_HIGH == "#d6e4f2"
    assert 'text="bright_white"' in (ROOT / "dirlume" / "themes.py").read_text()   # 16-colour names stay as they are


def test_button_tokens_still_readable():
    from dirlume.layout import button_tokens
    for tid in ("huddy", "github-dark"):
        p = themes.BY_ID[tid]
        for k, v in button_tokens(p).items():
            if k.endswith(("-text", "-text-hover")):
                assert min(themes.contrast(v, p.background), themes.contrast(v, p.surface)) >= 4.5, (tid, k, v)


def test_selection_rule_variables_follow_the_4_5_check():
    for p in themes.PALETTES:
        v = p.textual().variables
        if p.dark and themes.contrast(p.background, p.primary) >= 4.5:
            assert v["block-cursor-foreground"] == p.background and v["block-cursor-background"] == p.primary, p.id
        else:
            assert "block-cursor-foreground" not in v and "block-cursor-background" not in v, p.id
    assert "block-cursor-foreground" in themes.BY_ID["huddy"].textual().variables
    assert "block-cursor-foreground" in themes.BY_ID["github-dark"].textual().variables


class Sel(App):
    def __init__(self, tid):
        super().__init__()
        self.tid = tid

    def compose(self) -> ComposeResult:
        yield Tabs(Tab("One", id="a"), Tab("Two", id="b"))
        yield DataTable(id="t")
        yield OptionList("alpha", "beta", id="o")

    def on_mount(self):
        self.register_theme(themes.BY_ID[self.tid].textual())
        self.theme = self.tid
        t = self.query_one(DataTable)
        t.add_columns("x", "y")
        t.add_rows([("1", "2"), ("3", "4")])


def _hex(c) -> str:
    return "#{:02x}{:02x}{:02x}".format(*c.triplet)


@pytest.mark.parametrize("tid,text,fill", [("huddy", "#080e19", "#5ee1ff"), ("github-dark", "#0d1117", "#4493f8")])
async def test_selected_text_dark_on_accent(tid, text, fill):
    app = Sel(tid)
    async with app.run_test(size=(80, 24)) as pilot:
        app.query_one(Tabs).focus()
        await pilot.pause(0.1)
        s = app.query_one("#a", Tab).rich_style                          # the focused, accent-filled active tab
        assert (_hex(s.color), _hex(s.bgcolor)) == (text, fill)
        t = app.query_one(DataTable)
        t.focus()
        await pilot.pause(0.1)
        s = t.get_component_rich_style("datatable--cursor")              # focused table row
        assert (_hex(s.color), _hex(s.bgcolor)) == (text, fill)
        o = app.query_one(OptionList)
        o.focus()
        o.highlighted = 0
        await pilot.pause(0.1)
        s = o.get_component_rich_style("option-list--option-highlighted")   # focused list item
        assert (_hex(s.color), _hex(s.bgcolor)) == (text, fill)


def test_web_view_gets_the_soft_values():
    d = themes.get("huddy").to_dict()                                    # what /api/state and /api/themes send
    assert {k: d[k] for k in A4} == A4 and d["primary"] == "#5ee1ff" and d["branches"] == list(BRANCHES)
    page = (ROOT / "dirlume" / "static" / "index.html").read_text()
    apply = page[page.index("function applyTheme"):][:600]
    for key in ("background", "surface", "panel", "foreground"):
        assert f"'{key}'" in apply                                       # each becomes a CSS variable in the page
    t = themes.BY_ID["huddy"].textual()
    css = {k: str(v) for k, v in t.to_color_system().generate().items()}
    assert {k: css[k].lower() for k in A4} == A4                         # Textual CSS variables the TUI draws with
