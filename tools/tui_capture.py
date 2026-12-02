#!/usr/bin/env python3
"""Headless captures of the main Dirlume TUI screens (Textual pilot, no terminal needed).

  tools/tui_capture.py OUT_DIR [--size 140x45] [--theme github-dark]
      main · menus (every menu) · strategies · tidy · review · review-sensitive · scan settings · swap settings ·
      deep-scan · paths · model picker · finalise problem flow (1.6.7) · buttons default/hover/focus
      ->  OUT_DIR/<name>.svg, .txt (plain text) and .png (when cairosvg is present)
  tools/tui_capture.py OUT_DIR --menu-widths 80,100,120,160,200
      opens every menu at each width and checks: no wrapped row, no glyph past the box, nothing past the right edge,
      no return-arrow glyph anywhere -> OUT_DIR/menu-widths.txt (exit 1 on a failure)

Synthetic data only: a `dirlume demo-tree` folder plus two runtime-assembled secret-looking fixtures for the
sensitive review. Settings and caches live in a temporary XDG folder."""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))


def make_tree(base: Path) -> Path:
    tree = base / "demo"
    subprocess.run([sys.executable, "-m", "dirlume", "demo-tree", str(tree), "--files", "160"], check=True,
                   capture_output=True, cwd=str(HERE))
    rnd = random.Random(163)
    body = base64.b64encode(bytes(rnd.randrange(256) for _ in range(600))).decode()
    pem = "-----BEGIN " + "RSA PRIVATE KEY-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + \
          "\n-----END " + "RSA PRIVATE KEY-----\n"
    (tree / "Misc").mkdir(exist_ok=True)
    (tree / "Misc" / "server key backup.txt").write_text(pem)
    tok = "".join(rnd.choice("abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(32))
    (tree / "Misc" / "notes.txt").write_text("db password = " + tok + "\n")
    return tree


def screen_text(app) -> str:
    strips = app.screen._compositor.render_strips()
    return "\n".join(s.text.rstrip() for s in strips) + "\n"


HEIGHTS: dict[str, dict] = {}


def save(app, out: Path, name: str) -> None:
    try:
        box = app.screen.query_one(".dialog").region
        HEIGHTS[name] = {"screen": type(app.screen).__name__, "rows": box.height, "cols": box.width}
    except Exception:  # no dialog on this screen (main view, menus)
        pass
    svg = out / f"{name}.svg"
    app.save_screenshot(str(svg))
    (out / f"{name}.txt").write_text(screen_text(app))
    png(svg, out / f"{name}.png")


PNG_FONT = "DejaVu Sans Mono"     # 1.6.7: cairosvg has no font fallback; Fira Code lacks ▸ / ▾, DejaVu Sans Mono has them


def png(svg: Path, dest: Path) -> None:
    """SVG -> PNG with a monospace font that has every glyph Dirlume draws (the SVG itself keeps Textual's font)."""
    try:
        import cairosvg
        text = svg.read_text().replace('"Fira Code"', f'"{PNG_FONT}"').replace("Fira Code, monospace", f"{PNG_FONT}, monospace")
        cairosvg.svg2png(bytestring=text.encode(), write_to=str(dest))
    except Exception:  # PNG is optional
        pass


async def wait_for(pilot, cond, timeout=20.0) -> None:
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return
    raise AssertionError("condition not met")


def new_app(tree: Path, theme: str):
    from dirlume.settings import Settings
    from dirlume.termgfx import Graphics
    from dirlume.tui import DirlumeApp
    from dirlume.workspace import Workspace
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.data["theme"] = theme
    st.save()
    return DirlumeApp(Workspace(str(tree)), graphics=Graphics("braille", "capture", None, (10, 20)), settings=st)


async def capture_all(tree: Path, out: Path, size: tuple[int, int], theme: str) -> list[str]:
    from textual.widgets import Checkbox

    from dirlume.tui import ScanSettings, StrategyScreen
    from dirlume.tui_review import DeepScanDialog, ModelPickerDialog, PathsDialog, ReviewScreen
    from dirlume.tui_tidy import SwapSettingsDialog, TidyDialog
    done: list[str] = []
    app = new_app(tree, theme)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.pause(0.5)
        save(app, out, "01-main")
        done.append("01-main")
        await pilot.press("p")
        await pilot.pause(0.8)
        save(app, out, "02-main-proposal")
        done.append("02-main-proposal")
        for i, m in enumerate(app.menus):
            app.open_menu(i)
            await pilot.pause(0.3)
            name = f"03-menu-{i}-{m.title.lower()}"
            save(app, out, name)
            done.append(name)
            await pilot.press("escape")
            await pilot.pause(0.2)
        await pilot.press("k")
        await wait_for(pilot, lambda: isinstance(app.screen, StrategyScreen))
        await pilot.pause(0.3)
        save(app, out, "04-strategies")
        done.append("04-strategies")
        await pilot.press("escape")
        await pilot.pause(0.2)
        app.action_scan_settings()
        await wait_for(pilot, lambda: isinstance(app.screen, ScanSettings))
        save(app, out, "05-settings-scan")
        done.append("05-settings-scan")
        await pilot.press("escape")
        app.action_swap_settings()
        await wait_for(pilot, lambda: isinstance(app.screen, SwapSettingsDialog))
        save(app, out, "06-settings-swap")
        done.append("06-settings-swap")
        await pilot.press("escape")
        for act, cls, name in (("pick_models", ModelPickerDialog, "07-settings-models"), ("paths", PathsDialog, "08-settings-paths"),
                               ("deep_scan", DeepScanDialog, "09-deep-scan")):
            await app.run_action(act)
            await wait_for(pilot, lambda c=cls: isinstance(app.screen, c))
            await pilot.pause(0.3)
            save(app, out, name)
            done.append(name)
            await pilot.press("escape")
            await pilot.pause(0.2)
        extra = (("open", "13-open-folder"), ("naming", "14-naming"), ("dupes", "15-dupes"), ("rules", "16-rules"),
                 ("partition", "17-partition"), ("apply", "18-apply"), ("rename", "19-prompt-rename"), ("help", "20-text-help"),
                 ("models", "21-model-picker"))
        for act, name in extra:     # every other dialog, for the row-count table (best effort)
            try:
                if act == "rename":     # 1.6.9: Rename needs a selected proposal file (else it only logs a hint)
                    prop = app.current_prop() if hasattr(app, "current_prop") else None
                    if prop and prop.targets:
                        app.view = "proposal"
                        app.selection = ("file", sorted(prop.targets)[0])
                await app.run_action(act)
                await wait_for(pilot, lambda: app.screen is not app.main, timeout=5)
                await pilot.pause(0.6)
                save(app, out, name)
                done.append(name)
            except Exception as exc:  # a dialog this build does not have
                print(f"skip {name}: {exc!r}")
            for _ in range(3):
                if app.screen is app.main:
                    break
                await pilot.press("escape")
                await pilot.pause(0.3)
        if hasattr(app, "action_apply_changes"):          # 1.6.5: Apply changes… with nothing accepted (disabled + reason)
            app.action_apply_changes()
            await wait_for(pilot, lambda: app.screen is not app.main, timeout=5)
            await pilot.pause(0.3)
            save(app, out, "23-apply-disabled")
            done.append("23-apply-disabled")
            await pilot.press("escape")
            await pilot.pause(0.2)
        await pilot.press("z")
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        await pilot.pause(0.2)
        save(app, out, "10-tidy")
        done.append("10-tidy")
        dlg = app.screen
        for cb in dlg.query(Checkbox):
            if cb.id == "t-titles":
                cb.value = False
        dlg._start()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=60)
        await pilot.pause(0.4)
        save(app, out, "11-review")
        done.append("11-review")
        if hasattr(pilot, "resize_terminal"):       # 1.6.6: the review window at 80 and 140 columns
            for cols, rows_ in ((80, 24), (140, 45)):
                await pilot.resize_terminal(cols, rows_)
                await pilot.pause(0.5)
                save(app, out, f"28-review-{cols}x{rows_}")
                done.append(f"28-review-{cols}x{rows_}")
            await pilot.resize_terminal(*size)
            await pilot.pause(0.3)
        for _ in range(8):
            if app.screen.filter == "sensitive":
                break
            await pilot.press("f")
            await pilot.pause(0.15)
        await pilot.pause(0.3)
        save(app, out, "12-review-sensitive")
        done.append("12-review-sensitive")
        try:
            from dirlume.tui_review import EditItemDialog
            await pilot.press("e")
            await wait_for(pilot, lambda: isinstance(app.screen, EditItemDialog), timeout=5)
            await pilot.pause(0.3)
            save(app, out, "22-edit-item")
            done.append("22-edit-item")
            await pilot.press("escape")
        except Exception as exc:
            print(f"skip 22-edit-item: {exc!r}")
        if hasattr(app, "action_apply_changes") and isinstance(app.screen, ReviewScreen):
            scr = app.screen
            scr.plan.accept_all()
            scr.dirty = True
            scr._refresh_all()
            await pilot.pause(0.3)
            save(app, out, "24-review-accepted")
            done.append("24-review-accepted")
            await pilot.press("escape")
            await wait_for(pilot, lambda: app.screen is app.main)
            await pilot.pause(0.8)
            save(app, out, "26-main-accepted-hud")
            done.append("26-main-accepted-hud")
            app.action_apply_changes()
            await wait_for(pilot, lambda: app.screen is not app.main, timeout=5)
            await pilot.pause(0.3)
            save(app, out, "25-apply-enabled")
            done.append("25-apply-enabled")
            await pilot.click("#dry")
            await wait_for(pilot, lambda: not app.screen.query_one("#apply").disabled, timeout=30)
            await pilot.pause(0.2)
            save(app, out, "25b-apply-dry-run")
            done.append("25b-apply-dry-run")
            await pilot.press("escape")
            await pilot.pause(0.2)
            app.action_review_duplicates()
            await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=5)
            await pilot.pause(0.3)
            save(app, out, "27-review-duplicates")
            done.append("27-review-duplicates")
            await pilot.press("escape")
    return done


GALLERY = (("b-primary", "Start tidy scan", "primary"), ("b-neutral", "Review proposals…", "default"),
           ("b-danger", "Undo all", "warning"), ("b-reject", "Reject (x)", "default"), ("close", "Close", "default"))
GALLERY_ROLES = {"primary": "b-primary", "neutral": "b-neutral", "danger": "b-danger", "dismiss": "close"}


def gallery_screen():
    """1.6.7: one row of real Dirlume buttons, one per role (labels and variants as in the app), plus a focus sink."""
    from textual.containers import Vertical
    from textual.screen import ModalScreen
    from textual.widgets import Input, Label
    try:
        from dirlume.layout import Button  # 1.6.7: role buttons
    except ImportError:                     # 1.6.6: Textual's button
        from textual.widgets import Button
    from dirlume.layout import ButtonRow

    class ButtonGallery(ModalScreen):
        DEFAULT_CSS = "ButtonGallery { align: center middle; } ButtonGallery > Vertical { border: round $primary; background: $surface; }"

        def compose(self):
            with Vertical(classes="dialog"):
                yield Label("Buttons: primary · neutral · destructive (Undo all, Reject) · dismiss", classes="dlg-title")
                yield Input(placeholder="focus sink (no button focused)", id="sink")
                with ButtonRow(classes="buttons"):
                    for bid, label, variant in GALLERY:
                        yield Button(label, id=bid, variant=variant)

        def on_mount(self):
            self.query_one("#sink").focus()
    return ButtonGallery()


async def capture_buttons(tree: Path, out: Path, size: tuple[int, int], theme: str) -> list[str]:
    """Buttons default / hover (mouse) / focus (keyboard), one capture per role and state."""
    done: list[str] = []
    app = new_app(tree, theme)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.pause(0.3)
        app.push_screen(gallery_screen())
        await pilot.pause(0.4)
        await pilot.hover("#sink")
        await pilot.pause(0.2)
        save(app, out, "33-buttons-default")
        done.append("33-buttons-default")
        for role, bid in GALLERY_ROLES.items():
            app.screen.query_one("#sink").focus()
            await pilot.hover(f"#{bid}")
            await pilot.pause(0.25)
            save(app, out, f"33-buttons-hover-{role}")
            done.append(f"33-buttons-hover-{role}")
        await pilot.hover("#sink")
        for role, bid in GALLERY_ROLES.items():
            app.screen.query_one(f"#{bid}").focus()
            await pilot.pause(0.25)
            save(app, out, f"33-buttons-focus-{role}")
            done.append(f"33-buttons-focus-{role}")
        app.screen.query_one("#sink").focus()
        for role, bid in GALLERY_ROLES.items():      # 1.6.8: pressed (Textual's -active, held for the capture)
            b = app.screen.query_one(f"#{bid}")
            b.add_class("-active")
            await pilot.pause(0.25)
            save(app, out, f"33-buttons-pressed-{role}")
            done.append(f"33-buttons-pressed-{role}")
            b.remove_class("-active")
    return done


async def capture_problem(base: Path, out: Path, size: tuple[int, int], theme: str) -> list[str]:
    """1.6.7: a plan saved with leading-date rows (as 1.6.6 saved them) -> Finalise + hash fails -> the error dialog ->
    Show the problem item -> Review filtered to problems -> d fixes each row -> Finalise + hash succeeds. On 1.6.6 only
    the failure exists (a log line), so only 29 is captured."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import leading_date_tree as ldt

    from dirlume.tui_review import ReviewScreen
    root = ldt.make_tree(base / "leading-dates")
    ldt.stale_plan(root)
    done: list[str] = []
    app = new_app(root, theme)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.pause(0.3)
        app.action_plan_hash()
        await pilot.pause(0.6)
        save(app, out, "29-finalise-problem")
        done.append("29-finalise-problem")
        if app.screen is app.main or not app.screen.query("#problem"):
            return done
        await pilot.click("#problem")
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=5)
        await pilot.pause(0.4)
        save(app, out, "30-review-problems")
        done.append("30-review-problems")
        try:                            # 1.6.9: the edit dialog over the problems-filtered Review (a gap to Accept all)
            await pilot.press("e")
            await wait_for(pilot, lambda: not isinstance(app.screen, ReviewScreen), timeout=3)
            await pilot.pause(0.4)
            save(app, out, "30b-edit-over-problems")
            done.append("30b-edit-over-problems")
            await pilot.press("escape")
            await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), timeout=3)
            await pilot.pause(0.2)
        except Exception as exc:  # pragma: no cover - capture is best effort
            print(f"skip 30b-edit-over-problems: {exc!r}")
        for _ in range(len(app.screen.plan.problem_items())):
            await pilot.press("d")
            await pilot.pause(0.2)
            await pilot.press("down")
        await pilot.pause(0.3)
        save(app, out, "31-review-problems-fixed")
        done.append("31-review-problems-fixed")
        await pilot.press("h")
        await wait_for(pilot, lambda: not isinstance(app.screen, ReviewScreen), timeout=5)
        await pilot.pause(0.5)
        save(app, out, "32-finalise-ok")
        done.append("32-finalise-ok")
    return done


async def menu_widths(tree: Path, out: Path, widths: list[int], theme: str) -> bool:
    lines, ok = [], True
    for w in widths:
        app = new_app(tree, theme)
        async with app.run_test(size=(w, 40)) as pilot:
            await wait_for(pilot, lambda a=app: a.ws.tree is not None and a.screen is a.main)
            await pilot.pause(0.3)
            for i, m in enumerate(app.menus):
                app.open_menu(i)
                await pilot.pause(0.25)
                box = app.screen.query_one("#dropdown")
                ol = app.screen.query_one("#menu-list")
                r = box.region
                rows = [ln for ln in app.screen.rows()]
                text = screen_text(app)
                problems = []
                if r.right > w:
                    problems.append(f"box right edge {r.right} > {w}")
                if "\u23ce" in text or "\u21b5" in text:
                    problems.append("return-arrow glyph on screen")
                widest = max((t.cell_len for t in rows if t is not None), default=0)
                if widest > ol.content_region.width:
                    problems.append(f"row {widest} cells > list {ol.content_region.width}")
                if ol.virtual_size.width > ol.content_region.width:
                    problems.append("horizontal overflow")
                if ol.virtual_size.height != len(rows):   # one line per item / separator: nothing wrapped
                    problems.append(f"{ol.virtual_size.height} lines for {len(rows)} rows (wrap)")
                scr = text.splitlines()
                for y in range(r.y, min(r.bottom, len(scr))):
                    edge = scr[y][r.right - 1:r.right] if len(scr[y]) >= r.right else ""
                    if edge not in ("│", "╮", "╯", "┃", ""):
                        problems.append(f"stray glyph {edge!r} at right edge, row {y}")
                        break
                status = "OK" if not problems else "FAIL " + "; ".join(problems)
                ok &= not problems
                lines.append(f"{w:>3} cols  {m.title:<10} box x={r.x:<3} w={r.width:<3} right={r.right:<3} rows={len(rows):<3} {status}")
                if w in (80, 200) and i in (0, len(app.menus) - 1):
                    save(app, out, f"menu-w{w}-{m.title.lower()}")
                await pilot.press("escape")
                await pilot.pause(0.15)
    (out / "menu-widths.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return ok


async def capture_168(base: Path, out: Path, size: tuple[int, int], theme: str) -> list[str]:
    """1.6.8: the Actions tab (fresh and ready to dry-run), the Status pane during a dry run, the Apply confirmation and
    a menu whose disabled items say why. Best effort: an older build without a screen just skips it."""
    import threading

    from dirlume import review as reviewmod
    from dirlume.tidy import TidyConfig, tidy_scan
    done: list[str] = []
    tree = make_tree(base / "cap168")
    app = new_app(tree, theme)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await pilot.pause(1.0)
        save(app, out, "34-actions-after-scan")
        done.append("34-actions-after-scan")
        hist = next((i for i, m in enumerate(app._menus()) if m.title == "History"), None)
        if hist is not None:
            app.action_open_menu(hist)
            await pilot.pause(0.5)
            save(app, out, "35-menu-history-reasons")
            done.append("35-menu-history-reasons")
            await pilot.press("escape")
            await pilot.pause(0.3)
        plan = tidy_scan(tree, TidyConfig())
        plan.accept_all()
        plan.finalize()
        plan.save()
        app.ws.review = None
        await pilot.pause(1.0)
        save(app, out, "36-actions-ready")
        done.append("36-actions-ready")
        gate = threading.Event()
        real = reviewmod.dry_run_counts

        def slow(*a, **k):
            gate.wait(10)
            return real(*a, **k)
        reviewmod.dry_run_counts = slow
        try:
            app.action_apply_changes()
            await pilot.pause(0.5)
            if app.screen.query("#dry"):
                await pilot.click("#dry")
                await pilot.pause(0.6)
                save(app, out, "37-status-dry-run-running")
                done.append("37-status-dry-run-running")
            gate.set()
            await pilot.pause(0.8)
            save(app, out, "37b-actions-dry-run-done")
            done.append("37b-actions-dry-run-done")
            if app.screen.query("#apply"):
                await pilot.click("#apply")
                await pilot.pause(0.6)
                save(app, out, "38-apply-confirm")
                done.append("38-apply-confirm")
                if app.screen.query("#ok"):
                    await pilot.click("#ok")
                    await pilot.pause(2.5)
                    save(app, out, "39-actions-applied")
                    done.append("39-actions-applied")
        finally:
            gate.set()
            reviewmod.dry_run_counts = real
        for _ in range(3):
            if app.screen is not app.main:
                await pilot.press("escape")
                await pilot.pause(0.3)
    return done


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--size", default="140x45")
    ap.add_argument("--theme", default="github-dark")
    ap.add_argument("--menu-widths", default="")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="dirlume-cap-"))
    os.environ["XDG_CONFIG_HOME"] = str(base / "config")
    os.environ["XDG_CACHE_HOME"] = str(base / "cache")
    os.environ["OLLAMA_HOST"] = "127.0.0.1:9"
    for k in ("NO_COLOR", "FORCE_COLOR"):       # 1.6.7: captures are in colour (an inherited NO_COLOR made them grey)
        os.environ.pop(k, None)
    os.environ.setdefault("DIRLUME_SWAP_PROBE", "0")
    tree = make_tree(base)
    if a.menu_widths:
        return 0 if asyncio.run(menu_widths(tree, out, [int(x) for x in a.menu_widths.split(",")], a.theme)) else 1
    w, h = (int(x) for x in a.size.split("x"))
    names = asyncio.run(capture_all(tree, out, (w, h), a.theme))
    names += asyncio.run(capture_problem(base, out, (w, h), a.theme))
    names += asyncio.run(capture_buttons(tree, out, (130, 16), a.theme))
    try:
        names += asyncio.run(capture_168(base, out, (w, h), a.theme))
    except Exception as exc:  # an older build (BEFORE captures) without these screens
        print(f"skip 1.6.8 screens: {exc!r}")
    (out / "index.json").write_text(json.dumps({"size": a.size, "theme": a.theme, "screens": names, "dialog_rows": HEIGHTS},
                                               indent=1))
    (out / "dialog-rows.txt").write_text("".join(f"{k:<24} {v['screen']:<20} {v['rows']:>3} rows x {v['cols']} cols\n"
                                                 for k, v in HEIGHTS.items()))
    print(f"{len(names)} screens -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
