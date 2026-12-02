"""1.7.5: locked visual baseline. Every screen (main screen per tab), every drop-down menu and every dialog at 80x24,
140x40 and 200x50, compared with pytest-textual-snapshot. The baselines were generated from the unmodified 1.7.3 code;
1.7.5 may differ only in the 3D pane cells and the File menu's disabled-reason line. Synthetic data only.
Update baselines only on purpose: pytest tests/test_snapshots.py --snapshot-update
2.0.0-a3: baselines regenerated on purpose for the App Design Template 1.0 look (GitHub Dark unified tokens,
◆◇■□ glyphs, border-only focus); the Recent path is normalised so all 174 compare on macOS and Linux."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("pytest_textual_snapshot")
pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")   # the plugin's failure report uses utcnow()

from test_v163 import app_for  # noqa: E402

from dirlume import ops, sysinfo, tui  # noqa: E402
from dirlume import scan as scanmod  # noqa: E402
from dirlume.tidy import tidy_scan  # noqa: E402

SIZES = [(80, 24), (140, 40), (200, 50)]
ROOT = Path("/tmp/dirlume-snapshot-tree")       # fixed: the path is drawn on screen
FILES = ("Work/Kickoff Notes 2024-03-01.md", "Work/budget 2023.csv", "Photos/IMG_0001.txt", "Photos/trip/IMG_0002.txt",
         "Docs/a b.txt", "Docs/c.txt", "Docs/old/report 2021.md", "loose note.txt")    # text only: no extract warnings
STAMP = 1705312800                              # 2024-01-15: fixed file times

TABS = ["tab-actions", "tab-3d", "tab-graph", "tab-details", "tab-compare", "tab-preview", "tab-strategies",
        "tab-insights", "tab-search", "tab-log"]
MENUS = ["File", "Edit", "View", "Organize", "Naming", "Tools", "History", "Models", "Themes", "Help"]
DIALOGS = ["open", "scan_settings", "load", "export", "quit", "rename", "move", "rebucket", "tag", "search", "rules",
           "review", "review_duplicates", "review_problems", "tidy", "partition", "tidy_report", "plan_hash",
           "apply_plan", "undo_pick", "handoff", "sbpara", "strategies", "hybrid", "apply", "deep_scan", "pick_models",
           "paths", "naming", "dupes", "swap_settings", "models", "theme_pick", "help", "naming_help", "about",
           "review>edit", "review>undo_all"]


@pytest.fixture
def snap_tree(monkeypatch):
    shutil.rmtree(ROOT, ignore_errors=True)
    for rel in FILES:
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"synthetic {rel}\n" * 3)
    for p in sorted(ROOT.rglob("*"), reverse=True):
        os.utime(p, (STAMP, STAMP))
    os.utime(ROOT, (STAMP, STAMP))
    tidy_scan(ROOT).save()                       # a reviewable plan exists, so every plan dialog can open
    # the only run-to-run differences on screen: log clock times, scan timings, memory, the settings path, the version
    xdg = Path("/tmp/dirlume-snapshot-xdg")
    shutil.rmtree(xdg, ignore_errors=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg / "cache"))
    monkeypatch.setattr(sysinfo, "memory", lambda: sysinfo.Memory(16 << 30, 8 << 30, False, "snapshot"))
    monkeypatch.setattr(tui, "__version__", "1.7.x")
    # 2.0.0-a3: macOS resolves /tmp to /private/tmp, so the File menu / Open dialog "Recent:" entry differed by OS (the
    # 6 known failures). The stored recent path is shown as /tmp/... everywhere; nothing else on screen changes.
    from dirlume.settings import Settings
    real_add = Settings.add_recent

    def add_recent(self, folder, save=True):
        real_add(self, folder, save=False)
        self.data["recent_folders"] = ["/tmp/" + f[len("/private/tmp/"):] if f.startswith("/private/tmp/") else f
                                       for f in self.data.get("recent_folders", [])]
        if save:
            self.save()
    monkeypatch.setattr(Settings, "add_recent", add_recent)
    real_open_init = tui.OpenFolder.__init__      # the Open dialog's start path (the resolved root) the same way

    def open_init(self, start, *a, **k):
        real_open_init(self, "/tmp/" + start[len("/private/tmp/"):] if str(start).startswith("/private/tmp/") else start, *a, **k)
    monkeypatch.setattr(tui.OpenFolder, "__init__", open_init)
    monkeypatch.setattr(ops.LogEntry, "line", lambda e: f"12:00:00 {e.level.upper():5} {e.msg}")
    monkeypatch.setattr(ops.Operation, "elapsed", property(lambda _op: 0.0))   # "elapsed 0s" / "done in 0s"
    monkeypatch.setattr(scanmod, "time", type("T", (), {"__getattr__": lambda _s, n: getattr(time, n),
                                                        "perf_counter": staticmethod(lambda: 0.0)})())
    yield ROOT
    shutil.rmtree(ROOT, ignore_errors=True)


async def _ready(pilot):
    app = pilot.app
    for _ in range(300):
        if app.ws.tree is not None and app.screen is app.main and app.ws.strategies and not app.ws.ops.snapshot()["running"]:
            break
        await pilot.pause(0.05)
    await pilot.pause(0.6)


def _shot(kind: str, what: str):
    async def run_before(pilot):
        app = pilot.app
        app.animation_level = "none"             # no tab-underline animation caught mid-way
        await _ready(pilot)
        if kind == "tab":
            app.action_tab(what)
        elif kind == "menu":
            app.action_open_menu(MENUS.index(what))
        else:
            first, _, then = what.partition(">")
            await app.run_action(first)
            await pilot.pause(0.6)
            if then:
                await app.screen.run_action(then)
        if hasattr(app.screen, "fit_body"):
            app.screen.fit_body()                # the dialog's settled height (its first fit can race the body's mount)
        for w in app.screen.query("Input, TextArea"):
            w.cursor_blink = False               # a steady cursor: no blink phase caught by the screenshot
        await pilot.pause(0.8)
    return run_before


CASES = [("tab", t) for t in TABS] + [("menu", m) for m in MENUS] + [("dialog", d) for d in DIALOGS]


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("kind,what", CASES, ids=[f"{k}-{w.replace('>', '-')}" for k, w in CASES])
def test_snapshot(snap_compare, snap_tree, kind, what, size):
    assert snap_compare(app_for(snap_tree), terminal_size=size, run_before=_shot(kind, what))
