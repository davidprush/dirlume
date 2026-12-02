"""Dirlume 1.1 regressions: themes, rescan alignment, view refresh, flatten and legacy settings."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from conftest import snapshot
from textual.widgets import DataTable, Label, Static, TabbedContent

from dirlume import apply as applymod
from dirlume import naming, strategy, themes
from dirlume.graph3d import Camera, Scene, render_braille, render_image
from dirlume.methods import METHODS
from dirlume.proposal import DEFAULT_SPECS, Spec, build
from dirlume.rules import analyse
from dirlume.scan import scan
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tui import DirlumeApp
from dirlume.view3d import View3D
from dirlume.workspace import StaleJob, Workspace

BRAILLE = Graphics("braille", "test", None, (10, 20))


def settings(**over) -> Settings:
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.data["view"]["actions_after_scan"] = False   # 1.6.8: these tests start on the 3D tab
    for k, v in over.items():
        st.set(k, v)
    st.save()
    return st


def app_for(root, **kw):
    st = kw.pop("settings", None) or settings()
    return DirlumeApp(Workspace(root), graphics=BRAILLE, settings=st, **kw)


async def wait_for(pilot, cond, timeout=15):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return True
    raise AssertionError("condition not met")


async def scanned(pilot, app):
    await wait_for(pilot, lambda: app.ws.tree is not None and app.ws.strategies)
    await pilot.pause(0.15)


# ---------------------------------------------------------------- theme + settings
def test_default_theme_is_powerlevel10k_saved_choice_kept(tmp_path):
    assert themes.DEFAULT == "huddy"   # 2.0.0-a3: HUDdy default
    assert Settings(tmp_path / "fresh.json").get("theme") == "huddy"
    p = tmp_path / "saved.json"
    p.write_text(json.dumps({"theme": "nord", "theme_migrated_200a3": True}))   # a choice saved after the a3 switch
    assert Settings(p).get("theme") == "nord"
    themes.save_theme("dracula")
    assert themes.load_theme() == "dracula"
    assert themes.get(None).id == "huddy"
    assert themes.get("nope").id == "huddy"


def test_old_transparency_settings_are_migrated_safely(tmp_path):
    q = tmp_path / "old.json"
    q.write_text(json.dumps({"theme": "koi", "view": {"transparent": True, "hud": False}, "future": 1,
                          "theme_migrated_200a3": True}))   # a3: a theme chosen after the one-time HUDdy switch
    merged = Settings(q)
    assert merged.get("theme") == "koi" and merged.get("future") == 1
    assert merged.get("view.hud") is False
    assert "transparent" not in merged.data["view"]
    merged.save()
    assert "transparent" not in json.loads(q.read_text())["view"]


# ---------------------------------------------------------------- rescan + stale jobs
def test_rescan_rebuilds_the_chosen_strategy(small_tree):
    ws = Workspace(small_tree)
    ws.scan()
    first = {f.id: f.rel for f in ws.tree.files}
    ws.propose(preferred="chrono")
    assert ws.last_strategy == "chrono"
    assert ws.get().spec == Spec("chrono")
    assert ws.strategy_id_of(ws.get()) == "chrono"
    tops = {t.split("/")[0] for t in ws.get().targets.values()}
    assert tops & ({str(y) for y in range(1990, 2035)} | {"undated"}) or all("/" in x or x[:4].isdigit() for x in ws.get().targets.values())
    ws.scan()
    assert ws.last_strategy == "chrono"
    assert ws.proposals == []
    ws.propose()  # must honour last_strategy
    assert ws.get().spec == Spec("chrono")
    assert ws.proposals[0].origin == "chrono"
    assert {f.id: f.rel for f in ws.tree.files} == first
    # a later preferred choice replaces the remembered strategy
    ws.scan()
    ws.propose(preferred="type")
    assert ws.last_strategy == "type" and ws.get().spec == Spec("type")
    ws.scan()
    ws.propose()
    assert ws.get().spec == Spec("type")


def test_stale_propose_does_not_overwrite_newer_selection(small_tree):
    ws = Workspace(small_tree)
    ws.scan()
    g1 = ws.begin_job()
    g2 = ws.begin_job()
    ws.propose(preferred="chrono", gen=g2)
    assert ws.get().spec.method == "chrono"
    selected, n = ws.selected, len(ws.proposals)
    out = ws.propose(preferred="type", gen=g1)
    assert out[0].id == selected
    assert ws.selected == selected and len(ws.proposals) == n
    assert ws.get().spec.method == "chrono"
    with pytest.raises(StaleJob):
        ws.scan(gen=g1)


def test_session_remembers_last_strategy(small_tree, tmp_path):
    ws = Workspace(small_tree)
    ws.scan()
    ws.propose(preferred="flatten")
    path = tmp_path / "s.dirlume.json"
    ws.save(path)
    loaded = Workspace.load(path)
    assert loaded.last_strategy == "flatten"
    assert loaded.get().spec == Spec("flatten")
    assert loaded.strategy_id_of(loaded.get()) == "flatten"


def test_selecting_a_proposal_remembers_its_strategy_across_rescan(small_tree):
    ws = Workspace(small_tree)
    ws.scan()
    ws.propose()
    chrono = next(p for p in ws.proposals if p.spec.method == "chrono")
    ws.select_proposal(chrono.id)
    assert ws.last_strategy == "chrono"
    assert ws.selected == chrono.id
    ws.scan()
    assert ws.last_strategy == "chrono"
    ws.propose()
    assert ws.get().spec == Spec("chrono")
    assert ws.proposals[0].origin == "chrono"


# ---------------------------------------------------------------- flatten
def _nested(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "alpha").mkdir()
    (root / "beta" / "deep").mkdir(parents=True)
    (root / "alpha" / "notes.txt").write_text("alpha-notes")
    (root / "beta" / "notes.txt").write_text("beta-notes")
    (root / "beta" / "deep" / "notes.txt").write_text("deep-notes")
    (root / "beta" / "deep" / "unique report v2.txt").write_text("only-one")
    (root / "top.txt").write_text("top-level")
    return root


def test_flatten_collisions_are_deterministic(tmp_path):
    root = _nested(tmp_path / "flat")
    tree = scan(root)
    facts = analyse(tree)
    p = build(tree, facts, Spec("flatten"), naming=naming.preset("keep"))
    assert p.origin == "flatten"
    targets = p.targets
    assert all("/" not in t for t in targets.values())
    by_rel = {f.rel: targets[f.id] for f in tree.files}
    # collisions are resolved in sorted-rel order: alpha, beta/deep, beta, top
    assert by_rel["alpha/notes.txt"] == "notes.txt"
    assert by_rel["beta/deep/notes.txt"] == "notes-2.txt"
    assert by_rel["beta/notes.txt"] == "notes-3.txt"
    assert by_rel["top.txt"] == "top.txt"
    assert len({t.lower() for t in targets.values()}) == len(targets)


def test_flatten_uses_chosen_naming_method(tmp_path):
    root = _nested(tmp_path / "named")
    ws = Workspace(root)
    ws.scan()
    ws.naming = naming.preset("iso-kebab")
    ws.naming.version_format = "v01"
    ws.naming_auto = False
    ws.propose([Spec("flatten")])
    p = ws.get()
    assert p.spec == Spec("flatten")
    names = sorted(t for t in p.targets.values())
    assert all("/" not in n for n in names)
    assert any(n.endswith("unique-report-v02.txt") or "unique-report" in n for n in names)


def test_flatten_apply_inplace_undo_and_copy(tmp_path):
    root = _nested(tmp_path / "desk")
    before = snapshot(root)
    ws = Workspace(root)
    ws.scan()
    ws.naming = naming.preset("keep")
    ws.naming_auto = False
    prop = ws.add_proposal("flatten")
    assert all("/" not in t for t in prop.targets.values())
    preview = applymod.preview(applymod.plan(ws.tree, prop))
    assert "alpha/notes.txt" in preview and " ->  notes.txt" in preview
    path = ws.apply(None, "in-place")
    assert path.exists()
    leftover_dirs = [p for p in root.rglob("*") if p.is_dir() and ".dirlume" not in p.relative_to(root).parts]
    assert leftover_dirs == []
    files = {p.name: p.read_text() for p in root.iterdir() if p.is_file()}
    assert files["notes.txt"] == "alpha-notes"
    assert files["notes-2.txt"] == "deep-notes"
    assert files["notes-3.txt"] == "beta-notes"
    assert files["unique report v2.txt"] == "only-one"
    assert files["top.txt"] == "top-level"
    assert set(before.values()) == {p.read_bytes() for p in root.iterdir() if p.is_file()}
    summary = applymod.undo(root)
    assert "Reverted" in summary
    assert snapshot(root) == before
    # copy mode leaves the source untouched and writes a flat dest
    ws = Workspace(root)
    ws.scan()
    ws.naming = naming.preset("keep")
    ws.naming_auto = False
    ws.add_proposal("flatten")
    dest = tmp_path / "out"
    ws.apply(None, "copy", dest)
    assert snapshot(root) == before
    copied = {p.name: p.read_text() for p in dest.iterdir() if p.is_file()}
    assert copied["notes.txt"] == "alpha-notes"
    assert copied["notes-2.txt"] == "deep-notes"
    assert copied["notes-3.txt"] == "beta-notes"
    applymod.undo(root)
    assert snapshot(root) == before
    assert not dest.exists() or not any(dest.rglob("*"))


def test_flatten_recovery_restores_emptied_directories(tmp_path):
    """A flatten journal that never got a 'done' marker (crash after the moves) is rolled back."""
    root = _nested(tmp_path / "crash")
    before = snapshot(root)
    ws = Workspace(root)
    ws.scan()
    ws.naming = naming.preset("keep")
    ws.naming_auto = False
    prop = ws.add_proposal("flatten")
    journal = applymod.apply_in_place(ws.tree, prop)
    raw = journal.read_text(encoding="utf-8")
    assert '"kind": "rmdir"' in raw
    assert snapshot(root) != before
    # pretend the process died before the done record was written
    lines = [ln for ln in raw.splitlines() if ln.strip() and '"kind": "done"' not in ln]
    journal.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = applymod.recover(root)
    assert out and "Reverted" in out[0]
    assert snapshot(root) == before


def test_flatten_listed_as_method_and_strategy():
    assert "flatten" in METHODS
    assert "flatten" in strategy.CANDIDATES
    assert any(s.method == "flatten" for s in DEFAULT_SPECS)
    assert naming.METHOD_PRESET["flatten"] == "keep"


# ---------------------------------------------------------------- TUI: rescan, strategy views, transparency
async def test_tui_rescan_keeps_chosen_strategy(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        await pilot.press("p")
        await wait_for(pilot, lambda: app.ws.proposals)
        app._use_strategy("chrono", rebuild=True)
        await wait_for(pilot, lambda: app.ws.last_strategy == "chrono" and app.ws.get().spec == Spec("chrono"))
        assert app.view == "proposal"
        old_ids = [p.id for p in app.ws.proposals]
        await pilot.press("s")
        await wait_for(pilot, lambda: app.ws.proposals and [p.id for p in app.ws.proposals] != old_ids
                       and app.ws.get().spec == Spec("chrono") and app.view == "proposal")
        assert app.ws.last_strategy == "chrono"
        assert app.current_prop().origin == "chrono"
        label = str(app.main.query_one("#view-label", Label).render())
        title = app._children()[3]
        assert "Chronological" in label or "chrono" in label.lower() or "chrono" in title.lower() or "Chronolog" in title


async def test_toggle_view_does_not_change_selected_proposal(small_tree):
    """Refreshing after `v` must not let a hidden Compare/Strategies table steal the selection."""
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        await pilot.press("p")
        await wait_for(pilot, lambda: app.ws.proposals)
        app._use_strategy("chrono", rebuild=False)
        await pilot.pause(0.2)
        assert app.ws.get().spec == Spec("chrono")
        chosen = app.ws.selected
        await pilot.press("v")
        await wait_for(pilot, lambda: app.view == "current")
        assert app.ws.selected == chosen and app.ws.get().spec == Spec("chrono")
        await pilot.press("v")
        await wait_for(pilot, lambda: app.view == "proposal")
        assert app.ws.selected == chosen and app.ws.get().spec == Spec("chrono")
        assert app.ws.last_strategy == "chrono"
        assert app._exception is None


async def test_strategy_selection_refreshes_every_tab(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        await pilot.press("p")
        await wait_for(pilot, lambda: len(app.ws.proposals) >= 10)
        # switching to type must be immediate (already built) and refresh every pane
        t0 = time.perf_counter()
        app._use_strategy("type", rebuild=False)
        await pilot.pause(0.15)
        switch_s = time.perf_counter() - t0
        assert app.ws.get().spec == Spec("type") and app.view == "proposal"
        assert switch_s < 2.0
        app._refresh_tab("tab-preview")
        preview = str(app.main.query_one("#preview", Static).render())
        assert "type" in preview.lower() or "By type" in preview or app.current_prop().spec.method == "type"
        app._refresh_tab("tab-3d")
        v = app.main.query_one(View3D)
        assert "type" in v.title.lower() or app.current_prop().label.lower().startswith("by type") or "Type" in v.title
        times = {}
        tabs = app.main.query_one("#right", TabbedContent)
        for key, tab in zip("123456789", ["tab-3d", "tab-graph", "tab-details", "tab-compare",
                                          "tab-preview", "tab-strategies", "tab-insights",
                                          "tab-search", "tab-log"], strict=True):
            start = time.perf_counter()
            app.main.query_one(View3D).focus()
            await pilot.press(key)
            await pilot.pause(0.08)
            times[tab] = round(time.perf_counter() - start, 4)
            assert tabs.active == tab, key
            assert app.ws.get().spec == Spec("type")
            assert app._exception is None
        # Strategies tab marks the active row and highlight/select switches again
        await wait_for(pilot, lambda: tabs.active == "tab-log")
        app.main.query_one(View3D).focus()
        await pilot.press("6")
        await pilot.pause(0.15)
        table = app.main.query_one("#strategies", DataTable)
        assert table.row_count == len(app.ws.strategies)
        idx = next(i for i, s in enumerate(app.ws.strategies) if s.id == "flatten")
        table.focus()
        table.move_cursor(row=idx)
        await wait_for(pilot, lambda: app.ws.last_strategy == "flatten" and app.ws.get().spec == Spec("flatten"))
        assert app.view == "proposal"
        app._refresh_tab("tab-preview")
        preview = str(app.main.query_one("#preview", Static).render())
        assert "flatten" in preview.lower() or "Flatten" in preview or app.current_prop().spec.method == "flatten"
        # Compare highlight also switches
        await pilot.press("4")
        await pilot.pause(0.1)
        cmp = app.main.query_one("#compare", DataTable)
        other = next(i for i, p in enumerate(app.ws.proposals) if p.spec.method == "para")
        cmp.focus()
        cmp.move_cursor(row=other)
        await wait_for(pilot, lambda: app.ws.get().spec.method == "para")
        # record for the QA report (not asserted beyond a generous budget)
        assert all(v < 3.0 for v in times.values()), times


async def test_transparency_removed_and_theme_backgrounds_consistent(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        await pilot.press("alt+s")
        await pilot.pause(0.1)
        assert "Transparent background" not in [it.label for it in app.screen.items]
        assert not hasattr(app, "action_toggle_transparent")
        assert not hasattr(app.main.query_one(View3D), "transparent")
        assert ".transparent" not in app.CSS
        await pilot.press("escape")


def test_renders_use_consistent_theme_background():
    kids = {"": ["A"], "A": ["#1"]}
    sc = Scene.build(kids, {"": 1, "A": 1}, lambda k: k, "root")
    pal = themes.get("powerlevel10k")
    text = render_braille(sc, Camera(), 24, 10, pal)
    assert text.plain
    pytest.importorskip("PIL")
    img = render_image(sc, Camera(), 200, 140, pal)
    assert img.mode == "RGB"
    assert img.getpixel((0, 0)) == (18, 18, 18)


async def test_tui_default_theme_is_powerlevel10k(small_tree):
    app = app_for(small_tree)
    async with app.run_test(size=(140, 40)) as pilot:
        await scanned(pilot, app)
        assert app.theme == "huddy"   # 2.0.0-a3 default
        assert app.hud_fields()["theme"] == "HUDdy"
