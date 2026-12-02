"""Dirlume themes. One palette drives the TUI (Textual theme), the 3D renders
(terminal graphics and Braille) and the web view (CSS variables + 3D colours).

Established themes use their published palettes; Pride, Lux Marble, Koi, Starship and
Powerlevel10k are Dirlume originals inspired by their namesakes (see docs/THEMES.md).

2.0.0-a3 (App Design Template 1.0): the default is HUDdy (id ``huddy``, the God's Eye HUD palette, template §2.1 /
V13 tokens). ``gods-eye-hud`` is accepted as an alias everywhere and saved as ``huddy``. A settings file from 2.0.0-a2
or earlier lands on HUDdy once (settings flag ``theme_migrated_200a3``); later choices are kept. GitHub Dark is
unified on the template values (primary #4493f8, muted #8b949e, panel #21262d). HUDdy and GitHub Dark ship explicit
256/16-colour fallback maps (template §6.4) instead of trusting nearest-colour.
2.0.0-a4 (App Design Template 1.1, HUDdy Soft Contrast): softer HUDdy background/surface/panel/text, no hue
changes; dark text (the theme background) on solid accent selections in every dark theme that passes 4.5:1.
2.0.0-a4 + HUDdy Slate (Ops Brief S24 §2, approved by David): an OPT-IN alternate, id ``slate``, hidden until active exactly as in
SSHush 1.1.3: ``PALETTES`` / ``NAMES`` / ``BY_ID`` are the 23 a4 themes, so the Themes menu, the ``T`` picker, the ``t`` cycle,
the web theme list and ``dirlume themes`` show the same themes as a4. Slate is chosen by id (``dirlume themes --set slate``,
``"theme": "slate"`` in settings.json or ``--theme slate``); while it is the theme in use it also appears in those lists, and
``dirlume themes --all`` lists it. HUDdy stays the default; a saved theme is never overwritten.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

# 1.7.2: colour fallbacks that used to live in menubar.py / termgraph.py (same values; all colours stay in this module)
FALLBACK_ACCENT = "#7dcfff"       # menu bar accent when a theme has none
FALLBACK_PRIMARY = "#7aa2f7"      # menu bar brand face when a theme has none
FALLBACK_BACKGROUND = "#000000"   # menu bar brand text when a theme has no background
GRAPH_PALETTE = ("#7dcfff", "#bb9af7", "#9ece6a", "#e0af68", "#f7768e", "#73daca", "#ff9e64", "#2ac3de")  # 2D graph default
GRAPH_ACCENT = "#bb9af7"          # 2D graph title default

DEFAULT = "huddy"
# 2.0.0-a3: legacy / alternative ids that load as a palette id (template 1.0 keeps ``gods-eye-hud`` working)
ALIASES = {"gods-eye-hud": "huddy"}
MIGRATION_FLAG = "theme_migrated_200a3"   # settings key: the one-time switch to HUDdy already happened
MIGRATED_NOTE = "Theme: HUDdy is the new default look. Themes menu (or t / T) switches back anytime."


@dataclass(frozen=True)
class Palette:
    id: str
    name: str
    dark: bool
    background: str
    surface: str
    panel: str
    foreground: str
    muted: str
    primary: str
    secondary: str
    accent: str
    success: str
    warning: str
    error: str
    branches: tuple[str, ...]  # 8 colours for top-level branches in graphs

    def to_dict(self) -> dict:
        d = asdict(self)
        d["branches"] = list(self.branches)
        return d

    def textual(self):
        from textual.theme import Theme

        from .layout import button_tokens, contrast

        # 2.0.0-a4 (template 1.1 §2.5): on a solid primary fill (focused tab, table cursor, list/tree/menu item) the
        # text is the theme's own background, for every dark theme whose background reaches 4.5:1 on its primary.
        # Light themes and dark themes that fail the check keep Textual's automatic contrast.
        sel = ({"block-cursor-foreground": self.background, "block-cursor-background": self.primary}
               if self.dark and contrast(self.background, self.primary) >= 4.5 else {})
        return Theme(name=self.id, primary=self.primary, secondary=self.secondary, accent=self.accent,
                     foreground=self.foreground, background=self.background, surface=self.surface,
                     panel=self.panel, warning=self.warning, error=self.error, success=self.success,
                     dark=self.dark, variables={"text-muted": self.muted, "footer-key-foreground": self.accent,
                                                      "pane-fallback": pane_fallback(self), **button_tokens(self), **sel})


PALETTES: tuple[Palette, ...] = (
    # https://github.com/enkia/tokyo-night-vscode-theme
    Palette("tokyo-night", "Tokyo Night", True, "#1a1b26", "#24283b", "#414868", "#c0caf5", "#787c99",
            "#7aa2f7", "#bb9af7", "#7dcfff", "#9ece6a", "#e0af68", "#f7768e",
            ("#7aa2f7", "#bb9af7", "#7dcfff", "#9ece6a", "#e0af68", "#f7768e", "#73daca", "#ff9e64")),
    # https://ethanschoonover.com/solarized/
    Palette("solarized-dark", "Solarized Dark", True, "#002b36", "#073642", "#0d4a58", "#93a1a1", "#839496",
            "#268bd2", "#6c71c4", "#2aa198", "#859900", "#b58900", "#dc322f",
            ("#268bd2", "#2aa198", "#859900", "#b58900", "#cb4b16", "#d33682", "#6c71c4", "#dc322f")),
    Palette("solarized-light", "Solarized Light", False, "#fdf6e3", "#eee8d5", "#e4dcc4", "#586e75", "#7d8f95",
            "#268bd2", "#6c71c4", "#2aa198", "#859900", "#b58900", "#dc322f",
            ("#268bd2", "#2aa198", "#859900", "#b58900", "#cb4b16", "#d33682", "#6c71c4", "#dc322f")),
    # https://github.com/morhetz/gruvbox (dark, medium)
    Palette("gruvbox", "Gruvbox", True, "#282828", "#3c3836", "#504945", "#ebdbb2", "#a89984",
            "#83a598", "#d3869b", "#8ec07c", "#b8bb26", "#fabd2f", "#fb4934",
            ("#83a598", "#d3869b", "#8ec07c", "#b8bb26", "#fabd2f", "#fe8019", "#fb4934", "#458588")),
    # https://draculatheme.com/contribute (spec)
    Palette("dracula", "Dracula", True, "#282a36", "#343746", "#44475a", "#f8f8f2", "#6272a4",
            "#bd93f9", "#ff79c6", "#8be9fd", "#50fa7b", "#f1fa8c", "#ff5555",
            ("#bd93f9", "#ff79c6", "#8be9fd", "#50fa7b", "#f1fa8c", "#ffb86c", "#ff5555", "#6272a4")),
    # Monokai (Wimer Hazenberg)
    Palette("monokai", "Monokai", True, "#272822", "#33342c", "#49483e", "#f8f8f2", "#75715e",
            "#66d9ef", "#ae81ff", "#a6e22e", "#a6e22e", "#e6db74", "#f92672",
            ("#66d9ef", "#a6e22e", "#e6db74", "#fd971f", "#f92672", "#ae81ff", "#78dce8", "#ab9df2")),
    # https://github.com/chriskempson/tomorrow-theme (Night)
    Palette("tomorrow-night", "Tomorrow Night", True, "#1d1f21", "#282a2e", "#373b41", "#c5c8c6", "#969896",
            "#81a2be", "#b294bb", "#8abeb7", "#b5bd68", "#f0c674", "#cc6666",
            ("#81a2be", "#b294bb", "#8abeb7", "#b5bd68", "#f0c674", "#de935f", "#cc6666", "#c5c8c6")),
    # Material Theme (Darker)
    Palette("material-dark", "Material Dark", True, "#212121", "#292929", "#3a3a3a", "#eeffff", "#808080",
            "#82aaff", "#c792ea", "#89ddff", "#c3e88d", "#ffcb6b", "#f07178",
            ("#82aaff", "#c792ea", "#89ddff", "#c3e88d", "#ffcb6b", "#f78c6c", "#f07178", "#80cbc4")),
    # GitHub Primer (dark default / light default)
    # 2.0.0-a3: unified on App Design Template 1.0 (Decision 2): primary #4493f8, muted #8b949e, panel #21262d
    Palette("github-dark", "GitHub Dark", True, "#0d1117", "#161b22", "#21262d", "#e6edf3", "#8b949e",
            "#4493f8", "#bc8cff", "#39c5cf", "#3fb950", "#d29922", "#f85149",
            ("#4493f8", "#bc8cff", "#39c5cf", "#3fb950", "#d29922", "#db6d28", "#f85149", "#ff7b72")),
    Palette("github-light", "GitHub Light", False, "#ffffff", "#f6f8fa", "#d0d7de", "#1f2328", "#656d76",
            "#0969da", "#8250df", "#1b7c83", "#1a7f37", "#9a6700", "#cf222e",
            ("#0969da", "#8250df", "#1b7c83", "#1a7f37", "#9a6700", "#bc4c00", "#cf222e", "#bf3989")),
    # Dirlume original: rainbow + trans flag stripes on soft charcoal
    Palette("pride", "Pride", True, "#1b1a22", "#24222e", "#353244", "#f5f3ff", "#a19cb8",
            "#4d7cff", "#b25cff", "#5bcefa", "#3ccf6e", "#ffe14d", "#ff4d4d",
            ("#ff4d4d", "#ff9f1c", "#ffe14d", "#3ccf6e", "#4d7cff", "#b25cff", "#5bcefa", "#f5a9b8")),
    # Dirlume original: warm Calacatta marble, gold leaf, slate veins (light)
    Palette("lux-marble", "Lux Marble", False, "#f4f1ea", "#ebe6dc", "#d6cfc2", "#2b2622", "#7d7468",
            "#9c7a2c", "#5c6b73", "#8a6f4d", "#4f7a5a", "#b07d1f", "#a23b3b",
            ("#9c7a2c", "#5c6b73", "#8a6f4d", "#4f7a5a", "#b07a85", "#3e5170", "#4a4a4a", "#4f7c7a")),
    # Dirlume original: night pond, kohaku orange/red, gold ogon, lotus
    Palette("koi", "Koi", True, "#0e1b22", "#142833", "#1f3a47", "#e8efe9", "#86a3a6",
            "#ff7a3d", "#e8473f", "#f2c14e", "#7fbf7f", "#f2c14e", "#ff5a4f",
            ("#ff7a3d", "#f2c14e", "#e8473f", "#f4f1e8", "#6fc3df", "#7fbf7f", "#c9a0dc", "#ffb3a7")),
    # Dirlume original: deep space, nebula cyan/purple/pink (after the Starship prompt)
    Palette("starship", "Starship", True, "#0b0e1a", "#121729", "#1e2540", "#e6e9f5", "#7e86a8",
            "#5fd7ff", "#c678dd", "#ff6ac1", "#3ad97f", "#ffd166", "#ff5f6d",
            ("#5fd7ff", "#c678dd", "#ff6ac1", "#ffd166", "#3ad97f", "#ff8c42", "#7aa2ff", "#f8f8f2")),
    # Dirlume original: Powerlevel10k "rainbow" segment colours on xterm-256 black
    Palette("powerlevel10k", "Powerlevel10k", True, "#121212", "#1c1c1c", "#303030", "#d0d0d0", "#8a8a8a",
            "#00afff", "#af5fff", "#ffaf00", "#5fd700", "#ffaf00", "#ff3030",
            ("#00afff", "#5fd700", "#ffaf00", "#af5fff", "#00d7d7", "#ff8700", "#ff5fd7", "#87afff")),
    # https://catppuccin.com/palette (Mocha / Latte)
    Palette("catppuccin", "Catppuccin Mocha", True, "#1e1e2e", "#313244", "#45475a", "#cdd6f4", "#9399b2",
            "#89b4fa", "#cba6f7", "#94e2d5", "#a6e3a1", "#f9e2af", "#f38ba8",
            ("#89b4fa", "#cba6f7", "#94e2d5", "#a6e3a1", "#f9e2af", "#fab387", "#f5c2e7", "#89dceb")),
    Palette("catppuccin-latte", "Catppuccin Latte", False, "#eff1f5", "#e6e9ef", "#ccd0da", "#4c4f69", "#8c8fa1",
            "#1e66f5", "#8839ef", "#04a5e5", "#40a02b", "#df8e1d", "#d20f39",
            ("#1e66f5", "#8839ef", "#04a5e5", "#40a02b", "#df8e1d", "#fe640b", "#d20f39", "#179299")),
    # https://www.nordtheme.com/docs/colors-and-palettes
    Palette("nord", "Nord", True, "#2e3440", "#3b4252", "#434c5e", "#eceff4", "#9aa5b8",
            "#88c0d0", "#81a1c1", "#8fbcbb", "#a3be8c", "#ebcb8b", "#bf616a",
            ("#88c0d0", "#b48ead", "#a3be8c", "#ebcb8b", "#d08770", "#81a1c1", "#8fbcbb", "#bf616a")),
    # Atom One Dark
    Palette("one-dark", "One Dark", True, "#282c34", "#21252b", "#3e4451", "#abb2bf", "#7f848e",
            "#61afef", "#c678dd", "#56b6c2", "#98c379", "#e5c07b", "#e06c75",
            ("#61afef", "#c678dd", "#56b6c2", "#98c379", "#e5c07b", "#d19a66", "#e06c75", "#be5046")),
    # https://rosepinetheme.com/palette
    Palette("rose-pine", "Rosé Pine", True, "#191724", "#1f1d2e", "#26233a", "#e0def4", "#908caa",
            "#9ccfd8", "#c4a7e7", "#ebbcba", "#31748f", "#f6c177", "#eb6f92",
            ("#9ccfd8", "#c4a7e7", "#ebbcba", "#f6c177", "#eb6f92", "#31748f", "#e0def4", "#908caa")),
    # https://github.com/sainnhe/everforest (dark medium)
    Palette("everforest", "Everforest", True, "#2d353b", "#343f44", "#475258", "#d3c6aa", "#859289",
            "#7fbbb3", "#d699b6", "#83c092", "#a7c080", "#dbbc7f", "#e67e80",
            ("#7fbbb3", "#d699b6", "#83c092", "#a7c080", "#dbbc7f", "#e69875", "#e67e80", "#d3c6aa")),
    # https://github.com/rebelot/kanagawa.nvim (wave)
    Palette("kanagawa", "Kanagawa", True, "#1f1f28", "#2a2a37", "#363646", "#dcd7ba", "#727169",
            "#7e9cd8", "#957fb8", "#7fb4ca", "#98bb6c", "#e6c384", "#ff5d62",
            ("#7e9cd8", "#957fb8", "#7fb4ca", "#98bb6c", "#e6c384", "#ffa066", "#d27e99", "#7aa89f")),
    # 2.0.0-a3: HUDdy, the default (App Design Template 1.0 §2.1 / V13; same tokens as the NuzeHub TUI)
    # 2.0.0-a4: HUDdy Soft Contrast (template 1.1 §2.1.1): background/surface/panel lighter, foreground darker, hues
    # within ±2°; was #03060b / #0a1322 / #0f1c30 / #d6e4f2. Accent, status and branch colours unchanged.
    Palette("huddy", "HUDdy", True, "#080e19", "#0d192c", "#112138", "#c2cfdc", "#7d93ad",
            "#5ee1ff", "#93a8bf", "#5ee1ff", "#3dffa8", "#ffb547", "#ff5470",
            ("#5ee1ff", "#3dffa8", "#ffb547", "#ff5470", "#93a8bf", "#7d93ad", "#3ef0ff", "#64d2ff")),
)
BY_ID = {p.id: p for p in PALETTES}
NAMES = [p.id for p in PALETTES]

# 2.0.0-a4 + Slate: HUDdy Slate, an opt-in alternate (never the default, never in PALETTES / NAMES / BY_ID). Ops Brief S24 §2:
# panel #090e18, text #d9e4f1, steel-cyan accent #78c8dc with the panel colour as the text on it, status colours as in HUDdy,
# no pure white (bright cyan #a0d8e6 is the accent 30% toward white). Surface/panel are the §2 surface and raised steps;
# branches as in huddy-theme 0.2.0 (same tokens as SSHush 1.1.3 and NuzeHub TUI 0.3.2).
SLATE = Palette("slate", "HUDdy Slate", True, "#090e18", "#10192b", "#16233c", "#d9e4f1", "#7d93ad",
                "#78c8dc", "#93a8bf", "#78c8dc", "#3dffa8", "#ffb547", "#ff5470",
                ("#78c8dc", "#3dffa8", "#ffb547", "#ff5470", "#93a8bf", "#7d93ad", "#a0d8e6", "#64d2ff"))
OPT_IN: tuple[Palette, ...] = (SLATE,)
OPT_IN_IDS: tuple[str, ...] = tuple(p.id for p in OPT_IN)
ALL_PALETTES: tuple[Palette, ...] = PALETTES + OPT_IN
ALL_BY_ID = {p.id: p for p in ALL_PALETTES}   # the 23 default themes plus the opt-in ones, by id


def contrast(a: str, b: str) -> float:
    """2.0.0-a4: WCAG contrast ratio of two ``#rrggbb`` colours (the one in :mod:`dirlume.layout`)."""
    from .layout import contrast as _contrast
    return _contrast(a, b)


INK_HIGH = "#d6e4f2"   # 2.0.0-a4: HUDdy's strongest text (template 1.1: no #ffffff in HUDdy)


def canonical(theme_id: str | None) -> str:
    """2.0.0-a3: the palette id for ``theme_id`` with aliases resolved (``gods-eye-hud`` -> ``huddy``); unknown ids are
    returned unchanged so callers can still reject them."""
    tid = str(theme_id or "")
    return ALIASES.get(tid, tid)


def visible(active: str | None = None, include_all: bool = False) -> tuple[Palette, ...]:
    """2.0.0-a4 + Slate: the themes the Themes menu, the T picker, the t cycle and ``dirlume themes`` offer: the 23 default themes,
    plus an opt-in theme only while it is the one in use (``active``) or when ``include_all`` is set."""
    cur = canonical(active)
    return PALETTES + tuple(p for p in OPT_IN if include_all or p.id == cur)


def get(theme_id: str | None) -> Palette:
    return ALL_BY_ID.get(canonical(theme_id) or DEFAULT, BY_ID[DEFAULT])


def load_theme() -> str:
    from .settings import Settings

    name = canonical(Settings().get("theme", DEFAULT))
    return name if name in ALL_BY_ID else DEFAULT


def save_theme(name: str) -> None:
    from .settings import Settings

    name = canonical(name)
    if name in ALL_BY_ID:
        s = Settings()
        s.set("theme", name)


# ---- 2.0.0-a3 (template §6.4): 256- and 16-colour fallbacks for HUDdy and GitHub Dark -------------------------------
# Applied only when the console runs in 256 or 16 colours; truecolor always uses the palettes above. The 256 values are
# xterm indexes, the 16 values standard colour names; each is turned into the exact RGB of that index so the console's
# own downgrade lands on exactly the mapped colour (background, surface and panel stay distinct).
FALLBACK_ROLES = ("bg", "surface", "panel", "pane", "focus", "text", "muted", "up", "warn", "down")
FALLBACK_256: dict[str, dict[str, int]] = {
    "huddy": dict(bg=16, surface=234, panel=236, pane=24, focus=81, text=189, muted=103, up=85, warn=215, down=203),
    "github-dark": dict(bg=16, surface=234, panel=236, pane=25, focus=69, text=195, muted=246, up=71, warn=172, down=203),
    # 2.0.0-a4 + Slate: as HUDdy but the focus is xterm index 116, as in huddy-theme 0.2.0
    "slate": dict(bg=16, surface=234, panel=236, pane=24, focus=116, text=189, muted=103, up=85, warn=215, down=203),
}
FALLBACK_16: dict[str, str] = dict(bg="black", surface="blue", panel="bright_black", pane="cyan", focus="bright_cyan",
                                   text="bright_white", muted="white", up="bright_green", warn="bright_yellow",
                                   down="bright_red")
COLOUR_SYSTEMS_MAPPED = ("256", "standard")


def fallback_colours(theme_id: str, system: str) -> dict[str, str] | None:
    """Role -> exact #rrggbb of the mapped colour (``system`` is Rich's "256" or "standard"); None for truecolor or a
    theme without a map."""
    from rich._palettes import EIGHT_BIT_PALETTE, STANDARD_PALETTE
    from rich.color import ANSI_COLOR_NAMES

    def hx(c) -> str:
        return f"#{int(c[0]):02x}{int(c[1]):02x}{int(c[2]):02x}"

    tid = canonical(theme_id)
    if tid not in FALLBACK_256:
        return None
    if system == "256":
        return {role: hx(EIGHT_BIT_PALETTE[i]) for role, i in FALLBACK_256[tid].items()}
    if system == "standard":
        return {role: hx(STANDARD_PALETTE[ANSI_COLOR_NAMES[name]]) for role, name in FALLBACK_16.items()}
    return None


def fallback_palette(p: Palette, system: str) -> Palette:
    """``p`` with its roles replaced by the 256/16-colour map (same id and name), or ``p`` unchanged."""
    from dataclasses import replace

    c = fallback_colours(p.id, system)
    if c is None:
        return p
    return replace(p, background=c["bg"], surface=c["surface"], panel=c["panel"], foreground=c["text"], muted=c["muted"],
                   primary=c["focus"], secondary=c["muted"], accent=c["focus"], success=c["up"], warning=c["warn"],
                   error=c["down"])


def pane_fallback(p: Palette) -> str:
    """The unfocused pane-border colour in 256/16-colour mode (template §6.4); in truecolor the CSS keeps $primary 40%."""
    for system in COLOUR_SYSTEMS_MAPPED:
        c = fallback_colours(p.id, system)
        if c is not None and p.background == c["bg"] and p.primary == c["focus"]:
            return c["pane"]
    return mix(p.background, p.primary, 0.4)


def mix(c1: str, c2: str, t: float) -> str:
    """Blend two #rrggbb colours: t=0 gives c1, t=1 gives c2."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b, strict=False))


def rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
