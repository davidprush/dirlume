# Themes

Dirlume ships 22 themes. The **default** for a new install is **Powerlevel10k**. A theme already saved in `settings.json`
is left alone. The active theme applies everywhere: the TUI, the 3D view (Kitty, Sixel and Braille), headless PNG renders,
the web view (both directions are synced), and `dirlume themes` (● marks the active theme).

Switch themes with `t` (next), `T` (picker), the **Themes** menu, the web view's Theme selector, `dirlume themes --set ID`, or `--theme ID`.

| id | name | type | background | foreground | accent |
|---|---|---|---|---|---|
| `tokyo-night` | Tokyo Night | dark | `#1a1b26` | `#c0caf5` | `#7dcfff` |
| `solarized-dark` | Solarized Dark | dark | `#002b36` | `#93a1a1` | `#2aa198` |
| `solarized-light` | Solarized Light | light | `#fdf6e3` | `#586e75` | `#2aa198` |
| `gruvbox` | Gruvbox | dark | `#282828` | `#ebdbb2` | `#8ec07c` |
| `dracula` | Dracula | dark | `#282a36` | `#f8f8f2` | `#8be9fd` |
| `monokai` | Monokai | dark | `#272822` | `#f8f8f2` | `#a6e22e` |
| `tomorrow-night` | Tomorrow Night | dark | `#1d1f21` | `#c5c8c6` | `#8abeb7` |
| `material-dark` | Material Dark | dark | `#212121` | `#eeffff` | `#89ddff` |
| `github-dark` | GitHub Dark | dark | `#0d1117` | `#e6edf3` | `#39c5cf` |
| `github-light` | GitHub Light | light | `#ffffff` | `#1f2328` | `#1b7c83` |
| `pride` | Pride | dark | `#1b1a22` | `#f5f3ff` | `#5bcefa` |
| `lux-marble` | Lux Marble | light | `#f4f1ea` | `#2b2622` | `#8a6f4d` |
| `koi` | Koi | dark | `#0e1b22` | `#e8efe9` | `#f2c14e` |
| `starship` | Starship | dark | `#0b0e1a` | `#e6e9f5` | `#ff6ac1` |
| `powerlevel10k` | Powerlevel10k | dark | `#121212` | `#d0d0d0` | `#ffaf00` |
| `catppuccin` | Catppuccin Mocha | dark | `#1e1e2e` | `#cdd6f4` | `#94e2d5` |
| `catppuccin-latte` | Catppuccin Latte | light | `#eff1f5` | `#4c4f69` | `#04a5e5` |
| `nord` | Nord | dark | `#2e3440` | `#eceff4` | `#8fbcbb` |
| `one-dark` | One Dark | dark | `#282c34` | `#abb2bf` | `#56b6c2` |
| `rose-pine` | Rosé Pine | dark | `#191724` | `#e0def4` | `#ebbcba` |
| `everforest` | Everforest | dark | `#2d353b` | `#d3c6aa` | `#83c092` |
| `kanagawa` | Kanagawa | dark | `#1f1f28` | `#dcd7ba` | `#7fb4ca` |

Sources: official palettes for Tokyo Night, Solarized, Gruvbox, Dracula, Monokai, Tomorrow Night, Material, GitHub Primer,
Catppuccin (Mocha/Latte), Nord, One Dark, Rosé Pine, Everforest and Kanagawa. Pride (rainbow branch colours), Lux Marble (warm light marble),
Koi, Starship and Powerlevel10k (prompt-inspired) are Dirlume designs. Tests check WCAG contrast: body text is at least 4.5:1 on the
background for every theme.

![Themes collage](themes-collage.png)

## Consistent backgrounds (1.1.1)

The experimental 1.1.0 transparent-background option has been removed from the Themes menu, widgets and graph renderers.
The active palette controls chrome, tables, 3D PNG/Braille backgrounds and readable overlays again. Old `view.transparent`
values are safely ignored on load and removed on the next settings save; themes and other saved settings are retained.
Terminal-window opacity is a terminal-emulator preference, not a Dirlume setting.

The collage above is an earlier-release palette illustration, not a newly captured 1.1.1 screenshot.

## HUDdy Slate (opt-in; 2.0.0-a4 + Slate)

A quieter, cooler alternate to HUDdy. **Hidden until active**, as in SSHush 1.1.3: it is not one of the 23 themes in the table above and does not appear in the Themes menu, the `T` picker, the `t` cycle, the web theme list or `dirlume themes` until you turn it on. HUDdy stays the default.

Turn it on (any one of):

- `dirlume themes --set slate` (saved in `settings.json`; `dirlume themes --all` lists it without turning it on);
- `"theme": "slate"` in `settings.json` (`$XDG_CONFIG_HOME/dirlume/settings.json`);
- `dirlume tui --theme slate` (this session).

While it is the theme in use it also appears in the Themes menu, the `T` picker and `dirlume themes` (marked `(opt-in)`); choose any other theme there (or `dirlume themes --set huddy`) to leave it. A saved theme is never overwritten.

Id `slate`, name HUDdy Slate. Ops Brief S24 §2: background `#090e18`, surface `#10192b`, panel `#16233c`, foreground `#d9e4f1`, muted `#7d93ad`, primary and accent (steel cyan) `#78c8dc`, secondary `#93a8bf`, success `#3dffa8`, warning `#ffb547`, error `#ff5470`; branches `#78c8dc #3dffa8 #ffb547 #ff5470 #93a8bf #7d93ad #a0d8e6 #64d2ff`. Selected items use the background colour as dark text on the solid accent. No pure white. In 256 colours it maps like HUDdy except focus 116; in 16 colours exactly like HUDdy.

## HUDdy (default since 2.0.0-a3)

2.0.0-a4 (template 1.1, Soft Contrast): background `#080e19`, surface `#0d192c`, panel `#112138`, text
`#c2cfdc`; strongest text `#d6e4f2`; selected items on accent use the background colour as text. Hues unchanged.

App Design Template 1.0's God's Eye HUD palette under its official name. Id `huddy` (alias `gods-eye-hud`).
Background `#03060b`, surface `#0a1322`, panel `#0f1c30`, foreground `#d6e4f2`, muted `#7d93ad`, primary and accent
`#5ee1ff`, secondary `#93a8bf`, success `#3dffa8`, warning `#ffb547`, error `#ff5470`; branches `#5ee1ff #3dffa8
#ffb547 #ff5470 #93a8bf #7d93ad #3ef0ff #64d2ff`. In 256 colours it maps to xterm 16/234/236 (background, surface,
panel), pane border 24, focus 81, text 189, muted 103, up/warn/down 85/215/203; in 16 colours to black / blue /
bright black, cyan border, bright cyan focus. GitHub Dark (unified in 2.0.0-a3: primary `#4493f8`, muted `#8b949e`,
panel `#21262d`) maps to 16/234/236, border 25, focus 69, text 195, muted 246, up/warn/down 71/172/203.
