"""1.3 TUI dialogs: Tidy (the default action) and Swap protection settings.

Everything a CLI flag can do is a field here, so the TUI never needs typed options. Invalid input keeps every
field and says exactly what to type."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Checkbox, Input, Label, Select, Static

from . import memguard
from .layout import Button, ButtonRow, Check, FitBody, Section, StatusLine, form_row
from .tidy import TidyConfig

WHOLE = "__whole__"
STRAY_OPTIONS = [("stray by names (no model)", "names"), ("stray by local AI embeddings", "embed")]
SEPARATOR_OPTIONS = [("keep each name's own style (auto)", "auto"), ("space", "space"), ("dash", "dash"), ("underscore", "underscore")]
SWAP_LABEL = "Swap protection (protects Apple Silicon SSD from wear)"


class TidyDialog(FitBody, ModalScreen[TidyConfig | None]):
    """Options for one tidy run. Start = scan only; nothing moves before the reviewed plan hash is approved."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    FIT_BODY = "#t-body"
    DEFAULT_CSS = """
    TidyDialog > Vertical { border: round $primary; background: $surface; }
    TidyDialog Checkbox { border: none; }
    TidyDialog .lbl { color: $text-muted; }
    """

    def __init__(self, cfg: TidyConfig, root: str, subfolders: list[str], part_label: str = ""):
        super().__init__()
        self.cfg, self.root, self.subfolders = cfg, root, subfolders
        self.part_label = part_label         # 1.4: tidy one part of a partition (its scope is fixed)

    def compose(self) -> ComposeResult:
        c = self.cfg
        scope = c.only[0] if c.only and c.only[0] in self.subfolders else WHOLE
        stray = c.stray_method if c.stray_method in ("names", "embed") else "names"
        sep = c.separator if c.separator in dict((v, v) for _l, v in SEPARATOR_OPTIONS) else "auto"
        with Vertical(classes="dialog"):
            yield Label("Tidy — keeps your folders; renames only bad names; nothing moves until you approve the plan", classes="dlg-title")
            with VerticalScroll(id="t-body"):     # 1.6.9: scrolls (from the top) when the screen is short
                if self.part_label:
                    yield Label(Text(f"Part {c.part}: {self.part_label} — the scope is fixed by the partition", style="bold"), id="t-part")
                else:
                    yield form_row("Scope · depth (0 = all)",
                                   Select([("whole folder", WHOLE), *[(s, s) for s in self.subfolders]], value=scope, allow_blank=False,
                                          id="t-scope"),
                                   Input(str(int(c.depth)), id="t-depth", placeholder="0", classes="form-value"))
                yield Section("Names",
                              Grid(Check("Rename bad file names", c.rename_files, id="t-files"),
                                   Check("Rename bad folder names", c.rename_folders, id="t-folders"),
                                   Check("Move a leading date to the end (date suffix)", c.move_dates, id="t-dates"),
                                   Check("Titles for IMG_1234-style names (local model)", c.titles, id="t-titles"),
                                   Check("Suggest stray files for sibling folders", c.stray, id="t-stray"), classes="check-grid"))
                yield Section("Identical files — consolidate into _Duplicates, or delete the extra copies (this run only)",
                              Grid(Check("Identical files (by content) → _Duplicates", c.duplicates, id="t-dupes"),
                                   Check("Delete to the Trash (restorable)", False, id="t-trash"),
                                   Check("PERMANENTLY delete (no undo)", False, id="t-perm"), classes="check-grid"),
                              StatusLine("", id="t-del-warn"))
                yield Section("Sensitive files → _Sensitive_Data (proposals, review-first)",
                              Grid(Check("Sensitive files (PII, keys, credentials)", c.sensitive, id="t-sens"),
                                   Check("Also ask the local classifier (phi4-mini)", c.sensitive_ai, id="t-sens-ai"),
                                   Check("Propose 'Other' hits (off = report only)", c.sensitive_ai_other,
                                         id="t-sens-ai-other"), classes="check-grid"))
                yield Section("Name style · title model",
                              form_row("Separator", Select(SEPARATOR_OPTIONS, value=sep, allow_blank=False, id="t-sep")),
                              form_row("Title model", Input(c.chat_model, id="t-model", placeholder="e.g. qwen3.5:9b (only with titles)")),
                              collapsed=True, id="t-sec-names")
                yield Section("Stray suggestions — only into EXISTING sibling folders, each with a reason",
                              form_row("Method", Select(STRAY_OPTIONS, value=stray, allow_blank=False, id="t-smethod")),
                              form_row("Minimum score 0-1", Input(f"{self._thr(c.stray_method):g}", id="t-thr", placeholder="0.25",
                                                                  classes="form-value"), unit="names 0.25 · AI 0.6"),
                              form_row("Embedding model", Input(c.embed_model, id="t-embed",
                                                                placeholder="e.g. nomic-embed-text (only for AI stray)")),
                              collapsed=True, id="t-sec-stray")
            yield Static(swap_text(), id="tidy-swap", classes="status")
            yield StatusLine("", id="tidy-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Start tidy scan", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#ok", Button).focus()   # Enter starts with the saved options; Tab walks the fields
        self.call_after_refresh(self._fold_to_fit)

    def _fold_to_fit(self) -> None:
        """1.6.9: on a short screen (80x24) the sections after Names start folded (Enter / click opens one, the body
        scrolls), so the dialog opens on whole, closed boxes instead of one cut off at the bottom."""
        self.fit_body()
        body = self.query_one("#t-body", VerticalScroll)
        cap = body.styles.max_height
        need = sum(c.outer_size.height for c in body.children if c.display)
        if cap is not None and need > cap.value:
            for sec in list(body.query(Section))[1:]:
                if not sec.collapsed:
                    sec.toggle()
            self.call_after_refresh(self._snap_body, cap.value)
        body.scroll_home(animate=False)

    def _snap_body(self, cap: float) -> None:
        """1.7.1: the scroll body ends on a whole box: its height is the rows of the sections that fit completely (the
        two-line 1.6.6 title at 80 columns leaves no room for the last folded box, which was cut in half)."""
        body = self.query_one("#t-body", VerticalScroll)
        used = 0
        for c in body.children:
            if not c.display:
                continue
            h = c.outer_size.height
            if used + h > cap:
                break
            used += h
        if 0 < used < cap:
            body.styles.max_height = used

    def _thr(self, method: str) -> float:
        return float(self.cfg.stray_embed_threshold if method == "embed" else self.cfg.stray_threshold)

    def identical_mode(self) -> str:
        if self.query_one("#t-perm", Checkbox).value:
            return "permanent"
        if self.query_one("#t-trash", Checkbox).value:
            return "trash"
        return "consolidate"

    @on(Checkbox.Changed, "#t-trash, #t-perm")
    def delete_changed(self, event: Checkbox.Changed) -> None:
        other = "#t-perm" if event.checkbox.id == "t-trash" else "#t-trash"
        if event.value and self.query_one(other, Checkbox).value:
            self.query_one(other, Checkbox).value = False     # the two delete modes exclude each other
        self.query_one("#t-del-warn", Static).update(delete_text(self.identical_mode()))

    @on(Select.Changed, "#t-smethod")
    def method_changed(self, event: Select.Changed) -> None:
        self.query_one("#t-thr", Input).value = f"{self._thr(str(event.value)):g}"

    @on(Input.Submitted)
    def submitted(self, _event: Input.Submitted) -> None:
        self._start()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._start()
        else:
            self.dismiss(None)

    def _error(self, msg: str) -> None:
        for sec in self.query(Section):      # 1.6.3: the field the message names may sit in a collapsed section
            if sec.collapsed:
                sec.toggle()
        self.query_one("#tidy-msg", Static).update(Text(f"⚠ {msg}", style="bold red"))

    def _start(self) -> None:
        def box(wid: str) -> bool:
            return bool(self.query_one(f"#{wid}", Checkbox).value)
        try:
            depth = int(self.query_one("#t-depth", Input).value.strip() or "0") if not self.part_label else int(self.cfg.depth)
        except ValueError:
            self._error("Depth must be a whole number: 0 for all levels, 1 for this folder only.")
            return
        try:
            thr = float(self.query_one("#t-thr", Input).value.strip() or "0.25")
        except ValueError:
            self._error("Stray threshold must be a number between 0 and 1, e.g. 0.25.")
            return
        scope = str(self.query_one("#t-scope", Select).value) if not self.part_label else ""
        model = self.query_one("#t-model", Input).value.strip()
        method = str(self.query_one("#t-smethod", Select).value)
        embed_model = self.query_one("#t-embed", Input).value.strip()
        only = list(self.cfg.only) if self.part_label else ([] if scope == WHOLE else [scope])
        d = {**self.cfg.to_dict(), "only": only, "depth": depth, "rename_files": box("t-files"),
             "rename_folders": box("t-folders"), "duplicates": box("t-dupes"), "move_dates": box("t-dates"), "stray": box("t-stray"),
             "titles": box("t-titles"), "sensitive": box("t-sens"), "sensitive_ai": box("t-sens") and box("t-sens-ai"),
             "sensitive_ai_other": box("t-sens") and box("t-sens-ai") and box("t-sens-ai-other"),
             "separator": str(self.query_one("#t-sep", Select).value),
             "identical": self.identical_mode(),
             "stray_method": method, "embed_model": embed_model or self.cfg.embed_model,
             ("stray_embed_threshold" if method == "embed" else "stray_threshold"): thr, "chat_model": model}
        cfg = TidyConfig.from_dict(d)
        if cfg.titles and not cfg.chat_model:
            self._error("Titles need a local chat model: type one (e.g. qwen3.5:9b) or untick 'Titles'.")
            return
        if cfg.stray and method == "embed" and not embed_model:
            self._error("AI stray suggestions need a local embedding model: type one (e.g. nomic-embed-text) or choose 'by names'.")
            return
        try:
            cfg.validate()
        except ValueError as exc:
            self._error(str(exc))
            return
        self.dismiss(cfg)

    def action_cancel(self) -> None:
        self.dismiss(None)


def delete_text(mode: str) -> Text:
    """1.5: the red warning under the identical-files options ("" for consolidate)."""
    if mode == "trash":
        return Text("⚠ DELETE TO TRASH (this run only): every extra identical copy goes to the Trash after the plan hash is approved. "
                    "Each copy and its keeper are hashed again right before. Undo restores them while they are still in the Trash.",
                    style="bold red")
    if mode == "permanent":
        return Text("⚠ PERMANENT DELETE (this run only): extra identical copies are deleted for good — UNDO IS IMPOSSIBLE. Apply asks you "
                    "to type 'PERMANENTLY DELETE N FILES'. Files in project folders are never deleted.", style="bold red reverse")
    return Text("")


def swap_text() -> Text:
    p = memguard.PROTECTION
    if not p.enabled:
        return Text("⚠ SWAP PROTECTION IS OFF — model runs may swap heavily and wear the Mac's SSD. Tools ▸ Swap protection…",
                    style="bold red")
    return Text(f"✓ {SWAP_LABEL}: on · recycle +{p.warn_mb:g} MB · stop +{p.stop_mb:g} MB swap",
                style="green")


class SwapSettingsDialog(ModalScreen[dict | None]):
    """Settings ▸ swap protection: on/off and the warn/stop limits (MB of used-swap growth). Dismisses with the new values."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    SwapSettingsDialog > Vertical { border: round $primary; background: $surface; }
    SwapSettingsDialog .lbl { color: $text-muted; }
    """

    def __init__(self, enabled: bool, warn_mb: float, stop_mb: float):
        super().__init__()
        self.enabled, self.warn_mb, self.stop_mb = enabled, warn_mb, stop_mb

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog narrow"):
            yield Label("Settings ▸ Swap protection", classes="dlg-title")
            yield Label("Heavy swapping writes gigabytes to the soldered SSD of an Apple Silicon Mac and wears it out. With protection "
                        "on, every local-model run (tidy titles, deep scan, embeddings, LLM analysis, sb-para) watches USED swap: "
                        "at the warn limit the model runner is recycled, at the stop limit the run stops (nothing partial is "
                        "written; running it again continues from the cache).", classes="lbl")
            yield Section("Protection",
                          Check(SWAP_LABEL, self.enabled, id="sw-on"),
                          form_row("Warn + recycle at", Input(f"{self.warn_mb:g}", id="sw-warn", placeholder="512", classes="form-value"),
                                   unit="MB used-swap growth · 0 = off"),
                          form_row("Stop at", Input(f"{self.stop_mb:g}", id="sw-stop", placeholder="1024", classes="form-value"),
                                   unit="MB used-swap growth · 0 = off"))
            yield StatusLine("", id="swap-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Save", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    @on(Input.Submitted)
    def submitted(self, _event: Input.Submitted) -> None:
        self._save()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._save()
        else:
            self.dismiss(None)

    def _save(self) -> None:
        try:
            warn = float(self.query_one("#sw-warn", Input).value.strip() or "512")
            stop = float(self.query_one("#sw-stop", Input).value.strip() or "1024")
            memguard.validate_limits(warn, stop)
        except ValueError as exc:
            msg = str(exc) if "limit" in str(exc).lower() or "MB" in str(exc) else "Type numbers of MB, e.g. warn 512 and stop 1024."
            self.query_one("#swap-msg", Static).update(Text(f"⚠ {msg}", style="bold red"))
            return
        self.dismiss({"enabled": bool(self.query_one("#sw-on", Checkbox).value), "warn_mb": warn, "stop_mb": stop})

    def action_cancel(self) -> None:
        self.dismiss(None)
