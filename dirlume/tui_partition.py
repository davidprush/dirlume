"""Dirlume 1.4 TUI: partition a large folder into small, resumable parts and work through them one by one.

Organize ▸ Partition: work in parts… builds (or reopens) the partition and shows every part with its status. Enter tidies
the highlighted part (the usual Tidy dialog with the scope fixed), n resumes with the next part, s skips, r resets, b
rebuilds. Each part goes through the normal review queue → plan hash → apply → undo; applying marks the part applied."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Input, Label, Select, Static

from . import partition as partmod
from .layout import Button, ButtonRow, StatusLine

BY_OPTIONS = [("one part per subfolder; big folders split (both)", "both"), ("one part per top-level subfolder", "subfolder"),
              ("at most N files per part (count)", "count")]
STATUS_STYLE = {"pending": "", "planned": "yellow", "applied": "green", "done": "green", "skipped": "dim"}
STATUS_TEXT = {"pending": "pending", "planned": "scanned", "applied": "applied", "done": "no change", "skipped": "skipped"}


class PartitionDialog(ModalScreen[dict | None]):
    """How to split: by subfolder / file count / both, and the files per part."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    PartitionDialog > Vertical { border: round $primary; background: $surface; }
    PartitionDialog .lbl { color: $text-muted; }
    """

    def __init__(self, by: str = "both", max_files: int = partmod.DEFAULT_MAX, exists: bool = False):
        super().__init__()
        self.by, self.max_files, self.exists = by, max_files, exists

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog narrow"):
            yield Label("Partition — work through a large folder in small, resumable parts", classes="dlg-title")
            yield Label("Each part is one small tidy review (scan → review → plan hash → apply). Progress is saved, so you can stop "
                        "and continue later. First part: exact duplicates across the whole folder; last part: names of the "
                        "folders that were split.", classes="lbl")
            yield Label("Split by · files per part (20-100000)", classes="lbl")
            with Horizontal(classes="row"):
                yield Select(BY_OPTIONS, value=self.by if self.by in partmod.BY else "both", allow_blank=False, id="pt-by")
                yield Input(str(int(self.max_files)), id="pt-max", placeholder="500")
            yield StatusLine("", id="pt-msg")
            with ButtonRow(classes="buttons"):
                yield Button("Rebuild parts (keeps finished ones)" if self.exists else "Build parts", id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#ok", Button).focus()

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
        try:
            mx = int(self.query_one("#pt-max", Input).value.strip() or "500")
            if not 20 <= mx <= 100000:
                raise ValueError
        except ValueError:
            self.query_one("#pt-msg", Static).update(Text("⚠ Files per part must be a whole number from 20 to 100000, e.g. 500.",
                                                          style="bold red"))
            return
        self.dismiss({"by": str(self.query_one("#pt-by", Select).value), "max_files": mx})

    def action_cancel(self) -> None:
        self.dismiss(None)


class PartitionScreen(ModalScreen[tuple[str, str] | None]):
    """The parts and their status. Dismisses with (action, part id): ("tidy", id) or ("rebuild", "") or None."""
    BINDINGS = [
        Binding("enter", "tidy", "Tidy this part"),
        Binding("n", "next", "Next part (resume)"),
        Binding("s", "skip", "Skip"),
        Binding("r", "reset", "Reset to pending"),
        Binding("b", "rebuild", "Rebuild"),
        Binding("escape,q", "close", "Close"),
    ]
    DEFAULT_CSS = """
    PartitionScreen > Vertical { border: round $primary; background: $surface; }
    PartitionScreen #pt-title { text-style: bold; color: $accent; }
    PartitionScreen #pt-hint { color: $text-muted; }
    """

    def __init__(self, part: partmod.Partition):
        super().__init__()
        self.part = part

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog full") as box:
            box.border_title = "Partition"
            yield Static("", id="pt-title")
            yield DataTable(id="pt-table", cursor_type="row", zebra_stripes=True)
            yield Static("enter tidy this part · n next part (resume) · s skip · r reset to pending · b rebuild · esc close",
                         id="pt-hint")

    def on_mount(self) -> None:
        t = self.query_one("#pt-table", DataTable)
        t.add_column("Part", key="id", width=6)
        t.add_column("Status", key="status", width=9)
        t.add_column("Items", key="files", width=6)
        t.add_column("Changes", key="props", width=7)
        t.add_column("Scope", key="label")
        self._fill()
        t.focus()
        nxt = self.part.next_part()
        if nxt is not None:
            t.move_cursor(row=[x.id for x in self.part.parts].index(nxt.id))

    def _fill(self) -> None:
        t = self.query_one("#pt-table", DataTable)
        t.clear()
        for x in self.part.parts:
            t.add_row(x.id, Text(STATUS_TEXT.get(x.status, x.status), style=STATUS_STYLE.get(x.status, "")), str(x.count),
                      str(x.proposals) if x.status in ("planned", "applied") else "-", x.label, key=x.id)
        self.query_one("#pt-title", Static).update(
            f"Partition · by {self.part.by} · ≤ {self.part.max_files} files per part · {self.part.progress_line()}")

    def _current(self) -> str | None:
        t = self.query_one("#pt-table", DataTable)
        if not self.part.parts or t.cursor_row < 0:
            return None
        return self.part.parts[min(t.cursor_row, len(self.part.parts) - 1)].id

    @on(DataTable.RowSelected, "#pt-table")
    def selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_tidy()

    def action_tidy(self) -> None:
        pid = self._current()
        if pid is None:
            return
        if pid == partmod.FINAL_ID and not self.part.others_finished():
            self.notify("The last part (names of split folders) runs after every other part is applied, unchanged or skipped.",
                        severity="warning", timeout=6)
            return
        self.dismiss(("tidy", pid))

    def action_next(self) -> None:
        nxt = self.part.next_part()
        if nxt is None:
            self.notify("Every part is finished.", timeout=4)
            return
        self.dismiss(("tidy", nxt.id))

    def _set(self, status: str) -> None:
        pid = self._current()
        if pid is None:
            return
        kw = {"hash": "", "journal": "", "proposals": 0} if status == "pending" else {}
        self.part.mark(pid, status, **kw)
        self.part.save()
        row = self.query_one("#pt-table", DataTable).cursor_row
        self._fill()
        self.query_one("#pt-table", DataTable).move_cursor(row=row)

    def action_skip(self) -> None:
        self._set("skipped")

    def action_reset(self) -> None:
        self._set("pending")

    def action_rebuild(self) -> None:
        self.dismiss(("rebuild", ""))

    def action_close(self) -> None:
        self.dismiss(None)
