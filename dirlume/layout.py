"""Layout tokens and the shared layout TCSS for Dirlume's Textual TUI (1.6.3).

This module is the ONLY place that holds sizes and spacing: every screen gets its widths, heights, padding, margins,
gaps and alignment from the named tokens below (as TCSS variables such as ``$gap``) and from the reusable widgets
here. Colours are deliberately absent: they stay with the theme and the per-screen colour rules, so a layout change
can never recolour anything. The one exception (1.6.7) is buttons: ``Button`` carries a role and ``button_tcss()`` /
``button_tokens()`` colour the roles and their hover / focus states from ``$btn-*`` theme variables.
See docs/LAYOUT.md — the module is written as a prototype for other Textual apps: copy it, keep the generic part
(tokens, ``ButtonRow``, ``Section``, ``form_row``, ``GENERIC_TCSS``, the button roles) and replace ``APP_TCSS`` with
your own screens.

Units are terminal cells (columns × rows)."""

from __future__ import annotations

import re
from fractions import Fraction

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.geometry import NULL_OFFSET, Region, Size, Spacing
from textual.layout import ArrangeResult, Layout, WidgetPlacement
from textual.widget import Widget
from textual.widgets import Button as _TextualButton
from textual.widgets import Checkbox, Label, Static

# ---------------------------------------------------------------- tokens (cells)
MARGIN = 1          # outer margin around every dialog and full-screen pane
DIALOG_MARGIN_X = 2  # 1.6.8: a dialog's left/right margin: one free cell between its border and a pane border under it
GAP = 1             # between adjacent buttons, tabs and side-by-side panes
PAD_X = 1           # horizontal inner padding: panes, dialogs, inputs, tabs
PAD_Y = 0           # vertical inner padding: dense
ROW = 1             # one text row: labels, checkboxes, settings rows, status lines, section headers
SECTION_GAP = 0     # rows between the last field and the action row (1.6.4: none)
BTN_H = 3           # 1.6.8: a button is the most compact bordered form: thin rounded border + one label row (3 rows)
BORDER_W = 1          # a dialog / pane border is one cell on each side
BTN_PAD = 1         # 1 cell each side of a button label
BTN_MIN_W = 6       # smallest button ("OK" + 1 cell padding each side + the two border cells)
INPUT_H = 1         # inputs, value boxes and selects are one row (1.6.4: side edges only)
SIDEBAR_W = 24      # left pane minimum width (the folder tree)
TREE_W = 38         # left pane default width, % of the screen (View ▸ Wider/Narrower changes it)
TREE_W_MIN = 15     # ... and its limits, %
TREE_W_MAX = 70
LABEL_W = 26        # settings form: label column
VALUE_W = 12        # settings form: number value box at the right
DIALOG_W = 110      # dialog max width
DIALOG_NARROW_W = 100   # small forms
DIALOG_WIDE_W = 132     # dialogs with wide tables (strategies, models, naming)
MENU_MAX_W = 72     # drop-down menu max inner width
MENU_MAX_H = 40     # drop-down menu max rows before it scrolls
MENU_BOX_H = 90     # drop-down box max height, % of the screen
MENUBAR_H = 1
HUD_H = 2           # bottom status bar (two compact rows)
ACTIVITY_H = 8      # activity panel
DETAIL_H = 3        # review detail line
LIST_BOX_H = 6      # small bordered list (similar names), at most
ACTIONS_FULL_H = 21  # 1.6.9: View-pane rows needed for six bordered step rows + the guidance line
BODY_MIN_H = 3      # a dialog's table / tree / text body never shrinks below this
EDITOR_MIN_H = 8    # a text editor body (rules JSON) starts at least this tall
CHECK_COLS = 2      # checkboxes per row in a .check-grid
HINT_MAX_H = 2      # hint / status lines wrap to at most two rows
SCROLLBAR_W = 1     # scrollbar thickness

TOKENS: dict[str, int] = {k: v for k, v in dict(globals()).items() if k.isupper() and isinstance(v, int)}

# glyphs: a checkbox shows its state in characters, not only in colour (1.6.4)
CHECK_ON = "■"      # 2.0.0-a3: App Design Template 1.0 box glyphs (was [x] / [ ])
CHECK_OFF = "□"
RADIO_ON = "◆"      # 2.0.0-a3: template diamonds for radio / active markers
RADIO_OFF = "◇"
END_IDS = frozenset({"cancel", "close"})    # buttons that sit at the right end of an action row


PERCENT = {"TREE_W", "TREE_W_MIN", "TREE_W_MAX", "MENU_BOX_H"}   # these tokens are % of the screen, the rest are cells


def tcss_variables(tokens: dict[str, int] | None = None) -> str:
    """The tokens as TCSS variables: GAP -> ``$gap: 1;``, TREE_W -> ``$tree-w: 38%;`` and so on."""
    return "".join(f"${k.lower().replace('_', '-')}: {v}{'%' if k in PERCENT else ''};\n" for k, v in (tokens or TOKENS).items())


# ---------------------------------------------------------------- generic TCSS (reusable in any Textual app)
GENERIC_TCSS = """
/* buttons: a thin rounded border round one label row, 1 cell of padding each side of the label, 1 cell gap; Cancel/Close at the right end of the row */
Button { width: auto; min-width: $btn-min-w; height: $btn-h; line-pad: $btn-pad; padding: 0; margin: 0 $gap 0 0; border: none; }
ButtonRow { width: 100%; height: auto; margin: $section-gap 0 0 0; }
ButtonRow.-end { margin: 0; }
/* inputs, value boxes and selects: one row, side edges only, 1 cell of inner padding */
Input { width: 100%; height: $input-h; padding: 0 $pad-x; border-top: none; border-bottom: none; }
Select { width: 100%; height: auto; }
Select > SelectCurrent { height: $input-h; padding: 0 $pad-x; border-top: none; border-bottom: none; }
Select:focus > SelectCurrent { border-top: none; border-bottom: none; }
Input:focus { border-top: none; border-bottom: none; }
Checkbox, RadioButton { height: $row; padding: 0; border: none; }
.check-grid { layout: grid; grid-size: $check-cols; grid-gutter: 0 $gap; grid-rows: $row; height: auto; width: 100%; }
.check-grid > * { width: 100%; }
/* tabs: 1 cell of padding, 1 cell gap */
Tabs Tab { padding: 0 $pad-x; margin: 0 $gap 0 0; }
#right Tabs Tab { padding: 0; margin: 0 $gap 0 0; }   /* 1.6.9: View tabs: label + 1 cell, so all ten fit at 140 */
TabPane { padding: 0; }
/* dialogs: size to their content, capped by the screen with a 1-cell outer margin; dense (no vertical padding) */
.dialog { width: 1fr; max-width: $dialog-w; height: auto; max-height: 1fr; margin: $margin $dialog-margin-x; padding: $pad-y $pad-x;
          overflow-y: auto; scrollbar-size-vertical: $scrollbar-w; }
.dialog.narrow { max-width: $dialog-narrow-w; }
.dialog.wide { max-width: $dialog-wide-w; }
/* 1.6.6: full-screen panes are flush with the screen sides (no 1-cell strip where the main panes' borders showed through)
   and leave the menu bar and the status bar visible; .fit = height follows the content (no dead rows) */
.dialog.full { max-width: 100%; height: 1fr; margin: $menubar-h 0 $hud-h 0; }
.dialog.full.fit { height: auto; max-height: 100%; }
.dlg-title { width: 100%; height: auto; padding: 0; margin: 0; }
.lbl, .hint { width: 100%; height: auto; }
.status { width: 100%; height: auto; max-height: $hint-max-h; }
.row { width: 100%; height: auto; }
.row > * { width: 1fr; margin: 0 $gap 0 0; }
.row > Vertical { height: auto; }
/* settings forms: label + value on one line, rows tightly stacked */
.form-row { width: 100%; height: auto; }
.form-row > .form-label { width: $label-w; height: $input-h; padding: 0 $gap 0 0; content-align: left middle; }
.form-row > .form-value { width: $value-w; }
.form-row > Input, .form-row > Select { width: 1fr; }
.form-row > Input.form-value { width: $value-w; }
.form-row > .form-unit { width: auto; height: $input-h; padding: 0 0 0 $gap; content-align: left middle; }
Section { width: 100%; height: auto; padding: 0 $pad-x; border-title-align: left; }
Section > .section-body { width: 100%; height: auto; }
Section.-collapsed > .section-body { display: none; }
"""

DIALOG_SCREENS = ("Prompt", "Choose", "OpenFolder", "ApplyDialog", "TextDialog", "ScanSettings", "ModelPicker", "StrategyScreen",
                  "NamingScreen", "DupesScreen", "RulesScreen", "PartitionDialog", "PartitionScreen", "DeepScanDialog",
                  "EditItemDialog", "ReviewScreen", "ModelPickerDialog", "PathsDialog", "HandoffDialog", "TidyDialog",
                  "SwapSettingsDialog", "Confirm", "ApplyChangesDialog", "PlanHashDialog")

# ---------------------------------------------------------------- Dirlume screens
APP_TCSS = """
/* 1.6.8 Actions tab: one row per step, a bordered button and its state beside it (label aligned to the button text) */
#actions { padding: $pad-y $pad-x; }
.act-row { width: 100%%; height: auto; }
.act-row > .lbl { width: 1fr; height: auto; margin: $row 0 0 $gap; }
/* 1.6.9: a short View pane (80x24) shows the six steps as one-row buttons (role colours kept, no frame) */
#actions.-compact .act-row > .lbl { margin: 0 0 0 $gap; height: $row; }
#actions.-compact Button { height: $row; border: none; }
%(dialogs)s { align: center middle; }
EditItemDialog { align: center top; }   /* 1.6.9: sits over the list, never over the Review's button rows */
/* main screen: tree pane | tabbed pane, 1-cell gap, titled borders with a bottom-right badge */
#main { height: 1fr; }
#left { width: $tree-w; min-width: $sidebar-w; height: 1fr; }
#right { width: 1fr; height: 1fr; margin: 0 0 0 $gap; }
#view-label { width: 100%%; height: $row; padding: 0 $pad-x; }
#tree { height: 1fr; }
#graph, #details, #preview, #insights { padding: 0 $pad-x; }
#search-input { margin: 0; }
#activity { height: $activity-h; padding: 0 $pad-x; text-wrap: nowrap; text-overflow: ellipsis; }   /* 1.6.6: one row per line, … when long */
#hud { height: $hud-h; padding: 0; text-wrap: nowrap; text-overflow: ellipsis; }
/* 3D view */
View3D { height: 1fr; }
View3D > #v3d-canvas, View3D > #v3d-image { height: 1fr; width: 1fr; }
View3D > #v3d-hud { height: $row; padding: 0 $pad-x; }
/* menus */
MenuBar { dock: top; height: $menubar-h; width: 100%%; }
MenuScreen { align: left top; padding: 0; }
MenuScreen > #dropdown { width: auto; height: auto; max-height: $menu-box-h; padding: 0; }
MenuScreen #menu-why { height: auto; padding: 0; }
MenuScreen #menu-why.-one-row { text-wrap: nowrap; text-overflow: ellipsis; }   /* 1.7.5: File menu, one row per reason */
MenuScreen OptionList { width: auto; height: auto; max-height: $menu-max-h; padding: 0; scrollbar-size-vertical: $scrollbar-w;
                        overflow-x: hidden; }
/* dialog bodies size to their content; FitBody caps them so the action row always stays on screen */
#open-tree, #models, #strat, #naming-preview, #dupes, #preview-box, #text-body, #t-body { height: auto; min-height: $body-min-h; }
#rules-text { height: auto; min-height: $editor-min-h; }
#similar-box { height: auto; max-height: $list-box-h; }
#strat-why, #strat-tidy-help, #model-note, #mem, #servers { height: auto; }
/* review + partition (full screen, 1-cell outer margin) */
#rv-title, #pt-title { height: auto; }
#rv-sens { height: auto; max-height: $hint-max-h; }
#rv-warn { height: auto; max-height: $hint-max-h; }   /* 1.6.8: long plan warnings never push the buttons off a small screen */
#pt-table { height: 1fr; }
#rv-table { height: auto; min-height: $body-min-h; }   /* 1.6.6: the list sizes to its rows (FitBody caps it), details follow */
#rv-detail { height: $detail-h; }
#rv-hint, #pt-hint { height: auto; max-height: $hint-max-h; }
#ho-body { height: 1fr; }
"""


def app_tcss() -> str:
    return APP_TCSS % {"dialogs": ", ".join(DIALOG_SCREENS)}


def tcss() -> str:
    """The complete layout stylesheet: variables + generic rules + Dirlume screens."""
    return tcss_variables() + GENERIC_TCSS + app_tcss()


# ---------------------------------------------------------------- toolbar (wrapping button row)
class ToolbarLayout(Layout):
    """Left to right like a toolbar; a child that does not fit starts a new row. Gaps come from each child's right
    margin (dropped at the end of a row). Children with the class ``end`` (or a Cancel/Close button) sit right-aligned
    at the end of the last row — one footer row: primary actions left, Cancel right. A container with the class
    ``-end`` right-aligns every row."""

    name = "toolbar"

    def arrange(self, parent: Widget, children: list[Widget], size: Size, greedy: bool = True) -> ArrangeResult:
        parent.pre_layout(self)
        viewport = parent.app.viewport_size
        width = size.width
        sized = []
        for child in children:
            box = child._get_box_model(size, viewport, Fraction(width), Fraction(size.height), greedy=False)
            sized.append((child, int(box.width), int(box.height), box.margin.right))
        start = [c for c in sized if not is_end(c[0])]
        end = [c for c in sized if is_end(c[0])]
        rows: list[list[tuple[Widget, int, int, int]]] = [[]]
        used = 0
        for item in start:
            if rows[-1] and width and used + item[1] > width:
                rows.append([])
                used = 0
            rows[-1].append(item)
            used += item[1] + item[3]
        end_w = sum(w for _c, w, _h, _g in end) + sum(g for _c, _w, _h, g in end[:-1])
        if end and rows[-1] and width and used + end_w > width:
            rows.append([])
        placements: list[WidgetPlacement] = []
        y = 0
        right_all = parent.has_class("-end")
        for n, row in enumerate(rows):
            last = n == len(rows) - 1
            if not row and not (last and end):
                continue
            total = sum(w for _c, w, _h, _g in row) + sum(g for _c, _w, _h, g in row[:-1])
            x = max(0, width - total) if right_all else 0
            height = max([h for _c, _w, h, _g in row] + ([h for _c, _w, h, _g in end] if last else []))
            for child, w, h, gap in row:
                placements.append(WidgetPlacement(Region(x, y, w, h), NULL_OFFSET, Spacing(), child, 0, False, False, False))
                x += w + gap
            if last and end:
                x = max(x, width - end_w)
                for child, w, h, gap in end:
                    placements.append(WidgetPlacement(Region(x, y, w, h), NULL_OFFSET, Spacing(), child, 0, False, False, False))
                    x += w + gap
            y += height
        return placements


def is_end(widget: Widget) -> bool:
    return widget.has_class("end") or (widget.id or "") in END_IDS


class ButtonRow(Widget):
    """A wrapping row of buttons. ``ButtonRow(classes="buttons -end")`` right-aligns (footer row)."""

    DEFAULT_CSS = ""
    _toolbar = ToolbarLayout()

    @property
    def layout(self) -> Layout:
        return self._toolbar


# ---------------------------------------------------------------- collapsible form sections
class Section(Vertical, can_focus=True):
    """1.6.5: a collapsible settings section drawn as a thin rounded box with its title in the top border, like the
    main panes: ``╭─ ▾ Names ───╮ … ╰───╯``. 1.6.6: collapsed it is a CLOSED two-row box, ``╭─ ▸ Names ───╮`` over
    ``╰───╯`` (every box is closed; 1.6.5's one-row form left it open-ended).

    Enter / space (when the section has the focus) or a click on the title row toggles it. The border colour comes from
    the app's colour rules (Dirlume: the panes' existing ``$primary 40%`` / focus ``$primary``); this module sets no colour."""

    BINDINGS = [Binding("enter,space", "toggle_section", "Collapse / expand", show=False)]

    def __init__(self, title: str, *children: Widget, collapsed: bool = False, id: str | None = None,
                 classes: str = "") -> None:
        super().__init__(id=id, classes=classes)
        self.title_text = title
        self._body = list(children)
        self.collapsed = collapsed
        self.set_class(collapsed, "-collapsed")
        self._set_title()

    def _set_title(self) -> None:
        self.border_title = f"{'▸' if self.collapsed else '▾'} {self.title_text}"

    def compose(self) -> ComposeResult:
        yield Vertical(*self._body, classes="section-body")

    def on_click(self, event: events.Click) -> None:
        if event.y == 0:            # the title row (top border)
            event.stop()
            self.action_toggle_section()

    def action_toggle_section(self) -> None:
        self.toggle()

    def toggle(self) -> None:
        self.collapsed = not self.collapsed
        self.set_class(self.collapsed, "-collapsed")
        self._set_title()


SectionHeader = Section      # 1.6.3 name; the header is now the box's own top border


class Check(Checkbox):
    """A checkbox whose state is readable without colour: ``■`` ticked, ``□`` not ticked (theme colours kept).
    Textual's own checkbox always draws ``▐X▌`` and shows the state only by colour."""

    def __init__(self, label: str = "", value: bool = False, **kw) -> None:
        super().__init__(label, value, **kw)

    @property
    def _button(self) -> Content:
        return Content.assemble((CHECK_ON if self.value else CHECK_OFF, self.get_visual_style("toggle--button")))


class FitBody:
    """Mixin for a dialog screen with a table / tree / scroll body (``FIT_BODY`` = its selector, a direct child of the
    ``.dialog``): the body sizes to its content but is capped so the dialog, with its 1-cell margin, fits the screen
    and the action row stays visible."""

    FIT_BODY = ""

    def on_mount(self) -> None:
        self.call_after_refresh(self.fit_body)  # type: ignore[attr-defined]

    def on_resize(self) -> None:
        self.call_after_refresh(self.fit_body)  # type: ignore[attr-defined]

    def fit_body(self) -> None:
        try:
            body = self.query_one(self.FIT_BODY)  # type: ignore[attr-defined]
            dialog = self.query_one(".dialog")  # type: ignore[attr-defined]
        except Exception:
            return
        others = sum(c.outer_size.height for c in dialog.children if c is not body and c.display)
        m = dialog.styles.margin        # 1.6.6: the dialog's own vertical margin (full panes keep the menu + status bars)
        room = self.size.height - (m.top + m.bottom) - 2 * BORDER_W - 2 * PAD_Y - others  # type: ignore[attr-defined]
        floor = max(BODY_MIN_H, int(body.styles.min_height.value) if body.styles.min_height else 0)
        body.styles.max_height = max(floor, room)


class StatusLine(Static):
    """A status / message line that takes no row while it is empty (no stray blank rows above a button row)."""

    def __init__(self, content="", **kw) -> None:
        kw["classes"] = (kw.get("classes", "") + " status").strip()
        super().__init__(content, **kw)
        self.display = _has_text(content)

    def update(self, content="", *, layout: bool = True) -> None:
        super().update(content, layout=layout)
        shown = _has_text(content)
        if shown != self.display:
            self.display = shown
            fit = getattr(self.screen, "fit_body", None) if self.is_attached else None
            if fit is not None:     # a line appeared / vanished: re-cap the body so the action row stays on screen
                self.screen.call_after_refresh(fit)


def _has_text(content) -> bool:
    plain = content.plain if isinstance(content, Text) else str(content)
    return bool(plain.strip())


def form_row(label: str, *widgets: Widget, unit: str = "", id: str | None = None) -> Horizontal:
    """``label ........ [value]`` on one line."""
    parts: list[Widget] = [Label(label, classes="lbl form-label"), *widgets]
    if unit:
        parts.append(Label(unit, classes="lbl form-unit"))
    return Horizontal(*parts, classes="form-row", id=id)


# ---------------------------------------------------------------- button roles (1.7.0: outline buttons)
# Layout stays colour-free EXCEPT buttons. 1.7.0 (David's spec): a button is a thin ROUNDED border (╭╮╰╯) — the same
# style and colour family as the pop-up / subsection borders (``round $primary`` / ``$primary 40%``) — round one compact
# label row, on the theme's OWN background (transparent: no filled block, never white). Every button has a ROLE and
# its cue is the border + label hue: green accept (``primary``), grey ``neutral`` / ``dismiss``, red ``danger``.
#   default  border ``$btn-<role>-border`` (muted, like ``$primary 40%``), label ``$btn-<role>-text``
#   hover    border ``$btn-<role>-hover`` (the full role hue), label ``$btn-<role>-text-hover`` (a step brighter)
#   pressed  border ``$btn-<role>-pressed`` + a faint dark tint ``$btn-<role>-pressed-bg`` (Textual's ``-active``)
#   released back to default (or hover while the mouse is still on it)
#   focus    border ``$btn-<role>-focus`` = the theme ``$primary`` (blue in GitHub Dark, the pop-up border colour),
#            label bold
BUTTON_ROLES = ("primary", "neutral", "dismiss", "danger")
BUTTON_STATES = ("-border", "-hover", "-pressed", "-pressed-bg", "-focus", "-text", "-text-hover")
BTN_FOCUS_STYLE = "none"                        # 2.0.0-a3: focus = $primary border only, no bold (template Decision 3)
NEAR_WHITE_LUM = 0.72                           # a colour brighter than this counts as "white"

_DANGER_WORDS = ("undo all", "reject", "delete", "permanent", "trash", "erase", "discard")
_DISMISS_WORDS = ("close", "cancel", "esc", "back", "no")
_NEUTRAL_WORDS = ("dry run", "review", "undo", "tidy instead", "build all", "pick ", "insert examples", "rescan",
                  "rules only", "add server", "date to end", "move date")
_PRIMARY_WORDS = ("start", "apply", "accept", "save", "use ", "finalise", "approve", "ok", "yes", "build parts",
                  "rebuild", "build as", "show the problem", "merge")


def button_role(label: str, button_id: str | None = None, variant: str = "default") -> str:
    """The role of a button from its label (and id / variant as a fallback): ``primary`` (affirmative: Start, Apply,
    Accept, Save, Use this strategy, Finalise), ``neutral`` (Review…, Dry run, Undo, Tidy instead, Build all),
    ``dismiss`` (Close, Cancel, Esc) or ``danger`` (permanent delete, Undo all, Reject, Trash delete)."""
    text = " ".join(str(label).lower().split())
    bid = (button_id or "").lower()

    def has(words: tuple[str, ...]) -> bool:
        return any(re.search(rf"(?<![a-z]){re.escape(w.strip())}(?![a-z])", text) for w in words)

    def starts(words: tuple[str, ...]) -> bool:
        return any(re.match(rf"{re.escape(w.strip())}(?![a-z])", text) for w in words)

    if has(_DANGER_WORDS) or variant == "error":
        return "danger"
    if bid in END_IDS or starts(_DISMISS_WORDS):
        return "dismiss"
    if starts(_PRIMARY_WORDS):
        return "primary"
    if has(_NEUTRAL_WORDS):
        return "neutral"
    if has(_PRIMARY_WORDS) or variant in ("primary", "success", "warning"):
        return "primary"
    return "neutral"
    if any(text.startswith(w) or f" {w}" in text for w in _PRIMARY_WORDS) or variant in ("primary", "success", "warning"):
        return "primary"
    return "neutral"


class Button(_TextualButton):
    """A Textual ``Button`` that carries its role as a class (``btn-primary`` … ``btn-danger``). The role comes from
    the label (``button_role``) unless ``role=`` names it. The CSS type stays ``Button``, so every ``Button``
    selector, ``query(Button)`` and ``Button.Pressed`` handler works unchanged."""

    def __init__(self, label=None, variant="default", *, role: str | None = None, classes: str | None = None, **kw) -> None:
        r = role or button_role(str(label or ""), kw.get("id"), variant)
        if r not in BUTTON_ROLES:
            raise ValueError(f"unknown button role {r!r}")
        super().__init__(label, variant, classes=" ".join(c for c in (classes or "", f"btn-{r}") if c), **kw)
        self.role = r

    def set_role(self, role: str) -> None:
        for r in BUTTON_ROLES:
            self.remove_class(f"btn-{r}")
        self.add_class(f"btn-{role}")
        self.role = role


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    """``a`` moved ``t`` (0..1) of the way towards ``b``, as #rrggbb."""
    (r1, g1, b1), (r2, g2, b2) = _hex(a), _hex(b)
    return "#{:02x}{:02x}{:02x}".format(*(round(x + (y - x) * t) for x, y in ((r1, r2), (g1, g2), (b1, b2))))


def _lum(c: str) -> float:
    def ch(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = _hex(c)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable(colour: str, on: str, minimum: float = 3.0) -> str:
    """``colour`` moved towards black or white (away from ``on``) until it has ``minimum`` contrast on ``on``."""
    target = "#000000" if _lum(on) > 0.18 else "#ffffff"
    for i in range(21):
        c = mix(colour, target, i / 20)
        if contrast(c, on) >= minimum:
            return c
    return target


def _text_on(bg: str, light: str, dark: str) -> str:
    return light if contrast(bg, light) >= contrast(bg, dark) else dark


def colour_distance(a: str, b: str) -> float:
    """Euclidean RGB distance (0..441): how visibly two colours differ, hue included."""
    return sum((x - y) ** 2 for x, y in zip(_hex(a), _hex(b), strict=True)) ** 0.5


def near_white(c: str) -> bool:
    return _lum(c) > NEAR_WHITE_LUM


def button_tokens(p) -> dict[str, str]:
    """The ``btn-*`` theme variables for a palette ``p`` (1.7.0 outline buttons). Hues come from the theme itself:
    accept = ``success``, danger = ``error``, neutral = foreground→background grey, dismiss = ``muted``, focus =
    ``primary`` (the pop-up border colour). The default border sits ~45%% of the way to the background (the
    ``$primary 40%%`` subsection family); hover is the full hue; pressed lifts it towards the foreground with a faint tint.
    Labels read 4.5:1 on both the background and the dialog surface."""
    fg, bg, sf = p.foreground, p.background, p.surface
    hues = {"primary": p.success, "neutral": mix(fg, bg, 0.3), "dismiss": p.muted, "danger": p.error}
    out: dict[str, str] = {}
    for role, hue in hues.items():
        out[f"btn-{role}-border"] = mix(hue, bg, 0.45)
        out[f"btn-{role}-hover"] = hue
        out[f"btn-{role}-pressed"] = mix(hue, fg, 0.25)
        out[f"btn-{role}-pressed-bg"] = mix(hue, bg, 0.86)
        base = mix(hue, fg, 0.15) if role in ("primary", "danger") else hue
        text = readable(base, bg, 4.5)
        if contrast(text, sf) < 4.5:
            text = readable(text, sf, 4.5)
        out[f"btn-{role}-text"] = text
        out[f"btn-{role}-text-hover"] = readable(mix(text, fg, 0.4), sf, 4.5)
        out[f"btn-{role}-focus"] = p.primary
    out["btn-disabled-text"] = mix(p.muted, bg, 0.35)
    out["btn-disabled-border"] = mix(p.muted, bg, 0.65)
    if getattr(p, "id", "") in ("huddy", "github-dark", "slate"):   # 2.0.0-a3: template themes keep disabled labels >= 4.5:1
        out["btn-disabled-text"] = readable(readable(p.muted, bg, 4.5), sf, 4.5)
    return out


def button_tcss() -> str:
    """The button colour rules (roles × default / hover / pressed / focus, plus disabled). Every colour is a
    ``$btn-*`` theme variable; the face is ``transparent`` (the theme's own background) except a faint tint while
    pressed. ``tint`` / ``background-tint`` are cleared so Textual's own hover / pressed tints never lighten a face."""
    css = []
    for r in BUTTON_ROLES:
        css.append(f"Button.btn-{r} {{ color: $btn-{r}-text; background: transparent; border: round $btn-{r}-border; "
                   f"text-style: none; tint: transparent; background-tint: transparent; }}\n"
                   f"Button.btn-{r}:hover {{ color: $btn-{r}-text-hover; background: transparent; border: round $btn-{r}-hover; }}\n"
                   f"Button.btn-{r}.-active {{ color: $btn-{r}-text-hover; background: $btn-{r}-pressed-bg; "
                   f"border: round $btn-{r}-pressed; tint: transparent; }}\n"
                   f"Button.btn-{r}:focus {{ color: $btn-{r}-text; background: transparent; border: round $btn-{r}-focus; "
                   f"text-style: {BTN_FOCUS_STYLE}; background-tint: transparent; }}\n"
                   f"Button.btn-{r}:focus:hover {{ color: $btn-{r}-text-hover; background: transparent; "
                   f"border: round $btn-{r}-focus; text-style: {BTN_FOCUS_STYLE}; }}\n"
                   f"Button.btn-{r}:focus.-active {{ background: $btn-{r}-pressed-bg; border: round $btn-{r}-focus; }}\n"
                   f"Button.btn-{r}:disabled {{ color: $btn-disabled-text; background: transparent; "
                   f"border: round $btn-disabled-border; text-style: none; }}\n")
    return "".join(css)
