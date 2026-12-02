"""1.6.6: closed collapsed sections, one flush review frame sized to its list, one-row activity log lines,
a clean demo start (0 warnings), and a capture-based frame scan (doubled frames / open boxes)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import test_v163 as v163
from textual.app import App
from textual.widgets import Checkbox, DataTable

from dirlume import __version__, layout, testtree
from dirlume.layout import Section
from dirlume.tidy import tidy_scan
from dirlume.tui_review import ReviewScreen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import frame_scan  # noqa: E402

wait_for = v163.wait_for


def screen_text(app) -> str:
    return "\n".join(s.text.rstrip() for s in app.screen._compositor.render_strips()) + "\n"


def test_version():
    assert __version__.startswith(("1.6.", "1.7.", "2.0."))


def test_colours_still_identical_vs_1_6_2():
    v163.test_colour_declarations_unchanged_vs_1_6_2()
    v163.test_theme_variables_identical_vs_1_6_2()
    v163.test_layout_tcss_uses_tokens_and_holds_no_colours()


# ---------------------------------------------------------------- frame scanner itself
def test_frame_scan_flags_the_1_6_5_defects_and_passes_clean_boxes():
    doubled = "╭╭─ Review ──╮╮\n││ text      ││\n╰│           │╯\n ╰───────────╯\n"
    kinds = {p.split(" ")[0] + " " + p.split(" ")[1] for p in frame_scan.scan_text(doubled)}
    assert kinds == {"doubled frame"}
    open_top = "╭─ ▸ Name style ─╮\n╭─ ▸ Stray ──────╮\n  Start\n"
    probs = frame_scan.scan_text(open_top)
    assert len([p for p in probs if p.startswith("open box")]) == 2
    clean = "╭─ ▸ Name style ─╮\n╰────────────────╯\n╭─ ▾ Names ──────╮\n│ [x] one        │\n╰────────────────╯\n"
    assert frame_scan.scan_text(clean) == []
    covered = "╭──────╮   \n│ pane │   \n│  ╭───┴──╮\n│  │ dlg  │\n╰──╰──────╯\n"     # a dialog over a pane corner
    assert not [p for p in frame_scan.scan_text(covered) if p.startswith("open box")]


# ---------------------------------------------------------------- 1) collapsed sections are closed boxes
class SecApp(App):
    CSS = layout.tcss() + "Section { border: round $primary 40%; }"

    def compose(self):
        yield Section("Options", Checkbox("one", id="c1"), id="open")
        yield Section("More", Checkbox("three", id="c3"), collapsed=True, id="shut")
        yield Section("Last", Checkbox("four", id="c4"), collapsed=True, id="shut2")


@pytest.mark.asyncio
async def test_collapsed_section_is_a_closed_two_row_box():
    app = SecApp()
    async with app.run_test(size=(40, 12)) as pilot:
        await pilot.pause()
        shut = app.query_one("#shut", Section)
        assert shut.collapsed and shut.region.height == 2
        assert shut.styles.border_top[0] == "round" and shut.styles.border_bottom[0] == "round"
        rows = screen_text(app).splitlines()
        top, bottom = rows[shut.region.y], rows[shut.region.y + 1]
        assert top.startswith("╭─ ▸ More") and top.endswith("╮")
        assert bottom.startswith("╰") and bottom.endswith("╯") and set(bottom[1:-1]) == {"─"}
        assert frame_scan.scan_text(screen_text(app)) == []            # every box closed, no doubled frame
        shut.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert not shut.collapsed and shut.region.height == 3
        await pilot.press("enter")
        await pilot.pause()
        assert shut.collapsed and shut.region.height == 2 and frame_scan.scan_text(screen_text(app)) == []


@pytest.mark.asyncio
async def test_tidy_dialog_boxes_all_closed(tmp_path):
    from dirlume.tui_tidy import TidyDialog
    root = tmp_path / "s"
    (root / "a").mkdir(parents=True)
    (root / "a" / "x.txt").write_text("x")
    app = v163.app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_tidy()
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        await pilot.pause(0.3)
        secs = list(app.screen.query(Section))
        assert any(s.collapsed for s in secs)
        assert all(s.region.height == 2 for s in secs if s.collapsed)
        assert frame_scan.scan_text(screen_text(app)) == []


# ---------------------------------------------------------------- 2) review: one flush frame, no dead rows
def _tree(tmp_path, n):
    root = tmp_path / f"r{n}"
    for i in range(n):
        p = root / "Docs" / f"my   file {i:03d}.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"body {i}")
    return root


async def _review(pilot, app):
    await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
    app.action_review()
    await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
    await pilot.pause(0.4)
    return app.screen


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (140, 45)])
async def test_review_has_one_flush_frame_and_no_dead_rows(tmp_path, size):
    root = _tree(tmp_path, 4)
    tidy_scan(root).save()
    app = v163.app_for(root)
    async with app.run_test(size=size) as pilot:
        scr = await _review(pilot, app)
        box = scr.query_one(".dialog")
        assert box.region.x == 0 and box.region.width == size[0]           # flush with the screen sides
        assert box.styles.border_top[0] == "round"
        text = screen_text(app)
        assert frame_scan.scan_text(text) == []                             # one frame: no ╭╭ / ││ / ╰│
        rows = text.splitlines()
        assert rows[box.region.y].startswith("╭─ Review") and rows[box.region.y].endswith("╮")
        assert rows[box.region.bottom - 1].startswith("╰") and rows[box.region.bottom - 1].endswith("╯")
        table = scr.query_one("#rv-table", DataTable)
        assert table.region.height == table.row_count + 1                  # header + rows: no empty block
        detail = scr.query_one("#rv-detail")
        assert detail.region.y == table.region.bottom                      # details right under the list
        btn = scr.query_one("#rv-buttons")
        assert btn.region.bottom <= box.region.bottom - 1                   # action row inside the frame


@pytest.mark.asyncio
async def test_review_long_list_takes_the_space_and_keeps_the_buttons(tmp_path):
    root = _tree(tmp_path, 80)
    tidy_scan(root).save()
    app = v163.app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        scr = await _review(pilot, app)
        box, table = scr.query_one(".dialog"), scr.query_one("#rv-table", DataTable)
        assert table.row_count >= 60
        assert box.region.y == layout.MENUBAR_H and box.region.bottom == 45 - layout.HUD_H   # whole height between the bars
        assert scr.query_one("#rv-buttons").region.bottom <= box.region.bottom - 1
        assert scr.query_one("#rv-detail").region.y == table.region.bottom
        assert frame_scan.scan_text(screen_text(app)) == []


# ---------------------------------------------------------------- 3) activity log: one row per line, … when long
@pytest.mark.asyncio
async def test_activity_log_lines_truncate_on_one_row(tmp_path):
    root = tmp_path / "a"
    (root / "x").mkdir(parents=True)
    (root / "x" / "y.txt").write_text("y")
    app = v163.app_for(root)
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        long = "passes: " + " ".join(f"word{i}" for i in range(80)) + " END-MARK"
        app.log_msg(long)
        app.log_msg("short tail line")
        await pilot.pause(1.2)
        act = app.main.query_one("#activity")
        rows = screen_text(app).splitlines()[act.region.y:act.region.bottom]
        hit = [r for r in rows if "passes: word0" in r]
        assert len(hit) == 1 and hit[0].rstrip().endswith("…")             # truncated with …
        assert not any("END-MARK" in r for r in rows)                       # the rest is not wrapped onto a new row
        i = rows.index(hit[0])
        assert rows[i + 1].lstrip().startswith(tuple("0123456789")) and "short tail line" in rows[i + 1]
        assert all(len(r) <= 100 for r in rows)


# ---------------------------------------------------------------- 4) clean demo start: 0 warnings
def test_demo_tree_png_is_a_real_image():
    import io

    from PIL import Image
    im = Image.open(io.BytesIO(testtree.tiny_png()))
    im.load()
    assert im.format == "PNG"


@pytest.mark.asyncio
async def test_demo_tree_start_has_zero_warnings(tmp_path):
    root = testtree.make_tree(tmp_path / "demo", n=60)
    app = v163.app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.pause(1.0)
        assert app.ws.ops.warnings == 0 and app.ws.ops.errors == 0
        assert not [e for e in app.ws.ops.log_entries if e.level != "info"]
        assert "log: 0 warnings" in screen_text(app)


# ---------------------------------------------------------------- capture-based frame scan over every screen
@pytest.mark.asyncio
async def test_every_captured_screen_has_no_doubled_frame_or_open_box(tmp_path, monkeypatch):
    import tui_capture
    monkeypatch.setenv("DIRLUME_SWAP_PROBE", "0")
    tree = tui_capture.make_tree(tmp_path)
    out = tmp_path / "cap"
    out.mkdir()
    monkeypatch.setattr(tui_capture, "save", lambda app, o, name: (o / f"{name}.txt").write_text(tui_capture.screen_text(app)))
    names = await tui_capture.capture_all(tree, out, (140, 45), "github-dark")
    assert len(names) >= 30 and "28-review-80x24" in names
    problems = [f"{p.name}: {x}" for p in sorted(out.glob("*.txt")) for x in frame_scan.scan_text(p.read_text())]
    assert problems == []
    assert all("log: 0 warnings" in (out / f"{n}.txt").read_text() for n in names if n.startswith(("01-", "02-")))
