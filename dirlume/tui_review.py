"""1.2 TUI screens: deep-scan settings, the per-file review queue, and the item editor.

The review queue is keyboard-first and fits an 80x24 terminal: one table row per file, a
two-line detail, one hint line. a/enter accept · x reject · e edit · u undo decision ·
A accept all confident · L save decisions as rules · h finalise + plan hash · esc close (saved)."""

from __future__ import annotations

import contextlib
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Checkbox, DataTable, Input, Label, Select, Static

from . import identical as identmod
from . import models
from .deepscan import DeepConfig
from .layout import Button, ButtonRow, Check, FitBody, StatusLine
from .para import load_targets
from .paths import check_path
from .review import ReviewPlan

TIMEOUT_OPTIONS = [(models.timeout_label(t), t) for t in models.TIMEOUTS]
SAME_AS_CHAT = "__same__"

STATUS_MARK = {"pending": "·", "accepted": "✓", "rejected": "✗"}
STATUS_STYLE = {"pending": "", "accepted": "green", "rejected": "red"}
PROBLEM_MARK = "!"          # 1.6.7: the row breaks a rule finalising enforces (live, before Finalise + hash)


class DeepScanDialog(ModalScreen[DeepConfig | None]):
    """Settings for one deep scan. Invalid input keeps every field and says what to type."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    DeepScanDialog > Vertical { border: round $primary; background: $surface; }
    DeepScanDialog .lbl { color: $text-muted; }
    """

    def __init__(self, cfg: DeepConfig, root: str):
        super().__init__()
        self.cfg, self.root = cfg, root

    def compose(self) -> ComposeResult:
        c = self.cfg
        with Vertical(classes="dialog"):
            yield Label("PARA mode (opt-in) — deep scan re-files this folder into Projects / Areas / Resources / Archives", classes="dlg-title")
            yield Label("For a folder that already has a structure use Organize ▸ Tidy (z) instead. Local models only; nothing moves "
                        "until you approve the reviewed plan.", classes="lbl")
            yield Check("Yes, propose a PARA restructure of this folder", False, id="d-para")
            yield Label("Model server (localhost or LAN) · chat model · vision model · embedding model (empty = skip)", classes="lbl")
            with Horizontal(classes="row"):
                yield Input(c.endpoint, id="d-endpoint", placeholder="http://127.0.0.1:11434")
                yield Input(c.chat_model, id="d-chat", placeholder="chat, e.g. gemma4:12b")
            with Horizontal(classes="row"):
                yield Input(c.vision_model, id="d-vision", placeholder="vision (optional)")
                yield Input(c.embed_model, id="d-embed", placeholder="embeddings, e.g. nomic-embed-text")
            yield Label("PARA vault (read-only; empty = built-in skeleton with 00 Inbox) · confidence threshold", classes="lbl")
            with Horizontal(classes="row"):
                yield Input(c.vault, id="d-vault", placeholder="empty = built-in PARA skeleton")
                yield Input(f"{c.threshold:g}", id="d-threshold", placeholder="0.7")
            with Horizontal(classes="row"):
                yield Check("OCR with tesseract when installed", c.ocr != "off", id="d-ocr")
                yield Select(TIMEOUT_OPTIONS, value=models.snap_timeout(c.timeout), allow_blank=False, id="d-timeout",
                             prompt="Wait per request")
            yield StatusLine("", id="deep-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Start deep scan", id="ok", variant="primary")
                yield Button("Pick models…", id="pick")
                yield Button("Cancel", id="cancel")

    def _value(self, wid: str) -> str:
        return self.query_one(f"#{wid}", Input).value.strip()

    @on(Input.Submitted)
    def submitted(self, _event: Input.Submitted) -> None:
        self._start()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._start()
        elif event.button.id == "pick":
            self.action_pick()
        else:
            self.dismiss(None)

    def action_pick(self) -> None:
        def done(choice: dict | None) -> None:
            if not choice:
                return
            self.query_one("#d-chat", Input).value = choice["chat"]
            self.query_one("#d-vision", Input).value = choice["vision"]
            self.query_one("#d-embed", Input).value = choice["embed"]
            self.query_one("#d-timeout", Select).value = choice["timeout"]
        tv = self.query_one("#d-timeout", Select).value
        self.app.push_screen(ModelPickerDialog(self._value("d-endpoint") or self.cfg.endpoint, self._value("d-chat"),
                                               self._value("d-vision"), self._value("d-embed"),
                                               int(tv) if isinstance(tv, int) else models.DEFAULT_TIMEOUT), done)

    def _start(self) -> None:
        msg = self.query_one("#deep-msg", Static)
        if not self.query_one("#d-para", Checkbox).value:
            msg.update(Text("⚠ PARA mode is opt-in: tick 'Yes, propose a PARA restructure' — or use Organize ▸ Tidy (z) to keep "
                            "this folder's structure.", style="bold red"))
            return
        try:
            try:
                thr = float(self._value("d-threshold") or "0.7")
            except ValueError:
                raise ValueError("Threshold: type a number between 0 and 1, e.g. 0.7") from None
            cfg = DeepConfig.from_dict({**self.cfg.to_dict(), "endpoint": self._value("d-endpoint") or "http://127.0.0.1:11434",
                                        "chat_model": self._value("d-chat"), "vision_model": self._value("d-vision"),
                                        "embed_model": self._value("d-embed"), "vault": self._value("d-vault"), "threshold": thr,
                                        "ocr": "auto" if self.query_one("#d-ocr", Checkbox).value else "off",
                                        "timeout": float(models.snap_timeout(self.query_one("#d-timeout", Select).value))})
            cfg.validate()
            if cfg.vault:
                cfg.vault = str(check_path(cfg.vault, "vault", must_exist=True))
                load_targets(cfg.vault)
                v = Path(cfg.vault).expanduser().resolve()
                r = Path(self.root).resolve()
                if v == r or r in v.parents or v in r.parents:
                    raise ValueError("The vault and the scanned folder must not contain each other.")
        except (ValueError, OSError) as exc:
            msg.update(Text(f"⚠ {exc}", style="bold red"))  # every field keeps what was typed
            return
        self.dismiss(cfg)

    def action_cancel(self) -> None:
        self.dismiss(None)


class EditItemDialog(ModalScreen[bool]):
    """Edit PARA bucket, subfolder and name of one item; validation errors keep the input."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    EditItemDialog > Vertical { border: round $primary; background: $surface; }
    EditItemDialog .lbl { color: $text-muted; }
    """

    def __init__(self, plan: ReviewPlan, iid: str):
        super().__init__()
        self.plan, self.iid = plan, iid

    def compose(self) -> ComposeResult:
        it = self.plan.item(self.iid)
        if self.plan.is_tidy:
            with Vertical(classes="dialog narrow"):
                yield Label(f"Edit {it.id} (was {it.src}{'/' if it.kind == 'dir' else ''})"[:96], classes="dlg-title")
                yield Label("Folder (an existing folder; a folder item is renamed in place)", classes="lbl")
                yield Select([(b or "(top level)", b) for b in self.plan.targets.buckets], value=it.para, allow_blank=False,
                             id="e-para", disabled=it.kind == "dir")
                yield Label("Name — keep the casing; a date may only be a suffix" + (f" (keep .{it.ext})" if it.ext else ""), classes="lbl")
                yield Input(it.name, id="e-name")
                yield StatusLine("", id="edit-msg")
                with ButtonRow(classes="buttons"):
                    yield Button("Save + accept", id="ok", variant="primary")
                    yield Button("Move date to end", id="e-date", disabled=True)
                    yield Button("Cancel", id="cancel")
            return
        subs = sorted({s for b in self.plan.targets.subfolders.values() for s in b})
        with Vertical(classes="dialog narrow"):
            yield Label(f"Edit {it.id} (was {it.old_name})"[:96], classes="dlg-title")
            yield Label("PARA folder", classes="lbl")
            yield Select([(b, b) for b in self.plan.targets.buckets], value=it.para, allow_blank=False, id="e-para")
            yield Label("Subfolder (existing, or one new level; empty = none)" + (f" · e.g. {', '.join(subs[:3])}" if subs else ""), classes="lbl")
            yield Input(it.subfolder, id="e-sub")
            yield Label(f"File name (keep .{it.ext})" if it.ext else "File name", classes="lbl")
            yield Input(it.name, id="e-name")
            yield StatusLine("", id="edit-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Save + accept", id="ok", variant="primary")
                yield Button("Move date to end", id="e-date", disabled=True)
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#e-name", Input).focus()
        self._validate(self.query_one("#e-name", Input).value)

    def _validate(self, value: str) -> None:
        """1.6.7 live validation as you type: the rules finalising enforces; a leading date offers 'Move date to end'."""
        it = self.plan.item(self.iid)
        bad = self.plan.name_problems(it, value.strip())
        lead = any("date at the start" in b for b in bad)
        self.query_one("#e-date", Button).disabled = not lead
        msg = self.query_one("#edit-msg", Static)
        if bad:
            msg.update(Text("⚠ " + "; ".join(bad) + (" · Move date to end fixes it" if lead else ""), style="bold red"))
        else:
            msg.update("")

    @on(Input.Changed, "#e-name")
    def _changed(self, event: Input.Changed) -> None:
        self._validate(event.value)

    @on(Input.Submitted)
    def submitted(self, _event: Input.Submitted) -> None:
        self._save()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._save()
        elif event.button.id == "e-date":
            from .tidyname import move_date_to_end
            inp = self.query_one("#e-name", Input)
            inp.value = move_date_to_end(inp.value.strip(), self.plan.item(self.iid).kind == "dir")
            inp.focus()
        else:
            self.dismiss(False)

    def _save(self) -> None:
        para = str(self.query_one("#e-para", Select).value)
        sub = "" if self.plan.is_tidy else self.query_one("#e-sub", Input).value.strip()
        try:
            self.plan.edit(self.iid, para, sub, self.query_one("#e-name", Input).value.strip())
        except ValueError as exc:
            self.query_one("#edit-msg", Static).update(Text(f"⚠ {exc}", style="bold red"))
            return
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


FILTER_LABEL = {"all": "all changes", "names": "renames (naming review)", "identical": "identical files", "stray": "stray suggestions",
                "sensitive": "sensitive files", "problems": "problem rows (break a rule)"}


def _matches(it, flt: str, plan=None) -> bool:
    if flt == "problems":
        return bool(plan is not None and plan.item_problems(it))
    if flt == "all":
        return True
    if flt == "names":
        return it.change in ("rename", "folder")
    if flt == "identical":
        return it.change in ("identical", "duplicate")
    return it.change == flt


def sensitive_reason(it) -> str:
    """1.6.2: the reason code of a sensitive item, from its why line (rule ids of older plans are mapped)."""
    import re as _re

    from .sensitive import REASONS
    why = it.why_name or ""
    m = _re.search(r"reason ([a-z0-9_]+)", why)
    if m:
        return m.group(1)
    if "identical copy" in why:
        return "identical_copy"
    m = _re.search(r"rule ([a-z0-9-]+)", why)
    return REASONS.get(m.group(1), m.group(1)) if m else "?"


def sensitive_counts_text(plan) -> Text:
    """1.6.2: one or two lines of counts — proposed / report-only per category, then per reason. Never names or contents."""
    from .review import sensitive_summary
    if not getattr(plan, "is_tidy", False):
        return Text("")
    t = sensitive_summary(plan)
    if t["sensitive_mode"] == "off" or not (t["sensitive"] or t.get("sensitive_report_only_total")):
        return Text("")
    cats = " · ".join(f"{k} {v['proposed']}/{v['report_only']}" for k, v in t["sensitive_split"].items()
                      if v["proposed"] or v["report_only"])
    pr = " · ".join(f"{k} {v}" for k, v in list(t["sensitive_proposed_by_reason"].items())[:6]) or "none"
    ro = " · ".join(f"{k} {v}" for k, v in list(t["sensitive_report_only_by_reason"].items())[:6]) or "none"
    out = Text(no_wrap=True, overflow="ellipsis")
    out.append("sensitive (proposed/report-only): ", style="bold magenta")
    out.append(cats + "\n")
    out.append("reasons · proposed: ", style="magenta")
    out.append(pr)
    out.append(" | report-only: ", style="magenta")
    out.append(ro)
    return out


REVIEW_BUTTONS = (("rv-accept-all", "Accept all (A)"), ("rv-accept", "Accept (a)"), ("rv-reject", "Reject (x)"),
                  ("rv-fix-date", "Date to end (d)"), ("rv-undo", "Undo (u)"), ("rv-undo-all", "Undo all"), ("rv-hash", "Finalise + hash (h)"), ("close", "Close (esc)"))
REVIEW_BUTTON_ACTIONS = {"rv-accept-all": "accept_confident", "rv-accept": "accept", "rv-reject": "reject", "rv-fix-date": "fix_date", "rv-undo": "reset",
                         "rv-undo-all": "undo_all", "rv-hash": "hash", "close": "close"}


class Confirm(ModalScreen[bool]):
    """1.6.5: a yes/no question with one action row (the action left, Cancel right). Esc = no."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, body: str, ok_label: str = "OK", danger: bool = False):
        super().__init__()
        self.title_text, self.body, self.ok_label, self.danger = title, body, ok_label, danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog narrow"):
            yield Label(self.title_text, classes="dlg-title")
            yield Label(self.body, classes="lbl")
            with ButtonRow(classes="buttons"):
                yield Button(self.ok_label, id="ok", variant="error" if self.danger else "warning", role="danger" if self.danger else None)
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#cancel", Button).focus()       # the safe answer has the focus

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)


class ReviewScreen(FitBody, ModalScreen[str | None]):
    """Per-file queue. Dismisses with "learn" / "hash" / None after saving the plan.
    1.6.6: one flush rounded box sized to its content; the list grows to the screen and then scrolls (FitBody)."""
    FIT_BODY = "#rv-table"
    BINDINGS = [
        Binding("a,enter", "accept", "Accept"),
        Binding("x", "reject", "Reject"),
        Binding("d", "fix_date", "Move date to end"),
        Binding("e", "edit", "Edit"),
        Binding("u", "reset", "Undo decision"),
        Binding("A", "accept_confident", "Accept all confident"),
        Binding("L", "learn", "Save as rules"),
        Binding("h", "hash", "Finalise + hash"),
        Binding("f", "filter", "Filter (tidy)"),
        Binding("j", "move(1)", "Down", show=False),
        Binding("k", "keeper", "Keeper (identical)"),
        Binding("U", "restore_all", "Restore after Undo all"),
        Binding("escape,q", "close", "Close"),
    ]
    DEFAULT_CSS = """
    ReviewScreen > Vertical { border: round $primary; background: $surface; }
    ReviewScreen #rv-title { text-style: bold; color: $accent; }
    ReviewScreen #rv-detail { color: $foreground; }
    ReviewScreen #rv-hint { color: $text-muted; }
    """

    def __init__(self, plan: ReviewPlan, filter: str = "all"):
        super().__init__()
        self.plan = plan
        self.dirty = False
        self._before_undo_all: dict[str, str] | None = None
        # project folders first: they are the big decisions and each one moves as a single piece
        self.order = [i.id for i in plan.items if i.is_unit] + [i.id for i in plan.items if not i.is_unit]
        self.filter = "all"     # 1.4 tidy: all | names (naming review: file + folder renames) | duplicate | stray | problems
        if filter in FILTER_LABEL and filter != "all" and (plan.is_tidy or filter == "problems"):   # 1.6.5 / 1.6.7
            self.filter = filter
            self.order = self._ids_for(filter)
        self._why_col = bool(plan.is_tidy and any(i.sensitive for i in plan.items))

    def _ids_for(self, flt: str) -> list[str]:
        base = [i for i in self.plan.items if i.is_unit] + [i for i in self.plan.items if not i.is_unit]
        return [i.id for i in base if _matches(i, flt, self.plan)]

    def _mark(self, it) -> Text:
        if self.plan.item_problems(it):
            return Text(PROBLEM_MARK, style="bold red")
        return Text(STATUS_MARK[it.status], style=STATUS_STYLE[it.status])

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog full fit"):
            yield Static("", id="rv-title")
            if self.plan.warnings:
                yield Static(Text("⚠ " + "  ⚠ ".join(self.plan.warnings), style="bold red", overflow="ellipsis"), id="rv-warn")
            yield StatusLine("", id="rv-sens")      # 1.6.2: sensitive counts per category and per reason (counts only)
            yield DataTable(id="rv-table", cursor_type="row", zebra_stripes=True)
            yield Static("", id="rv-detail")
            hint = ("f filter (all/names/identical/stray/sensitive/problems) · e edit · k keeper · ! = breaks a rule · "
                    "U restores after Undo all") if self.plan.is_tidy else (
                    "f problems · e edit · L save as rules · ! = breaks a rule · U restores after Undo all")
            yield Static(hint, id="rv-hint")
            with ButtonRow(classes="buttons", id="rv-buttons"):     # 1.6.5: the actions as one button row (keys still work)
                for bid, label in REVIEW_BUTTONS:
                    yield Button(label, id=bid)

    def on_mount(self) -> None:
        t = self.query_one("#rv-table", DataTable)
        t.add_column("", key="st", width=1)
        if self.plan.is_tidy:   # 1.3 tidy: before -> after, one row per change
            t.add_column("Change", key="conf", width=9)
            if self._why_col:          # 1.6.2: the sensitive reason code (never the matched text); only when there are any
                t.add_column("Reason", key="why", width=max(6, max(len(sensitive_reason(i)) for i in self.plan.items
                                                                   if i.sensitive)))
            t.add_column("Before", key="was")
            t.add_column("After", key="dest")
        else:
            t.add_column("Conf", key="conf", width=4)
            t.add_column("Destination", key="dest")
            t.add_column("Was", key="was")
        for iid in self.order:
            t.add_row(*self._cells(iid), key=iid)
        self._title()
        t.focus()
        if self.order:
            self._detail(self.order[0])

    def _cells(self, iid: str) -> tuple:
        it = self.plan.item(iid)
        if self.plan.is_tidy:
            mark = self._mark(it)
            after = f"{it.folder}/{it.name}" if it.folder else it.name
            if it.deletes:
                after = "(to the Trash)" if it.action == "trash" else "(PERMANENT DELETE — no undo)"
            label = {"trash": "id→Trash", "delete": "id DELETE"}.get(it.action, it.change)
            if it.sensitive:      # 1.6: the category only — never the matched text
                label = f"S:{it.sensitive[:7]}"
            return (mark, Text(label, style="bold red" if it.deletes else "bold magenta" if it.sensitive else
                               "yellow" if it.change in ("identical", "duplicate", "stray") else ""),
                    *((Text(sensitive_reason(it), style="magenta") if it.sensitive else "",) if self._why_col else ()),
                    it.src + ("/" if it.kind == "dir" else ""), Text(after + ("/" if it.kind == "dir" else ""), style=STATUS_STYLE[it.status]))
        conf = Text(f"{it.confidence:.2f}", style="yellow" if it.confidence < self.plan.threshold else "")
        if it.is_unit:
            dest = Text(f"▣ {it.target}/  ({it.unit_kind} project, {it.files} files)", style=STATUS_STYLE[it.status] or "bold")
            return (self._mark(it), conf, dest, it.old_name + "/")
        return (self._mark(it), conf, Text(it.target, style=STATUS_STYLE[it.status]), it.old_name)

    def _title(self) -> None:
        c = self.plan.counts()
        h = f" · hash {self.plan.hash[:12]}…" if self.plan.hash else ""
        units = sum(1 for i in self.plan.items if i.is_unit)
        what = f"{len(self.plan.items) - units} files + {units} project folders" if units else f"{len(self.plan.items)} files"
        if self.plan.is_tidy:
            what = (f"{self.plan.stats.get('method') or self.plan.method}: {len(self.plan.items)} changes"   # 1.7.5: a method
                    if self.plan.method else f"tidy: {len(self.plan.items)} changes (structure kept)")
            if self.filter != "all":
                what += f" · showing {FILTER_LABEL[self.filter]} ({len(self.order)})"
            if self.filter == "identical":
                what += f" · {identmod.NOTE}"
            part = (self.plan.report or {}).get("partition")
            if part:
                what += f" · part {part}"
        elif self.filter == "problems":
            what += f" · showing {FILTER_LABEL['problems']} ({len(self.order)})"
        nprob = len(self.plan.problem_items())
        if nprob:
            what += f" · {nprob} problem{'s' if nprob != 1 else ''} (! rows; f filters them)"
        self.query_one("#rv-title", Static).update(
            f"Review {what} · {c['pending']} pending · {c['accepted']} accepted · {c['rejected']} rejected"
            f" · {len(self.plan.skipped)} skipped{h}")
        self.query_one("#rv-sens", Static).update(sensitive_counts_text(self.plan))
        box = self.query_one(".dialog")            # 1.6.3: titled pane with a small bottom-right badge
        box.border_title = "Review"
        box.border_subtitle = f"{c['pending']} pending"
        self.call_after_refresh(self.fit_body)     # 1.6.6: rows / header lines changed -> re-cap the list

    def _detail(self, iid: str) -> None:
        it = self.plan.item(iid)
        probs = self.plan.item_problems(it)
        try:
            btn = self.query_one("#rv-fix-date", Button)
            btn.disabled = not any("date at the start" in p for p in probs)
        except Exception:
            pass
        if probs:       # 1.6.7: the rule it breaks + the quick fixes, then before -> after
            fixes = ("d = move the date to the end · e = edit · x = reject" if any("date at the start" in p for p in probs)
                     else "e = edit · x = reject")
            after = f"{(it.folder + '/') if it.folder else ''}{it.name}{'/' if it.kind == 'dir' else ''}"
            body = Text(f"! problem: {'; '.join(probs)} · {fixes}\n", style="bold red")
            body.append(f"before: {it.src if self.plan.is_tidy else it.old_name}{'/' if it.kind == 'dir' else ''}\n"
                        f"after:  {after}", style="")
            body.no_wrap, body.overflow = True, "ellipsis"
            self.query_one("#rv-detail", Static).update(body)
            return
        if self.plan.is_tidy:
            why = it.why_para if it.change in ("duplicate", "identical", "stray", "sensitive") else it.why_name
            if it.change == "stray" and it.name != it.old_name:
                why = f"{it.why_para}; also renamed: {it.why_name}"
            conf = f" · confidence {it.confidence:.2f}" if it.source in ("model", "stray") or it.change in ("stray", "sensitive") else ""
            if it.deletes:
                after = (f"after:  {'(to the Trash, restorable)' if it.action == 'trash' else '(PERMANENT DELETE — undo impossible)'}"
                         f" · keeper stays: {it.keeper} · k = choose another keeper")
            else:
                after = (f"after:  {(it.folder + '/') if it.folder else ''}{it.name}{'/' if it.kind == 'dir' else ''}"
                         + (f" · keeper stays: {it.keeper} · k = another keeper" if it.change == "identical" else ""))
            self.query_one("#rv-detail", Static).update(Text(
                f"{it.change}: {why}  [{it.source}{conf}{', edited' if it.edited else ''}]\n"
                f"before: {it.src}{'/' if it.kind == 'dir' else ''}\n" + after,
                no_wrap=True, overflow="ellipsis"))
            return
        if it.is_unit:
            self.query_one("#rv-detail", Static).update(Text(
                f"Project folder ({it.unit_kind}; {', '.join(it.markers) or 'marker'}; {it.files} files) — moves as ONE piece, never split\n"
                f"PARA {it.conf_para:.2f}: {it.why_para}\n"
                f"Name: {it.why_name}  [{it.source}{', edited' if it.edited else ''}] · was {it.old_name}/",
                no_wrap=True, overflow="ellipsis"))
            return
        self.query_one("#rv-detail", Static).update(Text(
            f"PARA {it.conf_para:.2f}: {it.why_para}\n"
            f"Sub  {it.conf_subfolder:.2f}: {it.why_subfolder or '-'}\n"
            f"Name {it.conf_name:.2f}: {it.why_name}  [{it.source}{', edited' if it.edited else ''}] · was {it.old_name}",
            no_wrap=True, overflow="ellipsis"))

    def _current(self) -> str | None:
        t = self.query_one("#rv-table", DataTable)
        if not self.order or t.cursor_row < 0:
            return None
        return self.order[min(t.cursor_row, len(self.order) - 1)]

    def _refresh_row(self, iid: str) -> None:
        t = self.query_one("#rv-table", DataTable)
        cols = (("st", "conf", "why", "was", "dest") if self._why_col else ("st", "conf", "was", "dest")) if self.plan.is_tidy \
            else ("st", "conf", "dest", "was")
        for col, val in zip(cols, self._cells(iid), strict=True):
            t.update_cell(iid, col, val)
        self._title()
        self._detail(iid)

    def _refresh_all(self) -> None:
        for iid in self.order:     # only the rows shown (a filter hides the others)
            self._refresh_row(iid)
        cur = self._current()
        if cur:
            self._detail(cur)

    @on(DataTable.RowHighlighted, "#rv-table")
    def highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None and event.row_key.value:
            self._detail(str(event.row_key.value))

    @on(DataTable.RowSelected, "#rv-table")
    def selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_accept()

    def _next(self) -> None:
        t = self.query_one("#rv-table", DataTable)
        if t.cursor_row < len(self.order) - 1:
            t.move_cursor(row=t.cursor_row + 1)

    def action_move(self, d: int) -> None:
        t = self.query_one("#rv-table", DataTable)
        t.move_cursor(row=max(0, min(len(self.order) - 1, t.cursor_row + d)))

    def action_keeper(self) -> None:
        """1.5: k on an identical-files row makes the next copy of its group the keeper (outside tidy plans: up)."""
        if not self.plan.is_tidy:
            self.action_move(-1)
            return
        iid = self._current()
        if not iid:
            return
        try:
            new = self.plan.next_keeper(iid)
        except ValueError as exc:
            self.notify(str(exc), severity="warning", timeout=5)
            return
        self.dirty = True
        keep = self.query_one("#rv-table", DataTable).cursor_row
        self.order = self._ids_for(self.filter) if (self.plan.is_tidy or self.filter != "all") else self.order
        t = self.query_one("#rv-table", DataTable)
        t.clear()
        for x in self.order:
            t.add_row(*self._cells(x), key=x)
        self._title()
        if self.order:
            t.move_cursor(row=min(keep, len(self.order) - 1))
            self._detail(self.order[min(keep, len(self.order) - 1)])
        self.notify(f"Keeper is now {new} (chosen by you). The row is pending again.", timeout=4)

    def action_filter(self) -> None:
        """1.4 tidy: cycle all → names (the naming review) → duplicates → stray → sensitive → problems (1.6.7).
        Deep-scan plans: all ↔ problems."""
        cycle = list(FILTER_LABEL) if self.plan.is_tidy else ["all", "problems"]
        self.filter = cycle[(cycle.index(self.filter) + 1) % len(cycle)] if self.filter in cycle else "all"
        self.order = self._ids_for(self.filter)
        t = self.query_one("#rv-table", DataTable)
        t.clear()
        for iid in self.order:
            t.add_row(*self._cells(iid), key=iid)
        self._title()
        if self.order:
            t.move_cursor(row=0)
            self._detail(self.order[0])
        else:
            self.query_one("#rv-detail", Static).update(Text(f"No {FILTER_LABEL[self.filter]} in this plan. Press f for the next filter."))

    @on(Button.Pressed, "#rv-buttons Button")
    def _button(self, event: Button.Pressed) -> None:
        event.stop()
        action = REVIEW_BUTTON_ACTIONS.get(event.button.id or "")
        if action:
            if action not in ("close", "hash"):
                self.query_one("#rv-table", DataTable).focus()    # keys keep working after a click
            getattr(self, f"action_{action}")()

    def action_undo_all(self) -> None:
        """1.6.5: every decision in this review back to pending, after a confirm; U restores them until the review closes."""
        c = self.plan.counts()
        decided = c["accepted"] + c["rejected"]
        if not decided:
            self.notify("Nothing to undo: every change is still pending.", timeout=4)
            return

        def done(ok: bool | None) -> None:
            if not ok:
                return
            self._before_undo_all = self.plan.reset_all()
            self.dirty = True
            self._refresh_all()
            self.notify(f"Undo all: {decided} decisions reset to pending. Press U to restore them (until you close the review).",
                        timeout=6)
        self.app.push_screen(Confirm("Undo all decisions?",
                                     f"{c['accepted']} accepted and {c['rejected']} rejected changes go back to pending. "
                                     "Nothing on disk changes. U restores them until you close this review.",
                                     "Undo all"), done)

    def action_restore_all(self) -> None:
        if not self._before_undo_all:
            self.notify("Nothing to restore (U works after Undo all, until the review closes).", timeout=4)
            return
        n = self.plan.restore(self._before_undo_all)
        self._before_undo_all = None
        self.dirty = True
        self._refresh_all()
        self.notify(f"Restored {n} decisions.", timeout=4)

    def action_accept(self) -> None:
        iid = self._current()
        if iid:
            self.plan.accept(iid)
            self.dirty = True
            self._refresh_row(iid)
            self._next()

    def action_reject(self) -> None:
        iid = self._current()
        if iid:
            self.plan.reject(iid)
            self.dirty = True
            self._refresh_row(iid)
            self._next()

    def action_fix_date(self) -> None:
        """1.6.7 quick fix: move a leading date in this row's proposed name to the end (accepts the row, like an edit)."""
        iid = self._current()
        if not iid:
            return
        try:
            self.plan.fix_leading_date(iid)
        except ValueError as exc:
            self.notify(str(exc), severity="warning", timeout=5)
            return
        self.dirty = True
        self._refresh_row(iid)
        self.notify(f"Date moved to the end: {self.plan.item(iid).name}", timeout=4)

    def action_reset(self) -> None:
        iid = self._current()
        if iid:
            self.plan.reset(iid)
            self.dirty = True
            self._refresh_row(iid)

    def action_accept_confident(self) -> None:
        if self.plan.is_tidy and self.filter != "all":   # only the rows shown
            n = 0
            for iid in self.order:
                it = self.plan.item(iid)
                if it.status == "pending" and it.confidence >= self.plan.threshold:
                    self.plan.accept(iid)
                    n += 1
            self.dirty = self.dirty or bool(n)
            self._refresh_all()
            self.notify(f"Accepted {n} {FILTER_LABEL[self.filter]} (at or above {self.plan.threshold:g}).", timeout=4)
            return
        n = self.plan.accept_all(self.plan.threshold, include_inbox=False)
        self.dirty = self.dirty or bool(n)
        self._refresh_all()
        if self.plan.is_tidy:
            self.notify(f"Accepted {n} changes (rules, and suggestions at or above {self.plan.threshold:g}).", timeout=4)
        else:
            self.notify(f"Accepted {n} items at or above {self.plan.threshold:g} (00 Inbox items stay pending).", timeout=4)

    def action_edit(self) -> None:
        iid = self._current()
        if not iid:
            return

        def done(ok: bool | None) -> None:
            if ok:
                self.dirty = True
                self._refresh_row(iid)
        self.app.push_screen(EditItemDialog(self.plan, iid), done)

    def _save(self) -> None:
        if self.dirty:
            busy = getattr(self.app, "busy", None)     # 1.6.8: "review save" shows in the Status pane
            with busy("review save", "saving review decisions") if busy else contextlib.nullcontext():
                self.plan.save()
            self.dirty = False

    def action_learn(self) -> None:
        self._save()
        self.dismiss("learn")

    def action_hash(self) -> None:
        self._save()
        self.dismiss("hash")

    def action_close(self) -> None:
        self._save()
        self.dismiss(None)


class ModelPickerDialog(ModalScreen[dict | None]):
    """Pick chat, vision and embedding models in plain words. Models too big for this computer's memory
    are not offered at all; vision can simply be the chat model when that model sees images."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ModelPickerDialog > Vertical { border: round $primary; background: $surface; }
    ModelPickerDialog .lbl { color: $text-muted; }
    """

    def __init__(self, endpoint: str, chat: str = "", vision: str = "", embed: str = "", timeout: int = models.DEFAULT_TIMEOUT,
                 probe: models.Probe | None = None):
        super().__init__()
        self.endpoint, self.cur = endpoint, {"chat": chat, "vision": vision, "embed": embed}
        self.timeout = models.snap_timeout(timeout)
        self.probe: models.Probe | None = probe

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Choose local models", classes="dlg-title")
            yield Static("Looking for models…", id="mp-status")
            yield Label("Chat model — reads each file's text and suggests where it goes", classes="lbl")
            yield Select([], prompt="None — rules only (most files go to the Inbox)", id="mp-chat")
            yield Label("Vision model — describes photos (optional)", classes="lbl")
            yield Select([], prompt="None — skip photo descriptions", id="mp-vision")
            yield Label("Embedding model — groups similar files (optional)", classes="lbl")
            yield Select([], prompt="None — use word statistics instead", id="mp-embed")
            yield Label("How long to wait for each answer", classes="lbl")
            yield Select(TIMEOUT_OPTIONS, value=self.timeout, allow_blank=False, id="mp-timeout")
            yield StatusLine("", id="mp-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Use these", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        if self.probe is not None:
            self._fill(self.probe)
        else:
            self.run_worker(self._probe, thread=True, exclusive=True)

    def _probe(self) -> None:
        from .sysinfo import memory
        res = models.probe_endpoint(DeepConfig(endpoint=self.endpoint).root_url, memory())
        self.app.call_from_thread(self._fill, res)

    def _fill(self, res: models.Probe) -> None:
        self.probe = res
        mem = res.memory
        free = f"{mem.available_gb:.0f} of {mem.total_gb:.0f} GB memory free" if mem and mem.total else "memory unknown"
        found = len([m for m in res.models if not m.remote])
        status = (f"{found} local models found · {free}." if found else
                  "No models found. Start Ollama (or LM Studio) and pull a model, e.g. `ollama pull llama3.2`.")
        hidden = models.hidden_summary(res.models)
        self.query_one("#mp-status", Static).update(status + (f"\n{hidden}" if hidden else ""))
        chat = models.choices(res.models, "chat")
        vis = models.choices(res.models, "vision")
        emb = models.choices(res.models, "embed")
        self.query_one("#mp-chat", Select).set_options([(models.friendly(m), m.id) for m in chat])
        self.query_one("#mp-embed", Select).set_options([(models.friendly(m), m.id) for m in emb])
        self._vision_models = vis
        self._set_vision()
        for role, ms in (("chat", chat), ("embed", emb)):
            if self.cur[role] in {m.id for m in ms}:
                self.query_one(f"#mp-{role}", Select).value = self.cur[role]
            elif role == "chat" and not self.cur["chat"]:
                rec = next((m for m in chat if m.recommended), None)
                if rec:
                    self.query_one("#mp-chat", Select).value = rec.id

    def _chat_model(self) -> models.ModelInfo | None:
        v = self.query_one("#mp-chat", Select).value
        return next((m for m in (self.probe.models if self.probe else []) if m.id == v), None)

    def _set_vision(self) -> None:
        chat = self._chat_model()
        opts = []
        if chat is not None and chat.vision:
            opts.append((f"Same as the chat model ({chat.id}) — it can see images", SAME_AS_CHAT))
        opts += [(models.friendly(m), m.id) for m in getattr(self, "_vision_models", []) if chat is None or m.id != chat.id]
        sel = self.query_one("#mp-vision", Select)
        sel.set_options(opts)
        cur = self.cur["vision"]
        if cur and chat is not None and cur == chat.id and chat.vision:
            sel.value = SAME_AS_CHAT
        elif cur in {v for _, v in opts}:
            sel.value = cur

    @on(Select.Changed, "#mp-chat")
    def chat_changed(self, _event: Select.Changed) -> None:
        if self.probe is not None:
            self._set_vision()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._ok()
        else:
            self.dismiss(None)

    def _ok(self) -> None:
        def val(wid: str) -> str:
            v = self.query_one(wid, Select).value
            return v if isinstance(v, str) else ""
        chat, vision, embed = val("#mp-chat"), val("#mp-vision"), val("#mp-embed")
        if vision == SAME_AS_CHAT:
            vision = chat
        try:
            if self.probe is not None:
                models.check_choice(self.probe, chat, "chat")
                models.check_choice(self.probe, vision, "vision")
                models.check_choice(self.probe, embed, "embed")
        except ValueError as exc:
            self.query_one("#mp-msg", Static).update(Text(f"⚠ {exc}", style="bold red"))
            return
        t = self.query_one("#mp-timeout", Select).value
        self.dismiss({"chat": chat, "vision": vision, "embed": embed, "timeout": models.snap_timeout(t)})

    def action_cancel(self) -> None:
        self.dismiss(None)


PATH_FIELDS = [
    ("vault", "deep.vault", "PARA vault — read-only; its PARA folder names are used (empty = generic 00–04 skeleton)", "vault"),
    ("files", "handoff.files_dir", "Files/attachments folder — where non-Markdown files and project folders belong", "files"),
    ("staging", "handoff.staging", "Export staging folder — copies for manual placement go here (empty = app cache)", "staging"),
    ("sbpath", "sbpara.path", "sb-para program (optional; empty = sb-para on PATH)", ""),
    ("sbremote", "sbpara.remote", "sb-para remote (empty = local staging; a ':' means SSH and is refused)", ""),
]


class PathsDialog(ModalScreen[dict | None]):
    """Every folder Dirlume uses, typed by the user. Errors keep what was typed."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    PathsDialog > Vertical { border: round $primary; background: $surface; }
    PathsDialog .lbl { color: $text-muted; }
    """

    def __init__(self, values: dict[str, str], root: str = ""):
        super().__init__()
        self.values, self.root = values, root

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Folders — any path on this computer; nothing is ever written to the vault", classes="dlg-title")
            for wid, key, label, _role in PATH_FIELDS:
                yield Label(label, classes="lbl")
                yield Input(self.values.get(key, ""), id=f"p-{wid}", placeholder="empty = default")
            yield StatusLine("", id="paths-msg")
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
        out: dict[str, str] = {}
        try:
            vals = {key: self.query_one(f"#p-{wid}", Input).value.strip() for wid, key, _l, _r in PATH_FIELDS}
            vault = vals["deep.vault"]
            for wid, key, _label, role in PATH_FIELDS:
                v = vals[key]
                if v and role:
                    avoid = [self.root, vault] if role == "staging" else []
                    pth = check_path(v, role, must_exist=role == "vault", avoid=avoid)
                    if role == "vault":
                        load_targets(str(pth))
                    v = str(pth)
                if wid == "sbremote" and ":" in v:
                    raise ValueError("The sb-para remote contains ':' (SSH to another computer). Leave it empty for local staging.")
                out[key] = v
        except (ValueError, OSError) as exc:
            self.query_one("#paths-msg", Static).update(Text(f"⚠ {exc}", style="bold red"))
            return
        self.dismiss(out)

    def action_cancel(self) -> None:
        self.dismiss(None)


class HandoffDialog(ModalScreen[str | None]):
    """The hashed hand-off manifest: exactly what would be exported, then an explicit approval.
    Approve = type the first 8 characters of the manifest hash. Nothing goes to a vault."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    HandoffDialog > Vertical { border: round $primary; background: $surface; }
    """

    def __init__(self, manifest: dict, summary: list[str], details: list[str]):
        super().__init__()
        self.m, self.summary, self.details = manifest, summary, details

    def compose(self) -> ComposeResult:
        from textual.containers import VerticalScroll
        with Vertical(classes="dialog full"):
            yield Label("Hand-off manifest — approve to export copies for manual placement", classes="dlg-title")
            with VerticalScroll(id="ho-body"):
                yield Static("\n".join(self.summary) + "\n\n" + "\n".join(self.details))
            yield Label(f"To approve, type the first 8 characters of the manifest hash ({self.m['hash'][:4]}…):", classes="lbl")
            yield Input("", id="ho-approve", placeholder="e.g. 1a2b3c4d")
            yield StatusLine("", id="ho-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Approve and export", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    @on(Input.Submitted)
    def submitted(self, _event: Input.Submitted) -> None:
        self._ok()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self._ok()
        else:
            self.dismiss(None)

    def _ok(self) -> None:
        typed = self.query_one("#ho-approve", Input).value.strip().lower()
        if len(typed) < 8 or not self.m["hash"].startswith(typed):
            self.query_one("#ho-msg", Static).update(Text("⚠ That does not match the manifest hash. Nothing was written.", style="bold red"))
            return
        self.dismiss(self.m["hash"])

    def action_cancel(self) -> None:
        self.dismiss(None)
