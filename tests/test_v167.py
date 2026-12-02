"""1.6.7: no proposer ever proposes a leading-date name (A), the failing item is named plainly and can be found and fixed
in place (B), and buttons are coloured by role with visible hover / focus states (C, the one colour exception).
Synthetic names only."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import test_v163 as v163
from textual.widgets import DataTable, Input, Static

from dirlume import __version__, layout, review
from dirlume.layout import Button
from dirlume.tidy import TidyConfig, tidy_scan
from dirlume.tidyname import (
    LEADING_DATE_RULE,
    check_name,
    leading_date,
    move_date_to_end,
    name_problems,
    split_ext,
    titled_name,
)
from dirlume.tui import ApplyChangesDialog
from dirlume.tui_review import PROBLEM_MARK, EditItemDialog, ReviewScreen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import frame_scan  # noqa: E402
import leading_date_tree as ldt  # noqa: E402

wait_for = v163.wait_for
app_for = v163.app_for


def test_version():
    assert __version__.startswith(("1.6.", "1.7.", "2.0."))


# ---------------------------------------------------------------- A) date shapes
DATES = {     # shape -> (as written, the ISO date it means or None when kept as written)
    "YYYY-MM-DD": "2024-03-15", "YYYYMMDD": "20240315", "YYYY_MM_DD": "2024_03_15", "YYYY.MM.DD": "2024.03.15",
    "DD-MM-YYYY": "15-03-2024", "MM-DD-YYYY": "03-15-2024", "DD.MM.YYYY": "15.03.2024", "YYYY-MM": "2024-03",
    "YYYY-MM-DD HH.MM.SS": "2024-03-15 10.22.11", "YYYY-MM-DD at HH.MM.SS": "2024-03-15 at 10.22.11",
    "YYYYMMDD_HHMMSS": "20240315_101112", "IMG_YYYYMMDD": "IMG_20240315",
}
SEPS = {"space": " ", "underscore": "_", "dash": "-"}
CASES = [(shape, sep) for shape in DATES for sep in SEPS]


def _name(shape: str, sep: str, ext: str = ".md") -> str:
    s = SEPS[sep]
    return f"{DATES[shape]}{s}Kickoff{s}Notes{ext}"


def _no_lead(name: str) -> bool:
    stem, ext = split_ext(name)
    return leading_date(stem) is None and not name_problems(name, ext)


@pytest.mark.parametrize("shape,sep", CASES)
def test_every_date_shape_is_detected_at_the_start(shape, sep):
    stem, _ext = split_ext(_name(shape, sep))
    if shape == "IMG_YYYYMMDD":       # a camera prefix, not a leading date: the prefix goes, the date stays as a suffix
        assert leading_date(stem) is None
    else:
        assert leading_date(stem) is not None, shape
        assert LEADING_DATE_RULE in name_problems(_name(shape, sep), "md")


@pytest.mark.parametrize("shape,sep", CASES)
def test_check_name_never_proposes_a_leading_date(shape, sep):
    n = _name(shape, sep)
    chk = check_name(n)
    new = chk.new or n
    assert _no_lead(new), (shape, sep, "proposal starts with a date")
    assert "Kickoff" in new and "Notes" in new
    assert "2024" in new                       # the date is kept (as a suffix), never dropped


@pytest.mark.parametrize("shape,sep", CASES)
def test_move_date_to_end_handles_every_shape(shape, sep):
    n = _name(shape, sep)
    out = move_date_to_end(n)
    assert _no_lead(out) and out.endswith(".md") and "2024" in out, (shape, sep, "moved")
    assert move_date_to_end(out) == out        # idempotent


def test_date_shape_details():
    assert check_name("15.03.2024 Weekly Sync.md").new == "Weekly Sync 2024-03-15.md"       # dots = day first -> ISO
    assert check_name("15-03-2024 Board Minutes.md").new == "Board Minutes 2024-03-15.md"   # day > 12 -> ISO
    assert check_name("03-15-2024 Budget.md").new == "Budget 2024-03-15.md"                 # month first -> ISO
    assert check_name("04-03-2024 Board Minutes.md").new == "Board Minutes 04-03-2024.md"   # ambiguous: kept as written
    assert check_name("2024-03-08 at 10.22.11 Sketch.png").new == "Sketch 2024-03-08 10.22.11.png"
    assert check_name("IMG_20240310 Beach Day.jpg").new == "Beach Day 2024-03-10.jpg"
    assert not check_name("1984 Novel.txt").bad                                              # a title, not a date
    assert not check_name("2024-03-01 Tax Notes.pdf", move_dates=False).bad                  # kept by choice


@pytest.mark.parametrize("title", ["2024-03-15 Minutes", "15.03.2024 Minutes", "20240315 Minutes", "2024-03 Minutes"])
def test_ai_titles_never_start_with_a_date(title):
    out = titled_name(title, check_name("IMG_0001.jpg"), "jpg")
    assert _no_lead(out) or not leading_date(split_ext(out)[0]), out


def _tree(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    for i, (shape, sep) in enumerate(CASES):
        p = root / "Shapes" / f"{i:02d}" / _name(shape, sep, ".txt")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"synthetic {i}")
    return root


@pytest.mark.parametrize("move_dates", [True, False])
def test_tidy_proposals_never_break_the_rule_and_finalise(tmp_path, move_dates):
    root = _tree(tmp_path)
    plan = tidy_scan(root, TidyConfig(move_dates=move_dates))
    plan.accept_all()
    assert plan.problem_items() == []
    for it in plan.items:
        if it.status == "accepted" and not it.deletes and not it.sensitive:
            assert leading_date(split_ext(it.name)[0]) is None, it.change
    plan.finalize()                              # no PlanProblem
    if not move_dates:                           # a rename that would keep a leading date is report-only, with a reason
        un = (plan.report or {}).get("unfixable") or []
        assert any("leading-date" in u.get("issues", []) and "report-only" in u.get("why", "") for u in un)


def test_identical_copies_with_leading_dates_get_a_date_suffix(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    plan = tidy_scan(root, TidyConfig(move_dates=True))
    ident = [i for i in plan.items if i.change == "identical" and not i.deletes]
    assert len(ident) == 2
    assert all(leading_date(split_ext(i.name)[0]) is None and "leading date moved" in (i.why_name + i.why_para) for i in ident)


def test_user_edits_are_validated_and_refused_with_a_leading_date(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    plan = tidy_scan(root, TidyConfig(move_dates=True))
    it = next(i for i in plan.items if i.kind != "dir" and not i.deletes and i.ext)
    for bad in ("2024-03-15 Edited", "15.03.2024 Edited", "20240315_101112 Edited", "2024-03-15 at 10.22.11 Edited",
                "2024_03_15_Edited", "03-15-2024-Edited"):
        bad = f"{bad}.{it.ext}"
        with pytest.raises(ValueError, match="no date at the start"):
            plan.edit(it.id, name=bad)
        assert _no_lead(move_date_to_end(bad))
    plan.edit(it.id, name=move_date_to_end(f"2024-03-15 Edited.{it.ext}"))
    assert it.name == f"Edited 2024-03-15.{it.ext}"


# ---------------------------------------------------------------- A) BEFORE / AFTER proof on the synthetic tree
def test_stale_1_6_6_plan_fails_with_a_plain_problem_and_is_fixed_in_place(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    assert ldt.stale_plan(root) == 2                    # the rows 1.6.6 saved (identical copies keeping a leading date)
    plan = review.ReviewPlan.load(root)
    with pytest.raises(review.PlanProblem) as ei:
        plan.finalize()
    pb = ei.value
    assert pb.row >= 1 and pb.total == len(plan.items) and pb.change == "identical copy" and LEADING_DATE_RULE in pb.rule
    assert f"Row {pb.row} of {pb.total}" in str(pb)
    for it in plan.problem_items():
        plan.fix_leading_date(it.id)
    assert plan.problem_items() == []
    plan.finalize()


@pytest.mark.skipif(not os.environ.get("DIRLUME_SRC_166"), reason="set DIRLUME_SRC_166 to a 1.6.6 source tree")
def test_before_1_6_6_fails_after_1_6_7_passes(tmp_path):
    code = ("import sys; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[3]);"
            "import leading_date_tree as l; from pathlib import Path; from dirlume.tidy import tidy_scan, TidyConfig;"
            "r = l.make_tree(Path(sys.argv[2])); p = tidy_scan(r, TidyConfig(move_dates=True)); p.accept_all()\n"
            "try:\n p.finalize(); print('OK')\nexcept ValueError: print('FAILED')")
    res = {}
    for tag, src in (("before", os.environ["DIRLUME_SRC_166"]), ("after", str(ROOT))):
        out = subprocess.run([sys.executable, "-c", code, src, str(tmp_path / tag), str(ROOT / "tools")],
                             capture_output=True, text=True, env={**os.environ, "OLLAMA_URL": "http://127.0.0.1:9"})
        res[tag] = out.stdout.strip().splitlines()[-1]
    assert res == {"before": "FAILED", "after": "OK"}


# ---------------------------------------------------------------- B) error dialog, problems filter, live '!', quick fixes
def test_error_text_names_the_item_plainly_and_quotes_no_contents(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    plan = review.ReviewPlan.load(root)
    with pytest.raises(review.PlanProblem) as ei:
        plan.finalize()
    text = ApplyChangesDialog.problem_text(plan, ei.value)
    assert f"row {ei.value.row} of {ei.value.total}" in text and "identical copy" in text and LEADING_DATE_RULE in text
    assert "Show the problem item" in text and "d moves the date to the end" in text
    for body in {b for b in ldt.FILES.values() if len(b) > 3}:
        assert body not in text                  # never file contents


@pytest.mark.asyncio
async def test_finalise_failure_show_problem_fix_and_finalise(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_plan_hash()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        dlg = app.screen
        await wait_for(pilot, lambda: dlg.focused is not None)          # 1.6.8: finalise runs in a worker
        assert dlg.focused is not None and dlg.focused.id == "problem"
        reason = str(dlg.query_one("#ap-reason", Static).render())
        assert "row 1 of 19" in reason and "identical copy" in reason and "rule broken" in reason
        assert dlg.query_one("#problem", Button).role == "primary"
        await pilot.click("#problem")
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        scr = app.screen
        assert scr.filter == "problems" and len(scr.order) == 2
        table = scr.query_one("#rv-table", DataTable)
        assert table.cursor_row == 0
        assert all(PROBLEM_MARK in str(table.get_row_at(r)[0]) for r in range(table.row_count))      # live '!'
        detail = "\n".join(str(w.render()) for w in scr.query(Static) if w.id and w.id.startswith("rv-d"))
        assert "problem" in detail and LEADING_DATE_RULE in detail
        assert not scr.query_one("#rv-fix-date", Button).disabled
        await pilot.press("d")                   # quick fix: date to the end
        await pilot.pause(0.2)
        assert PROBLEM_MARK not in str(table.get_row_at(0)[0])      # mark gone, row stays visible in the filter
        assert table.row_count == 2
        await pilot.press("down")
        await pilot.press("x")                   # the other quick fix: reject
        await pilot.pause(0.2)
        assert scr.plan.problem_items() == []
        await pilot.press("h")
        await wait_for(pilot, lambda: not isinstance(app.screen, (ReviewScreen, ApplyChangesDialog)) and app.screen is not app.main)
        assert review.ReviewPlan.load(root).hash


@pytest.mark.asyncio
async def test_problems_filter_is_reachable_by_cycling_f(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        seen = []
        for _ in range(8):
            await pilot.press("f")
            await pilot.pause(0.1)
            seen.append(app.screen.filter)
        assert "problems" in seen
        title = str(app.screen.query_one("#rv-title", Static).render())
        assert "2 problems" in title


@pytest.mark.asyncio
async def test_edit_dialog_validates_live_and_offers_move_date_to_end(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_review_problems()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        await pilot.press("e")
        await wait_for(pilot, lambda: isinstance(app.screen, EditItemDialog))
        dlg = app.screen
        msg = dlg.query_one("#edit-msg", Static)
        assert "⚠" in str(msg.render()) and not dlg.query_one("#e-date", Button).disabled      # shown on open
        name = dlg.query_one("#e-name", Input)
        name.value = "Fine Name.txt"
        await pilot.pause(0.2)
        assert "⚠" not in str(msg.render()) and dlg.query_one("#e-date", Button).disabled      # live
        name.value = "20240315_101112 Typed.txt"
        await pilot.pause(0.2)
        assert "⚠" in str(msg.render())
        await pilot.click("#e-date")
        await pilot.pause(0.2)
        assert _no_lead(name.value) and "Typed" in name.value
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        assert len(app.screen.plan.problem_items()) == 1


# ---------------------------------------------------------------- C) button roles and states
ROLE_EXAMPLES = {
    "primary": ["Start tidy scan", "Start deep scan", "Apply", "Apply…", "Accept all (A)", "Accept (a)", "Save", "Save + accept",
                "Use this strategy", "Finalise + hash (h)", "Show the problem item"],
    "neutral": ["Review proposals…", "Dry run", "Undo (u)", "Tidy instead (z)", "Build all proposals", "Date to end (d)",
                "Move date to end"],
    "dismiss": ["Close", "Cancel", "Close (esc)"],
    "danger": ["Undo all", "Reject (x)", "Delete permanently", "Move to Trash and delete"],
}


@pytest.mark.parametrize("role", list(ROLE_EXAMPLES))
def test_button_roles_follow_the_brief(role):
    for label in ROLE_EXAMPLES[role]:
        assert layout.button_role(label) == role, label
    variant = "primary" if role == "neutral" else "default"     # the label wins over the old variant (Dry run was primary)
    assert all(Button(lbl, variant=variant).role == role for lbl in ROLE_EXAMPLES[role])


def _all_button_sources():
    import inspect

    import dirlume.tui as t
    import dirlume.tui_partition as tp
    import dirlume.tui_review as tr
    import dirlume.tui_tidy as tt
    return {m.__name__: inspect.getsource(m) for m in (t, tp, tr, tt)}


def test_every_module_uses_the_role_button():
    import dirlume.tui as t
    import dirlume.tui_partition as tp
    import dirlume.tui_review as tr
    import dirlume.tui_tidy as tt
    for m in (t, tp, tr, tt):
        assert m.Button is layout.Button, m.__name__
    for name, src in _all_button_sources().items():
        assert "from textual.widgets import Button" not in src and "textual.widgets.Button" not in src, name


@pytest.mark.asyncio
async def test_every_button_on_every_screen_has_exactly_one_role(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    app = app_for(root)
    seen: dict[str, str] = {}

    def collect():
        for b in app.screen.query("Button"):
            roles = [c for c in b.classes if c.startswith("btn-")]
            assert len(roles) == 1 and isinstance(b, Button), (type(app.screen).__name__, str(b.label))
            seen[str(b.label)] = roles[0]
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        for act in ("scan_settings", "swap_settings", "pick_models", "paths", "deep_scan", "naming", "dupes", "rules",
                    "partition", "apply_changes", "tidy", "strategies", "review", "plan_hash"):
            try:
                await app.run_action(act)
                await wait_for(pilot, lambda: app.screen is not app.main, timeout=5)
            except Exception:
                continue
            await pilot.pause(0.3)
            collect()
            for _ in range(4):
                if app.screen is app.main:
                    break
                await pilot.press("escape")
                await pilot.pause(0.2)
    assert len(seen) >= 20
    assert seen.get("Reject (x)") == "btn-danger" and seen.get("Undo all") == "btn-danger"
    assert seen.get("Close") == "btn-dismiss" and seen.get("Cancel") == "btn-dismiss"
    assert seen.get("Show the problem item") == "btn-primary" and seen.get("Review proposals…") == "btn-neutral"




@pytest.mark.asyncio
async def test_hover_and_focus_differ_from_default_and_from_each_other(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        await app.run_action("apply_changes")
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        scr = app.screen
        for bid in ("review", "cancel"):
            b = scr.query_one(f"#{bid}", Button)
            if b.disabled:
                continue
            scr.set_focus(None)
            await pilot.hover("#ap-reason")
            await pilot.pause(0.2)
            default = (b.styles.background, b.styles.color, str(b.styles.text_style), b.styles.border_top)
            await pilot.hover(f"#{bid}")
            await pilot.pause(0.2)
            hover = (b.styles.background, b.styles.color, str(b.styles.text_style), b.styles.border_top)
            await pilot.hover("#ap-reason")
            b.focus()
            await pilot.pause(0.2)
            focus = (b.styles.background, b.styles.color, str(b.styles.text_style), b.styles.border_top)
            assert hover != default and focus != default and hover != focus, bid
            # 1.6.8: focus = accent border + bold underline, no reverse (reverse made white faces)
            # 2.0.0-a3 (template Decision 3): focus = the $primary border only, never bold
            assert "bold" not in focus[2] and "reverse" not in focus[2] and "bold" not in hover[2]
            assert focus[3] != default[3]


def test_colour_snapshot_only_button_roles_differ_from_1_6_2():
    v163.test_colour_declarations_unchanged_vs_1_6_2()
    v163.test_theme_variables_identical_vs_1_6_2()
    v163.test_layout_tcss_uses_tokens_and_holds_no_colours()
    from cssaudit import colour_decls, is_button_role_decl
    extra = [d for d in colour_decls() if is_button_role_decl(*d)]
    assert len(extra) >= 4 * 4 and all(d[0].startswith("Button.btn-") for d in extra)


# ---------------------------------------------------------------- frames stay clean
@pytest.mark.asyncio
async def test_problem_dialog_and_filtered_review_have_clean_frames(tmp_path):
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_plan_hash()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        await pilot.pause(0.3)
        txt = "\n".join(s.text.rstrip() for s in app.screen._compositor.render_strips())
        assert frame_scan.scan_text(txt) == []
        await pilot.click("#problem")
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        await pilot.pause(0.3)
        txt = "\n".join(s.text.rstrip() for s in app.screen._compositor.render_strips())
        assert frame_scan.scan_text(txt) == []
