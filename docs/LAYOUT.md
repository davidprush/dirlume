# Dirlume TUI layout (1.6.8) — the prototype for Textual apps

All sizes and spacing in Dirlume's terminal UI come from **one module**, `dirlume/layout.py`. No other file
sets a width, height, padding, margin, gap or alignment: per-screen stylesheets hold colours only, and
`tests/test_v163.py` fails if a literal size shows up anywhere else (1.6.4 density checks: `tests/test_v164.py`; 1.6.5 boxed sections: `tests/test_v165.py`). Colours are never set in the layout
module — with ONE exception since 1.6.7, buttons (see *Button roles and states* below) — so changing the rhythm can never recolour a theme (GitHub Dark and the 21 others are untouched;
the same test compares every colour declaration and every resolved theme variable with 1.6.2).

Units are terminal cells: columns × rows.

## Tokens

Each token is a Python constant **and** a TCSS variable (`GAP` → `$gap`). `layout.tcss()` emits the variables
first, then the generic rules, then the app's screen rules; `DirlumeApp.CSS = layout.tcss() + <colour rules>`.

| Python | TCSS | Value | Used for |
|---|---|---|---|
| `MARGIN` | `$margin` | 1 | outer margin around every dialog and full-screen pane |
| `GAP` | `$gap` | 1 | between adjacent buttons, tabs and side-by-side panes |
| `PAD_X` | `$pad-x` | 1 | horizontal inner padding: panes, dialogs, inputs, tabs |
| `PAD_Y` | `$pad-y` | 0 | vertical inner padding: dense |
| `ROW` | `$row` | 1 | one text row: labels, checkboxes, settings rows, status lines, section headers |
| `SECTION_GAP` | `$section-gap` | 0 | no blank row between the last field and the action row (1.6.3: 1) |
| `BTN_H` | `$btn-h` | 1 | every button and action row is exactly one row (1.6.3: 3, half-block top/bottom edges) |
| `BORDER_W` | `$border-w` | 1 | a dialog / pane border, one cell per side (used when a body is sized to fit) |
| `BTN_PAD` | `$btn-pad` | 1 | 1 cell each side of a button label |
| `BTN_MIN_W` | `$btn-min-w` | 6 | smallest button ("OK" + padding + edges) |
| `INPUT_H` | `$input-h` | 1 | single-line input, value box and Select: one row, no top/bottom border (1.6.3: 3) |
| `SIDEBAR_W` | `$sidebar-w` | 24 | left pane minimum width (the folder tree) |
| `TREE_W` | `$tree-w` | 38% | left pane default width, % of the screen (View ▸ Wider/Narrower changes it) |
| `TREE_W_MIN` | `$tree-w-min` | 15% | ... and its limits, % |
| `TREE_W_MAX` | `$tree-w-max` | 70% |  |
| `LABEL_W` | `$label-w` | 26 | settings form: label column |
| `VALUE_W` | `$value-w` | 12 | settings form: number value box at the right |
| `DIALOG_W` | `$dialog-w` | 110 | dialog max width |
| `DIALOG_NARROW_W` | `$dialog-narrow-w` | 100 | small forms |
| `DIALOG_WIDE_W` | `$dialog-wide-w` | 132 | dialogs with wide tables (strategies, models, naming) |
| `MENU_MAX_W` | `$menu-max-w` | 72 | drop-down menu max inner width |
| `MENU_MAX_H` | `$menu-max-h` | 40 | drop-down menu max rows before it scrolls |
| `MENU_BOX_H` | `$menu-box-h` | 90% | drop-down box max height, % of the screen |
| `MENUBAR_H` | `$menubar-h` | 1 |  |
| `HUD_H` | `$hud-h` | 2 | bottom status bar (two compact rows) |
| `ACTIVITY_H` | `$activity-h` | 8 | activity panel |
| `DETAIL_H` | `$detail-h` | 3 | review detail line |
| `LIST_BOX_H` | `$list-box-h` | 6 | small bordered list (similar names), max height |
| `BODY_MIN_H` | `$body-min-h` | 3 | a dialog's table / tree / scroll body never shrinks below this |
| `EDITOR_MIN_H` | `$editor-min-h` | 8 | the rules editor's minimum height |
| `CHECK_COLS` | `$check-cols` | 2 | checkbox grid columns (`.check-grid`) |
| `HINT_MAX_H` | `$hint-max-h` | 2 | hint / status lines wrap to at most two rows |
| `SCROLLBAR_W` | `$scrollbar-w` | 1 | scrollbar thickness |

Python code uses the constants (`layout.TREE_W_MIN`, `layout.MENU_MAX_W` …); TCSS uses the variables.
A token's TCSS name must not shadow a theme variable (`BORDER` would become `$border`, the theme's border colour);
`tests/test_v164.py` checks this.

Glyphs (also in `layout.py`): `CHECK_ON = "[x]"`, `CHECK_OFF = "[ ]"`. Ids that go to the right end of an action row:
`END_IDS = {"cancel", "close"}` (or give a button the class `end`).

## Building blocks

| Piece | What it gives you |
|---|---|
| `ButtonRow` | A toolbar: buttons left to right, `$gap` between them, every button `$btn-h` (1) tall, wrapping to the next row when the width runs out (custom `ToolbarLayout`). Cancel / Close (`END_IDS`, or class `end`) sit right-aligned on the same row as the primary actions (on a new row only if they do not fit). `ButtonRow(classes="buttons -end")` right-aligns every row. |
| Buttons | One row, no border: width = label + `$btn-pad` each side, no fixed minimum beyond `$btn-min-w`. A plain button's face is the existing `$panel` (set in `DirlumeApp.DEFAULT_CSS`, so Textual's own primary / hover / pressed colours still win), focus = the theme's bold reverse. |
| `Check` | A `Checkbox` drawn as `[x]` / `[ ]`, so the state reads without colour (Textual draws `▐X▌` for both states). Theme colours kept. |
| `.check-grid` | `Grid(*checks, classes="check-grid")`: checkboxes in `$check-cols` columns, one row each. |
| `FitBody` | Mixin for a dialog screen with a table / tree / scroll body: set `FIT_BODY = "#id"` (a direct child of `.dialog`). The body is as tall as its content, capped so the whole dialog with its margin fits the screen and the action row stays visible; recomputed on mount, resize and when a `StatusLine` appears or vanishes. |
| `Section(title, *widgets, collapsed=False)` | 1.6.5: a collapsible settings section drawn as a thin **rounded box** with the title in its top border, like the main panes: `╭─ ▾ Title ───╮ … ╰───╯`. No blank rows inside (1 cell of horizontal padding). Collapsed it is a **closed two-row box**, `╭─ ▸ Title ───╮` over `╰───╯` (1.6.6; every box is closed). Enter/space while it has the focus, or a click on the title row, toggles it. The border colour comes from the app's colour rules (Dirlume reuses the panes' `$primary 40%`, focus `$primary`); `layout.py` sets none. (`SectionHeader` is kept as an alias of `Section`.) |
| `form_row(label, *widgets, unit="")` | `label (LABEL_W) │ value │ unit` on one line. Give a number box the class `form-value` to get the `$value-w` box at the right; other inputs take the rest of the row. |
| `.dialog` | A modal box with a `$margin` outer margin on every side, `$pad-x` inner padding, no vertical padding, height = its content (header + rows + help + action row), capped by the screen. Variants: `.narrow` (`$dialog-narrow-w`), `.wide` (`$dialog-wide-w`), `.full` (1.6.6: flush with the screen sides, between the menu bar and the status bar, so no strip of the main panes' borders shows beside it; add `.fit` to size it to its content, as the review does). `.tall` was removed in 1.6.4. |
| `.status` | A status line just above the action row: full width, at most `$hint-max-h` rows; `StatusLine` takes no row while empty. |
| `.lbl`, `.hint`, `.dlg-title` | Full-width text rows that wrap (height auto). |
| Panes | `#left` / `#right` on the main screen: 1-cell round borders, a title (`border_title`) and a small bottom-right badge (`border_subtitle`), `$gap` apart. |

## Bordered buttons (1.6.8)

- Form: `border: round <role border>` round ONE label row, `line-pad` 1 → **3 rows**, width = label + 4. This is the most
  compact bordered form (a rounded frame needs a top and a bottom row). `BTN_H = 3`.
- Tokens per role (`primary`, `neutral`, `dismiss`, `danger`), made by `button_tokens(palette)`:
  `$btn-<r>` (default face), `-hover`, `-pressed` (Textual `-active`), `-border` (role hue, 3:1 on every face),
  `-focus` (theme accent ring; another theme accent when it is too close to the border), `-text` (4.5:1 on every face);
  `$btn-disabled`, `-disabled-text`, `-disabled-border`. Faces are 82 / 64 / 46 % tints of the role hue towards the
  background and are never near-white (`near_white`: relative luminance > 0.72 is pulled back to the hue).
- States: default → hover (stronger tint) → pressed (strongest) → released (back to default / hover). Focus keeps the
  face and changes the border to the accent and the label to **bold underline** (no reverse: reverse made white faces).
  Textual's own `tint` / `background-tint` are cleared on buttons.
- GitHub Dark uses Primer hues: primary `#2ea043`, neutral `#8b949e`, dismiss `#6e7681`, danger `#f85149`, focus ring
  `#1f6feb`.
- Dialogs: `DIALOG_MARGIN_X = 2` keeps one free cell between a dialog border and a pane border under it.
- Actions tab rows: `.act-row` (button + state label aligned to the label row).

## Button roles and states (1.6.7 — the one colour exception)

Every button has a **role**, set automatically from its label by `layout.button_role()` (the old Textual `variant` is
only a fallback) and stored as a class (`btn-primary`, `btn-neutral`, `btn-dismiss`, `btn-danger`). Dirlume's
`Button` is `layout.Button`, a Textual `Button` subclass (CSS type still `Button`, so selectors, `query(Button)` and
`Button.Pressed` handlers are unchanged); pass `role=` to override. `layout.button_tcss()` colours the roles and their
states; `layout.button_tokens(palette)` makes the `$btn-*` theme variables, which `themes.Palette.textual()` adds to every
Dirlume theme (`DirlumeApp.get_theme_variable_defaults()` supplies them for any other theme).

| Role | Buttons | Face | Hover | Focus (keyboard) | Label |
|---|---|---|---|---|---|
| primary / affirmative | Start tidy scan, Start deep scan, Apply, Accept all, Accept, Save, Save + accept, Use this strategy, Use these, Finalise + hash, Show the problem item, Build parts, Approve and export, Merge duplicates | `$btn-primary` (GitHub Dark `#238636`) | `$btn-primary-hover` (`#2ea043`) | reversed: face `$btn-primary-text`, label `$btn-primary-focus` (`#196c2e`), bold underline | `$btn-primary-text` (`#ffffff`) |
| neutral | Review proposals…, Dry run, Undo, Tidy instead, Build all proposals, Date to end, Move date to end, Pick models…, Rules only, Add server…, Rescan servers, Insert examples | `$btn-neutral` (`#21262d`) | `$btn-neutral-hover` (`#30363d`) | reversed: label `$btn-neutral-focus` (`#1f6feb`) | `$btn-neutral-text` (`#e6edf3`) |
| dismiss / secondary | Close, Cancel, Close (esc) | `$btn-dismiss` (`#0d1117`, an inset face) | `$btn-dismiss-hover` (`#21262d`) | reversed: label `$btn-dismiss-focus` (`#0d1117`) | `$btn-dismiss-text` (`#7d8590`, muted) |
| destructive | Undo all, Reject, permanent delete, Trash delete (any confirm marked dangerous) | `$btn-danger` (`#da3633`) | `$btn-danger-hover` (`#f85149`) | reversed: label `$btn-danger-focus` (`#b62324`) | `$btn-danger-text` (`#ffffff`) |
| any, disabled | — | `$btn-disabled` (`#161b22`) | — | — | `$btn-disabled-text` (`#484f58`) |

- GitHub Dark uses GitHub Primer's own button colours. Every other theme gets a fallback derived from its own colours:
  primary = `success`, neutral = `panel`, dismiss = `background` with `muted` text, danger = `error`; hover moves 22%
  towards the foreground; the focus label is moved away from the face until it has at least 3:1 contrast.
- **Hover** (mouse) changes only the fill colour. **Focus** (keyboard) is visible without colour: `BTN_FOCUS_STYLE` =
  `bold reverse underline` (the button turns into a light face with a role-coloured, underlined label). A focused
  button under the mouse keeps the reverse + underline. Hover and focus differ from the default and from each other
  (`tests/test_v167.py`).
- Audit: everything except the `Button.btn-<role>[:hover|:focus|:focus:hover|.-active|:disabled]` declarations (values
  `$btn-*` only) and the `btn-*` theme variables is still identical to 1.6.2 (`tests/cssaudit.py`
  `colour_decls(buttons=False)`, `theme_variables()`).
- To reuse: copy `Button`, `button_role`, `button_tokens`, `button_tcss`, add `layout.button_tcss()` to your App CSS and
  the `button_tokens(...)` dict to your theme's `variables`.

## Rhythm rules

1. Every box is closed and drawn once: `tools/frame_scan.py` checks captures for doubled frames (`╭╭`, `│╯`, `╰│` …) and open boxes; `tests/test_v166.py` runs it over every captured screen.
1. No blank rows inside a dialog: each block is a rounded `Section` box (title in the border); the action row follows the last box directly.
2. Every form row is one row: checkboxes, value boxes, inputs and Selects (`$input-h` = 1; a Select's list still drops down). Labels sit in the `$label-w` column, the field on the same row.
3. Every dialog ends with exactly ONE action row: primary actions left, Cancel / Close right-aligned on the same row; a status line, if any, sits just above it.
4. Dialogs are as tall as their content; tables and trees never stretch to fill (`FitBody`).
5. Every dialog keeps a 1-cell margin to the screen edge at every terminal size.
6. Menus: drop-downs are built to an exact cell width, are never wider than the screen and are shifted left so
   their right border is always on screen; no separator at the top/bottom or twice in a row; the brand in the
   menu bar shortens (then hides) before a menu title would be cut.

## Review and Apply changes (1.6.5)

- The review's actions are one `ButtonRow` (Accept all · Accept · Reject · Undo · Undo all · Finalise + hash · Close, keys
  shown in brackets and still bound); Close is right-aligned. Below about 100 columns the row wraps like a toolbar.
- 1.6.6: the review is one flush rounded box sized to its list (`FitBody` caps the list so the details, hint and
  buttons stay on screen); the details follow the last row directly.
- The activity panel never wraps: each log line is one row, ending with `…` when long.
- `Confirm(title, body, ok_label)` (tui_review.py): a yes/no dialog with one action row; Cancel has the focus.
- `ApplyChangesDialog` (tui.py): counts by action type, the plan hash, a dry-run status line and one action row
  (Dry run · Apply · Cancel). With nothing to apply it shows the reason instead (Review proposals… · Close).
- 1.6.7: when finalising stops at a row that breaks a rule, the same dialog (title *Finalise + hash — the reviewed
  plan*) names it — row R of T, change type, rule broken — with **Show the problem item** (focused) · Review proposals…
  · Close. The review then opens filtered to `problems` (also in the `f` cycle) with the cursor on the first; a red `!`
  marks every row that breaks a rule, live; `d` / *Date to end (d)* moves a leading date to the end.

## Reusing it in another app

Copy `layout.py`, keep the tokens, `ToolbarLayout`/`ButtonRow`, `Section`, `form_row` and `GENERIC_TCSS` (add one colour rule,
`Section { border: round <your border colour>; }`), replace
`APP_TCSS`/`DIALOG_SCREENS` with your screens, and set `CSS = layout.tcss() + YOUR_COLOUR_RULES` on the App.
Keep colours out of the layout module; keep sizes out of everything else; copy the audit tests from
`tests/test_v163.py` and `tests/test_v164.py` (no literal spacing outside the module, layout TCSS uses only tokens, colours unchanged).

## Compromises (by design, to keep colours untouched)

- Tabs keep Textual's underline style: pill borders and a filled active tab would need new colours. They get the
  token padding (`$pad-x`) and a `$gap` between tabs. Dirlume has no sub-tab row.
- Buttons are one row with no border (1.6.4), so a button is a block of colour rather than an outline (a thin outline
  would need 3 rows). 1.6.4–1.6.6 used the existing `$panel` face; 1.6.7 colours buttons by role (above).
- Inputs and Selects keep the theme's left/right edge glyphs (`▊ … ▎`, colour from the theme's focus/blur border) so
  a one-row field is still visibly a field; only the top/bottom border rows are gone.
- The right pane's new border reuses the left pane's existing border colours (`$primary 40%`, `$primary` on focus).
