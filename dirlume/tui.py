"""Textual terminal UI in the style of euporie: a menu bar with drop-down menus on top,
the workspace in the middle, an activity panel and a persistent HUD at the bottom.
Every command lives in the menus (with its shortcut); there is no key footer."""

from __future__ import annotations

import contextlib
import errno
import json
import textwrap
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.timer import Timer
from textual.widgets import (
    Checkbox,
    DataTable,
    DirectoryTree,
    Input,
    Label,
    OptionList,
    RichLog,
    Select,
    Static,
    TabbedContent,
    TabPane,
    Tabs,
    TextArea,
    Tree,
)

from . import __version__, insights, layout, memguard, models, naming, ops, remote, sysinfo, termgraph, themes
from . import apply as applymod
from . import identical as identmod
from . import review as reviewmod
from .layout import Button, ButtonRow, Check, FitBody, Section, StatusLine, form_row
from .llm import LLMConfig
from .menubar import SEP, Item, Menu, MenuBar, MenuScreen
from .methods import METHODS
from .proposal import Spec
from .scan import format_bytes
from .settings import Settings
from .termgfx import Graphics, detect
from .tui_partition import PartitionDialog, PartitionScreen
from .tui_review import Confirm, DeepScanDialog, HandoffDialog, ModelPickerDialog, PathsDialog, ReviewScreen
from .tui_tidy import SWAP_LABEL, SwapSettingsDialog, TidyDialog
from .userrules import EXAMPLE_RULES, Rule
from .view3d import View3D
from .workspace import ALGORITHMS, StaleJob, Workspace

if TYPE_CHECKING:
    from .web import WebServer


def swap_safe(fn):
    """1.3: a worker that may talk to a local model reports a swap-protection stop instead of crashing the app
    (memguard.SwapStop is a BaseException so no `except Exception` can swallow it)."""
    import functools

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except memguard.SwapStop as exc:
            self.call_from_thread(self.log_msg, f"[red]Stopped by swap protection: {exc}[/]")
            self.call_from_thread(self.notify, f"Stopped by swap protection: {exc}", severity="error", timeout=10)
            return None
    return wrapper

TABS = [("tab-actions", "Actions"), ("tab-3d", "3D"), ("tab-graph", "2D graph"), ("tab-details", "Details"), ("tab-compare", "Compare"),
        ("tab-preview", "Dry run"), ("tab-strategies", "Strategies"), ("tab-insights", "Insights"),
        ("tab-search", "Search"), ("tab-log", "Log")]
# 1.6.9: short View tab labels for a narrow pane (every tab stays identifiable at 80 columns)
TAB_SHORT = {"tab-actions": "Act", "tab-3d": "3D", "tab-graph": "2D", "tab-details": "Info", "tab-compare": "Cmp",
             "tab-preview": "Dry", "tab-strategies": "Strat", "tab-insights": "Stats", "tab-search": "Find", "tab-log": "Log"}
# 1.6.8: the Actions tab — the six workflow steps, their buttons and the action each runs
ACTION_STEPS = [(1, "1 Scan / Tidy (z)"), (2, "2 Review (V)"), (3, "3 Finalise + hash (H)"), (4, "4 Dry run"),
                (5, "5 Apply"), (6, "6 Undo / History (U)")]
ACTION_RUN = {1: "tidy", 2: "review", 3: "plan_hash", 4: "apply_changes", 5: "apply_changes", 6: "undo_pick"}
MOUSE_3D = """3D view (focus it with 1 or a click)
  ← → ↑ ↓ rotate · shift+arrows pan · + / - zoom · Home reset · [ / ] previous / next node
  backspace parent · enter expand/collapse files · space auto-spin · g graphics ↔ braille
  mouse: drag rotate · right-drag or shift-drag pan · wheel zoom · click select"""


# ---------------------------------------------------------------- small dialogs
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

class Prompt(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, value: str = "", placeholder: str = "", hint: str = "", danger: bool = False):
        super().__init__()
        self.title_text, self.value, self.placeholder, self.hint, self.danger = title, value, placeholder, hint, danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(Text(self.title_text, style="bold red") if self.danger else self.title_text, classes="dlg-title")
            yield Input(self.value, placeholder=self.placeholder, id="prompt-input")
            if self.danger and self.hint:   # 1.5: the delete warning, red, before the user confirms
                yield Static(Text(self.hint, style="bold red"), id="prompt-warn")
            else:
                yield Label(self.hint or "Enter to confirm · Esc to cancel", classes="hint")

    @on(Input.Submitted)
    def done(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Choose(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, options: list[tuple[str, str]], highlight: str | None = None):
        super().__init__()
        self.title_text, self.options, self.highlight = title, options, highlight

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.title_text, classes="dlg-title")
            yield OptionList(*[label for _, label in self.options], id="choose-list")

    def on_mount(self) -> None:
        ids = [k for k, _ in self.options]
        if self.highlight in ids:
            self.query_one(OptionList).highlighted = ids.index(self.highlight)

    @on(OptionList.OptionSelected)
    def picked(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.options[event.option_index][0])

    def action_cancel(self) -> None:
        self.dismiss(None)


class TextDialog(FitBody, ModalScreen[None]):
    FIT_BODY = "#text-body"
    BINDINGS = [Binding("escape,q", "close", "Close")]

    def __init__(self, title: str, body: str | Text):
        super().__init__()
        self.title_text, self.body = title, body

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide tall"):
            yield Label(self.title_text, classes="dlg-title")
            with VerticalScroll(id="text-body"):
                yield Static(self.body)
            yield Label("Esc to close", classes="hint")

    def action_close(self) -> None:
        self.dismiss(None)


def brand_version(v: str | None = None) -> str:
    """2.0.0-a1: the menu-bar brand keeps 1.7.5's width, so every menu title and drop-down stays where it was (a longer
    brand shifted the Tools drop-down onto a pane corner): a prerelease X.Y.Z-aN shows as X.YaN there; --version, About
    and Help show the full version."""
    v = v or __version__
    parts = v.split("-", 1)
    nums = parts[0].split(".")
    if len(parts) == 2 and len(nums) == 3 and parts[1][:1] in ("a", "b") and parts[1][1:].isdigit():
        return f"{nums[0]}.{nums[1]}{parts[1]}"
    return v


def short_path(path: str, width: int = 44) -> str:
    """1.6.8: a path shortened for display only: ~ for the home folder, then …/last/parts when still too long."""
    home = str(Path.home())
    p = "~" + path[len(home):] if path == home or path.startswith(home + "/") else path
    if len(p) <= width:
        return p
    parts = p.split("/")
    tail = parts[-1]
    for part in reversed(parts[:-1]):
        if len(part) + len(tail) + 3 > width:
            break
        tail = part + "/" + tail
    return "…/" + tail


class PlanHashDialog(ModalScreen[str | None]):
    """1.6.8: the finalised plan hash with real buttons: Accept (→ Apply changes: dry run, then apply), Edit / Adjust
    (→ back to the review), Copy command (the dry-run command, full path, to the clipboard), Close. Sized to its
    content; the hash has its own row; the commands show a shortened path (the copied command has the full one)."""
    BINDINGS = [Binding("escape", "close", "Close")]

    def __init__(self, plan_hash: str, root: str, exported: str):
        super().__init__()
        self.plan_hash, self.root, self.exported = plan_hash, root, exported

    def command(self, short: bool = False) -> str:
        import shlex
        if short:      # display: shortened path and hash (Copy command copies the full, runnable command)
            return f"dirlume apply-plan {shlex.quote(short_path(self.root, 32))} --hash {self.plan_hash[:12]}… --dry-run"
        return f"dirlume apply-plan {shlex.quote(self.root)} --hash {self.plan_hash} --dry-run"

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Reviewed plan hash — finalised", classes="dlg-title")
            yield Label(self.plan_hash, id="ph-hash")
            yield Label("Apply runs only this exact plan. Accept opens Apply changes (dry run first, then apply on "
                        "your confirm). From a shell (Copy command copies it in full):", classes="lbl")
            yield Label("  " + self.command(short=True), classes="lbl", id="ph-cmd")
            yield Label(f"Hash exported to {short_path(self.exported, 60)}", classes="hint", id="ph-export")
            yield StatusLine("", id="ph-status")
            with ButtonRow(classes="buttons"):
                yield Button("Accept", id="accept", role="primary")
                yield Button("Edit / Adjust", id="edit", role="neutral")
                yield Button("Copy command", id="copy", role="neutral")
                yield Button("Close", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#accept", Button).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "copy":
            self.app.copy_to_clipboard(self.command())
            self.query_one("#ph-status", StatusLine).update("Copied the dry-run command (with the full folder path).")
        elif bid in ("accept", "edit"):
            self.dismiss(bid)
        else:
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class OpenFolder(FitBody, ModalScreen[str | None]):
    FIT_BODY = "#open-tree"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, start: str, recent: list[str]):
        super().__init__()
        self.start, self.recent = start, recent

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide tall"):
            yield Label("Choose the folder to organise", classes="dlg-title")
            yield Input(self.start, id="open-input")
            if self.recent:
                yield Label("Recent: " + "  ·  ".join(self.recent[:4]), classes="hint")
            yield DirectoryTree(self.start if Path(self.start).is_dir() else str(Path.home()), id="open-tree")
            yield Label("Pick a folder in the tree or type a path, then Enter (Esc cancels)", classes="hint")

    @on(DirectoryTree.DirectorySelected)
    def chose(self, event: DirectoryTree.DirectorySelected) -> None:
        event.stop()
        self.query_one("#open-input", Input).value = str(event.path)

    @on(DirectoryTree.NodeHighlighted)
    def hovered(self, event: DirectoryTree.NodeHighlighted) -> None:
        event.stop()

    @on(Input.Submitted)
    def done(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ScanSettings(ModalScreen[dict | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg

    def compose(self) -> ComposeResult:
        c = self.cfg
        with Vertical(classes="dialog narrow"):
            yield Label("Scan settings", classes="dlg-title")
            yield Section("Skip and ignore — comma-separated; also read from .dirlumeignore",
                          form_row("Folders to skip", Input(", ".join(c.skip_dirs), id="skip", placeholder="globs, e.g. node_modules, .git")),
                          form_row("Ignore patterns", Input(", ".join(c.ignore), id="ignore", placeholder="*.tmp, build/, /Archive/2019/*")))
            yield Section("Limits",
                          form_row("Maximum files", Input("" if c.max_files is None else str(c.max_files), id="maxf", type="integer",
                                                          classes="form-value"), unit="empty = unlimited"),
                          form_row("Extraction workers", Input(str(c.workers), id="workers", type="integer", classes="form-value"),
                                   unit="0 = auto"))
            yield Section("Options",
                          Check("Include hidden files and folders", c.include_hidden, id="hidden"),
                          Check("Read file contents (PDF, Office, EXIF, text)", c.extract_content, id="content"),
                          Check("Cache extracted contents between scans", c.cache, id="cache"))
            yield Static("Saving rescans the folder; nothing is moved.", id="scan-msg", classes="status hint")
            with ButtonRow(classes="buttons"):
                yield Button("Save and rescan", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "ok":
            self.dismiss(None)
            return
        maxf = self.query_one("#maxf", Input).value.strip()
        workers = self.query_one("#workers", Input).value.strip()
        self.dismiss({"skip_dirs": [s.strip() for s in self.query_one("#skip", Input).value.split(",") if s.strip()],
                      "ignore": [s.strip() for s in self.query_one("#ignore", Input).value.split(",") if s.strip()],
                      "max_files": int(maxf) if maxf else None, "workers": int(workers or 0),
                      "include_hidden": self.query_one("#hidden", Checkbox).value,
                      "extract_content": self.query_one("#content", Checkbox).value,
                      "cache": self.query_one("#cache", Checkbox).value})

    def action_cancel(self) -> None:
        self.dismiss(None)


class ApplyChangesDialog(ModalScreen[str | None]):
    """1.6.5: File / Tools ▸ Apply changes… — accepted counts by action, the plan hash, a dry run, then apply on confirm.

    reason != "": nothing to apply; the dialog explains why and offers the review. 1.6.7: problem = the item finalising stopped
    at (row, change type, rule) with 'Show the problem item'. Dismisses with "apply", "review", "problem" or None."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, plan: reviewmod.ReviewPlan | None, reason: str = "", problem: reviewmod.PlanProblem | None = None,
                 title: str = "Apply changes — the reviewed plan"):
        super().__init__()
        self.plan, self.reason, self.problem, self.title_text = plan, reason, problem, title
        self.dry_ok = False

    @staticmethod
    def problem_text(plan: reviewmod.ReviewPlan | None, pb: reviewmod.PlanProblem) -> str:
        """Plain words: which row, what kind of change, which rule. Names only as the review shows them; never contents."""
        others = 0
        if plan is not None:
            others = sum(1 for i in plan.problem_items() if i.status == "accepted" and i.id != pb.item_id)
        more = f" ({others} more accepted row{'s' if others != 1 else ''} with a problem)" if others else ""
        fix = ("d moves the date to the end, e edits the name, x rejects the change" if "date at the start" in pb.rule
               else "e edits it, x rejects the change")
        return (f"The plan cannot be finalised yet: one accepted change breaks a rule{more}.\n"
                f"Problem: row {pb.row} of {pb.total} · {pb.change} · rule broken: {pb.rule}.\n"
                f"Show the problem item opens the review on it: {fix}.")

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.title_text, classes="dlg-title")
            if self.problem is not None:
                yield Label(self.problem_text(self.plan, self.problem), classes="lbl", id="ap-reason")
                with ButtonRow(classes="buttons"):
                    yield Button("Show the problem item", id="problem", variant="primary")
                    yield Button("Review proposals…", id="review", disabled=self.plan is None)
                    yield Button("Close", id="cancel")
                return
            if self.reason or self.plan is None:
                yield Label(self.reason or "Nothing to apply.", classes="lbl", id="ap-reason")
                with ButtonRow(classes="buttons"):
                    yield Button("Review proposals…", id="review", disabled=self.plan is None)
                    yield Button("Close", id="cancel")
                return
            plan = self.plan
            counts = reviewmod.action_counts(plan)
            total = sum(counts.values())
            rows = [f"{n:>6}  {label}" for key, label in reviewmod.ACTION_LABELS if (n := counts[key])]
            yield Label(f"{total} accepted changes:", classes="lbl", id="ap-total")
            yield Static("\n".join(rows), id="ap-counts")
            yield Label(f"Plan hash {plan.hash}", classes="lbl", id="ap-hash")
            warn = reviewmod.delete_warning(plan) if plan.is_tidy else ""
            if warn:
                yield Static(Text(warn, style="bold red"), id="ap-warn")
            perm = reviewmod.permanent_count(plan)
            undo = ("Afterwards History ▸ Undo (u) reverts it" + (", except the permanently deleted copies." if perm else "."))
            yield Label(undo, classes="hint", id="ap-undo")
            yield StatusLine("Dry run first: it re-checks every file and changes nothing.", id="ap-dry")
            with ButtonRow(classes="buttons"):
                yield Button("Dry run", id="dry", variant="primary")
                yield Button("Apply…" if perm else "Apply", id="apply", variant="warning", disabled=True)
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        btn = self.query("#problem") or self.query("#dry") or self.query("#cancel")
        btn.first().focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "dry":
            event.button.disabled = True
            self.query_one("#ap-dry", StatusLine).update("Dry run: checking every file…")
            self._dry_run()
        elif bid == "apply" and self.dry_ok:
            self.dismiss("apply")
        elif bid == "review":
            self.dismiss("review")
        elif bid == "problem":
            self.dismiss("problem")
        elif bid == "cancel":
            self.dismiss(None)

    @work(thread=True, exclusive=True, group="apply-dry")
    def _dry_run(self) -> None:
        assert self.plan is not None
        try:
            with self.app.busy(  # type: ignore[attr-defined]
                    "dry run", "verifying hashes and contents (nothing is written)"):
                c = reviewmod.dry_run_counts(self.plan, self.plan.hash)
        except Exception as exc:
            self.app.call_from_thread(self._dry_done, None, str(exc))
            return
        self.app.call_from_thread(self._dry_done, c, "")

    def _dry_done(self, c: dict | None, err: str) -> None:
        line = self.query_one("#ap-dry", StatusLine)
        if c is None:
            line.update(Text(f"Dry run refused: {err} Nothing changed.", style="bold red"))
            self.query_one("#dry", Button).disabled = False
            return
        extra = "".join(f" · {n} {lbl}" for n, lbl in ((c["trash"], "to the Trash"), (c["delete"], "PERMANENT deletes")) if n)
        line.update(f"Dry run OK: {c['checked']} checked, hash + contents match · {c['renames_moves']} moves/renames{extra} · "
                    "nothing changed on disk. Apply is a separate step and asks to confirm.")
        self.dry_ok = True
        self.app._dry_ok_hash = self.plan.hash        # type: ignore[attr-defined]  # 1.6.8: the Actions tab shows it
        self.query_one("#apply", Button).disabled = False
        # 1.6.8: the focus goes to Cancel, NOT to Apply. 1.6.7 focused Apply here, so the Enter that started the dry run,
        # pressed once more, applied the plan at once (that is how a "dry run" seemed to create _Duplicates).
        self.query_one("#cancel", Button).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)


class ApplyDialog(FitBody, ModalScreen[tuple[str, str] | None]):
    FIT_BODY = "#preview-box"
    """Dry-run preview, then the user chooses in-place (journal) or a separate copy - every time."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, label: str, preview: str, default_dest: str, default_mode: str):
        super().__init__()
        self.label, self.preview, self.default_dest, self.default_mode = label, preview, default_dest, default_mode

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide tall"):
            yield Label(f"Apply “{self.label}” — dry run", classes="dlg-title")
            with VerticalScroll(id="preview-box"):
                yield Static(Text(self.preview), id="preview-text")
            yield Label("Copy destination (copy mode only; must be outside the folder, new or empty):")
            yield Input(self.default_dest, id="dest")
            with ButtonRow(classes="buttons"):
                yield Button("Apply in place (undoable)", id="inplace", variant="warning")
                yield Button("Build as a separate copy", id="copy", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        # 1.6.8: this is a dry-run preview; the safe answer has the focus (1.6.7 focused an apply button: Enter applied)
        self.query_one("#cancel", Button).focus()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "inplace":
            self.dismiss(("in-place", ""))
        elif event.button.id == "copy":
            self.dismiss(("copy", self.query_one("#dest", Input).value))
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- model picker
class ModelPicker(FitBody, ModalScreen[dict | None]):
    FIT_BODY = "#models"
    """Shown before the first scan: probe servers, estimate RAM per model, recommend one."""
    BINDINGS = [Binding("escape", "cancel", "Cancel"), Binding("r", "probe", "Rescan servers"),
                Binding("n", "rules_only", "Rules only"), Binding("a", "add_server", "Add server")]

    def __init__(self, extra: dict[str, str], current: str = "", first_run: bool = False, context: int = 8192):
        super().__init__()
        self.extra, self.current, self.first_run, self.context = dict(extra), current, first_run, context
        self.found: list[models.ModelInfo] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide tall", id="model-dialog"):
            yield Label("Choose a model — before scanning" if self.first_run else "Choose a model", classes="dlg-title")
            yield Static("Reading memory and probing local Ollama, LM Studio and OpenAI-compatible servers (local only) …", id="mem")
            yield Static("", id="servers")
            yield DataTable(id="models", cursor_type="row", zebra_stripes=True)
            yield Static("", id="model-note", classes="hint")
            with ButtonRow(classes="buttons"):
                yield Button("Use selected model", id="use", variant="primary")
                yield Button("Rules only (n)", id="rules")
                yield Button("Add server… (a)", id="add")
                yield Button("Rescan servers", id="probe")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        t = self.query_one("#models", DataTable)
        t.add_columns("", "Model", "Server", "Params", "Quant", "RAM est.", "Fit", "Note")
        self.action_probe()

    @work(thread=True, exclusive=True)
    @swap_safe
    def action_probe(self) -> None:
        mem = sysinfo.memory()
        res = models.probe_all(self.extra, mem, self.context)
        self.app.call_from_thread(self._show, res)

    def _show(self, res: models.Probe) -> None:
        mem = res.memory
        if mem and mem.total:
            uni = f" · unified memory, GPU budget {mem.gpu_budget / models.GiB:.1f} GiB" if mem.unified else ""
            self.query_one("#mem", Static).update(Text.from_markup(
                f"[b]Memory[/b] {mem.total_gb:.1f} GiB total · {mem.available_gb:.1f} GiB available{uni} · source {mem.source}"
                f" · context {self.context} tokens"))
        self.query_one("#servers", Static).update(Text("Servers: " + " · ".join(f"{k}: {v}" for k, v in res.servers.items())))
        self.found = res.models
        t = self.query_one("#models", DataTable)
        t.clear()
        colours = {"fits": "green", "tight": "yellow", "too big": "red", "remote": "cyan", "unknown": "dim"}
        best_row = 0
        for i, m in enumerate(res.models):
            if m.id == self.current or (m.recommended and not self.current):
                best_row = i
            t.add_row("★" if m.recommended else ("·" if m.kind == "chat" else "e"), m.id, m.server,
                      f"{m.params_b:g}B" if m.params_b else "–", m.quant or "–",
                      f"{m.ram_bytes / models.GiB:.1f} GiB" if m.ram_bytes else "–",
                      Text(m.fit, style=colours.get(m.fit, "")), m.note + (" · embeddings" if m.kind == "embedding" else ""), key=str(i))
        if res.models:
            t.move_cursor(row=best_row)
            rec = next((m for m in res.models if m.recommended), None)
            self.query_one("#model-note", Static).update(
                f"★ recommended: {rec.label} — the largest chat model that fits your free memory." if rec else
                "No model fits comfortably; choose a smaller one or use rules only.")
        else:
            self.query_one("#model-note", Static).update("No model server found. Start Ollama or LM Studio and press r, "
                                                         "add a server, or continue with rules only.")
        t.focus()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "cancel":
            self.dismiss(None)
        elif bid == "rules":
            self.dismiss({"rules_only": True})
        elif bid == "probe":
            self.action_probe()
        elif bid == "add":
            def got(url):
                if url:
                    self.extra[f"openai-{len(self.extra) + 1}"] = url.strip()
                    self.action_probe()
            self.app.push_screen(Prompt("OpenAI-compatible server URL", "http://localhost:8000/v1"), got)
        elif bid == "use":
            self._use()

    @on(DataTable.RowSelected, "#models")
    def row_chosen(self, event: DataTable.RowSelected) -> None:
        self._use()

    def action_rules_only(self) -> None:
        self.dismiss({"rules_only": True})

    def action_add_server(self) -> None:
        self.query_one("#add", Button).press()

    def _use(self) -> None:
        t = self.query_one("#models", DataTable)
        if not self.found:
            self.dismiss({"rules_only": True})
            return
        m = self.found[t.cursor_row]
        self.dismiss({"model": m, "extra": self.extra})

    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- strategies
class StrategyScreen(FitBody, ModalScreen[str | None]):
    FIT_BODY = "#strat"
    BINDINGS = [Binding("escape", "cancel", "Cancel"), Binding("z", "tidy", "Tidy", show=False)]

    def __init__(self, strategies, engine: str):
        super().__init__()
        self.strategies, self.engine = strategies, engine

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide tall"):
            yield Label(f"Suggested organisation strategies ({self.engine})", classes="dlg-title")
            yield DataTable(id="strat", cursor_type="row", zebra_stripes=True)
            yield Static("", id="strat-why")
            yield Static(Text("Or keep your folders as they are: Tidy (z) fixes bad names only, consolidates identical files and "
                              "proposes sensitive files for _Sensitive_Data — review-first, nothing moves until you apply.",
                              style="dim"), id="strat-tidy-help")
            with ButtonRow(classes="buttons"):
                yield Button("Use this strategy", id="use", variant="primary")
                yield Button("Build all proposals", id="all")
                yield Button("Tidy instead (z)", id="tidy")
                yield Button("Close", id="cancel")

    def on_mount(self) -> None:
        t = self.query_one("#strat", DataTable)
        t.add_columns("#", "Score", "Strategy", "Rules", "Model", "Naming")
        for i, s in enumerate(self.strategies):
            t.add_row(str(i + 1), f"{s.score:.0f}", s.label, f"{s.rule_score:.0f}", "–" if s.llm_score is None else f"{s.llm_score:.0f}",
                      s.naming, key=s.id)
        t.focus()
        self._why(0)

    @on(DataTable.RowHighlighted, "#strat")
    def hl(self, event: DataTable.RowHighlighted) -> None:
        self._why(event.cursor_row)

    def _why(self, i: int) -> None:
        if 0 <= i < len(self.strategies):
            s = self.strategies[i]
            self.query_one("#strat-why", Static).update(Text(f"{s.label}: " + " · ".join(s.reasons)))

    @on(DataTable.RowSelected, "#strat")
    def chosen(self, event: DataTable.RowSelected) -> None:
        self.dismiss(str(event.row_key.value))

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "use":
            t = self.query_one("#strat", DataTable)
            self.dismiss(self.strategies[t.cursor_row].id if self.strategies else None)
        elif event.button.id == "all":
            self.dismiss("__all__")
        elif event.button.id == "tidy":
            self.dismiss("__tidy__")
        else:
            self.dismiss(None)

    def action_tidy(self) -> None:
        """1.6.2: Tidy from the strategies popup — the same folder, keeps its structure."""
        self.dismiss("__tidy__")

    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- naming
class NamingScreen(FitBody, ModalScreen[tuple[naming.NamingConvention, bool] | None]):
    FIT_BODY = "#naming-preview"
    """Pick a naming convention with a live preview on files from the current folder."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, conv: naming.NamingConvention, auto: bool, samples: list[naming.NameContext]):
        super().__init__()
        self.conv = naming.NamingConvention.from_dict(conv.to_dict())
        self.auto = auto
        self.samples = samples or naming.EXAMPLES
        self._loading = True

    def compose(self) -> ComposeResult:
        c = self.conv
        with Vertical(classes="dialog wide tall"):
            yield Label("Naming conventions", classes="dlg-title")
            with Horizontal(classes="row"):
                yield Select([(v[0], k) for k, v in naming.PRESETS.items()] + [("Custom template", "custom")],
                             value=c.preset if c.preset in naming.PRESETS else "custom", id="preset", allow_blank=False)
                yield Select([(f"version {k}", k) for k in naming.VERSION_FORMATS], value=c.version_format, id="version", allow_blank=False)
                yield Select([(f"case {k}", k) for k in naming.CASES], value=c.case, id="case", allow_blank=False)
            with Horizontal(classes="row"):
                yield Select([(f"date {k}", k) for k in naming.DATE_FORMATS], value=c.date_format, id="datefmt", allow_blank=False)
                yield Select([(f"valid on {k}", k) for k in naming.TARGET_OS], value=c.target_os, id="os", allow_blank=False)
                yield Input(str(c.max_length), id="maxlen", type="integer", placeholder="max length")
            yield Label("Template — tokens: " + " ".join("{" + t + "}" for t in naming.TOKENS), classes="hint")
            yield Input(c.template, id="template")
            with Horizontal(classes="row"):
                yield Input(c.project, id="project", placeholder="{project} value (blank = from facts)")
                yield Input(c.client, id="client", placeholder="{client} value")
            yield Check("Follow each method's natural convention (Johnny.Decimal → ID prefix, Chronological → date first …)",
                           self.auto, id="auto")
            yield Check("Use model-proposed name stems (Models ▸ LLM name stems)", c.use_llm_stems, id="stems")
            yield Static("", id="naming-desc", classes="hint")
            yield DataTable(id="naming-preview", zebra_stripes=True)
            with ButtonRow(classes="buttons"):
                yield Button("Apply to all proposals", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        t = self.query_one("#naming-preview", DataTable)
        t.add_columns("Current name", "New name", "Issues")
        self.refresh_preview()
        self.call_after_refresh(self._loaded)

    def _loaded(self) -> None:
        self._loading = False

    def _read(self) -> naming.NamingConvention | str:
        c = naming.NamingConvention.from_dict(self.conv.to_dict())
        c.version_format = str(self.query_one("#version", Select).value)
        c.case = str(self.query_one("#case", Select).value)
        c.date_format = str(self.query_one("#datefmt", Select).value)
        c.target_os = str(self.query_one("#os", Select).value)
        c.template = self.query_one("#template", Input).value
        c.project = self.query_one("#project", Input).value.strip()
        c.client = self.query_one("#client", Input).value.strip()
        c.use_llm_stems = self.query_one("#stems", Checkbox).value
        try:
            c.max_length = int(self.query_one("#maxlen", Input).value or 80)
            c.validate()
        except ValueError as exc:
            return str(exc)
        return c

    @on(Select.Changed, "#preset")
    def preset_changed(self, event: Select.Changed) -> None:
        if event.value in naming.PRESETS and not self._loading:
            p = naming.preset(str(event.value))
            p.version_format = str(self.query_one("#version", Select).value)
            p.target_os = str(self.query_one("#os", Select).value)
            self.conv = p
            self.query_one("#template", Input).value = p.template
            self.query_one("#case", Select).value = p.case
            self.query_one("#datefmt", Select).value = p.date_format
            self.query_one("#auto", Checkbox).value = False  # an explicit choice overrides "follow each method"
        self.refresh_preview()

    @on(Select.Changed, "#version,#case,#datefmt,#os")
    @on(Input.Changed)
    @on(Checkbox.Changed)
    def changed(self, event) -> None:
        if not self._loading and getattr(event, "control", None) is not None and event.control.id in ("template", "case"):
            self.query_one("#auto", Checkbox).value = False
        self.refresh_preview()

    def refresh_preview(self) -> None:
        c = self._read()
        t = self.query_one("#naming-preview", DataTable)
        t.clear()
        desc = self.query_one("#naming-desc", Static)
        if isinstance(c, str):
            desc.update(Text(f"⚠ {c}", style="bold red"))
            return
        pid = self.conv.preset
        same = pid in naming.PRESETS and c.template == naming.preset(pid).template
        desc.update(naming.PRESETS[pid][1] if same else f"Custom template {c.template}")
        for old, new, probs in naming.preview(c, self.samples[:14]):
            t.add_row(old, new, Text(", ".join(probs) or "ok", style="red" if probs else "green"))

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "ok":
            self.dismiss(None)
            return
        c = self._read()
        if isinstance(c, str):
            self.app.bell()
            return
        pid = self.conv.preset
        c.preset = pid if pid in naming.PRESETS and c.template == naming.preset(pid).template else "custom"
        self.dismiss((c, self.query_one("#auto", Checkbox).value))

    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- duplicates & rules
class DupesScreen(FitBody, ModalScreen[str | None]):
    FIT_BODY = "#dupes"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, groups, similar, tree):
        super().__init__()
        self.groups, self.similar, self.ftree = groups, similar, tree

    def compose(self) -> ComposeResult:
        wasted = sum(g.wasted for g in self.groups)
        with Vertical(classes="dialog wide tall"):
            yield Label(f"Duplicates: {sum(len(g.ids) - 1 for g in self.groups)} extra copies in {len(self.groups)} groups · "
                        f"{format_bytes(wasted)} reclaimable · {identmod.NOTE}", classes="dlg-title", id="dupes-title")
            yield DataTable(id="dupes", zebra_stripes=True, cursor_type="row")
            yield Label(f"Similar names (not identical content): {len(self.similar)} groups", classes="hint")
            with VerticalScroll(id="similar-box"):
                yield Static(Text("\n".join("  ≈ " + "  |  ".join(g[:4]) for g in self.similar[:60]) or "none"))
            yield Label("Merge keeps one copy per group and moves the others to .dirlume/duplicates/ — undo with History ▸ Undo.",
                        classes="hint")
            with ButtonRow(classes="buttons"):
                yield Button("Merge duplicates", id="merge", variant="warning", disabled=not self.groups)
                yield Button("Close", id="cancel")

    def on_mount(self) -> None:
        t = self.query_one("#dupes", DataTable)
        t.add_columns("Size", "Copies", "Keep", "Others")
        byid = {f.id: f for f in self.ftree.files}
        for g in self.groups[:500]:
            t.add_row(format_bytes(g.size), str(len(g.ids)), byid[g.keep].rel,
                      ", ".join(byid[i].rel for i in g.ids if i != g.keep)[:120])

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss("merge" if event.button.id == "merge" else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class RulesScreen(FitBody, ModalScreen[list | None]):
    FIT_BODY = "#rules-text"
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, rules: list[dict]):
        super().__init__()
        self.rules = rules

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide tall"):
            yield Label("Rules — conditions → actions, first match wins (JSON)", classes="dlg-title")
            yield Label("fields: name ext path size age_days content kind tag date topic project · ops: is is_not in contains "
                        "not_contains startswith endswith matches glob gt lt ge le · actions: move rename tag ignore", classes="hint")
            yield TextArea(json.dumps(self.rules, indent=2), language="json", id="rules-text")
            yield StatusLine("", id="rules-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Save rules", id="ok", variant="primary")
                yield Button("Insert examples", id="examples")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        area = self.query_one("#rules-text", TextArea)
        if event.button.id == "examples":
            try:
                cur = json.loads(area.text or "[]")
            except ValueError:
                cur = []
            area.text = json.dumps(cur + EXAMPLE_RULES, indent=2)
            return
        if event.button.id != "ok":
            self.dismiss(None)
            return
        try:
            data = json.loads(area.text or "[]")
            if not isinstance(data, list):
                raise ValueError("the rules must be a JSON list")
            for d in data:
                Rule.from_dict(d)
        except (ValueError, KeyError, TypeError) as exc:
            self.query_one("#rules-msg", Static).update(Text(f"⚠ {exc}", style="bold red"))
            return
        self.dismiss(data)

    def action_cancel(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- main screen
class MainScreen(Screen):
    """App-wide keys live on this screen, so they never fire while a dialog is open."""

    BINDINGS = [
        Binding("f10", "app.open_menu(0)", "Menu", show=False),
        Binding("o", "app.open", "Open", show=False),
        Binding("s", "app.scan", "Scan", show=False),
        Binding("S", "app.scan_settings", "Scan settings", show=False),
        Binding("p", "app.propose", "Propose", show=False),
        Binding("k", "app.strategies", "Strategies", show=False),
        Binding("v", "app.toggle_view", "Cur/Prop", show=False),
        Binding("n", "app.next_proposal", "Next", show=False),
        Binding("N", "app.prev_proposal", "Prev", show=False),
        Binding("r", "app.rename", "Rename", show=False),
        Binding("m", "app.move", "Move", show=False),
        Binding("b", "app.rebucket", "Re-bucket", show=False),
        Binding("h", "app.hybrid", "Hybrid", show=False),
        Binding("c", "app.naming", "Naming", show=False),
        Binding("a", "app.apply", "Apply", show=False),
        Binding("u", "app.undo", "Undo", show=False),
        Binding("U", "app.undo_pick", "Undo…", show=False),
        Binding("M", "app.models", "Models", show=False),
        Binding("l", "app.llm", "LLM", show=False),
        Binding("L", "app.llm_stems", "LLM stems", show=False),
        Binding("f", "app.folder_names", "LLM folders", show=False),
        Binding("d", "app.duplicate", "Duplicate", show=False),
        Binding("D", "app.dupes", "Duplicates", show=False),
        Binding("slash", "app.search", "Search", show=False),
        Binding("number_sign", "app.tag", "Tag", show=False),
        Binding("R", "app.rules", "Rules", show=False),
        Binding("i", "app.insights", "Insights", show=False),
        Binding("E", "app.export", "Export", show=False),
        Binding("A", "app.toggle_activity", "Activity", show=False),
        Binding("w", "app.web", "Web", show=False),
        Binding("t", "app.theme_cycle", "Theme", show=False),
        Binding("T", "app.theme_pick", "Pick theme", show=False),
        Binding("escape,ctrl+g", "app.cancel_op", "Cancel", show=False),
        # 1.6.8: Actions is key 0 so 1–9 keep their 1.6.7 tabs (1 = 3D … 9 = Log)
        *[Binding(str(i), f"app.tab('{tid}')", name, show=False) for i, (tid, name) in enumerate(TABS)],
        Binding("z", "app.tidy", "Tidy", show=False),
        Binding("W", "app.partition", "Work in parts", show=False),
        Binding("P", "app.deep_scan", "Deep scan", show=False),
        Binding("V", "app.review", "Review queue", show=False),
        Binding("H", "app.plan_hash", "Plan hash", show=False),
        Binding("ctrl+s", "app.save", "Save", show=False),
        Binding("ctrl+o", "app.load", "Load", show=False),
        Binding("question_mark,f1", "app.help", "Help", show=False),
        Binding("q", "app.quit", "Quit", show=False),
    ]

    def __init__(self, graphics: Graphics, menus: list[Menu]):
        super().__init__()
        self.graphics = graphics
        self.menus = menus

    def on_mount(self) -> None:
        self.app._after_mount()  # type: ignore[attr-defined]

    def compose(self) -> ComposeResult:
        yield MenuBar(self.menus, brand=f"Dirlume {brand_version()}", id="menubar")
        with Horizontal(id="main"):
            with Vertical(id="left") as left:
                left.border_title = "Folder"
                yield Label("No folder yet — File ▸ Open folder (o)", id="view-label")
                yield Tree("·", id="tree")
            with TabbedContent(id="right", initial="tab-3d") as right:
                right.border_title = "View"
                with TabPane("Actions", id="tab-actions"), VerticalScroll(id="actions"):   # 1.6.8: the guided workflow
                    yield Label("Open a folder to start (File ▸ Open folder, o).", classes="lbl", id="act-next")
                    for n, label in ACTION_STEPS:
                        with Horizontal(classes="act-row"):
                            yield Button(label, id=f"act-{n}", role="neutral", disabled=True)
                            yield Label("", classes="lbl", id=f"act-{n}-state")
                with TabPane("3D", id="tab-3d"):
                    yield View3D(self.graphics, id="view3d")
                with TabPane("2D graph", id="tab-graph"), VerticalScroll():
                    yield Static(self.app._welcome(), id="graph")  # type: ignore[attr-defined]
                with TabPane("Details", id="tab-details"), VerticalScroll():
                    yield Static("Select a node in the tree or the 3D view.", id="details")
                with TabPane("Compare", id="tab-compare"):
                    yield DataTable(id="compare", cursor_type="row", zebra_stripes=True)
                with TabPane("Dry run", id="tab-preview"), VerticalScroll():
                    yield Static("", id="preview")
                with TabPane("Strategies", id="tab-strategies"):
                    yield DataTable(id="strategies", cursor_type="row", zebra_stripes=True)
                with TabPane("Insights", id="tab-insights"), VerticalScroll():
                    yield Static("Scan a folder to see statistics.", id="insights")
                with TabPane("Search", id="tab-search"):
                    yield Input(placeholder="search: words  ext:pdf  kind:Images  tag:x  size>2MB  after:2024  path:…  -exclude",
                                id="search-input")
                    yield DataTable(id="search-results", cursor_type="row", zebra_stripes=True)
                with TabPane("Log", id="tab-log"):
                    yield RichLog(id="log", wrap=True, markup=True)
        yield Static("", id="activity")
        yield Static("", id="hud")


# ---------------------------------------------------------------- app
class DirlumeApp(App):
    # 1.6.7: buttons are coloured by ROLE (primary / neutral / dismiss / danger) with hover and focus states, all from
    # layout.button_tcss() and the theme's $btn-* variables (the one colour exception; replaces 1.6.4's $panel face).
    TITLE = "Dirlume"
    CSS = layout.tcss() + layout.button_tcss() + """
    #left { border: round $primary 40%; }
    #left:focus-within { border: round $primary; }
    #right { border: round $primary 40%; }
    #right:focus-within { border: round $primary; }
    #view-label { color: $text-muted; background: $boost; }
    #activity { background: $surface; border-top: solid $panel; color: $foreground; }
    #activity.hidden { display: none; }
    #hud { background: $panel; color: $foreground; }
    #hud.hidden { display: none; }
    .dialog { border: round $primary; background: $surface; }
    Section { border: round $primary 40%; }
    Section:focus-within { border: round $primary; }
    Section:focus { border: round $primary; }   /* 2.0.0-a3: border-only focus, no bold */
    .dlg-title { text-style: bold; color: $accent; }
    .hint { color: $text-muted; }
    #similar-box { border: round $panel; }
    #preview-box { border: round $panel; }
    /* 2.0.0-a3 (template §6.4): 256/16-colour mode uses the mapped pane border; focus keeps $primary */
    App.-cfb #left, App.-cfb #right, App.-cfb Section { border: round $pane-fallback; }
    App.-cfb #left:focus-within, App.-cfb #right:focus-within, App.-cfb Section:focus-within { border: round $primary; }
    App.-c16 Button:focus { text-style: reverse; }
    """

    def get_theme_variable_defaults(self) -> dict[str, str]:
        """1.6.7: $btn-* button colours for any theme that does not set them (Textual's built-in ones)."""
        from .themes import BY_ID, DEFAULT
        return {**super().get_theme_variable_defaults(), **layout.button_tokens(BY_ID[DEFAULT])}

    def __init__(self, ws: Workspace | None = None, session_path: str | None = None, web_port: int | None = None,
                 graphics: Graphics | None = None, settings: Settings | None = None, skip_model_picker: bool = False):
        self._dirlume_themes: dict[str, Theme] = {p.id: p.textual() for p in themes.ALL_PALETTES}
        self._opt_in_on: set[str] = set()   # 2.0.0-a4 + Slate: opt-in themes offered right now (only the one in use)
        super().__init__()
        for t in self._dirlume_themes.values():
            self.register_theme(t)
        self.settings = settings or Settings()
        self.ws = ws or Workspace()
        self._last_hud: Text | None = None   # 2.0.0-a3: declared (watch_theme resets it)
        self.colour_system = "truecolor"   # 2.0.0-a3: set from the real console in on_mount (headless runs: truecolor)
        self._theme_migrated = bool(getattr(self.settings, "theme_migrated", False))
        if self._theme_migrated and self.ws.theme:
            self.ws.theme = themes.DEFAULT   # the one-time switch also wins over a session's saved theme
        self.session_path = session_path
        self.view = "current"
        self.web: WebServer | None = None
        self.web_port = web_port if web_port is not None else int(self.settings.get("web.port", 8765))   # 0 = any free port
        self.graphics = graphics or detect()
        self.session = remote.detect(graphics_mode=self.graphics.mode)   # 1.7.3: SSH without env signals -> Status
        self.selection: tuple[str, str] | None = None
        self._tree_nodes: dict = {}
        self.main: MainScreen = None  # created in on_mount
        self._seen_version = -1
        self._seen_view = ""
        self.skip_model_picker = skip_model_picker
        self.probe: models.Probe | None = None
        self.model_info: models.ModelInfo | None = None
        self.pending = 0
        self.watching = False
        self._watch_timer: Timer | None = None
        self._watch_known: set[str] = set()
        self._search_hits: list[str] = []
        self._status_msg = ""
        self._shown_strategies = False
        self._menu_open = False
        self._pane_keys: dict[str, tuple] = {}
        self._shape_cache: dict[tuple, tuple] = {}
        self._compare_stats: dict[tuple, dict] = {}
        self._cache_epoch: tuple = ()
        self._pending_strategy = ""
        self._pending_generation = -1
        self._method_chosen_at = 0.0
        if not self.ws.last_strategy:
            self.ws.last_strategy = str(self.settings.get("last_strategy") or "")
        self.menus = self._menus()

    # only the Dirlume themes are offered anywhere (menu, theme picker, command palette)
    @property
    def available_themes(self) -> dict[str, Theme]:
        return {k: v for k, v in self._dirlume_themes.items() if k not in themes.OPT_IN_IDS or k in self._opt_in_on}

    def get_theme(self, theme_name: str) -> Theme | None:
        return self._dirlume_themes.get(themes.canonical(theme_name)) or self._dirlume_themes[themes.DEFAULT]

    def palette(self) -> themes.Palette:
        """2.0.0-a3: the active palette as drawn: the 256/16-colour map in those modes, else the theme itself."""
        p = themes.get(self.theme)
        return themes.fallback_palette(p, self.colour_system) if self.colour_system in themes.COLOUR_SYSTEMS_MAPPED else p

    def get_system_commands(self, screen):
        for cmd in super().get_system_commands(screen):
            if "theme" in cmd.title.lower():
                yield cmd.__class__("Change theme", "Pick one of the Dirlume themes", self.action_theme_pick)
            else:
                yield cmd

    # ------------------------------------------------------------ menus
    def _menus(self) -> list[Menu]:
        def has_tree() -> bool:
            return self.ws.tree is not None

        def has_prop() -> bool:
            return bool(self.ws.proposals)

        def llm_on() -> bool:
            return self.ws.llm.active

        def has_review() -> bool:
            return self.ws.review is not None or bool(self.ws.root and reviewmod.plan_path(self.ws.root).is_file())

        def algo_items() -> list[Item]:
            return [Item(f"Algorithm: {label}", f"set_algorithm('{k}')", checked=self.ws.algorithm == k, radio=True)
                    for k, label in ALGORITHMS.items()]

        def file_items() -> list[Item]:
            rec = [Item(f"Recent: {self._short(p, 40)}", f"open_path({json.dumps(p)})") for p in self.settings.get("recent_folders", [])[:6]]
            return [Item("Open folder…", "open", "o"), *rec, SEP,
                    Item("Rescan", "scan", "s", enabled=lambda: bool(self.ws.root)),
                    Item("Scan settings & ignore patterns…", "scan_settings", "S"), SEP,
                    Item("Save session", "save", "ctrl+s"), Item("Load session…", "load", "ctrl+o"),
                    Item("Export dry-run report…", "export", "E", enabled=has_prop),
                    Item(self.apply_changes_label(), "apply_changes", enabled=lambda: self.accepted_count() > 0), SEP,
                    Item("Web view", "web", "w", checked=lambda: self.web is not None),
                    Item("Watch folder (suggest only)", "watch", checked=lambda: self.watching, enabled=has_tree), SEP,
                    Item("Quit", "quit", "q")]

        def edit_items() -> list[Item]:
            return [Item("Rename selection…", "rename", "r", enabled=has_prop), Item("Move selection…", "move", "m", enabled=has_prop),
                    Item("Re-bucket selection…", "rebucket", "b", enabled=has_prop),
                    Item("Duplicate proposal", "duplicate", "d", enabled=has_prop), SEP,
                    Item("Search / filter…", "search", "/", enabled=has_tree), Item("Tag selection or results…", "tag", "#", enabled=has_tree),
                    Item("Rules…", "rules", "R"), SEP, *algo_items(), SEP,
                    Item("Cancel running operation", "cancel_op", "esc", enabled=lambda: bool(self.ws.ops.current))]

        def view_items() -> list[Item]:
            active = self._active_tab()
            return [Item("Current ↔ proposal", "toggle_view", "v", enabled=has_prop),
                    Item("Next proposal", "next_proposal", "n", enabled=has_prop),
                    Item("Previous proposal", "prev_proposal", "N", enabled=has_prop), SEP,
                    Item("Review proposals…", "review", enabled=has_review),
                    Item("Review duplicates… (identical = same SHA-256)", "review_duplicates", enabled=has_review),
                    Item("Review problems… (rows that break a rule)", "review_problems", enabled=has_review), SEP,
                    *[Item(name, f"tab('{tid}')", str(i), checked=active == tid, radio=True)
                      for i, (tid, name) in enumerate(TABS)],
                    SEP, Item("Activity panel", "toggle_activity", "A", checked=lambda: bool(self.settings.get("view.activity"))),
                    Item("HUD status bar", "toggle_hud", checked=lambda: bool(self.settings.get("view.hud"))),
                    Item("Wider tree", "tree_width(6)"), Item("Narrower tree", "tree_width(-6)"),
                    Item("3D: pixel graphics ↔ Braille", "toggle_3d_mode", "g")]

        def organize_items() -> list[Item]:
            root = lambda: bool(self.ws.root)  # noqa: E731
            return [Item("Tidy this folder (keeps structure, bad names only)…", "tidy", "z", enabled=root),
                    Item("Partition: work through a large folder in parts…", "partition", "W", enabled=root),
                    Item("Review queue (before → after)…", "review", "V", enabled=has_review),
                    Item("Tidy report: junk · empty folders · unfixable names", "tidy_report", enabled=has_review),
                    Item("Plan hash (finalise, show, export)", "plan_hash", "H", enabled=has_review),
                    Item("Dry-run apply of reviewed plan", "dry_run_plan", enabled=has_review),
                    Item("Apply reviewed plan… (hash-checked)", "apply_plan", enabled=has_review),
                    Item("Undo latest change", "undo", "u", enabled=lambda: self._has_journals()),
                    Item("Hand-off manifest → approve export…", "handoff", enabled=has_review),
                    Item("sb-para (optional): propose · list · apply · pull · cleanup…", "sbpara", enabled=has_review), SEP,
                    Item("Generate proposals", "propose", "p", enabled=has_tree),
                    Item("Suggested strategies…", "strategies", "k", enabled=has_tree),
                    Item("Hybrid builder…", "hybrid", "h", enabled=has_tree), SEP,
                    *[Item(f"Add proposal: {m.name}", f"add_spec('{m.id}')", enabled=has_tree) for m in METHODS.values()],
                    Item("Add proposal: content clusters (TF-IDF)", "add_spec('@tfidf')", enabled=has_tree),
                    Item("Add proposal: agglomerative clusters", "add_spec('@agglomerative')", enabled=has_tree),
                    Item("Add proposal: embedding clusters", "add_spec('@embed')", enabled=lambda: has_tree() and llm_on()),
                    Item("Add proposal: date events", "add_spec('@date')", enabled=has_tree), SEP,
                    Item("Apply… (dry run first)", "apply", "a", enabled=has_prop), SEP,
                    Item("Deep scan → PARA restructure (opt-in, local AI)…", "deep_scan", "P", enabled=root),
                    Item("Choose deep-scan models…", "pick_models"),
                    Item("Folders: vault · files · staging · sb-para…", "paths")]

        def naming_items() -> list[Item]:
            c = self.ws.naming
            return [Item("Naming conventions… (live preview)", "naming", "c"),
                    Item("Follow each method's convention", "naming_auto", checked=lambda: self.ws.naming_auto), SEP,
                    *[Item(v[0], f"naming_preset('{k}')", checked=not self.ws.naming_auto and c.preset == k, radio=True)
                      for k, v in naming.PRESETS.items()], SEP,
                    *[Item(f"Version format {k}", f"version_format('{k}')", checked=c.version_format == k, radio=True)
                      for k in naming.VERSION_FORMATS], SEP,
                    *[Item(f"Names valid on: {k}", f"target_os('{k}')", checked=c.target_os == k, radio=True)
                      for k in naming.TARGET_OS], SEP,
                    Item("LLM name stems from contents", "llm_stems", "L", enabled=lambda: has_tree() and llm_on())]

        def tools_items() -> list[Item]:
            return [Item("Find duplicates & similar names…", "dupes", "D", enabled=has_tree),
                    Item("Insights & statistics", "insights", "i", enabled=has_tree),
                    Item("Search / filter…", "search", "/", enabled=has_tree),
                    Item("Rules…", "rules", "R"),
                    Item("Recover interrupted apply", "recover", enabled=lambda: bool(self.ws.root)),
                    Item(self.apply_changes_label(), "apply_changes", enabled=lambda: self.accepted_count() > 0), SEP,
                    Item("Settings: " + SWAP_LABEL, "swap_toggle", checked=lambda: memguard.PROTECTION.enabled),
                    Item("Settings: swap limits (warn / stop MB)…", "swap_settings"),
                    Item("Settings: tidy options (separator, date suffix)…", "tidy")]

        def history_items() -> list[Item]:
            js = [j for j in applymod.list_journals(self.ws.root) if not j.name.endswith(".undone.jsonl")] if self.ws.root else []
            return [Item("Apply… (dry run first)", "apply", "a", enabled=has_prop),
                    Item("Undo latest change", "undo", "u", enabled=lambda: bool(js)),
                    Item("Undo a chosen change…", "undo_pick", "U", enabled=lambda: bool(js)),
                    Item("Recover interrupted apply", "recover", enabled=lambda: bool(self.ws.root)), SEP,
                    Item("Default apply: separate copy", "apply_mode('copy')", checked=lambda: self.settings.get("apply_mode") == "copy", radio=True),
                    Item("Default apply: in place", "apply_mode('inplace')", checked=lambda: self.settings.get("apply_mode") == "inplace", radio=True),
                    SEP, *[Item(applymod.describe_journal(j)[:60], "noop", enabled=lambda: False) for j in reversed(js[-5:])]]

        def models_items() -> list[Item]:
            cur = f"{self.ws.llm.provider}: {self.ws.llm.model}" if self.ws.llm.active else "rules only"
            return [Item("Choose model… (RAM fit)", "models", "M"),
                    Item("Rules only (no model)", "rules_only", checked=lambda: not self.ws.llm.active),
                    Item(f"Current: {cur}"[:60], "noop", enabled=lambda: False), Item("Test connection", "test_llm", enabled=llm_on), SEP,
                    Item("Run LLM analysis", "llm", "l", enabled=lambda: has_tree() and llm_on()),
                    Item("LLM name stems from contents", "llm_stems", "L", enabled=lambda: has_tree() and llm_on()),
                    Item("LLM folder names", "folder_names", "f", enabled=lambda: has_prop() and llm_on()),
                    Item("Rank strategies with the model", "rank", enabled=lambda: has_tree() and llm_on()), SEP,
                    Item(SWAP_LABEL, "swap_toggle", checked=lambda: memguard.PROTECTION.enabled),
                    Item("Swap limits (warn / stop MB)…", "swap_settings"), SEP, *algo_items()]

        def theme_items() -> list[Item]:
            return [Item("Next theme", "theme_cycle", "t"), Item("Pick theme…", "theme_pick", "T"), SEP,
                    *[Item(p.name + ("" if p.dark else "  (light)"), f"set_theme('{p.id}')", checked=self.theme == p.id, radio=True)
                      for p in themes.visible(self.theme)]]

        def help_items() -> list[Item]:
            return [Item("Keys & mouse", "help", "?"), Item("Naming conventions guide", "naming_help"), Item("About Dirlume", "about")]

        return [Menu("File", file_items), Menu("Edit", edit_items), Menu("View", view_items),
                Menu("Organize", organize_items, "g"), Menu("Naming", naming_items, "n"), Menu("Tools", tools_items),
                Menu("History", history_items, "y"), Menu("Models", models_items), Menu("Themes", theme_items, "s"),
                Menu("Help", help_items)]

    def action_open_menu(self, index: int) -> None:
        if self._menu_open or self.main is None:
            return
        bar = self.main.query_one(MenuBar)
        self._menu_open = True

        def done(result: str | None) -> None:
            self._menu_open = False
            if result and result.startswith("__menu__"):
                self.call_after_refresh(self.action_open_menu, int(result[8:]))
            elif result and result != "noop":
                self.call_after_refresh(self.run_action, result)
        self.push_screen(MenuScreen(bar, index), done)

    def get_key_display(self, binding) -> str:
        """1.6.2: never draw Textual's return-arrow glyph for Enter (it rendered as a stray green arrow in some terminal +
        font combinations); show the word instead."""
        return super().get_key_display(binding).replace("⏎", "enter")

    def open_menu(self, index: int) -> None:
        self.action_open_menu(index)

    def action_noop(self) -> None:
        pass

    def on_key(self, event) -> None:
        # alt+<letter> opens the menu with that hotkey (euporie / desktop convention)
        if event.key.startswith("alt+") and len(event.key) == 5 and isinstance(self.screen, MainScreen):
            for i, m in enumerate(self.menus):
                if m.hotkey == event.key[-1]:
                    event.stop()
                    self.action_open_menu(i)
                    return

    # ------------------------------------------------------------ lifecycle
    def on_mount(self) -> None:
        if not self.is_headless:   # 2.0.0-a3: 256/16 colours -> the explicit fallback maps (template §6.4)
            cs = str(getattr(self.console, "color_system", None) or "truecolor")
            if cs in themes.COLOUR_SYSTEMS_MAPPED:
                self.colour_system = cs
                self._dirlume_themes = {p.id: themes.fallback_palette(p, cs).textual() for p in themes.ALL_PALETTES}
                for t in self._dirlume_themes.values():
                    self.register_theme(t)
            self.set_class(cs in themes.COLOUR_SYSTEMS_MAPPED, "-cfb")
            self.set_class(cs == "standard", "-c16")
        wst = themes.canonical(self.ws.theme)
        wanted = wst if wst in themes.ALL_BY_ID else themes.get(self.settings.get("theme")).id
        self._apply_theme(wanted)
        self.ws.theme = wanted
        self.main = MainScreen(self.graphics, self.menus)
        self.push_screen(self.main)

    def _after_mount(self) -> None:
        memguard.configure_from_settings(self.settings)
        table = self.main.query_one("#compare", DataTable)
        table.add_columns("", "Proposal", "Algorithm", "Folders", "Top", "Depth", "Moved", "Renamed", "Largest")
        st = self.main.query_one("#strategies", DataTable)
        st.add_columns("#", "Score", "Strategy", "Rules", "Model", "Naming", "Why")
        sr = self.main.query_one("#search-results", DataTable)
        sr.add_columns("File", "Kind", "Size", "Tags")
        self.main.query_one(View3D).set_palette(themes.get(self.theme))
        self._apply_layout()
        tab = self.settings.get("view.tab", "tab-3d")
        if tab in dict(TABS):
            self.main.query_one("#right", TabbedContent).active = tab
        self.set_interval(0.5, self._poll)
        self.main.query_one(View3D).focus()
        self.log_msg(f"Graphics: {self.graphics.mode} ({self.graphics.reason}) · F10 or alt+letter opens the menus")
        if self.session.remote:
            self.log_msg(self.remote_warning())
        if self.settings.error:
            self.log_msg(f"[yellow]{self.settings.error}[/]")
        if self._theme_migrated:
            self.log_msg(themes.MIGRATED_NOTE)   # 2.0.0-a3: once, plain INFO
        if not memguard.PROTECTION.enabled:
            self.log_msg("[red]⚠ Swap protection is OFF: model runs may swap heavily and wear the SSD. Tools ▸ Settings turns it on.[/]")
        if self.ws.root:
            inc = applymod.incomplete_journals(self.ws.root)
            if inc:
                self.log_msg(f"[yellow]{len(inc)} interrupted apply found — History ▸ Recover interrupted apply rolls it back.[/]")
        self._migrate_models()
        if not self.settings.get("model_chosen") and not self.skip_model_picker:
            self.action_models(first_run=True)
        else:
            self._quiet_probe()
            self._continue_startup()

    def _migrate_models(self) -> None:
        """1.6.5: once, saved model names the local server does not have become the default (never pulled; no server = later).
        Runs before the first scan so no ranking call uses a missing model; after the flag is set it does no network call."""
        from . import modelpick
        if (self.settings.data.get("migrations") or {}).get(modelpick.MIGRATION_FLAG):
            return
        try:
            lines = modelpick.migrate(self.settings)
        except Exception as exc:       # never block startup on a migration
            self.log_msg(f"[yellow]Model migration skipped: {exc}[/]")
            return
        if not lines:
            return
        llm = self.settings.data.get("llm") or {}
        if self.ws.llm.provider == "ollama" and llm.get("model") and self.ws.llm.model != llm["model"]:
            self.ws.llm.model = llm["model"]
        for line in lines:
            self.log_msg(line)       # plain text = INFO in the activity log

    def _continue_startup(self) -> None:
        if self.ws.tree:
            self.refresh_all()
        elif self.ws.root:
            self.action_scan()

    @work(thread=True, group="probe")
    @swap_safe
    def _quiet_probe(self) -> None:
        if not self.ws.llm.active or self.ws.llm.provider == "grok":
            return
        try:
            res = models.probe_all(models.configured_servers(self.settings.get("llm", {})), sysinfo.memory(),
                                   int(self.settings.get("llm.context", 8192)), include_grok=False)
        except Exception:
            return
        self.probe = res
        self.model_info = next((m for m in res.models if m.id == self.ws.llm.model), None)
        if self.model_info is None:
            self.call_from_thread(self.log_msg, f"[yellow]Model {self.ws.llm.model} is not listed by any server right now; "
                                                "rules fill in until it is back (Models ▸ Choose model).[/]")

    def watch_theme(self, name: str) -> None:
        if self.main is None or not self.main.is_mounted:
            return
        try:
            self.main.query_one(View3D).set_palette(self.palette())
        except Exception:
            pass
        # 2.0.0-a3: the status bar (THEME label + every chip colour), the activity panel and the menu bar follow the
        # active theme at once, not on the next poll (SSHush 1.0.1 kept saying THEME HUDdy in GitHub Dark).
        self._last_hud = None
        self._render_hud()
        self._render_activity()
        try:
            self.main.query_one("#menubar").refresh()
        except NoMatches:
            pass
        if self.ws.theme != name:
            self.ws.theme = name
            self.ws.touch(data=False)

    def _welcome(self) -> Text:
        t = Text()
        t.append("Dirlume\n", style="bold")
        t.append("Start here: Organize ▸ Tidy this folder (z). Tidy keeps your folders and renames only bad names "
                 "(camera/scanner names, copies, leading dates, odd characters); identical files (by content) go to _Duplicates; nothing moves "
                 "before you review and approve the plan hash.\n\n")
        t.append("File ▸ Open folder (o) · Organize ▸ Tidy (z) → Review (V) → Plan hash (H) → Apply reviewed plan · Undo (u) · F10 opens the menus\n\n")
        t.append("Restructuring is opt-in: proposals (p) with PARA, Johnny.Decimal, ACCESS, chronological, by type, by project, "
                 "flatten or content clusters, or Deep scan → PARA (P).\n")
        return t

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _short(path: str, n: int = 28) -> str:
        home = str(Path.home())
        p = "~" + path[len(home):] if path.startswith(home) else path
        return p if len(p) <= n else "…" + p[-(n - 1):]

    def _active_tab(self) -> str:
        try:
            return str(self.main.query_one("#right", TabbedContent).active)
        except Exception:
            return ""

    def status(self, msg: str) -> None:
        self._status_msg = msg
        self._render_hud()

    def log_msg(self, msg: str) -> None:
        try:
            self.main.query_one("#log", RichLog).write(msg)
        except Exception:
            pass
        plain = Text.from_markup(msg).plain if "[" in msg else msg
        level = "error" if "[red]" in msg else "warn" if "[yellow]" in msg else "info"
        self.ws.ops.log(level, plain)
        self.status(msg)

    def _save_settings(self) -> None:
        s = self.settings
        s.data["theme"] = self.theme
        s.data["naming"] = {**self.ws.naming.to_dict(), "auto": self.ws.naming_auto}
        s.data["algorithm"] = self.ws.algorithm
        s.data["rules"] = [r.to_dict() for r in self.ws.user_rules]
        c = self.ws.scan_config
        s.data["scan"].update({"include_hidden": c.include_hidden, "workers": c.workers, "cache": c.cache, "ignore": list(c.ignore),
                               "max_files": c.max_files or 0, "extract_content": c.extract_content, "skip_dirs": list(c.skip_dirs)})
        if self.ws.proposals:
            s.data["methods"] = [p.spec.method for p in self.ws.proposals][:12]
            sel = self.current_prop()
            if sel:
                s.data["method"] = sel.spec.method
        s.data["last_strategy"] = self.ws.last_strategy
        s.save()

    def _poll(self) -> None:
        wst = themes.canonical(self.ws.theme)
        if wst in themes.ALL_BY_ID and wst != self.theme:
            self._apply_theme(wst)  # changed from the web view
            self._save_settings()
        if self.ws.version != self._seen_version or self.view != self._seen_view:
            try:
                self.refresh_all()
            except NoMatches:  # the main screen is being torn down (quitting)
                pass
        self._render_activity()
        self._render_hud()
        self._fit_tab_labels()
        if self._active_tab() == "tab-actions":
            self.fill_actions()

    def current_prop(self):
        try:
            return self.ws.get()
        except KeyError:
            return None

    # ------------------------------------------------------------ HUD + activity
    def _seg(self, t: Text, label: str, value: str, colour: str) -> None:
        pal = self.palette()
        t.append(f" {label} ", style=f"bold {pal.background} on {colour}")
        t.append(f" {value} ", style=f"{pal.foreground} on {pal.surface}")

    _mem_cache: tuple[float, sysinfo.Memory | None] = (-1e9, None)

    def _mem(self) -> sysinfo.Memory | None:
        if time.monotonic() - self._mem_cache[0] > 10:
            try:
                self._mem_cache = (time.monotonic(), sysinfo.memory())
            except Exception:
                self._mem_cache = (time.monotonic(), None)
        return self._mem_cache[1]

    def hud_fields(self) -> dict[str, str]:
        llm = self.ws.llm
        if llm.active:
            fit = self.model_info.fit if self.model_info else ("remote" if llm.provider == "grok" else "unknown")
            ram = f"{self.model_info.ram_bytes / models.GiB:.1f}G {fit}" if self.model_info and self.model_info.ram_bytes else fit
            server, model = llm.provider, llm.model or "?"
        else:
            server, model, ram = "none", "rules only", "–"
        mem = self.probe.memory if self.probe and self.probe.memory else self._mem()
        if mem:
            free = f"{mem.available_gb:.0f}/{mem.total_gb:.0f}G free"
            ram = free if ram == "–" else f"{ram} · {free}"
        prop = self.current_prop()
        nconv = self.ws.naming_for(prop.spec) if prop else self.ws.naming
        nlabel = ("auto:" if self.ws.naming_auto else "") + (naming.PRESETS[nconv.preset][0] if nconv.preset in naming.PRESETS else "custom")
        snap = self.ws.ops.snapshot()
        if snap.get("running") and snap["llm"]["status"] == "waiting":
            llm_state = f"waiting {snap['llm']['latency']:.1f}s · queue {snap['queue']}"
        elif not llm.active:
            llm_state = "off"
        elif snap.get("llm", {}).get("status") == "error":
            llm_state = "error (rules used)"
        else:
            llm_state = "ready"
        return {"server": server, "model": model, "ram": ram, "folder": (Path(self.ws.root).name or self.ws.root) if self.ws.root else "none",
                "method": (prop.spec.label() if prop else "–") + f" [{self.ws.algorithm}]",
                "naming": nlabel, "version": nconv.version_format, "theme": themes.get(self.theme).name,
                "apply": "in place" if self.settings.get("apply_mode") == "inplace" else "copy",
                "proposal": f"{self.ws.proposals.index(prop) + 1}/{len(self.ws.proposals)} {prop.label[:24]}" if prop else "–",
                "pending": f"{self.pending} changes", "llm": llm_state, "op": self.ws.ops.status_line()}

    def identical_field(self) -> str:
        """1.5 HUD: identical files of the loaded tidy plan (groups · extra copies · reclaimable · mode)."""
        plan = self.ws.review
        if plan is None or not plan.is_tidy or not plan.identical:
            return ""
        t = reviewmod.identical_summary(plan)
        from .scan import format_bytes
        mode = {"consolidate": "→ _Duplicates", "trash": "TRASH", "permanent": "PERMANENT DELETE"}.get(plan.identical, plan.identical)
        return f"{t['identical_groups']} groups · {t['identical_extras']} extra · {format_bytes(t['identical_bytes'])} · {mode}"

    def swap_field(self) -> str:
        """HUD text: OFF warning, the live used-swap delta of a running model run, or the limits."""
        lv = memguard.live()
        if not lv["enabled"]:
            return "OFF ⚠ SSD wear"
        if lv["run"]:
            if not lv["active"]:
                return f"guard on · {lv['run']} (no swap reading here)"
            st = {"stop": "STOP", "warn": "warn+recycle"}.get(lv["state"], "ok")
            return f"+{lv['growth_mb']:.0f}/{lv['stop_mb']:g} MB {st}"
        return f"on {lv['warn_mb']:g}/{lv['stop_mb']:g} MB"

    def _render_hud(self) -> None:
        if self.main is None or not self.main.is_mounted:
            return
        try:
            hud = self.main.query_one("#hud", Static)
        except NoMatches:
            return
        pal = self.palette()
        h = self.hud_fields()
        l1 = Text(no_wrap=True, overflow="ellipsis")
        self._seg(l1, "SERVER", h["server"], pal.primary)
        self._seg(l1, "MODEL", h["model"][:28], pal.secondary)
        self._seg(l1, "RAM", h["ram"], pal.success if "fits" in h["ram"] or h["ram"] == "–" else pal.warning)
        self._seg(l1, "DIR", h["folder"], pal.accent)
        # 2.0.0-a3: THEME moved before METHOD so the active theme's label is on screen at 120 columns (it was cut off)
        self._seg(l1, "THEME", h["theme"], pal.accent)
        self._seg(l1, "METHOD", h["method"][:40], pal.primary)
        self._seg(l1, "NAMING", f"{h['naming']} {h['version']}", pal.secondary)
        l2 = Text(no_wrap=True, overflow="ellipsis")
        sw = self.swap_field()
        self._seg(l2, "SWAP", sw, pal.error if sw.startswith("OFF") or "STOP" in sw else pal.warning if "warn" in sw else pal.success)
        acc = self.accepted_count()
        if acc:      # 1.6.5: accepted review changes wait for File / Tools ▸ Apply changes… (early in the row: never cut off)
            self._seg(l2, "ACCEPTED", f"{acc} · File ▸ Apply changes…", pal.warning)
        ident = self.identical_field()
        if ident:
            self._seg(l2, "IDENT", ident, pal.error if "DELETE" in ident or "TRASH" in ident else pal.secondary)
        self._seg(l2, "APPLY", h["apply"], pal.warning)
        self._seg(l2, "PROPOSAL", h["proposal"], pal.primary)
        self._seg(l2, "PENDING", h["pending"], pal.warning if self.pending else pal.success)
        self._seg(l2, "LLM", h["llm"], pal.error if "error" in h["llm"] else pal.secondary)
        self._seg(l2, "OP", h["op"][:60], pal.accent)
        if self._status_msg:
            l2.append(" " + (Text.from_markup(self._status_msg).plain if "[" in self._status_msg else self._status_msg), style=pal.muted)
        width = max(20, hud.size.width or self.size.width)
        for line in (l1, l2):
            line.truncate(width, overflow="ellipsis")
        both = Text("\n").join([l1, l2])
        both.no_wrap, both.overflow = True, "ellipsis"  # never wrap: the HUD is exactly two rows
        if getattr(self, "_last_hud", None) != both:
            self._last_hud = both
            hud.update(both)

    def _render_activity(self) -> None:
        try:
            box = self.main.query_one("#activity", Static)
        except NoMatches:
            return
        if box.has_class("hidden"):
            return
        pal = self.palette()
        s = self.ws.ops.snapshot()
        t = Text(no_wrap=True, overflow="ellipsis")
        warn = self._remote_rows(box, s)
        for line in warn:
            t.append(line + "\n", style=pal.warning)
        if s.get("name"):
            state = "RUNNING" if s["running"] else s["status"].upper()
            if s["running"]:   # 1.6.8: a spinner, so a step with no count still visibly moves
                t.append(SPINNER[int(time.monotonic() * 8) % len(SPINNER)] + " ", style=f"bold {pal.accent}")
            t.append(f"{state:10}", style=f"bold {pal.accent if s['running'] else pal.muted}")
            t.append(f"{s['name']} · {s['phase']}  ")
            t.append(ops.bar(s["fraction"], 30), style=pal.primary)
            tot = f"/{s['total']}" if s["total"] else ""
            t.append(f"  {s['done']}{tot}  {s['fraction'] * 100:4.0f}%  {s['rate']:.0f}/s  ETA {ops.fmt_secs(s['eta'])}"
                     f"  elapsed {ops.fmt_secs(s['elapsed'])}\n")
            t.append("  item: ", style=pal.muted)
            t.append((s.get("item") or "–")[-110:] + "\n")
            lm = s["llm"]
            t.append("  LLM:  ", style=pal.muted)
            if lm["model"]:
                t.append(f"{lm['model']} · {lm['status']} · {lm['latency']:.1f}s · tokens in {lm['tokens_in']} out {lm['tokens_out']}"
                         f" · prompt {lm['prompt_chars']} chars · queue {s['queue']}\n")
            else:
                t.append("no request\n")
            lv = memguard.live()
            if lv["run"] or not lv["enabled"]:
                t.append("  swap: ", style=pal.muted)
                if not lv["enabled"]:
                    t.append("PROTECTION OFF — runs are not watched (Tools ▸ Settings)\n", style=f"bold {pal.error}")
                elif lv["active"]:
                    t.append(f"used +{lv['growth_mb']:.0f} MB since start (now {lv['used_mb']:.0f} MB) · warn {lv['warn_mb']:g} · stop "
                             f"{lv['stop_mb']:g} · {lv['requests']} requests · {lv['recycles']} recycles\n",
                             style=pal.error if lv["state"] == "stop" else pal.warning if lv["state"] == "warn" else "")
                else:
                    t.append(f"guard on ({lv['run']}; used swap is not readable on this system)\n", style=pal.muted)
        else:
            t.append("IDLE      no operation running\n" + ("" if warn else "\n\n"), style=pal.muted)
        t.append(f"  log: {s.get('warnings', 0)} warnings · {s.get('errors', 0)} errors" + ("  ·  Esc cancels" if s.get("running") else "") + "\n",
                 style=pal.muted)
        n_tail = max(0, 3 - (len(warn) if s.get("name") else max(0, len(warn) - 2)))   # 1.7.2: room for the warning
        for e in self.ws.ops.tail(n_tail) if n_tail else []:
            # 1.6.6: one row per entry; the panel (text-wrap: nowrap) ends a long line with … instead of wrapping to column 0
            t.append("  " + e.line().replace("\n", " ") + "\n", style=pal.error if e.level == "error" else pal.warning if e.level == "warn" else pal.muted)
        if getattr(self, "_last_activity", None) != t:
            self._last_activity = t
            box.update(t)

    def remote_warning(self) -> str:
        msgs = self.session.messages(ascii_only=not self.graphics.text_ok)
        return msgs[0] if msgs else ""

    def _remote_rows(self, box: Static, snap: dict) -> list[str]:
        """1.7.2: the persistent SSH warning at the top of the Status pane, wrapped to its width. It takes the rows the
        idle padding and the log tail would use, so the pane keeps its height (running: at most 3 rows, … when cut)."""
        if not self.session.remote:
            return []
        width = max(20, (box.content_size.width or self.size.width - 2) - 1)
        cap = 3 if snap.get("name") else 5
        rows: list[str] = []
        for text in self.session.messages(ascii_only=not self.graphics.text_ok):   # long form, else the compact one
            rows = textwrap.wrap(text, width, break_on_hyphens=False)
            if len(rows) <= cap:
                break
        if len(rows) > cap:
            rows = rows[:cap]
            rows[-1] = rows[-1][:width - 1].rstrip() + "…"
        return rows

    def _apply_layout(self) -> None:
        self.main.query_one("#activity", Static).set_class(not self.settings.get("view.activity", True), "hidden")
        self.main.query_one("#hud", Static).set_class(not self.settings.get("view.hud", True), "hidden")
        w = int(self.settings.get("view.tree_width", layout.TREE_W))
        self.main.query_one("#left").styles.width = f"{max(layout.TREE_W_MIN, min(layout.TREE_W_MAX, w))}%"

    # ------------------------------------------------------------ refresh
    def _data_key(self) -> tuple:
        return (id(self.ws), id(self.ws.tree), self.ws.data_version)

    def _layout_key(self) -> tuple:
        prop = self.current_prop()
        which = prop.id if self.view == "proposal" and prop else "current"
        return (*self._data_key(), which)

    def refresh_all(self) -> None:
        """Invalidate on model changes, but build only the tree and the visible pane.

        Selection/theme changes do not recompute facts, Compare stats or Insights. Hidden
        panes retain a key, not an eagerly rebuilt widget; entering them catches up once.
        """
        self._seen_version = self.ws.version
        self._seen_view = self.view
        self.sub_title = self.ws.root
        if self.main is None or not self.main.is_mounted:
            return
        self._invalidate_data()
        if not self.ws.tree:
            return
        self._ensure_pane("tree")
        prop = self.current_prop()
        self.pending = int(self._stats_for(prop)["files"] - self._stats_for(prop)["unchanged"]) if prop else 0
        self._refresh_tab(self._active_tab())
        # Cheap identity/cursor sync, not table/stat/layout reconstruction.
        self._sync_table_cursors()

    def _invalidate_data(self) -> None:
        epoch = self._data_key()
        if epoch != self._cache_epoch:
            self._cache_epoch = epoch
            self._shape_cache.clear()
            self._compare_stats.clear()

    def _stats_for(self, prop) -> dict:
        self._invalidate_data()
        key = (*self._data_key(), prop.id)
        if key not in self._compare_stats:
            self._compare_stats[key] = prop.stats(self.ws.tree)
        return self._compare_stats[key]

    def _ensure_pane(self, pane: str) -> None:
        if pane == "tab-actions":
            self.fill_actions()
            return
        self._invalidate_data()
        if not self.ws.tree:
            return
        data = self._data_key()
        layout = self._layout_key()
        if pane == "tab-insights":
            key = data
        elif pane in ("tab-compare", "tab-strategies"):
            key = (*data, self.ws.selected)
        elif pane == "tab-search":
            key = (*data, self.main.query_one("#search-input", Input).value)
        elif pane == "tab-details":
            key = (*layout, self.selection)
        elif pane in ("tree", "tab-3d", "tab-preview"):
            key = layout
        else:
            key = (*layout, self.theme)
        if self._pane_keys.get(pane) == key:
            return
        fills = {"tree": self.fill_tree, "tab-3d": self.fill_3d, "tab-graph": self.fill_graph,
                 "tab-details": self.show_details, "tab-compare": self.fill_compare,
                 "tab-preview": self.fill_preview, "tab-strategies": self.fill_strategies,
                 "tab-insights": self.fill_insights, "tab-search": self._refresh_search}
        fill = fills.get(pane)
        if fill:
            fill()
            self._pane_keys[pane] = key

    def _children(self):
        self._invalidate_data()
        key = self._layout_key()
        if key not in self._shape_cache:
            prop = self.current_prop()
            self._shape_cache[key] = self.ws.children(prop.id if self.view == "proposal" and prop else "current")
        return self._shape_cache[key]

    def _pane_badges(self, prop=None) -> None:
        """1.6.3: titled panes with a small bottom-right badge (counts only)."""
        left, right = self.main.query_one("#left"), self.main.query_one("#right")
        left.border_subtitle = f"{len(self.ws.tree.files)} files" if self.ws.tree is not None else ""
        right.border_subtitle = (f"proposal {self.ws.proposals.index(prop) + 1}/{len(self.ws.proposals)}"
                                 if prop and self.view == "proposal" else "current")

    def fill_tree(self) -> None:
        tree = self.main.query_one("#tree", Tree)
        with tree.prevent(Tree.NodeHighlighted):
            self._fill_tree()

    def _fill_tree(self) -> None:
        kids, counts, label, title = self._children()
        tree = self.main.query_one("#tree", Tree)
        expanded = {key for key, node in self._tree_nodes.items() if node.is_expanded}
        selected = self.selection
        tree.clear()
        tree.root.set_label(Text(f"{Path(self.ws.root).name}/", style="bold"))
        tree.root.data = ("dir", "")
        self._tree_nodes = {("dir", ""): tree.root}
        prop = self.current_prop()
        mark = f"  [{self.ws.proposals.index(prop) + 1}/{len(self.ws.proposals)}]" if prop and self.view == "proposal" else ""
        self.main.query_one("#view-label", Label).update(f"{title}{mark}  ·  v toggles")
        self._pane_badges(prop)
        limit = [0]

        def add(node, key):
            for k in kids.get(key, []):
                limit[0] += 1
                if limit[0] > 20000:
                    return
                if k.startswith("#"):
                    leaf = node.add_leaf(Text(label(k)), data=("file", k[1:]))
                    self._tree_nodes[("file", k[1:])] = leaf
                else:
                    child = node.add(Text(f"{label(k)}/  ", style="bold") + Text(str(counts.get(k, 0)), style="dim"),
                                     data=("dir", k), expand=("dir", k) in expanded or k.count("/") < 1)
                    self._tree_nodes[("dir", k)] = child
                    add(child, k)
        add(tree.root, "")
        tree.root.expand()
        node = self._tree_nodes.get(selected) if selected else None
        if node:
            tree.move_cursor(node)
        elif selected:
            self.selection = ("dir", "")

    def fill_graph(self) -> None:
        kids, counts, label, title = self._children()
        pal = self.palette()
        self.main.query_one("#graph", Static).update(termgraph.render(kids, counts, title, label=label, palette=pal.branches,
                                                                     accent=pal.secondary))

    def fill_3d(self) -> None:
        kids, counts, label, title = self._children()
        v = self.main.query_one(View3D)
        v.set_source(kids, counts, label, title)
        if self.selection:
            kind, key = self.selection
            v.select_key("#" + key if kind == "file" else key)

    def _table_rows(self, table: DataTable, rows: list[tuple[str, tuple]]) -> None:
        """Update by row identity; clear only when the actual row set/order changes.

        DataTable.clear() resets cursor to zero and posts RowHighlighted. Suppressing
        those messages at the *table* prevents queued synthetic events acting as input.
        """
        with table.prevent(DataTable.RowHighlighted, DataTable.RowSelected):
            old = [r.key.value for r in table.ordered_rows]
            if old != [key for key, _ in rows]:
                table.clear()
                for key, cells in rows:
                    table.add_row(*cells, key=key)
            else:
                columns = [c.key for c in table.ordered_columns]
                for key, cells in rows:
                    for col, value in zip(columns, cells, strict=True):
                        if table.get_cell(key, col) != value:
                            table.update_cell(key, col, value)
        self._sync_table_cursors()

    def _sync_table_cursors(self) -> None:
        """Cursor belongs to the selected identity, never a stale remembered row index."""
        prop = self.current_prop()
        if self._pending_strategy and not self.ws.job_current(self._pending_generation):
            self._pending_strategy = ""
        sid = self._pending_strategy or (self.ws.strategy_id_of(prop) if prop else self.ws.last_strategy)
        for selector, wanted in (("#strategies", sid), ("#compare", self.ws.selected)):
            table = self.main.query_one(selector, DataTable)
            for row, item in enumerate(table.ordered_rows):
                if item.key.value == wanted:
                    if table.cursor_row != row:
                        with table.prevent(DataTable.RowHighlighted, DataTable.RowSelected):
                            table.move_cursor(row=row, animate=False, scroll=True)
                    break

    def fill_compare(self) -> None:
        rows = []
        for i, p in enumerate(self.ws.proposals):
            st = self._stats_for(p)
            rows.append((p.id, ("*" if p.id == self.ws.selected else str(i + 1), p.label, p.algorithm, str(st["folders"]),
                                str(st["top_level"]), str(st["max_depth"]), str(st["moved"]), str(st["renamed"]),
                                str(st["largest_folder"]))))
        self._table_rows(self.main.query_one("#compare", DataTable), rows)

    def fill_preview(self) -> None:
        prop = self.current_prop()
        if not prop:
            self.main.query_one("#preview", Static).update("Generate proposals with Organize ▸ Generate proposals (p).")
            return
        try:
            text = applymod.preview(applymod.plan(self.ws.tree, prop), 400)
        except Exception as exc:
            text = f"Plan problem: {exc}"
        self.main.query_one("#preview", Static).update(Text(f"Dry run for {prop.label}\n\n") + Text(text))

    def fill_strategies(self) -> None:
        prop = self.current_prop()
        current = self.ws.strategy_id_of(prop) if prop else self.ws.last_strategy
        rows = [(s.id, ("*" if s.id == current else str(i + 1), f"{s.score:.0f}", s.label, f"{s.rule_score:.0f}",
                        "–" if s.llm_score is None else f"{s.llm_score:.0f}", s.naming, " · ".join(s.reasons)[:120]))
                for i, s in enumerate(self.ws.strategies)]
        self._table_rows(self.main.query_one("#strategies", DataTable), rows)

    def fill_insights(self) -> None:
        try:
            self.main.query_one("#insights", Static).update(Text(insights.stats_text(self.ws.stats())))
        except Exception as exc:
            self.main.query_one("#insights", Static).update(f"Insights unavailable: {exc}")

    # ------------------------------------------------------------ selection
    @on(Tree.NodeHighlighted, "#tree")
    def tree_highlight(self, event: Tree.NodeHighlighted) -> None:
        data = event.node.data
        if not (isinstance(data, tuple) and len(data) == 2) or not self.ws.tree:
            return
        self.selection = data
        kind, key = data
        self.main.query_one(View3D).select_key("#" + key if kind == "file" else key)
        self._ensure_pane("tab-details") if self._active_tab() == "tab-details" else None

    @on(View3D.Selected)
    def view3d_selected(self, event: View3D.Selected) -> None:
        if event.key is None:
            return
        self.selection = ("file", event.key[1:]) if event.key.startswith("#") else ("dir", event.key)
        self._ensure_pane("tab-details") if self._active_tab() == "tab-details" else None
        node = self._tree_nodes.get(self.selection)
        if node is not None:  # keep the tree cursor on the 3D selection
            parent = node.parent
            while parent is not None:
                parent.expand()
                parent = parent.parent
            tree = self.main.query_one("#tree", Tree)

            def move() -> None:
                if self._tree_nodes.get(self.selection) is node and tree.is_mounted:
                    tree.move_cursor(node)
                    tree.scroll_to_node(node, animate=False)
            tree.call_after_refresh(move)
        v = self.main.query_one(View3D)
        name = v.scene.nodes[v.selected].label if v.scene is not None and v.selected is not None else self.selection[1]
        self.status(f"Selected {name or '/'} — Edit menu: rename · move · re-bucket · tag")

    def show_details(self) -> None:
        if not self.selection or not self.ws.tree:
            self.main.query_one("#details", Static).update("Select a file or folder to see its details.")
            return
        kind, key = self.selection
        t = Text()
        if kind == "file":
            f = self.ws.tree.by_id().get(key)
            if f is None:
                self.main.query_one("#details", Static).update("The selected file is no longer in this scan.")
                return
            fa = self.ws.facts.get(key)
            prop = self.current_prop()
            t.append(f.name + "\n", style="bold")
            t.append(f"now:      {f.rel}\n")
            if prop:
                t.append(f"proposed: {prop.targets.get(key, '')}\n", style="bold")
            t.append(f"{f.ext.upper() or 'FILE'} · {format_bytes(f.size)} · modified {f.mtime}\n", style="dim")
            if fa:
                t.append(f"\nPARA {fa.para} · {fa.hierarchy} · topic {fa.topic} · project {fa.project}\n")
                t.append(f"kind {fa.kind} · date {fa.date} · engine {fa.engine} · confidence {fa.confidence:.2f}\n")
                if fa.stem:
                    t.append(f"name stem: {fa.stem}\n")
                if fa.tags:
                    t.append("tags: " + ", ".join(fa.tags) + "\n", style="bold")
                t.append(f"why: {fa.reason}\n", style="italic")
                probs = naming.issues(f.name, self.ws.naming.target_os)
                if probs:
                    t.append("current name: " + "; ".join(probs) + "\n", style="red")
            if f.meta:
                t.append("\nmeta: " + ", ".join(f"{k}={v}" for k, v in list(f.meta.items())[:8]) + "\n", style="dim")
            if f.excerpt:
                t.append("\n" + f.excerpt[:800], style="dim")
        else:
            t.append(f"{key or '/'}\n", style="bold")
            kids, counts, _, _ = self._children()
            t.append(f"{counts.get(key, 0)} files below · {len(kids.get(key, []))} direct children\n")
        self.main.query_one("#details", Static).update(t)

    @on(DataTable.RowHighlighted, "#compare")
    @on(DataTable.RowSelected, "#compare")
    def compare_pick(self, event) -> None:
        if not self._user_table_event(event, "tab-compare"):
            return
        key = event.row_key.value if event.row_key is not None else None
        if not key:
            return
        key = str(key)
        if not any(p.id == key for p in self.ws.proposals):
            return  # stale row left over from a rescan that rebuilt the table
        if key == self.ws.selected and self.view == "proposal":
            self._sync_table_cursors()
            if event.__class__.__name__ == "RowSelected":
                prop = self.current_prop()
                if prop:
                    self.log_msg(f"Selected proposal {prop.label}")
            return
        self._pending_strategy = ""
        self.ws.select_proposal(key)
        self._method_chosen_at = time.time()
        self.view = "proposal"
        self.refresh_all()
        if event.__class__.__name__ == "RowSelected":
            prop = self.current_prop()
            if prop:
                self.log_msg(f"Selected proposal {prop.label}")

    @on(DataTable.RowHighlighted, "#strategies")
    def strategy_highlight(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is None or not self._user_table_event(event, "tab-strategies"):
            return
        self._use_strategy(str(event.row_key.value), rebuild=True)

    @on(DataTable.RowSelected, "#strategies")
    def strategy_pick(self, event: DataTable.RowSelected) -> None:
        if event.row_key is None or not self._user_table_event(event, "tab-strategies"):
            return
        self._use_strategy(str(event.row_key.value), rebuild=True)

    @on(DataTable.RowSelected, "#search-results")
    def search_pick(self, event: DataTable.RowSelected) -> None:
        self.selection = ("file", str(event.row_key.value))
        self._ensure_pane("tab-details") if self._active_tab() == "tab-details" else None
        self.action_tab("tab-details")

    @on(Input.Submitted, "#search-input")
    def search_submit(self, event: Input.Submitted) -> None:
        self._run_search(event.value)

    @on(TabbedContent.TabActivated, "#right")
    def tab_changed(self, event: TabbedContent.TabActivated) -> None:
        tab = str(event.pane.id) if event.pane is not None else ""
        if tab and self.settings.get("view.tab") != tab:
            self.settings.set("view.tab", tab)
        self._refresh_tab(tab)

    def _refresh_tab(self, tab: str) -> None:
        if self.main is None or not self.main.is_mounted:
            return
        try:
            self._ensure_pane(tab)
            self._sync_table_cursors()
        except NoMatches:
            pass

    def _user_table_event(self, event, tab: str) -> bool:
        if self._active_tab() != tab or event.row_key is None:
            return False
        table = event.control
        # A queued highlight from an old table layout is not a user choice.
        if not table.row_count:
            return False
        if table.ordered_rows[table.cursor_row].key != event.row_key:
            return False
        return event.__class__.__name__ != "RowHighlighted" or bool(table.has_focus)

    def _refresh_search(self) -> None:
        """Re-run the current search query so results stay in sync after a rescan or strategy switch."""
        try:
            q = self.main.query_one("#search-input", Input).value
        except Exception:
            return
        if q or self._search_hits:
            self._run_search(q, announce=False)

    # ------------------------------------------------------------ actions: view
    def action_tab(self, tab: str) -> None:
        # A focused Input in the now-hidden Search pane can reactivate its old
        # tab during layout. Release it before switching, then focus the new pane.
        self.main.set_focus(None)
        self.main.query_one("#right", TabbedContent).active = tab
        focus = {"tab-3d": "#view3d", "tab-search": "#search-input", "tab-actions": "#tree",
                 "tab-strategies": "#strategies", "tab-compare": "#compare"}.get(tab, "#tree")
        self.main.query_one(focus).focus()
        # tab_changed persists once after activation (not twice per key).

    def action_toggle_activity(self) -> None:
        self.settings.set("view.activity", not self.settings.get("view.activity", True))
        self._apply_layout()

    def action_toggle_hud(self) -> None:
        self.settings.set("view.hud", not self.settings.get("view.hud", True))
        self._apply_layout()

    def action_tree_width(self, d: int) -> None:
        self.settings.set("view.tree_width", max(layout.TREE_W_MIN, min(layout.TREE_W_MAX, int(self.settings.get("view.tree_width", layout.TREE_W)) + d)))
        self._apply_layout()

    def action_toggle_3d_mode(self) -> None:
        self.main.query_one(View3D).action_toggle_mode()

    def action_help(self) -> None:
        t = Text()
        for m in self.menus:
            t.append(f"{m.title}  (alt+{m.hotkey})\n", style="bold")
            for it in m.items():
                if it.is_separator or not it.key:
                    continue
                t.append(f"  {it.key:>8}  {it.label}\n")
        t.append("\n" + MOUSE_3D + "\n\nMenus: F10 or alt+letter opens · ← → switch · ↑ ↓ move · Enter run · Esc close · mouse click\n")
        t.append("After a scan the 'Suggested organisation strategies' popup also offers Tidy (z): keep the folder structure, "
                 "fix bad names, identical files, sensitive files (Organize ▸ Tidy this folder).\n")
        self.push_screen(TextDialog(f"Dirlume {__version__} — keys and mouse", t))

    def action_about(self) -> None:
        mem = sysinfo.memory()
        self.push_screen(TextDialog("About Dirlume", Text(
            f"Dirlume {__version__} — a terminal folder organiser with 3D views.\n\n"
            f"Settings: {self.settings.path}\nMemory: {mem.total_gb:.1f} GiB total, {mem.available_gb:.1f} GiB available ({mem.source})\n"
            f"Graphics: {self.graphics.mode} ({self.graphics.reason})\nTheme: {themes.get(self.theme).name}"
            "\n\n"
            "Nothing is moved until you apply a proposal; every apply is journaled and undoable.\n"
)))

    def action_naming_help(self) -> None:
        t = Text("Presets\n", style="bold")
        for _k, (label, desc, _) in naming.PRESETS.items():
            t.append(f"  {label:24} ", style="bold")
            t.append(desc + "\n")
        t.append("\nTokens: " + " ".join("{" + x + "}" for x in naming.TOKENS) + "\n")
        t.append("Version formats: " + ", ".join(naming.VERSION_FORMATS) + "\n")
        t.append("Illegal characters — Windows: < > : \" / \\ | ? * and CON, PRN, AUX, NUL, COM1-9, LPT1-9, no trailing dot/space;\n"
                 "macOS: : and /; Linux: / and NUL. Every name is limited to 255 bytes. 'portable' applies all of them.\n")
        self.push_screen(TextDialog("Naming conventions", t))

    # ------------------------------------------------------------ actions: file
    def action_open(self) -> None:
        def done(path):
            if path:
                self.action_open_path(path)
        self.push_screen(OpenFolder(self.ws.root or str(Path.cwd()), self.settings.get("recent_folders", [])), done)

    def action_open_path(self, path: str) -> None:
        p = Path(path).expanduser()
        if not p.is_dir():
            self.log_msg(f"[red]{p} is not a folder[/]")
            return
        self.ws.root = str(p.resolve())
        self.ws.tree = None
        self._shown_strategies = False
        self.settings.add_recent(self.ws.root)
        self.action_scan()

    def action_scan_settings(self) -> None:
        c = self.ws.scan_config

        def done(values):
            if values:
                for k, val in values.items():
                    setattr(c, k, val)
                self._save_settings()
                self.log_msg(f"Scan settings saved: skip {len(c.skip_dirs)} patterns, ignore {len(c.ignore)}, max_files={c.max_files}, "
                             f"hidden={c.include_hidden}, contents={c.extract_content}, cache={c.cache}")
                if self.ws.root:
                    self.action_scan()
        self.push_screen(ScanSettings(c), done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_scan(self) -> None:
        if not self.ws.root:
            self.call_from_thread(self.log_msg, "Choose a folder first (File ▸ Open folder).")
            return
        gen = self.ws.begin_job()
        self._pending_strategy = ""
        self.call_from_thread(self.status, f"Scanning {self.ws.root} …")
        rescan = self.ws.tree is not None
        had = bool(self.ws.proposals)
        pref = self.ws.last_strategy
        try:
            tree = self.ws.scan(gen=gen)
        except StaleJob:
            return
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Scan cancelled; the previous view is kept.[/]")
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Scan failed: {exc}[/]")
            return
        if not self.ws.job_current(gen):
            return
        rebuilt = False
        if (had or pref) and rescan:
            try:
                self.ws.propose(preferred=pref or None, gen=gen)
                rebuilt = bool(self.ws.proposals)
            except StaleJob:
                return
            except ops.Cancelled:
                pass
            except Exception as exc:
                self.call_from_thread(self.log_msg, f"[yellow]Could not rebuild proposals after rescan: {exc}[/]")
        self.view = "proposal" if rebuilt else "current"
        self.settings.add_recent(self.ws.root)
        sc = tree.stats
        extra = f"; rebuilt {self.ws.get().label}" if rebuilt and self.current_prop() else ""
        self.call_from_thread(self.log_msg, f"{tree.note} (walk {sc.get('walk_s')}s, extract {sc.get('extract_s')}s; "
                                            f"{sc.get('cached', 0)} cached, {sc.get('reused', 0)} unchanged){extra}")
        if self.ws.llm.active:
            try:
                for e in self.ws.rank_strategies():
                    self.call_from_thread(self.log_msg, f"[yellow]{e}[/]")
                if getattr(self.ws, "rank_model", ""):
                    self.call_from_thread(self.log_msg, f"Strategies ranked with {self.ws.rank_model} (local)")
            except ops.Cancelled:
                pass
        if getattr(self, "_actions_landed", None) != self.ws.root and self.settings.get("view.actions_after_scan", True):
            self._actions_landed = self.ws.root          # 1.6.8: Actions is the landing tab after a folder's first scan
            self.call_from_thread(self._land_on_actions)
        if not self._shown_strategies and self.ws.strategies and self.settings.get("view.strategies_after_scan", True):
            self._shown_strategies = True
            self.call_from_thread(self.action_strategies)
        elif rebuilt:
            self._shown_strategies = True

    def action_save(self) -> None:
        def done(path):
            if path:
                try:
                    self.session_path = str(self.ws.save(path))
                    self.log_msg(f"Session saved to {self.session_path}")
                except OSError as exc:
                    self.log_msg(f"[red]{exc}[/]")
        default = self.session_path or str(Path.cwd() / "session.dirlume.json")
        self.push_screen(Prompt("Save session to", default), done)

    def action_load(self) -> None:
        def done(path):
            if not path:
                return
            try:
                ws = Workspace.load(path)
            except Exception as exc:
                self.log_msg(f"[red]Could not load {path}: {exc}[/]")
                return
            self.ws = ws
            self.session_path = path
            self.view = "proposal" if ws.proposals else "current"
            if themes.canonical(ws.theme) in themes.ALL_BY_ID:
                self._apply_theme(themes.canonical(ws.theme))
            if self.web:  # keep the web view on the same model
                self.web.stop()
                self.web = None
                self.action_web()
            self.refresh_all()
            self.log_msg(f"Loaded session {path}")
        self.push_screen(Prompt("Load session from", self.session_path or "session.dirlume.json"), done)

    def action_export(self) -> None:
        if not self.current_prop():
            self.log_msg("No proposal to report on (Organize ▸ Generate proposals).")
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        default = str(Path(self.ws.root) / applymod.STATE_DIR / "reports" / f"dry-run-{stamp}.md")

        def done(path):
            if not path:
                return
            fmt = Path(path).suffix.lstrip(".").lower()
            fmt = fmt if fmt in ("md", "csv", "json") else "md"
            try:
                p = Path(path).expanduser()
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(self.ws.report(None, fmt), encoding="utf-8")
            except OSError as exc:
                self.log_msg(f"[red]Export failed: {exc}[/]")
                return
            self.log_msg(f"Dry-run report written to {p}")
        self.push_screen(Prompt("Export dry-run report to (.md, .csv or .json)", default), done)

    def action_watch(self) -> None:
        if self.watching:
            self.watching = False
            if self._watch_timer:
                self._watch_timer.stop()
            self.log_msg("Watch mode off.")
            return
        if not self.ws.tree:
            self.log_msg("Scan first.")
            return
        self.watching = True
        self._watch_known = {f.rel for f in self.ws.tree.files}
        self._watch_timer = self.set_interval(10, self._watch_tick)
        self.log_msg("Watch mode on: rescans every 10 s and suggests a place for new files (never moves anything).")

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def _watch_tick(self) -> None:
        pref = self.ws.last_strategy
        had = bool(self.ws.proposals)
        gen = self.ws.begin_job()
        try:
            tree = self.ws.scan(gen=gen)
            if had or pref:
                self.ws.propose(preferred=pref or None, gen=gen)
        except (StaleJob, Exception):
            return
        new = [f for f in tree.files if f.rel not in self._watch_known]
        self._watch_known = {f.rel for f in tree.files}
        prop = self.current_prop()
        for f in new[:20]:
            where = prop.targets.get(f.id, "?") if prop else "(generate proposals to get suggestions)"
            self.call_from_thread(self.log_msg, f"new: {f.rel} → suggested {where}")

    # ------------------------------------------------------------ actions: organise
    def action_propose(self) -> None:
        if not self.ws.tree:
            self.log_msg("Scan first (File ▸ Rescan).")
            return
        self._propose_worker("")

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def _propose_worker(self, first: str) -> None:
        gen = self.ws.begin_job()
        self._pending_strategy = ""
        try:
            self.ws.propose(preferred=first or None, gen=gen)
        except StaleJob:
            return
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Cancelled.[/]")
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]{exc}[/]")
            return
        if not self.ws.job_current(gen):
            return
        self.view = "proposal"
        self.call_from_thread(self._save_settings)
        self.call_from_thread(self.log_msg, f"{len(self.ws.proposals)} proposals ({self.ws.algorithm}). View ▸ Next proposal (n) · Compare (4).")

    def action_add_spec(self, spec: str) -> None:
        if not self.ws.tree:
            self.log_msg("Scan first.")
            return
        self._add_spec_worker(spec)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def _add_spec_worker(self, spec: str) -> None:
        try:
            p = self.ws.add_proposal(spec)
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]{exc}[/]")
            return
        self._method_chosen_at = time.time()      # 1.7.5: Review now reviews this method (see _review_prop)
        self.view = "proposal"
        self.call_from_thread(self.log_msg, f"Added proposal {p.label}")

    def action_strategies(self) -> None:
        if not self.ws.strategies:
            self.log_msg("Scan first: strategies are ranked from the scan.")
            return
        engine = ("rules + " + (getattr(self.ws, "rank_model", "") or self.ws.llm.model)
                  if any(s.llm_score is not None for s in self.ws.strategies) else "rules")

        def done(choice):
            if choice == "__all__":
                self.action_propose()
            elif choice == "__tidy__":
                self.action_tidy()
            elif choice:
                self._use_strategy(choice)
        self.push_screen(StrategyScreen(self.ws.strategies, engine), done)

    def _use_strategy(self, sid: str, rebuild: bool = True) -> None:
        st = next((s for s in self.ws.strategies if s.id == sid), None)
        if st is None:
            return
        self._method_chosen_at = time.time()      # 1.7.5: Review now reviews this method (see _review_prop)
        if self._pending_strategy == sid:
            return
        current = self.current_prop()
        if current and self.ws.strategy_id_of(current) == sid and not self._pending_strategy:
            self.ws.select_strategy(sid)
            if self.view != "proposal":
                self.view = "proposal"
                self.refresh_all()
            return
        # Selection supersedes an older missing-strategy computation immediately.
        self.ws.begin_job()
        self._pending_strategy = ""
        prev = self.ws.selected
        prev_view = self.view
        existing = self.ws.select_strategy(sid)
        if existing is not None:
            self.view = "proposal"
            if prev != existing.id or prev_view != "proposal":
                self.refresh_all()
                self.log_msg(f"Strategy: {st.label} (naming {st.naming})")
            return
        if rebuild:
            self._pending_strategy = sid
            self._pending_generation = self.ws.job_gen
            self.log_msg(f"Building strategy: {st.label} (naming {st.naming})")
            self._strategy_worker(sid, self.ws.job_gen)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def _strategy_worker(self, sid: str, gen: int) -> None:
        """Build just a missing strategy, preserving existing proposals/manual edits."""
        tree = self.ws.tree
        try:
            if not self.ws.proposals:
                self.ws.propose(preferred=sid, gen=gen)
            else:
                p = self.ws.proposal_for(sid)
                with self.ws.lock:
                    if not self.ws.job_current(gen) or self.ws.tree is not tree:
                        return
                    self.ws.proposals.append(p)
                    self.ws.selected = p.id
                    self.ws.last_strategy = sid
                    self.ws.touch()
        except Exception as exc:
            self.call_from_thread(self._strategy_done, sid, gen, str(exc))
            return
        self.call_from_thread(self._strategy_done, sid, gen, "")

    def _strategy_done(self, sid: str, gen: int, error: str) -> None:
        if not self.ws.job_current(gen):
            return
        self._pending_strategy = ""
        if error:
            self.log_msg(f"[yellow]Strategy {sid}: {error}[/]")
        else:
            self.view = "proposal"
            self.log_msg(f"Strategy ready: {sid}")
        self.refresh_all()

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_rank(self) -> None:
        if not self.ws.tree:
            return
        for e in self.ws.rank_strategies():
            self.call_from_thread(self.log_msg, f"[yellow]{e}[/]")
        if getattr(self.ws, "rank_model", ""):
            self.call_from_thread(self.log_msg, f"Strategies ranked with {self.ws.rank_model} (local)")
        self.call_from_thread(self.action_strategies)

    def action_toggle_view(self) -> None:
        if not self.ws.proposals:
            self.log_msg("No proposals yet (p).")
            return
        self.view = "current" if self.view == "proposal" else "proposal"
        self.refresh_all()
        self.status(f"Showing {'the current structure' if self.view == 'current' else self.current_prop().label}")

    def _step(self, d: int) -> None:
        if not self.ws.proposals:
            self.log_msg("No proposals yet (p).")
            return
        ids = [p.id for p in self.ws.proposals]
        i = ids.index(self.ws.selected) if self.ws.selected in ids else 0
        self._pending_strategy = ""
        self.ws.select_proposal(ids[(i + d) % len(ids)])
        self.view = "proposal"
        self.refresh_all()
        self.status(f"Proposal {self.current_prop().label}")

    def action_next_proposal(self) -> None:
        self._step(1)

    def action_prev_proposal(self) -> None:
        self._step(-1)

    def _need_edit(self):
        prop = self.current_prop()
        if self.view != "proposal" or not prop:
            self.log_msg("Edits apply to a proposal. Generate proposals (p) and view one (v).")
            return None, None
        data = self.selection
        if data == ("dir", ""):
            self.log_msg("The root itself can't be edited; select a folder or file below it ([ ] in 3D).")
            return None, None
        if not data or (data[0] == "file" and data[1] not in prop.targets):
            self.log_msg("Select a file or folder (tree or 3D view) first.")
            return None, None
        if data[0] == "dir" and data[1] not in prop.folders():
            self.log_msg("That folder is not in this proposal; select a node of the proposal.")
            return None, None
        return prop, data

    def action_rename(self) -> None:
        prop, data = self._need_edit()
        if not prop:
            return
        kind, key = data
        cur = prop.targets[key].rpartition("/")[2] if kind == "file" else key.rpartition("/")[2]

        def done(value):
            if value:
                try:
                    res = prop.rename_file(key, value) if kind == "file" else prop.rename_folder(key, value)
                except (ValueError, KeyError) as exc:
                    self.log_msg(f"[red]{exc}[/]")
                    return
                self.selection = (kind, key if kind == "file" else res)
                self.ws.touch()
                self.log_msg(f"Renamed → {res}")
        self.push_screen(Prompt(f"Rename {cur}", cur), done)

    def action_move(self) -> None:
        prop, data = self._need_edit()
        if not prop:
            return
        kind, key = data

        def done(value):
            if value is None:
                return
            try:
                res = prop.move_file(key, value) if kind == "file" else prop.move_folder(key, value)
            except (ValueError, KeyError) as exc:
                self.log_msg(f"[red]{exc}[/]")
                return
            self.selection = (kind, key if kind == "file" else res)
            self.ws.touch()
            self.log_msg(f"Moved → {res}")
        start = key.rpartition("/")[0] if kind == "dir" else prop.targets[key].rpartition("/")[0]
        self.push_screen(Prompt("Move to folder (created if new; empty = top level)", start,
                                ", ".join(prop.folders()[:6])), done)

    def action_rebucket(self) -> None:
        prop, data = self._need_edit()
        if not prop:
            return
        kind, key = data
        tops = sorted({t.split("/")[0] for t in prop.targets.values() if "/" in t})
        if kind == "dir":
            tops = [b for b in tops if b != key.split("/")[0] or "/" not in key]
            tops = [b for b in tops if b != key]

        def done(value):
            if value:
                try:
                    res = prop.rebucket(key, value) if kind == "file" else prop.rebucket_folder(key, value)
                except (ValueError, KeyError) as exc:
                    self.log_msg(f"[red]{exc}[/]")
                    return
                if kind == "dir":
                    self.selection = ("dir", res)
                self.ws.touch()
                self.log_msg(f"Re-bucketed → {res}")
        what = "file" if kind == "file" else "folder"
        self.push_screen(Choose(f"Move {what} to top-level bucket", [(b, b) for b in tops]), done)

    def action_hybrid(self) -> None:
        if not self.ws.tree:
            self.log_msg("Scan first.")
            return
        opts = [(m.id, f"{m.name} — {m.summary}") for m in METHODS.values()]

        def got_top(top):
            if not top:
                return

            def got_inner(inner):
                if inner is None:
                    return

                def got_over(text):
                    if text is None:
                        return
                    try:
                        spec = Spec.parse(top + (">" + inner if inner != "-" else "") + ("," + text if text else ""))
                    except (KeyError, ValueError) as exc:
                        self.log_msg(f"[red]{exc}[/]")
                        return
                    p = self.ws.add_proposal(spec)
                    self.view = "proposal"
                    self.log_msg(f"Built hybrid {p.label}")
                self.push_screen(Prompt("Per-subtree overrides (optional), e.g. Archives=chrono,Projects=project", ""), got_over)
            self.push_screen(Choose("Method inside each top-level folder", [("-", "(none)"), *opts]), got_inner)
        self.push_screen(Choose("Top-level method", opts), got_top)

    def action_duplicate(self) -> None:
        if not self.current_prop():
            self.log_msg("No proposal to duplicate (p).")
            return
        p = self.ws.duplicate(self.ws.selected)
        self.ws.select_proposal(p.id)
        self.log_msg(f"Duplicated as {p.label}")

    def action_set_algorithm(self, algo: str) -> None:
        self.ws.set_algorithm(algo)
        self._save_settings()
        self.log_msg(f"Algorithm: {ALGORITHMS[algo]}" + (" — generate proposals (p) to use it." if self.ws.tree else ""))
        if algo in ("llm", "hybrid") and not self.ws.llm_facts and self.ws.llm.active and self.ws.tree:
            self.log_msg("Run Models ▸ Run LLM analysis (l) so the model can decide.")

    # ------------------------------------------------------------ naming
    def _samples(self) -> list[naming.NameContext]:
        if not self.ws.tree:
            return list(naming.EXAMPLES)
        out: list[naming.NameContext] = []
        step = max(1, len(self.ws.tree.files) // 14)
        for f in self.ws.tree.files[::step][:14]:
            fa = self.ws.facts.get(f.id)
            if fa is None:
                continue
            stem = fa.stem or Path(fa.new_name).stem
            out.append(naming.NameContext(f.name, f.ext, stem=stem, date=fa.date if fa.date != f.mtime else "",
                                          project=fa.project, topic=fa.topic, kind=fa.kind, para=fa.para,
                                          seq=len(out) + 1, jd=f"31.{len(out) + 1:02d}"))
        return out or list(naming.EXAMPLES)

    def action_naming(self) -> None:
        def done(res):
            if res:
                conv, auto = res
                self._set_naming(conv, auto)
        self.push_screen(NamingScreen(self.ws.naming, self.ws.naming_auto, self._samples()), done)

    def _set_naming(self, conv: naming.NamingConvention, auto: bool) -> None:
        n = self.ws.set_naming(conv, auto)
        self._save_settings()
        self.log_msg(f"Naming: {conv.label()}{' (following each method)' if auto else ''} — {n} names updated")

    def action_naming_auto(self) -> None:
        self._set_naming(self.ws.naming, not self.ws.naming_auto)

    def action_naming_preset(self, pid: str) -> None:
        c = naming.preset(pid)
        old = self.ws.naming
        c.version_format, c.target_os, c.max_length, c.use_llm_stems = old.version_format, old.target_os, old.max_length, old.use_llm_stems
        self._set_naming(c, False)

    def action_version_format(self, fmt: str) -> None:
        c = naming.NamingConvention.from_dict(self.ws.naming.to_dict())
        c.version_format = fmt
        self._set_naming(c, self.ws.naming_auto)

    def action_target_os(self, os_: str) -> None:
        c = naming.NamingConvention.from_dict(self.ws.naming.to_dict())
        c.target_os = os_
        self._set_naming(c, self.ws.naming_auto)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_llm_stems(self) -> None:
        if not self.ws.tree or not self.ws.llm.active:
            self.call_from_thread(self.log_msg, "Name stems need a scan and a model (Models ▸ Choose model).")
            return
        try:
            n, errors = self.ws.llm_name_stems()
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Cancelled.[/]")
            return
        for e in errors:
            self.call_from_thread(self.log_msg, f"[yellow]{e}[/]")
        self.call_from_thread(self.log_msg, f"The model proposed {n} name stems; proposals renamed.")

    # ------------------------------------------------------------ 1.2 deep scan / review / hashed apply / sb-para
    def _deep_cfg(self):
        from .deepscan import DeepConfig
        d = dict(self.settings.get("deep") or {})
        if not d.get("chat_model") and self.ws.llm.active and self.ws.llm.provider == "ollama":
            d["chat_model"] = self.ws.llm.model  # the model chosen in Models ▸ Choose model, if it is a local Ollama one
        d["swap_warn_mb"], d["swap_stop_mb"] = memguard.effective_limits()   # 1.3: Tools ▸ Settings ▸ Swap protection
        return DeepConfig.from_dict(d)

    # ------------------------------------------------------------ 1.3 tidy + swap protection
    def _tidy_cfg(self):
        from .tidy import TidyConfig
        d = dict(self.settings.get("tidy") or {})
        d["identical"] = "consolidate"     # 1.5: a delete mode is chosen per run, never remembered
        deep = self._deep_cfg()
        d.setdefault("chat_model", deep.chat_model)
        d.setdefault("endpoint", deep.endpoint)
        return TidyConfig.from_dict(d)

    def _subfolders(self) -> list[str]:
        try:
            return sorted((p.name for p in Path(self.ws.root).iterdir() if p.is_dir() and not p.name.startswith(".")), key=str.lower)
        except OSError:
            return []

    def action_tidy(self) -> None:
        if not self.ws.root:
            self.log_msg("Choose a folder first (File ▸ Open folder).")
            return

        def done(cfg) -> None:
            if cfg is None:
                return
            self._keep_tidy_options(cfg)
            self.run_tidy(cfg)
        self.push_screen(TidyDialog(self._tidy_cfg(), self.ws.root, self._subfolders()), done)

    def _keep_tidy_options(self, cfg) -> None:
        keep = {k: v for k, v in cfg.to_dict().items() if k not in ("only", "files", "dirs", "part", "identical")}
        self.settings.data.setdefault("tidy", {}).update(keep)
        self.settings.save()

    # ------------------------------------------------------------ 1.4 partitioning (large folders in resumable parts)
    def action_partition(self) -> None:
        from . import partition as partmod
        if not self.ws.root:
            self.log_msg("Choose a folder first (File ▸ Open folder).")
            return
        try:
            p = partmod.Partition.load(self.ws.root)
        except Exception as exc:
            self.log_msg(f"[red]Could not read the partition: {exc}[/]")
            p = None
        if p is None:
            self._partition_dialog(False)
        else:
            self._partition_screen(p)

    def _partition_dialog(self, exists: bool) -> None:
        from . import partition as partmod
        saved = self.settings.get("partition") or {}

        def done(out: dict | None) -> None:
            if out is None:
                return
            try:
                p = partmod.rebuild(self.ws.root, out["by"], out["max_files"])
                p.save()
            except Exception as exc:
                self.log_msg(f"[red]Partition failed: {exc}[/]")
                return
            self.settings.data["partition"] = dict(out)
            self.settings.save()
            self.log_msg(f"Partition: {len(p.parts)} parts (by {p.by}, ≤ {p.max_files} files). {p.progress_line()}")
            self._partition_screen(p)
        self.push_screen(PartitionDialog(saved.get("by", "both"), int(saved.get("max_files", partmod.DEFAULT_MAX)), exists), done)

    def _partition_screen(self, p) -> None:
        def done(res) -> None:
            if not res:
                return
            action, pid = res
            if action == "rebuild":
                self._partition_dialog(True)
            elif action == "tidy":
                self.tidy_part(pid)
        self.push_screen(PartitionScreen(p), done)

    def tidy_part(self, pid: str) -> None:
        from . import partition as partmod
        p = partmod.Partition.load(self.ws.root)
        if p is None:
            self.log_msg("No partition yet: Organize ▸ Partition (W).")
            return
        try:
            base = p.tidy_config(pid, self._tidy_cfg())
            label = p.part(pid).label
        except Exception as exc:
            self.log_msg(f"[red]{exc}[/]")
            return

        def done(cfg) -> None:
            if cfg is None:
                return
            self._keep_tidy_options(cfg)
            self.run_tidy(p.tidy_config(pid, cfg))     # the part's scope and limits always win over the dialog
        self.push_screen(TidyDialog(base, self.ws.root, self._subfolders(), part_label=label), done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def run_tidy(self, cfg) -> None:
        self.call_from_thread(self.status, "Tidy (structure kept) … Esc cancels")
        try:
            plan = self.ws.tidy(cfg)
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Tidy cancelled; nothing changed.[/]")
            return
        except memguard.SwapStop as exc:
            self.call_from_thread(self.log_msg, f"[red]Tidy stopped by swap protection; no plan written, nothing changed. {exc}[/]")
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Tidy failed: {exc}[/]")
            return
        for line in reviewmod.summary_lines(plan):
            self.call_from_thread(self.log_msg, line)
        if getattr(cfg, "part", ""):
            from . import partition as partmod
            p = partmod.Partition.load(self.ws.root)
            if p is not None:
                self.call_from_thread(self.log_msg, f"Part {cfg.part}: {p.progress_line()}"
                                      + ("" if plan.items else " · Organize ▸ Partition (W), n = next part"))
        if not plan.items:
            self.call_from_thread(self.log_msg, "[green]Nothing to tidy: every name already follows the policy.[/]")
            self.call_from_thread(self.action_tidy_report)
            return
        self.call_from_thread(self.action_review)

    def action_tidy_report(self) -> None:
        plan = self._plan()
        if plan is None:
            return
        if not plan.is_tidy:
            self.log_msg("The current plan is a deep scan; run Organize ▸ Tidy (z) for the tidy report.")
            return
        rep = plan.report or {}
        t = Text()
        titles = {"junk": "Junk files (listed only, never deleted)", "empty": "Empty folders (listed only, never deleted)",
                  "zero_byte": "Empty (zero-byte) files (listed only; never treated as identical copies)",
                  "unfixable": "Bad names rules cannot fix (turn on Titles with a local model, or edit the name by hand)",
                  "name_taken": "Clean name already taken (left as is)"}
        ident = rep.get("identical") or {}
        tot = ident.get("totals") or {}
        mode = {"consolidate": "→ _Duplicates", "trash": "→ Trash", "permanent": "→ PERMANENT delete"}.get(ident.get("mode", ""), "")
        t.append(f"Identical-file groups: {rep.get('dup_groups', 0)} (extra copies are in the review queue {mode}) · "
                 f"report-only groups (every copy inside project folders): {tot.get('report_only', 0)} · hard-linked names left alone: "
                 f"{tot.get('hardlinks', 0)} · symlinks skipped: {tot.get('symlinks', 0)} · placeholders skipped (never read): "
                 f"{tot.get('placeholders', 0)}\n", style="bold")
        for g in [g for g in ident.get("groups") or [] if g.get("report_only")][:100]:
            t.append(f"  report only: {len(g['members'])} copies inside project folders, keeper {g['keeper']}\n")
        t.append("\n")
        for key, title in titles.items():
            vals = rep.get(key) or []
            if not vals and key == "name_taken":
                continue
            t.append(f"{title}: {len(vals)}\n", style="bold")
            for v in vals[:300]:
                if isinstance(v, dict):
                    extra = v.get("wanted") or ", ".join(v.get("issues") or [])
                    v = f"{v.get('src', '')}  ({extra}{'; ' + v['why'] if v.get('why') else ''})"
                t.append(f"  {v}\n")
            if len(vals) > 300:
                t.append(f"  … {len(vals) - 300} more\n")
            t.append("\n")
        self.push_screen(TextDialog("Tidy report — nothing here is changed", t))

    def _save_swap(self, enabled: bool, warn: float, stop: float) -> None:
        self.settings.data["swap"] = {"enabled": bool(enabled), "warn_mb": float(warn), "stop_mb": float(stop)}
        self.settings.save()
        memguard.configure(enabled=bool(enabled), warn_mb=float(warn), stop_mb=float(stop))
        if enabled:
            self.log_msg(f"[green]Swap protection on: recycle at +{warn:g} MB, stop at +{stop:g} MB used swap.[/]")
        else:
            self.log_msg("[yellow]⚠ Swap protection is OFF: model runs may swap heavily and wear the SSD.[/]")   # a choice, not an error
            self.notify("Swap protection is OFF — model runs may wear the SSD.", severity="warning", timeout=8)
        self._render_hud()

    def action_swap_toggle(self) -> None:
        p = memguard.PROTECTION
        self._save_swap(not p.enabled, p.warn_mb, p.stop_mb)

    def action_swap_settings(self) -> None:
        p = memguard.PROTECTION

        def done(out: dict | None) -> None:
            if out is not None:
                self._save_swap(out["enabled"], out["warn_mb"], out["stop_mb"])
        self.push_screen(SwapSettingsDialog(p.enabled, p.warn_mb, p.stop_mb), done)

    def action_deep_scan(self) -> None:
        if not self.ws.root:
            self.log_msg("Choose a folder first (File ▸ Open folder).")
            return

        def done(cfg) -> None:
            if cfg is None:
                return
            for k, v in cfg.to_dict().items():
                self.settings.data.setdefault("deep", {})[k] = v
            self.settings.save()
            self.run_deep_scan(cfg)
        self.push_screen(DeepScanDialog(self._deep_cfg(), self.ws.root), done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def run_deep_scan(self, cfg) -> None:
        self.call_from_thread(self.status, "Deep scan (local only) … Esc cancels")
        try:
            plan = self.ws.deep_scan(cfg)
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Deep scan cancelled; nothing changed.[/]")
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Deep scan failed: {exc}[/]")
            return
        for line in reviewmod.summary_lines(plan):
            self.call_from_thread(self.log_msg, line)
        self.call_from_thread(self.action_review)

    def _plan(self) -> reviewmod.ReviewPlan | None:
        if self.ws.review is not None and self.ws.review.root != self.ws.root:
            self.ws.review = None  # another folder was opened
        try:
            plan = self.ws.review or self.ws.load_review()
        except Exception as exc:
            self.log_msg(f"[red]Could not read the review plan: {exc}[/]")
            return None
        if plan is None:
            self.log_msg("No plan yet: Organize ▸ Tidy (z), or Deep scan → PARA (P).")
        return plan

    def _review_prop(self):
        """1.7.5: the proposal of a method the user picked after the saved plan was made (None = review that plan)."""
        prop = self.current_prop() if self.view == "proposal" and self.ws.tree is not None else None
        if prop is None or prop.id == "review" or not self._method_chosen_at:
            return None
        path = reviewmod.plan_path(self.ws.root)
        return None if path.is_file() and path.stat().st_mtime >= self._method_chosen_at else prop

    def action_review(self, filter: str = "all") -> None:
        prop = self._review_prop()
        if prop is not None:            # 1.7.5: Review reviews the chosen method's plan, not an older Tidy plan
            sid = self.ws.strategy_id_of(prop)
            st = next((s for s in self.ws.strategies if s.id == sid), None)
            built = reviewmod.from_proposal(self.ws.root, self.ws.tree, prop, sid, st.label if st else prop.label)
            built.save()
            with self.ws.lock:
                self.ws.review = built
        plan = self._plan()
        if plan is None:
            return

        def done(result) -> None:
            if result == "learn":
                self.action_learn_rules()
            elif result == "hash":
                self.action_plan_hash()
            else:
                c = plan.counts()
                self.log_msg(f"Review saved: {c['accepted']} accepted · {c['rejected']} rejected · {c['pending']} pending.")
        self.push_screen(ReviewScreen(plan, filter), done)

    def action_learn_rules(self) -> None:
        if self._plan() is None:
            return
        rules = self.ws.learn_rules()
        self.settings.set("rules", rules)
        n = sum(1 for r in rules if str(r.get("name", "")).startswith(reviewmod.LEARNED_PREFIX))
        self.log_msg(f"Saved review decisions as user rules ({n} learned rules). Edit them in Tools ▸ Rules.")

    def action_plan_hash(self) -> None:
        plan = self._plan()
        if plan is None:
            return
        if (not plan.hash or plan.compute_hash() != plan.hash) and not plan.counts()["accepted"]:
            self.log_msg("Accept at least one file in the review queue (V) first.")
            return
        self._finalise_worker(plan)     # 1.6.8: off the UI thread, with "finalise + hash" in the Status pane

    def _fit_tab_labels(self) -> None:
        """1.6.9: full View tab labels when they fit the pane, else the short set (never clipped mid-word)."""
        try:
            tabbed = self.main.query_one("#right", TabbedContent)
            width = tabbed.query_one(Tabs).size.width
        except NoMatches:
            return
        if not width or getattr(self, "_tab_fit_w", None) == width:
            return
        self._tab_fit_w = width
        full = sum(len(name) + layout.GAP for _t, name in TABS)
        labels = dict(TABS) if full <= width else TAB_SHORT
        for tid, _name in TABS:
            tab = tabbed.get_tab(tid)
            if str(tab.label) != labels[tid]:
                tab.label = labels[tid]

    def _land_on_actions(self) -> None:
        """Show the Actions tab without moving the keyboard focus (a dialog may be open)."""
        try:
            self.main.query_one("#right", TabbedContent).active = "tab-actions"
        except NoMatches:
            pass

    def _has_journals(self) -> bool:
        return bool(self.ws.root) and any(not j.name.endswith(".undone.jsonl") for j in applymod.list_journals(self.ws.root))

    def menu_disabled_reason(self, item) -> str:
        """1.6.8: why a menu item is greyed out, from the current state (shown in the menu's footer)."""
        a = item.action.split("(")[0]
        llm_actions = {"enrich", "deep_scan", "llm_names", "llm_rename", "chat", "ask", "model_suggest", "rank", "explain"}
        if a in ("cancel_job", "cancel"):
            return "nothing is running"
        if not self.ws.root:
            return "open a folder first (File ▸ Open folder, o)"
        if a in ("undo", "undo_pick", "undo_all", "history"):
            return "nothing applied yet"
        if a == "apply_changes":
            return "accept changes in Review first (V)"
        if a.startswith("review") or a in ("plan_hash", "dry_run_plan", "apply_plan", "learn_rules"):
            return "no tidy plan yet (Organize ▸ Tidy, z)"
        if self.ws.tree is None:
            return "scan the folder first (File ▸ Rescan, s)"
        if not self.ws.llm.active and (a in llm_actions or "llm" in a or "model" in a or a == "test_llm"):
            return "needs a local model (Models menu)"
        if not self.ws.proposals:
            return "make a proposal first (Organize menu)"
        return "not available in the current state"

    # ------------------------------------------------------------ 1.6.8 Actions tab
    def action_steps(self) -> list[dict]:
        """The six workflow steps: enabled?, state, the reason when disabled, the key. Pure state, no side effects."""
        root = self.ws.root
        plan = self._actions_plan()
        c = plan.counts() if plan is not None else {}
        problem = getattr(self, "_plan_problem", None)
        problems = 1 if problem and plan is not None and problem[0] == plan.root else 0
        final = self._actions_final(plan)
        dry = bool(final and plan is not None and getattr(self, "_dry_ok_hash", "") == plan.hash)
        js = [j for j in applymod.list_journals(root) if not j.name.endswith(".undone.jsonl")] if root else []
        applied = bool(plan is not None and plan.hash and getattr(self, "_applied_hash", "") == plan.hash and js)
        files = len(self.ws.tree.files) if self.ws.tree else 0
        steps: list[dict] = [
            dict(n=1, enabled=bool(root), done=plan is not None,
                 state=(f"scanned {files} files" if self.ws.tree else "not scanned yet") + (" · tidy plan ready" if plan else ""),
                 reason="Open a folder first: File ▸ Open folder (o)."),
            dict(n=2, enabled=plan is not None or self._review_prop() is not None, done=bool(plan is not None and c.get("accepted") and not c.get("pending")),
                 state=(f"{c.get('pending', 0)} pending · {c.get('accepted', 0)} accepted · {c.get('rejected', 0)} rejected · "
                        f"{problems} problem{'s' if problems != 1 else ''}") if plan is not None else "",
                 reason="No tidy plan yet: run step 1 (z)."),
            dict(n=3, enabled=bool(plan is not None and c.get("accepted")), done=final,
                 state=(f"finalised · hash {plan.hash[:12]}…" if final and plan is not None else "not finalised")
                 + (f" · problem: {problem[1][:60]}" if problems and problem else ""),
                 reason="Accept at least one change in Review first (step 2, V)."),
            dict(n=4, enabled=final, done=dry, state="dry run OK for this hash" if dry else "not run for this hash",
                 reason="Finalise the plan first (step 3, H)."),
            dict(n=5, enabled=dry and not applied, done=applied,
                 state="applied · History ▸ Undo (u / U) reverts it" if applied else "opens Apply: it asks to confirm before anything changes",
                 reason="Run the dry run for this hash first (step 4)."),
            dict(n=6, enabled=bool(js), done=False, state=f"{len(js)} applied change{'s' if len(js) != 1 else ''} can be undone",
                 reason="Nothing applied yet."),
        ]
        nxt = next((s for s in steps if s["enabled"] and not s["done"] and s["n"] < 6), None)
        for s in steps:
            s["next"] = s is nxt
        return steps

    def _actions_plan(self):
        """The plan the Actions tab describes, WITHOUT side effects: the open plan, else the saved one (read-only copy,
        re-read only when plan.json changes). Never assigns ws.review (the poll must not swap a plan under a dialog)."""
        root = self.ws.root
        if not root:
            return None
        if self.ws.review is not None and self.ws.review.root == root:
            return self.ws.review
        path = reviewmod.plan_path(root)
        if not path.is_file():
            return None
        key = (str(path), path.stat().st_mtime_ns)
        if getattr(self, "_act_plan_key", None) != key:
            self._act_plan_key = key
            self._act_plan = reviewmod.ReviewPlan.load(root)
        return self._act_plan

    def _actions_final(self, plan) -> bool:
        """Finalised = the stored hash still matches the decisions (cached per plan state; hashing every poll is waste)."""
        if plan is None or not plan.hash:
            return False
        key = (id(plan), plan.hash, tuple(sorted(plan.counts().items())), tuple((i.status, i.target) for i in plan.items[:2000]))
        if getattr(self, "_act_final_key", None) != key:
            self._act_final_key = key
            self._act_final = plan.compute_hash() == plan.hash
        return bool(self._act_final)

    def fill_actions(self) -> None:
        try:
            self._fill_actions()
        except NoMatches:       # the pane is being built or torn down (a resize, another screen mounting)
            pass

    def _fill_actions(self) -> None:
        box = self.main.query_one("#actions")
        steps = self.action_steps()
        labels = dict(ACTION_STEPS)
        nxt = next((s for s in steps if s["next"]), None)
        if not self.ws.root:
            guide = "Open a folder to start (File ▸ Open folder, o)."
        elif nxt is None:
            guide = "All steps done. History ▸ Undo (u / U) reverts an applied change."
        else:
            guide = f"Next: step {labels[nxt['n']]} — press the button or its key (0 shows this tab). Menus keep every item."
        box.query_one("#act-next", Label).update(guide)
        for s in steps:
            b = box.query_one(f"#act-{s['n']}", Button)
            b.disabled = not s["enabled"]
            want = "primary" if s["next"] else "neutral"
            if b.role != want:
                b.set_role(want)
            mark = "✓ " if s["done"] else ("▶ " if s["next"] else "")
            text = (mark + s["state"]) if s["enabled"] or s["done"] else f"disabled: {s['reason']}"
            box.query_one(f"#act-{s['n']}-state", Label).update(text)
        # 1.6.9: compact rows when the pane is short, and keep the next step on screen
        if box.size.height:
            box.set_class(box.size.height < layout.ACTIONS_FULL_H, "-compact")
        n_next = nxt["n"] if nxt else 0
        if n_next and getattr(self, "_act_scrolled", None) != (n_next, box.size.height):
            self._act_scrolled = (n_next, box.size.height)
            box.scroll_to_widget(box.query_one(f"#act-{n_next}", Button), animate=False)

    @on(Button.Pressed, "#actions Button")
    def _action_step(self, event: Button.Pressed) -> None:
        n = int(str(event.button.id).split("-")[1])
        self.call_later(self.run_action, ACTION_RUN[n])

    @work(thread=True, exclusive=True, group="finalise")
    def _finalise_worker(self, plan) -> None:
        try:
            with self.busy("finalise + hash", "hashing the reviewed plan", expected=(reviewmod.PlanProblem,)):
                if not plan.hash or plan.compute_hash() != plan.hash:
                    plan.finalize()
                    plan.save()
                out = reviewmod.review_dir(plan.root) / "plan.sha256"
                out.write_text(f"{plan.hash}  plan.json\n", encoding="utf-8")
        except reviewmod.PlanProblem as pb:       # 1.6.7: name the item plainly and offer to show it
            self.call_from_thread(self._finalise_problem, plan, pb)
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Could not finalise the plan: {exc}[/]")
            return
        self.call_from_thread(self._finalise_done, plan, out)

    def _finalise_problem(self, plan, pb) -> None:
        self._plan_problem = (plan.root, str(pb))
        plan.save()
        self.log_msg(f"[red]Could not finalise the plan: {pb}[/]")
        self.push_screen(ApplyChangesDialog(plan, problem=pb, title="Finalise + hash — the reviewed plan"),
                         self._apply_changes_done(plan))

    def _finalise_done(self, plan, out) -> None:
        self._plan_problem = None
        self.log_msg(f"Plan hash {plan.hash} (exported to {out})")

        def done(choice: str | None) -> None:
            if choice == "accept":
                self.action_apply_changes()
            elif choice == "edit":
                self.action_review()
        self.push_screen(PlanHashDialog(plan.hash, plan.root, str(out)), done)

    # 1.6.8: one helper for "show this step in the Status pane now": spinner, step name, elapsed; works from any thread.
    @contextlib.contextmanager
    def busy(self, name: str, phase: str = "", expected: tuple[type[BaseException], ...] = ()):
        """1.7.0: an ``expected`` exception (e.g. a PlanProblem the caller shows in a dialog) ends the step as
        ``stopped`` at INFO with a note, instead of a second ``failed`` ERROR line next to the dialog."""
        op = self.ws.ops.start(name, phase=phase or name)
        self._kick_activity()
        status, note = "done", ""
        try:
            yield op
        except expected:
            status, note = "stopped", "problem shown in the dialog"
            raise
        except BaseException:
            status = "failed"
            raise
        finally:
            self.ws.ops.finish(op, status, note)
            self._kick_activity()

    def _kick_activity(self) -> None:
        try:
            if threading.get_ident() == self._thread_id:
                self._render_activity()
            else:
                self.call_from_thread(self._render_activity)
        except Exception:   # app shutting down
            pass

    @staticmethod
    def _shell_quote(path: str) -> str:
        import shlex
        return shlex.quote(path)

    def action_dry_run_plan(self) -> None:
        plan = self._plan()
        if plan is None:
            return
        try:
            text = reviewmod.dry_run(plan, plan.hash, 300)
        except Exception as exc:
            self.log_msg(f"[yellow]{exc} Finalise with Plan hash (H) first.[/]")
            return
        self.push_screen(TextDialog(f"Dry run of reviewed plan {plan.hash[:12]} — nothing changes", Text(text)))

    def action_apply_plan(self) -> None:
        plan = self._plan()
        if plan is None:
            return
        if not plan.hash:
            self.log_msg("Finalise the review first: Organize ▸ Plan hash (H).")
            return

        warn = reviewmod.delete_warning(plan) if plan.is_tidy else ""

        def got_hash(h: str | None) -> None:
            if h:
                self._apply_approved(plan, h.strip())
        self.push_screen(Prompt("Approve plan hash (apply refuses anything else)", plan.hash, hint=warn, danger=bool(warn)), got_hash)

    def _apply_approved(self, plan: reviewmod.ReviewPlan, h: str) -> None:
        """Apply the approved hash: permanent deletes need the typed text; tidy plans apply in place; others ask copy / in place."""
        warn = reviewmod.delete_warning(plan) if plan.is_tidy else ""
        def run(mode: str, confirm: str = "") -> None:
            dest = self.settings.get("dest") or str(Path(plan.root).parent / (Path(plan.root).name + "-organised"))
            self.run_apply_plan(h.strip(), mode, dest if mode == "copy" else "", confirm)

        def got_mode(mode: str | None, confirm: str = "") -> None:
            if not mode:
                return
            if confirm:                       # permanent deletes: the exact typed text is the confirmation
                run(mode, confirm)
                return
            # 1.6.8: every apply ends with an explicit yes/no (Cancel has the focus), so no stray Enter applies a plan
            n = sum(reviewmod.action_counts(plan).values())
            where = "a separate copy (the original stays untouched)" if mode == "copy" else "in place (journaled; History ▸ Undo reverts it)"
            self.push_screen(Confirm(f"Apply {n} accepted changes now?",
                                     f"This changes files on disk: {where}. Plan hash {h.strip()[:12]}…. A dry run never does this.",
                                     "Apply now"), lambda yes: run(mode) if yes else self.log_msg("Apply cancelled; nothing changed."))
        if plan.is_tidy and reviewmod.permanent_count(plan):   # 1.5: permanent delete needs the exact typed text
            want = reviewmod.permanent_confirm_text(plan)

            def got_confirm(typed: str | None) -> None:
                if (typed or "").strip() != want:
                    self.log_msg(f"[red]Permanent delete NOT confirmed (type exactly: {want}). Nothing changed.[/]")
                    return
                got_mode("in-place", typed.strip() if typed else "")
            self.push_screen(Prompt(f"⚠ UNDO IS IMPOSSIBLE — type exactly: {want}", "", want,
                                    hint=warn + " · Enter to confirm · Esc to cancel", danger=True), got_confirm)
            return
        if plan.is_tidy:   # tidy renames in place (journaled; History ▸ Undo reverts it)
            got_mode("in-place")
            return
        self.push_screen(Choose("Apply the reviewed plan how?", [("copy", "Separate copy (original untouched)"),
                                                                 ("in-place", "In place (journaled, undo with u)")],
                                "copy" if self.settings.get("apply_mode") == "copy" else "in-place"), got_mode)

    # ------------------------------------------------------------ 1.6.5 Apply changes… / Review proposals… / Review duplicates…
    def accepted_count(self) -> int:
        plan = self.ws.review
        if plan is None and self.ws.root and getattr(self, "_plan_probed", None) != self.ws.root:
            self._plan_probed = self.ws.root         # a saved plan on disk counts too (loaded once per folder)
            try:
                if reviewmod.plan_path(self.ws.root).is_file():
                    plan = self.ws.load_review()
            except Exception:
                plan = None
        if plan is not None and self.ws.root and plan.root != self.ws.root:
            return 0
        return plan.counts()["accepted"] if plan is not None else 0

    def apply_changes_label(self) -> str:
        n = self.accepted_count()
        if n:
            return f"Apply changes… ({n} accepted)"
        return "Apply changes… (nothing accepted yet: review first)"

    def action_apply_changes(self) -> None:
        plan = None
        try:
            if self.ws.root:
                plan = self._plan_quiet()
        except Exception as exc:
            self.push_screen(ApplyChangesDialog(None, f"Could not read the reviewed plan: {exc}"))
            return
        if plan is None:
            self.push_screen(ApplyChangesDialog(None, "Nothing to apply: there is no reviewed plan for this folder yet. "
                                                      "Run Organize ▸ Tidy (z) or a deep scan, accept changes in the review, then "
                                                      "come back here."))
            return
        if not plan.counts()["accepted"]:
            self.push_screen(ApplyChangesDialog(plan, "Nothing to apply: no change is accepted yet. Open the review "
                                                      "(View ▸ Review proposals…), accept changes (a, or Accept all), then "
                                                      "come back here."), self._apply_changes_done(plan))
            return
        try:
            if not plan.hash or plan.compute_hash() != plan.hash:
                plan.finalize()
                plan.save()
        except reviewmod.PlanProblem as pb:
            self.push_screen(ApplyChangesDialog(plan, problem=pb), self._apply_changes_done(plan))
            return
        except Exception as exc:
            self.push_screen(ApplyChangesDialog(plan, f"The plan cannot be finalised: {exc} Fix it in the review."),
                             self._apply_changes_done(plan))
            return
        self.push_screen(ApplyChangesDialog(plan), self._apply_changes_done(plan))

    def _apply_changes_done(self, plan: reviewmod.ReviewPlan):
        def done(result: str | None) -> None:
            if result == "apply":
                self._apply_approved(plan, plan.hash)
            elif result == "review":
                self.action_review()
            elif result == "problem":
                self.action_review_problems()
        return done

    def action_review_problems(self) -> None:
        """1.6.7: the review filtered to the rows that break a rule, cursor on the first, the rule in the details pane."""
        plan = self._plan()
        if plan is None:
            return
        if not plan.problem_items():
            self.log_msg("No problem rows: every change in the review passes the naming and destination rules.")
            return
        self.action_review(filter="problems")

    def _plan_quiet(self) -> reviewmod.ReviewPlan | None:
        if self.ws.review is not None and self.ws.review.root != self.ws.root:
            self.ws.review = None
        return self.ws.review or self.ws.load_review()

    def action_review_duplicates(self) -> None:
        plan = self._plan()
        if plan is None:
            return
        if not plan.is_tidy or not any(_i.change == "identical" for _i in plan.items):
            self.log_msg("No identical files in this plan (identical = same SHA-256 content). Organize ▸ Tidy (z) finds them.")
            return
        self.action_review(filter="identical")

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def run_apply_plan(self, h: str, mode: str, dest: str, confirm: str = "") -> None:
        try:
            path = self.ws.apply_reviewed(h, mode, dest or None, confirm=confirm or None)
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Apply cancelled and rolled back; nothing changed.[/]")
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Apply refused or rolled back; nothing was lost: {exc}[/]")
            return
        if mode == "in-place":
            self.view = "current"
        self._applied_hash = h                       # 1.6.8: the Actions tab marks step 5 done for this hash
        self.call_from_thread(self.log_msg, f"[green]Applied reviewed plan ({mode}). Journal {path}. History ▸ Undo reverts it.[/]")
        stats = applymod.journal_result(path)
        if stats:
            self.call_from_thread(self.log_msg, f"[yellow]Identical copies: trashed {stats.get('trashed', 0)} · permanently deleted "
                                  f"{stats.get('deleted', 0)} (undo impossible for these) · skipped after re-verify {stats.get('skipped', 0)} · "
                                  "manifest in .dirlume/identical/[/]")
        part = ((self.ws.review.report if self.ws.review is not None else {}) or {}).get("partition")
        if part:
            from . import partition as partmod
            p = partmod.Partition.load(self.ws.root)
            if p is not None:
                self.call_from_thread(self.log_msg, f"[green]Part {part} applied.[/] {p.progress_line()} · "
                                      "Organize ▸ Partition (W), n = next part")

    # ------------------------------------------------------------ 1.2.1: models, folders, approved hand-off, sb-para
    def action_pick_models(self) -> None:
        d = self._deep_cfg()

        def done(choice: dict | None) -> None:
            if not choice:
                return
            deep = self.settings.data.setdefault("deep", {})
            deep.update({"chat_model": choice["chat"], "vision_model": choice["vision"], "embed_model": choice["embed"],
                         "timeout": float(choice["timeout"])})
            self.settings.save()
            self.log_msg(f"Deep-scan models: chat {choice['chat'] or 'none'} · vision {choice['vision'] or 'none'} · "
                         f"embed {choice['embed'] or 'none'} · wait {models.timeout_label(choice['timeout'])}")
        self.push_screen(ModelPickerDialog(d.endpoint, d.chat_model, d.vision_model, d.embed_model, int(d.timeout)), done)

    def action_paths(self) -> None:
        from .tui_review import PATH_FIELDS
        vals = {key: str(self.settings.get(key) or "") for _w, key, _l, _r in PATH_FIELDS}

        def done(out: dict | None) -> None:
            if out is None:
                return
            for key, v in out.items():
                self.settings.set(key, v, save=False)
            if out.get("deep.vault") is not None:
                self.settings.set("handoff.vault", out["deep.vault"], save=False)
            self.settings.save()
            self.log_msg("Folders saved.")
        self.push_screen(PathsDialog(vals, self.ws.root or ""), done)

    def _handoff_cfg(self):
        from .handoff import HandoffConfig
        cfg = HandoffConfig.from_dict(self.settings.get("handoff"))
        cfg.vault = cfg.vault or str(self.settings.get("deep.vault") or "")
        return cfg

    def _finalised_plan(self) -> reviewmod.ReviewPlan | None:
        plan = self._plan()
        if plan is None:
            return None
        if not plan.hash or plan.compute_hash() != plan.hash:
            self.log_msg("Finalise the reviewed plan first (V to review, then H for the plan hash).")
            return None
        return plan

    def _manifest_dialog(self, plan: reviewmod.ReviewPlan, then) -> None:
        from . import handoff
        try:
            m = handoff.manifest(plan, plan.hash, self._handoff_cfg())
        except Exception as exc:
            self.log_msg(f"[red]Hand-off refused: {exc}[/]")
            return
        if not m["entries"]:
            self.log_msg("The reviewed plan accepts nothing; nothing to hand off.")
            return
        self.push_screen(HandoffDialog(m, handoff.summary_lines(m), handoff.detail_lines(m, 400)), then)

    def action_handoff(self) -> None:
        plan = self._finalised_plan()
        if plan is None:
            return

        def done(mhash: str | None) -> None:
            if mhash:
                self.run_export(plan, mhash)
        self._manifest_dialog(plan, done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def run_export(self, plan: reviewmod.ReviewPlan, mhash: str) -> None:
        from . import handoff
        try:
            res = handoff.export(plan, plan.hash, mhash, self._handoff_cfg())
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Export refused: {exc}[/]")
            return
        for line in res.lines():
            self.call_from_thread(self.log_msg, line)
        self.call_from_thread(self.log_msg, "[green]Nothing was written to a vault. Place the copies by hand (see PLACEMENT.md).[/]")

    def action_sbpara(self) -> None:
        plan = self._finalised_plan()
        if plan is None:
            return
        opts = [("list", "list — show sb-para's proposals (read only)"), ("propose", "propose — let sb-para prepare proposals"),
                ("apply", "apply N — needs your approval"), ("pull", "pull — needs your approval"),
                ("cleanup", "cleanup — needs your approval")]

        def picked(cmd: str | None) -> None:
            if not cmd:
                return
            if cmd in ("list", "propose"):
                self.run_sbpara(plan, cmd, None, False)
                return

            def approved(mhash: str | None) -> None:
                if not mhash:
                    self.log_msg(f"sb-para {cmd}: not approved; nothing was run.")
                    return
                if cmd != "apply":
                    self.run_sbpara(plan, cmd, None, True)
                    return

                def number(v: str | None) -> None:
                    if v and v.strip().isdigit() and int(v) > 0:
                        self.run_sbpara(plan, cmd, int(v), True)
                    elif v is not None:
                        self.log_msg("sb-para apply needs a proposal number (see sb-para list).")
                self.push_screen(Prompt("sb-para apply: proposal number N", "", "e.g. 1"), number)
            self._manifest_dialog(plan, approved)
        self.push_screen(Choose("sb-para (optional)", opts), picked)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def run_sbpara(self, plan: reviewmod.ReviewPlan, cmd: str, n: int | None, approved: bool) -> None:
        from .sbpara import SbParaConfig, run
        vault = str(self.settings.get("handoff.vault") or self.settings.get("deep.vault") or "")
        try:
            res = run(SbParaConfig.from_dict(self.settings.get("sbpara")), cmd, n, approved=approved, avoid=[plan.root, vault])
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]sb-para {cmd} refused: {exc}[/]")
            return
        self.call_from_thread(self.log_msg, res.line())
        for line in res.output_tail.splitlines():
            self.call_from_thread(self.log_msg, "  " + line)

    # ------------------------------------------------------------ models
    def choose_model(self, m: models.ModelInfo, extra: dict | None = None) -> None:
        self.ws.llm = LLMConfig(provider=m.server if m.server in ("ollama", "lmstudio") else "openai",
                                endpoint=m.endpoint, model=m.id, api_key_env="",
                                timeout=float(self.settings.get("llm.timeout", 120)), batch=int(self.settings.get("llm.batch", 12)),
                                context=int(self.settings.get("llm.context", 8192)))
        self.model_info = m
        self.settings.data["llm"].update({"provider": self.ws.llm.provider, "endpoint": m.endpoint, "model": m.id,
                                          "api_key_env": self.ws.llm.api_key_env, "rules_only": False})
        if extra is not None:
            self.settings.data["llm"]["extra_servers"] = extra
        self.settings.data["model_chosen"] = True
        self.settings.save()
        ram = f"{m.ram_bytes / models.GiB:.1f} GiB" if m.ram_bytes else "n/a"
        self.log_msg(f"Model: {m.label} on {m.server} · RAM {ram} ({m.fit})")

    def action_models(self, first_run: bool = False) -> None:
        def done(res):
            if res is None:
                if first_run:
                    self.settings.set("model_chosen", True)
                    self.log_msg("No model chosen — rules only. Models ▸ Choose model picks one later.")
                    self._continue_startup()
                return
            if res.get("rules_only"):
                self.ws.llm = LLMConfig()
                self.settings.data["llm"].update({"provider": "", "model": "", "endpoint": "", "rules_only": True})
                self.settings.data["model_chosen"] = True
                self.settings.save()
                self.model_info = None
                self.log_msg("Rules only: no model will be called.")
            else:
                self.choose_model(res["model"], res.get("extra"))
            if first_run:
                self._continue_startup()
        self.push_screen(ModelPicker(models.configured_servers(self.settings.get("llm", {})), self.ws.llm.model, first_run,
                                     int(self.settings.get("llm.context", 8192))), done)

    def action_rules_only(self) -> None:
        if self.ws.llm.active:
            self.ws.llm = LLMConfig()
            self.settings.data["llm"]["rules_only"] = True
            self.settings.save()
            self.log_msg("Rules only: no model will be called.")
        else:
            self.action_models()

    @work(thread=True)
    @swap_safe
    def action_test_llm(self) -> None:
        from .llm import Client
        try:
            msg = Client(self.ws.llm).ping()
        except Exception as exc:
            msg = f"[yellow]{exc} Rules will be used while it is down.[/]"
        self.call_from_thread(self.log_msg, msg)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_llm(self) -> None:
        if not self.ws.tree:
            self.call_from_thread(self.log_msg, "Scan first.")
            return
        if not self.ws.llm.active:
            self.call_from_thread(self.log_msg, "Rules only. Models ▸ Choose model picks Ollama, LM Studio, an OpenAI-compatible server or Grok.")
            return
        try:
            errors = self.ws.analyse_llm()
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]LLM analysis cancelled; rules kept.[/]")
            return
        had = bool(self.ws.proposals)
        if had:
            self.ws.propose(preferred=self.ws.last_strategy or None)
        for e in errors:
            self.call_from_thread(self.log_msg, f"[yellow]{e}[/]")
        self.call_from_thread(self.log_msg, "LLM analysis done" + (" (proposals rebuilt)" if had else "") +
                              (f", {len(errors)} problems; rules filled the gaps" if errors else ""))

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_folder_names(self) -> None:
        prop = self.current_prop()
        if not prop:
            self.call_from_thread(self.log_msg, "No proposal selected (p).")
            return
        if not self.ws.llm.active:
            self.call_from_thread(self.log_msg, "Folder naming needs a model (Models ▸ Choose model).")
            return
        n = self.ws.llm_folder_names(prop)
        self.call_from_thread(self.log_msg, f"LLM renamed {n} folders in {prop.label}")

    # ------------------------------------------------------------ tools
    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_dupes(self) -> None:
        if not self.ws.tree:
            self.call_from_thread(self.log_msg, "Scan first.")
            return
        try:
            groups = self.ws.find_dupes()
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Duplicate search cancelled.[/]")
            return
        self.call_from_thread(self._show_dupes, groups)

    def _show_dupes(self, groups) -> None:
        def done(choice):
            if choice == "merge":
                self._merge_dupes()
        self.push_screen(DupesScreen(groups, self.ws.similar, self.ws.tree), done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def _merge_dupes(self) -> None:
        try:
            path = self.ws.merge_dupes()
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Merge refused or failed; nothing was lost: {exc}[/]")
            return
        self.view = "current"
        self.call_from_thread(self.log_msg, f"[green]Duplicates moved to .dirlume/duplicates (journal {path.name}). History ▸ Undo restores them.[/]")

    def action_insights(self) -> None:
        if not self.ws.tree:
            self.log_msg("Scan first.")
            return
        self.fill_insights()
        self.action_tab("tab-insights")

    def action_search(self) -> None:
        if not self.ws.tree:
            self.log_msg("Scan first.")
            return
        self.action_tab("tab-search")

    def _run_search(self, text: str, announce: bool = True) -> None:
        t = self.main.query_one("#search-results", DataTable)
        t.clear()
        try:
            hits = self.ws.search(text, limit=2000)
        except ValueError as exc:
            self.log_msg(f"[red]{exc}[/]")
            return
        self._search_hits = [f.id for f in hits]
        for f in hits:
            fa = self.ws.facts.get(f.id)
            t.add_row(f.rel, fa.kind if fa else "", format_bytes(f.size), ", ".join(fa.tags) if fa else "", key=f.id)
        if announce:
            self.status(f"{len(hits)} files match {text!r} — Edit ▸ Tag applies to all results")

    def action_tag(self) -> None:
        if not self.ws.tree:
            return
        on_search = self._active_tab() == "tab-search" and bool(self._search_hits)
        if on_search:
            fids = list(self._search_hits)
        elif self.selection and self.selection[0] == "file":
            fids = [self.selection[1]]
        else:
            self.log_msg("Select a file, or search and tag all results.")
            return

        def done(value):
            if not value:
                return
            remove = value.startswith("-")
            n = self.ws.tag(fids, value.lstrip("-"), remove)
            self.log_msg(f"{'Removed' if remove else 'Added'} tag {value.lstrip('-')!r} on {n} files")
            if on_search:
                self._run_search(self.main.query_one("#search-input", Input).value)
        self.push_screen(Prompt(f"Tag {len(fids)} file(s) — prefix with - to remove", "", "e.g. invoice"), done)

    def action_rules(self) -> None:
        def done(data):
            if data is None:
                return
            self.ws.user_rules = [Rule.from_dict(d) for d in data]
            self._save_settings()
            self.log_msg(f"{len(self.ws.user_rules)} rules saved" + (" — generate proposals (p) to apply them." if self.ws.tree else ""))
        self.push_screen(RulesScreen([r.to_dict() for r in self.ws.user_rules]), done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_recover(self) -> None:
        if not self.ws.root:
            return
        try:
            out = self.ws.recover()
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Recovery problem: {exc}[/]")
            return
        self.call_from_thread(self.log_msg, "\n".join(out) if out else "Nothing to recover: every apply finished or was rolled back.")

    def action_cancel_op(self) -> None:
        if isinstance(self.focused, Input) and self.screen is self.main:
            self.main.query_one(View3D).focus()  # Esc leaves the search box so single-key commands work again
            return
        if self.ws.ops.cancel():
            self.log_msg("[yellow]Cancelling …[/]")

    # ------------------------------------------------------------ apply / history
    def action_apply_mode(self, mode: str) -> None:
        self.settings.set("apply_mode", mode)
        self.log_msg(f"Default apply mode: {'in place' if mode == 'inplace' else 'separate copy'}")

    def action_apply(self) -> None:
        prop = self.current_prop()
        if not prop or not self.ws.tree:
            self.log_msg("Generate and select a proposal first (p, n).")
            return
        try:
            text = applymod.preview(applymod.plan(self.ws.tree, prop), 300)
        except Exception as exc:
            self.log_msg(f"[red]{exc}[/]")
            return
        dest = self.settings.get("dest") or str(Path(self.ws.root).parent / (Path(self.ws.root).name + "-organised"))

        def done(choice):
            if choice:
                if choice[0] == "copy":
                    self.settings.set("dest", choice[1])
                self.run_apply(prop.id, *choice)
        self.push_screen(ApplyDialog(prop.label, text, dest, self.settings.get("apply_mode", "copy")), done)

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def run_apply(self, pid: str, mode: str, dest: str) -> None:
        try:
            path = self.ws.apply(pid, mode, dest or None)
        except ops.Cancelled:
            self.call_from_thread(self.log_msg, "[yellow]Apply cancelled and rolled back; nothing changed.[/]")
            return
        except Exception as exc:
            self.call_from_thread(self.log_msg, f"[red]Apply refused or failed and was rolled back; nothing was lost: {exc}[/]")
            return
        if mode == "in-place":
            self.view = "current"
        self.call_from_thread(self.log_msg, f"[green]Applied ({mode}). Journal {path}. History ▸ Undo reverts it.[/]")

    @work(thread=True, exclusive=True, group="io")
    @swap_safe
    def action_undo(self) -> None:
        self._undo(None)

    def _undo(self, journal) -> None:
        if not self.ws.root:
            self.call_from_thread(self.log_msg, "Nothing to undo: no folder open.")
            return
        with self.busy("undo", "reverting the last applied change" if journal is None else f"reverting {Path(journal).name}"):
            try:
                msg = self.ws.undo(journal)
            except Exception as exc:          # "nothing to undo" and refusals are messages, not failed operations
                msg = f"[yellow]{exc}[/]"
        self.view = "current"
        self.call_from_thread(self.log_msg, msg)

    def action_undo_pick(self) -> None:
        js = [j for j in applymod.list_journals(self.ws.root) if not j.name.endswith(".undone.jsonl")] if self.ws.root else []
        if not js:
            self.log_msg("No applied changes to undo.")
            return

        def done(path):
            if path:
                self.run_worker(lambda: self._undo(path), thread=True, group="io", exclusive=True)
        self.push_screen(Choose("Undo which change? (newer changes should be undone first)",
                                [(str(j), applymod.describe_journal(j)) for j in reversed(js)]), done)

    # ------------------------------------------------------------ web + themes
    def action_web(self) -> None:
        from .web import WebServer
        if self.web:
            self.web.stop()
            self.web = None
            self.log_msg("Web view stopped.")
            return
        if not self.ws.tree:
            self.log_msg("Scan first.")
            return
        try:
            try:
                self.web = WebServer(self.ws, port=self.web_port, hud=self.hud_fields).start()
            except OSError as exc:
                if not self.web_port or exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                    raise
                # 1.4: the fixed port is taken by another program (seen on BotMachine) - use any free port instead
                self.log_msg(f"[yellow]Port {self.web_port} is in use; the web view uses a free port instead.[/]")
                self.web = WebServer(self.ws, port=0, hud=self.hud_fields).start()
        except OSError as exc:
            self.log_msg(f"[red]Web view failed: {exc}[/]")
            return
        port = self.web.httpd.server_address[1]
        self.log_msg(f"Web view at {self.web.url}  (remote: ssh -L {port}:127.0.0.1:{port} host)")

    def action_theme_cycle(self) -> None:
        names = [p.id for p in themes.visible(self.theme)]
        cur = themes.canonical(self.theme)
        i = names.index(cur) if cur in names else -1
        self.action_set_theme(names[(i + 1) % len(names)])

    def action_theme_pick(self) -> None:
        def done(name):
            if name:
                self.action_set_theme(name)
        mark = {True: layout.RADIO_ON, False: layout.RADIO_OFF}
        self.push_screen(Choose("Theme", [(p.id, f"{mark[p.id == self.theme]} {p.name}") for p in themes.visible(self.theme)], self.theme), done)

    def _apply_theme(self, name: str) -> None:
        """2.0.0-a4 + Slate: switch to ``name``; an opt-in theme is offered (menu, picker, cycle) only while it is in use."""
        if name in themes.OPT_IN_IDS:
            self._opt_in_on.add(name)
        self.theme = name
        self._opt_in_on &= {name}

    def action_set_theme(self, name: str) -> None:
        name = themes.canonical(name)   # 2.0.0-a3: "gods-eye-hud" -> "huddy" (saved as huddy)
        if name not in themes.ALL_BY_ID:
            return
        self._apply_theme(name)
        self.settings.set("theme", name)
        self.refresh_all()
        self.status(f"Theme: {themes.get(name).name}")

    async def action_quit(self) -> None:
        self.ws.ops.cancel()
        try:
            self._save_settings()
        except Exception:
            pass
        self.exit()

    def on_unmount(self) -> None:
        if self.web:
            self.web.stop()


def run(ws: Workspace | None = None, session: str | None = None, port: int | None = None,
        settings: Settings | None = None, skip_model_picker: bool = False) -> None:
    graphics = detect()  # 1.7.3: environment only; nothing is written to the terminal
    remote.force_truecolor()                     # 1.7.3: 24-bit colour named by the environment -> truecolor
    DirlumeApp(ws, session, port, graphics, settings, skip_model_picker).run()
