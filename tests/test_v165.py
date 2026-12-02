"""1.6.5: review button row + Undo all, Apply changes… (counts, plan hash, dry run, apply, undo), View ▸ Review…,
qwen3.5:9b default + one-time model migration, identical = content only (SHA-256), boxed collapsible sections."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
import test_v163 as v163
from textual.app import App
from textual.widgets import Button, Checkbox, Static

from dirlume import __version__, dupes, identical, layout, modelpick, models
from dirlume import apply as applymod
from dirlume import review as reviewmod
from dirlume.layout import Section
from dirlume.scan import ScanConfig, scan
from dirlume.settings import DEFAULTS, Settings
from dirlume.tidy import tidy_scan
from dirlume.tui import ApplyChangesDialog
from dirlume.tui_review import REVIEW_BUTTONS, Confirm, ReviewScreen

ROOT = Path(__file__).resolve().parents[1]
wait_for = v163.wait_for


def test_version():
    assert __version__.startswith(("1.6.", "1.7.", "2.0."))
    assert "version = \"2.0.0-a4\"" in (ROOT / "pyproject.toml").read_text()


def test_colours_still_identical_vs_1_6_2():
    v163.test_colour_declarations_unchanged_vs_1_6_2()
    v163.test_theme_variables_identical_vs_1_6_2()
    v163.test_layout_tcss_uses_tokens_and_holds_no_colours()


# ---------------------------------------------------------------- synthetic tidy tree
@pytest.fixture
def ttree(tmp_path):
    root = tmp_path / "t"
    files = {"Notes/2024-03-01 Kickoff Notes.md": "kickoff", "Docs/Report FINAL (1).txt": "report", "Docs/my   file.txt": "mine",
             "Docs/c.txt": "gamma", "Docs/dup-one.txt": "same content here", "Other/dup-two.txt": "same content here"}
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    return root


def app_for(root):
    return v163.app_for(root)


def _plan(root):
    plan = tidy_scan(root)
    plan.save()
    return plan


# ---------------------------------------------------------------- identical = content only
def test_identical_is_content_only(tmp_path):
    root = tmp_path / "i"
    for rel, body in {"a/report.txt": "one", "b/report.txt": "two", "c/x.bin": "same bytes", "d/totally-other.dat": "same bytes",
                      "e/report.txt": "three"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    res = identical.scan(root)
    groups = [sorted(g.members) for g in res.groups]
    assert groups == [["c/x.bin", "d/totally-other.dat"]]            # different names, same content: grouped
    import hashlib
    assert res.groups[0].sha256 == hashlib.sha256(b"same bytes").hexdigest()
    tree = scan(root, ScanConfig())                                    # Tools ▸ Find duplicates uses the same rule
    dg = dupes.find_duplicates(tree)
    assert [sorted(g.rels) for g in dg] == [["c/x.bin", "d/totally-other.dat"]]
    assert dg[0].digest == hashlib.sha256(b"same bytes").hexdigest()
    assert identical.NOTE == "identical = same SHA-256 content"


def test_identical_same_size_different_content_not_grouped(tmp_path):
    root = tmp_path / "j"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir()
    (root / "a" / "same.txt").write_bytes(b"x" * 200_000 + b"A")
    (root / "b" / "same.txt").write_bytes(b"x" * 200_000 + b"B")       # same name, size, head; differs only at the end
    (root / "b" / "mid.txt").write_bytes(b"x" * 100_000 + b"C" + b"x" * 100_000)
    (root / "a" / "mid2.txt").write_bytes(b"x" * 100_000 + b"D" + b"x" * 100_000)   # same size + head + tail, differs mid
    assert identical.scan(root).groups == []
    assert dupes.find_duplicates(scan(root, ScanConfig())) == []


# ---------------------------------------------------------------- model default + migration
def test_qwen_is_the_default_everywhere():
    assert modelpick.APP_DEFAULT == "qwen3.5:9b" and modelpick.FALLBACKS[0] == "qwen3.5:9b"
    assert DEFAULTS["llm"]["model"] == "qwen3.5:9b" and DEFAULTS["deep"]["chat_model"] == "qwen3.5:9b"
    assert "deepseek" not in str(DEFAULTS)
    from dirlume.sysinfo import Memory
    G = 1024 ** 3
    ms = [models.ModelInfo(server="ollama", endpoint="", id="gemma3:12b", params_b=12, quant="Q4_K_M", size_bytes=7 * G),
          models.ModelInfo(server="ollama", endpoint="", id="qwen3.5:9b", params_b=9, quant="Q4_K_M", size_bytes=6 * G)]
    out = models.assess(ms, Memory(total=64 * G, available=48 * G, unified=True, source="test", gpu_budget=48 * G))
    assert [m.id for m in out if m.recommended] == ["qwen3.5:9b"]      # bigger gemma would win on size; the default wins


def tags(*names):
    return lambda url: {"models": [{"name": n} for n in names]}


def test_model_migration_runs_once_at_info(caplog):
    st = Settings()
    st.data["llm"].update({"provider": "ollama", "model": "deepseek-r1:8b"})
    st.data["deep"]["chat_model"] = "deepseek-r1:8b"
    st.data.setdefault("tidy", {})["chat_model"] = "gemma3:4b"          # installed: kept
    st.save()
    with caplog.at_level(logging.INFO, logger="dirlume"):
        lines = modelpick.migrate(st, fetch=tags("qwen3.5:9b", "gemma3:4b"))
    assert len(lines) == 2 and all("deepseek-r1:8b" in ln and "qwen3.5:9b" in ln for ln in lines)
    assert [r.levelno for r in caplog.records if "Model migration" in r.message] == [logging.INFO, logging.INFO]
    again = Settings()
    assert again.get("llm.model") == "qwen3.5:9b" and again.get("deep.chat_model") == "qwen3.5:9b"
    assert again.get("tidy.chat_model") == "gemma3:4b"
    assert again.get("migrations")[modelpick.MIGRATION_FLAG] is True
    again.data["llm"]["model"] = "deepseek-r1:8b"                         # chosen again later: never migrated twice
    assert modelpick.migrate(again, fetch=tags("qwen3.5:9b")) == []
    assert again.get("llm.model") == "deepseek-r1:8b"


def test_model_migration_waits_when_ollama_is_unreachable():
    st = Settings()
    st.data["llm"].update({"provider": "ollama", "model": "deepseek-r1:8b"})

    def down(url):
        raise OSError("connection refused")
    assert modelpick.migrate(st, fetch=down) == []
    assert st.get("llm.model") == "deepseek-r1:8b"
    assert not (st.get("migrations") or {}).get(modelpick.MIGRATION_FLAG)     # runs on a later start instead
    assert modelpick.migrate(st, fetch=tags("qwen3.5:9b")) and st.get("llm.model") == "qwen3.5:9b"


def test_model_migration_never_pulls(monkeypatch):
    seen = []
    st = Settings()
    st.data["llm"].update({"provider": "ollama", "model": "deepseek-r1:8b"})
    modelpick.migrate(st, fetch=lambda url: seen.append(url) or {"models": []})
    assert seen and all(u.endswith("/api/tags") for u in seen)


# ---------------------------------------------------------------- review buttons + Undo all
@pytest.mark.asyncio
async def test_review_buttons_one_row_and_keys_still_bound(ttree):
    _plan(ttree)
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        await pilot.pause(0.3)
        scr = app.screen
        ids = [b.id for b in scr.query("#rv-buttons Button")]
        assert ids == [i for i, _ in REVIEW_BUTTONS]
        btns = list(scr.query("#rv-buttons Button"))
        assert len({b.region.y for b in btns}) == 1 and all(b.region.height == layout.BTN_H for b in btns)
        close = scr.query_one("#close", Button)
        assert close.region.right == scr.query_one("#rv-buttons").content_region.right      # Close right-aligned
        keys = {b.key: b.action for b in scr._bindings.key_to_bindings and
                [x for v in scr._bindings.key_to_bindings.values() for x in v]}
        for k, act in (("a", "accept"), ("enter", "accept"), ("x", "reject"), ("u", "reset"), ("A", "accept_confident"),
                       ("h", "hash"), ("escape", "close")):
            assert keys.get(k) == act, k
        await pilot.press("a")
        await pilot.pause(0.2)
        assert scr.plan.counts()["accepted"] == 1
        await pilot.click("#rv-reject")
        await pilot.pause(0.2)
        assert scr.plan.counts()["rejected"] == 1
        assert "a/enter accept" not in str(scr.query_one("#rv-hint", Static).render())    # the key-hint line is gone


@pytest.mark.asyncio
async def test_undo_all_resets_after_confirm_and_U_restores(ttree):
    _plan(ttree)
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        scr = app.screen
        await pilot.pause(0.3)
        await pilot.press("a", "a", "x")
        await pilot.pause(0.2)
        n = scr.plan.counts()["accepted"]
        assert n == 2 and scr.plan.counts()["rejected"] == 1
        await pilot.click("#rv-undo-all")
        await wait_for(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.press("escape")                                   # cancelled: nothing changes
        await wait_for(pilot, lambda: app.screen is scr)
        assert scr.plan.counts()["accepted"] == n
        await pilot.click("#rv-undo-all")
        await wait_for(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.click("#ok")
        await wait_for(pilot, lambda: app.screen is scr)
        c = scr.plan.counts()
        assert c["accepted"] == 0 and c["rejected"] == 0 and c["pending"] == len(scr.plan.items)
        await pilot.press("U")
        await pilot.pause(0.2)
        assert scr.plan.counts()["accepted"] == n and scr.plan.counts()["rejected"] == 1


@pytest.mark.asyncio
async def test_review_header_says_identical_is_sha256(ttree):
    _plan(ttree)
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_review_duplicates()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        scr = app.screen
        assert scr.filter == "identical"
        assert identical.NOTE in str(scr.query_one("#rv-title", Static).render())
        assert all(scr.plan.item(i).change == "identical" for i in scr.order) and scr.order


# ---------------------------------------------------------------- menus
@pytest.mark.asyncio
async def test_menu_items_present(ttree):
    _plan(ttree)
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        menus = {m.title: m.items() for m in app.menus}
        acts = {t: [i.action for i in items] for t, items in menus.items()}
        assert "apply_changes" in acts["File"] and "apply_changes" in acts["Tools"]
        assert "review" in acts["View"] and "review_duplicates" in acts["View"]
        item = next(i for i in menus["File"] if i.action == "apply_changes")
        assert "nothing accepted" in item.label and not item.enabled()            # disabled, with the reason
        app.ws.review.accept_all()
        item = next(i for i in app.menus[0].items() if i.action == "apply_changes")
        assert "accepted" in item.label and item.enabled()
        app._render_hud()
        assert "ACCEPTED" in str(app.main.query_one("#hud", Static).render())


# ---------------------------------------------------------------- Apply changes…
@pytest.mark.asyncio
async def test_apply_dialog_disabled_when_nothing_accepted(ttree):
    _plan(ttree)
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_apply_changes()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        scr = app.screen
        assert "no change is accepted" in str(scr.query_one("#ap-reason").render())
        assert not scr.query("#apply") and scr.query_one("#cancel", Button)
        await pilot.press("escape")


@pytest.mark.asyncio
async def test_apply_changes_dry_run_then_apply_then_undo(ttree):
    plan = _plan(ttree)
    before = sorted(p.relative_to(ttree).as_posix() for p in ttree.rglob("*") if p.is_file() and ".dirlume" not in p.parts)
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        p = app._plan_quiet()
        p.accept_all()
        p.save()
        app.action_apply_changes()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        scr = app.screen
        counts = reviewmod.action_counts(p)
        assert sum(counts.values()) == p.counts()["accepted"] > 0
        assert counts["duplicates"] == 1                                           # → _Duplicates
        assert p.hash and p.hash in str(scr.query_one("#ap-hash").render())
        assert scr.query_one("#apply", Button).disabled                             # dry run first
        await pilot.click("#dry")
        await wait_for(pilot, lambda: not scr.query_one("#apply", Button).disabled)
        assert "Dry run OK" in str(scr.query_one("#ap-dry").render())
        assert "History ▸ Undo" in str(scr.query_one("#ap-undo").render())
        unchanged = sorted(x.relative_to(ttree).as_posix() for x in ttree.rglob("*") if x.is_file() and ".dirlume" not in x.parts)
        assert unchanged == before                                                  # the dry run changed nothing
        await pilot.click("#apply")
        from dirlume.tui_review import Confirm  # 1.6.8: apply asks to confirm
        await wait_for(pilot, lambda: isinstance(app.screen, Confirm))
        await pilot.click("#ok")
        await wait_for(pilot, lambda: bool(applymod.list_journals(ttree)), timeout=20)
        await wait_for(pilot, lambda: any(".dirlume" not in x.parts and "_Duplicates" in x.parts for x in ttree.rglob("*")))
        msg = applymod.undo(ttree)
        assert msg
        after = sorted(x.relative_to(ttree).as_posix() for x in ttree.rglob("*") if x.is_file() and ".dirlume" not in x.parts)
        assert after == before                                                      # undo restores the tree
    assert plan.root == app.ws.root


@pytest.mark.asyncio
async def test_permanent_delete_still_needs_the_typed_confirmation(ttree):
    from dirlume.tidy import TidyConfig
    from dirlume.tui import Prompt
    cfg = TidyConfig()
    cfg.identical = "permanent"
    plan = tidy_scan(ttree, cfg)
    plan.save()
    app = app_for(ttree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        p = app._plan_quiet()
        p.accept_all()
        assert reviewmod.permanent_count(p) == 1
        app.action_apply_changes()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        scr = app.screen
        assert scr.query_one("#ap-warn") and reviewmod.action_counts(p)["delete"] == 1
        assert "except the permanently deleted" in str(scr.query_one("#ap-undo").render())
        await pilot.click("#dry")
        await wait_for(pilot, lambda: not scr.query_one("#apply", Button).disabled)
        await pilot.click("#apply")
        await wait_for(pilot, lambda: isinstance(app.screen, Prompt))               # the typed confirmation, unchanged
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert not applymod.list_journals(ttree)                                    # nothing applied without it
        assert (ttree / "Other" / "dup-two.txt").exists() and (ttree / "Docs" / "dup-one.txt").exists()


# ---------------------------------------------------------------- boxed collapsible sections
class SecApp(App):
    CSS = layout.tcss() + "Section { border: round $primary 40%; }"

    def compose(self):
        yield Section("Options", Checkbox("one", id="c1"), Checkbox("two", id="c2"), id="open")
        yield Section("More", Checkbox("three", id="c3"), collapsed=True, id="shut")


@pytest.mark.asyncio
async def test_sections_are_rounded_boxes_title_in_border():
    app = SecApp()
    async with app.run_test(size=(60, 12)) as pilot:
        await pilot.pause()
        sec, shut = app.query_one("#open", Section), app.query_one("#shut", Section)
        assert sec.styles.border_top[0] == "round" and sec.styles.border_bottom[0] == "round"
        assert sec.border_title == "▾ Options" and shut.border_title == "▸ More"
        assert sec.region.height == 2 + 2                      # two rows + top/bottom border: no blank rows inside
        c1, c2 = app.query_one("#c1"), app.query_one("#c2")
        assert c1.region.y == sec.region.y + 1 and c2.region.y == c1.region.y + 1
        assert shut.region.height == 2 and shut.styles.border_bottom[0] == "round"   # 1.6.6: collapsed = closed 2-row box
        shut.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert not shut.collapsed and shut.region.height == 3 and shut.border_title == "▾ More"
        await pilot.click("#shut", offset=(4, 0))               # a click on the title row toggles
        await pilot.pause()
        assert shut.collapsed and shut.region.height == 2
        lines = "".join(seg.text for seg in app.screen._compositor.render_strips()[0])
        assert lines.startswith("╭─ ▾ Options") and lines.rstrip().endswith("╮")


@pytest.mark.asyncio
async def test_dialog_sections_have_no_inner_blank_rows(tmp_path):
    from dirlume.tui import ScanSettings
    from dirlume.tui_tidy import TidyDialog
    root = tmp_path / "s"
    (root / "a").mkdir(parents=True)
    (root / "a" / "x.txt").write_text("x")
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        for opener, cls in ((app.action_scan_settings, ScanSettings), (app.action_tidy, TidyDialog)):
            opener()
            await wait_for(pilot, lambda c=cls: isinstance(app.screen, c))
            await pilot.pause(0.3)
            for sec in app.screen.query(Section):
                if sec.collapsed:
                    assert sec.region.height == 2          # 1.6.6: closed two-row box
                    continue
                body = sec.query_one(".section-body")
                kids = [k for k in body.children if k.display]
                assert body.region.height == sum(k.outer_size.height for k in kids)
                assert sec.region.height == body.outer_size.height + 2       # border rows only, no blank rows
                ys = sorted({w.region.y for k in kids for w in [k, *k.query("*")] if w.region.height})
                assert ys == list(range(body.region.y, body.region.bottom)) # every row inside the box is used
            await pilot.press("escape")
            await pilot.pause(0.2)


@pytest.mark.asyncio
async def test_app_start_migrates_once_and_updates_the_status_bar(tmp_path, monkeypatch):
    from dirlume.llm import LLMConfig
    from dirlume.termgfx import Graphics
    from dirlume.tui import DirlumeApp
    from dirlume.workspace import Workspace
    root = tmp_path / "m"
    (root / "a").mkdir(parents=True)
    (root / "a" / "x.txt").write_text("x")
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.data["llm"].update({"provider": "ollama", "model": "deepseek-r1:8b"})
    st.save()
    calls = []
    monkeypatch.setattr(modelpick, "installed", lambda ep, fetch=None, fresh=False: (fresh and calls.append(ep)) or frozenset({"qwen3.5:9b"}))
    ws = Workspace(str(root))
    ws.llm = LLMConfig(provider="ollama", model="deepseek-r1:8b")
    app = DirlumeApp(ws, graphics=Graphics("braille", "test", None, (10, 20)), settings=st)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        assert app.ws.llm.model == "qwen3.5:9b" and app.hud_fields()["model"] == "qwen3.5:9b"
        mig = [e for e in app.ws.ops.log_entries if "Model migration" in e.msg]
        assert len(mig) == 1 and mig[0].level == "info" and "deepseek-r1:8b" in mig[0].msg
        assert not any("fallback" in e.msg for e in app.ws.ops.log_entries)
    assert st.get("migrations")[modelpick.MIGRATION_FLAG] is True and len(calls) == 1
    app2 = DirlumeApp(Workspace(str(root)), graphics=Graphics("braille", "test", None, (10, 20)), settings=Settings())
    async with app2.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app2.ws.tree is not None and app2.screen is app2.main)
    assert len(calls) == 1                                                  # once: no second listing, no second change
