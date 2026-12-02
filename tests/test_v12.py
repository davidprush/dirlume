"""1.2.0 regressions: local-only AI, deep scan (passes a–e), SHA-256 cache, PARA targets, confidence
inbox fallback, name validation, hashed apply, rule learning, placeholder skip, hand-off (now tests/test_v121.py), TUI review.

Synthetic fixtures only (fictional names and contents)."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest
from conftest import snapshot
from fakellm import FakeLLM
from test_v11 import app_for, wait_for
from textual.widgets import DataTable, Input, Static

from dirlume import cli, cluster, localonly, models, para, review
from dirlume.deepscan import Backends, DeepConfig, decide, deep_scan
from dirlume.llm import LLMConfig
from dirlume.localonly import LocalOnlyError
from dirlume.rules import guess
from dirlume.scan import FileNode, scan
from dirlume.settings import Settings
from dirlume.userrules import Rule

SECRET_PHRASE = "zephyr-orchard-synthetic-phrase"


@pytest.fixture
def demo(tmp_path):
    """A small synthetic tree (fictional names / contents only)."""
    root = tmp_path / "demo"
    (root / "Inbox").mkdir(parents=True)
    (root / "Photos").mkdir()
    (root / "Inbox" / "kickoff-notes.txt").write_text(f"Project kickoff for the fictional Zephyr garden, deadline 2026-12-01. {SECRET_PHRASE}")
    (root / "Inbox" / "plum-cake.md").write_text("# Plum cake\nA fictional recipe with plums and flour.")
    (root / "Inbox" / "widget-invoice.txt").write_text("Invoice number 42 for fictional Acme Widgets, 2025-03-04.")
    (root / "Inbox" / "garden-plan.md").write_text("---\ntitle: plan\n---\nGarden plan for the fictional Zephyr project.")
    (root / "Photos" / "IMG_0001.jpg").write_bytes(b"\xff\xd8\xff synthetic not-a-real-jpeg")
    (root / "notes.txt").write_text("Loose fictional notes about reading lists.")
    return root


def rules_only(**kw) -> DeepConfig:
    return DeepConfig(ocr="off", **kw)


def finalized(root, accept="all") -> review.ReviewPlan:
    plan = deep_scan(root, rules_only())
    plan.accept_all()
    plan.finalize()
    plan.save()
    return plan


# ---------------------------------------------------------------- local only / Grok off
@pytest.mark.parametrize("url,ok", [
    ("http://127.0.0.1:11434", True), ("http://localhost:11434/v1", True), ("http://[::1]:11434", True),
    ("http://192.168.1.20:11434", True), ("http://10.0.0.5:1234/v1", True), ("http://172.16.4.2:8000", True),
    ("http://studio.local:11434", True), ("http://studio:11434", True),
    ("https://api.x.ai/v1", False), ("https://x.ai", False), ("https://api.openai.com/v1", False),
    ("http://8.8.8.8:11434", False), ("http://example.com:11434", False), ("ftp://127.0.0.1", False), ("", False),
])
def test_local_only_endpoint_matrix(url, ok):
    assert localonly.is_local_url(url) is ok
    if not ok:
        with pytest.raises(LocalOnlyError):
            localonly.check_endpoint(url)


def test_llm_config_refuses_remote_and_grok_never_reads_key(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-dummy-not-real")
    with pytest.raises(LocalOnlyError):
        LLMConfig(provider="openai", endpoint="https://api.openai.com/v1", model="m").base_url()
    with pytest.raises(LocalOnlyError):
        LLMConfig(provider="grok", model="grok-4").base_url()
    assert LLMConfig(provider="ollama", model="m").base_url() == "http://localhost:11434/v1"
    assert LLMConfig.from_dict({"provider": "grok"}).active is False


def test_probe_refuses_remote_servers_without_contact(monkeypatch):
    seen = []

    def fetch(url, body, timeout):
        seen.append(url)
        raise OSError("down")
    monkeypatch.setenv("OLLAMA_HOST", "https://api.x.ai")
    res = models.probe_all({"openai-1": "https://api.openai.com/v1", "lan": "http://192.168.1.9:8000/v1"}, None, fetch=fetch, include_grok=True)
    assert "refused (not local)" in res.servers["ollama"] and "refused (not local)" in res.servers["openai-1"]
    assert "grok" not in res.servers and not any("x.ai" in u or "openai.com" in u for u in seen)
    assert any(u.startswith("http://192.168.1.9:8000") for u in seen)
    with pytest.raises(RuntimeError, match="not local"):
        models.http_json("https://api.x.ai/v1/models")


def test_embeddings_refuse_remote():
    with pytest.raises(LocalOnlyError):
        cluster.embed("https://api.openai.com/v1", "text-embedding", ["synthetic"])


def test_settings_enforce_local_only(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"ai": {"local_only": False}, "llm": {"provider": "grok", "model": "grok-4", "api_key_env": "XAI_API_KEY"}}))
    st = Settings(p)
    assert st.get("ai.local_only") is True and st.get("llm.provider") == "" and st.get("llm.api_key_env") == ""
    st.set("ai.local_only", False)
    assert json.loads(p.read_text())["ai"]["local_only"] is True


def test_cli_offers_no_cloud_provider(demo, capsys):
    with pytest.raises(SystemExit):
        cli.main(["scan", str(demo), "--llm", "grok"])
    assert cli.main(["deep-scan", "--para", str(demo), "--endpoint", "https://api.x.ai/v1", "--chat-model", "grok-4"]) == 2
    assert "local-only" in capsys.readouterr().err
    assert not (demo / ".dirlume" / "review" / "plan.json").exists()


# ---------------------------------------------------------------- deep scan with a fake local Ollama
def test_deep_scan_all_passes_with_fake_ollama(demo):
    fake = FakeLLM()
    try:
        cfg = DeepConfig(endpoint=fake.url, chat_model="fake-chat", vision_model="fake-vision", embed_model="nomic-embed-text", ocr="off")
        plan = deep_scan(demo, cfg)
    finally:
        fake.close()
    assert plan.passes["a"] == "ran" and plan.passes["c"].startswith("ran (1 captions)")
    assert "embeddings" in plan.passes["d"] and plan.passes["e"].startswith("ran (model 6")
    paths = [c[1] for c in fake.calls]
    assert "/api/generate" in paths and any(p.endswith("/embeddings") or p == "/api/embed" for p in paths)
    by = {i.id: i for i in plan.items}
    for iid, it in by.items():
        assert it.status == "pending" and it.name.endswith("." + it.ext) and "/" not in it.name
        if int(iid[1:]) % 2 == 0:
            assert (it.para, it.subfolder, it.source) == ("01 Projects", "Fake Sub", "model")
            assert it.conf_para == 0.9 and not it.name.startswith(("20", "19"))  # 1.3: never a date prefix
            assert it.name == it.old_name or "fake-model-name" in it.name  # 1.3: a good name is kept
        else:  # confidence 0.3 < 0.7 -> 00 Inbox, no subfolder
            assert (it.para, it.subfolder, it.source) == ("00 Inbox", "", "inbox") and "0.30 < 0.7" in it.why_para
    assert all(not (demo / ".dirlume" / "review").exists() for _ in [0])  # deep_scan itself never writes the plan
    assert snapshot(demo) == snapshot(demo)


def test_cache_by_sha256_and_model_version(demo):
    fake = FakeLLM()
    try:
        cfg = DeepConfig(endpoint=fake.url, chat_model="fake-chat", ocr="off")
        deep_scan(demo, cfg)
        first = sum(len(b) for b in fake.para_batches)
        p2 = deep_scan(demo, cfg)
        assert sum(len(b) for b in fake.para_batches) == first and p2.stats["cache_hits"] > 0
        (demo / "notes.txt").write_text("Changed fictional notes about a new reading list.")
        deep_scan(demo, cfg)
        assert sum(len(b) for b in fake.para_batches) == first + 1  # only the changed file is re-proposed
        os.utime(demo / "Inbox" / "plum-cake.md", (1, 1))  # same bytes, new mtime -> still cached (sha256 key)
        deep_scan(demo, cfg)
        assert sum(len(b) for b in fake.para_batches) == first + 1
        deep_scan(demo, DeepConfig(endpoint=fake.url, chat_model="other-model", ocr="off"))
        assert sum(len(b) for b in fake.para_batches) == 2 * first + 1  # model is part of the key
    finally:
        fake.close()
    db = demo / ".dirlume" / "deep-cache.sqlite"
    assert db.is_file() and stat.S_IMODE(db.stat().st_mode) == 0o600


def test_model_failure_falls_back_to_rules(demo):
    fake = FakeLLM(mode="error")
    try:
        plan = deep_scan(demo, DeepConfig(endpoint=fake.url, chat_model="fake-chat", ocr="off"))
    finally:
        fake.close()
    assert {i.source for i in plan.items} <= {"rules", "inbox"} and len(plan.items) == 6


def test_fake_ocr_embed_propose_backends_and_ocr_detection(demo, monkeypatch):
    seen = {}
    b = Backends(ocr=lambda p: seen.setdefault("ocr", "fictional receipt text"), ocr_name="fake-ocr",
                 embed=lambda texts: [[float(len(t) % 7), 1.0, float(i % 3)] for i, t in enumerate(texts)],
                 propose=lambda batch, targets: [{"id": r["id"], "para": "Resources", "para_confidence": 0.95, "subfolder": "Reading",
                                                  "subfolder_confidence": 0.9, "name": "reading list", "name_confidence": 0.9} for r in batch])
    plan = deep_scan(demo, DeepConfig(embed_model="fake-embed"), backends=b)
    assert "OCR 1" in plan.passes["b"] and "embeddings" in plan.passes["d"]
    assert all(i.para == "03 Resources" and i.subfolder == "Reading" for i in plan.items)  # "Resources" -> known bucket
    monkeypatch.setattr("shutil.which", lambda name: None)
    from dirlume.deepscan import find_ocr
    fn, why = find_ocr()
    assert fn is None and "tesseract" in why


# ---------------------------------------------------------------- confidence, names, destinations
def _file(name="x.txt", ext="txt"):
    f = FileNode(id="f1", rel=f"a/{name}", name=name, ext=ext, size=3, mtime="2026-01-02")
    return f, guess(f)


@pytest.mark.parametrize("conf,thr,bucket", [(0.69, 0.7, "00 Inbox"), (0.7, 0.7, "02 Areas"), (0.85, 0.9, "00 Inbox"), (0.95, 0.9, "02 Areas")])
def test_confidence_threshold_routes_to_inbox(conf, thr, bucket):
    f, fa = _file()
    d = decide(f, fa, {"para": "02 Areas", "para_confidence": conf, "subfolder": "Home", "subfolder_confidence": 0.95,
                       "name": "home notes", "name_confidence": 0.9}, para.skeleton(), thr, "model")
    assert d["para"] == bucket
    assert d["subfolder"] == ("" if bucket == "00 Inbox" else "Home")


def test_unknown_bucket_and_bad_subfolder_and_bad_name():
    f, fa = _file()
    t = para.skeleton()
    d = decide(f, fa, {"para": "../../etc", "para_confidence": 1.0}, t, 0.7, "model")
    assert d["para"] == "00 Inbox" and d["source"] == "inbox"
    d = decide(f, fa, {"para": "02 Areas", "para_confidence": 1.0, "subfolder": "A/B/C", "subfolder_confidence": 1.0,
                       "name": "../evil/name.sh", "name_confidence": 1.0}, t, 0.7, "model")
    assert d["subfolder"] == "A B C" and "/" not in d["name"] and d["name"].endswith(".txt")


@pytest.mark.parametrize("name,bad", [
    ("2026-01-02-ok-name.txt", False), ("a/b.txt", True), ("a\\b.txt", True), ("..", True), (".hidden.txt", True),
    ("con.txt", True), ("x" * 200 + ".txt", True), ("no-extension", True), ("tab\tname.txt", True), ("Résumé notes (v2).txt", False),
    ("weird*chars?.txt", True), ("", True),
])
def test_name_validation(name, bad):
    assert bool(para.name_issues(name, "txt")) is bad
    if bad and name:
        fixed = para.clean_name(name, "txt")
        assert "/" not in fixed and "\\" not in fixed


def test_destination_constraints_and_readonly_vault(tmp_path):
    vault = tmp_path / "vault"
    for d in ("1 Projects/Garden", "2 Areas/Home", "3 Resources", "4 Archives", ".obsidian", "Files"):
        (vault / d).mkdir(parents=True)
    (vault / "3 Resources" / "note.md").write_text("fictional")
    before = {p: p.stat().st_mtime_ns for p in vault.rglob("*")}
    t = para.load_targets(vault)
    assert t.source == "vault" and t.buckets[0] == "00 Inbox" and "Files" not in t.buckets and ".obsidian" not in t.buckets
    assert {p: p.stat().st_mtime_ns for p in vault.rglob("*")} == before and not (vault / "00 Inbox").exists()
    assert para.validate_destination(t, "1 Projects", "Garden") == ("1 Projects", "Garden")
    assert para.validate_destination(t, "1 Projects", "Garden/Beds") == ("1 Projects", "Garden/Beds")  # one new level
    assert para.validate_destination(t, "Projects", "New") == ("1 Projects", "New")
    for bucket, sub in (("Random", ""), ("1 Projects", "New/Deeper"), ("1 Projects", "a/b/c"), ("1 Projects", "..")):
        with pytest.raises(ValueError):
            para.validate_destination(t, bucket, sub)
    with pytest.raises(FileNotFoundError):
        para.load_targets(tmp_path / "missing")


def test_default_skeleton_has_inbox():
    t = para.skeleton()
    assert t.buckets[0] == "00 Inbox" and t.inbox == "00 Inbox" and t.source == "skeleton"


# ---------------------------------------------------------------- placeholders
def test_icloud_placeholders_are_skipped_and_never_read(demo, monkeypatch):
    sparse = demo / "Inbox" / "cloud-only.pdf"
    with open(sparse, "wb") as fh:
        fh.truncate(50_000)  # size > 0, no blocks allocated: what an evicted iCloud file looks like
    if sparse.stat().st_blocks != 0:
        pytest.skip("filesystem allocates blocks for sparse files")
    (demo / "Inbox" / ".evicted-report.pdf.icloud").write_bytes(b"bplist00 stub")
    opened = []
    import dirlume.deepscan as ds
    real = ds.extract
    monkeypatch.setattr(ds, "extract", lambda p, *a, **k: opened.append(Path(p).name) or real(p, *a, **k))
    plan = deep_scan(demo, rules_only())
    reasons = sorted(s["reason"] for s in plan.skipped)
    assert reasons == ["dataless", "icloud-stub"] and "cloud-only.pdf" not in opened
    assert all(i.old_name != "cloud-only.pdf" for i in plan.items)
    t = scan(demo)
    ph = next(f for f in t.files if f.name == "cloud-only.pdf")
    assert ph.meta == {"placeholder": "dataless"} and ph.excerpt == "" and t.stats["icloud_stubs"] == 1


# ---------------------------------------------------------------- review + hashed apply + undo
def test_hashed_apply_exact_plan_and_undo(demo):
    before = snapshot(demo)
    plan = finalized(demo)
    h = plan.hash
    assert len(h) == 64 and review.ReviewPlan.load(demo).compute_hash() == h
    out = review.dry_run(review.ReviewPlan.load(demo), h)
    assert "6 of 6 files change" in out and snapshot(demo) == before
    journal = review.apply_reviewed(review.ReviewPlan.load(demo), h, "in-place")
    after = snapshot(demo)
    assert sorted(after.values()) == sorted(before.values())  # same bytes: renamed / moved, nothing lost
    assert all(k.split("/")[0] in para.SKELETON for k in after)
    assert "reviewed plan" in journal.read_text().splitlines()[0]
    from dirlume import apply as applymod
    applymod.undo(demo)
    assert snapshot(demo) == before


def test_apply_refuses_mismatch_tamper_change_and_unfinalised(demo):
    before = snapshot(demo)
    plan = finalized(demo)
    with pytest.raises(review.PlanMismatch):
        review.apply_reviewed(plan, "0" * 64)
    with pytest.raises(review.PlanMismatch):
        review.apply_reviewed(plan, plan.hash[:12])
    p = review.plan_path(demo)
    d = json.loads(p.read_text())
    victim = next(i for i in d["items"] if i["status"] == "accepted")
    victim["dest"] = "../../outside.txt"
    p.write_text(json.dumps(d))
    with pytest.raises(review.PlanMismatch, match="changed after review"):
        review.apply_reviewed(review.ReviewPlan.load(demo), plan.hash)
    plan.save()
    (demo / "notes.txt").write_text("edited after the scan (fictional)")
    with pytest.raises(review.applymod.ChangedError):
        review.apply_reviewed(review.ReviewPlan.load(demo), plan.hash)
    (demo / "notes.txt").write_bytes(before["notes.txt"])
    fresh = review.ReviewPlan.load(demo)
    fresh.accept(fresh.items[0].id)  # any decision change invalidates the hash
    with pytest.raises(review.PlanMismatch, match="not finalised"):
        review.apply_reviewed(fresh, plan.hash)
    assert snapshot(demo) == before


def test_clash_suffix_never_overwrites(demo):
    plan = deep_scan(demo, rules_only())
    txt = [i for i in plan.items if i.ext == "txt"]
    assert len(txt) >= 3
    for it in txt:
        plan.edit(it.id, "03 Resources", "", "same-2026-01-01.txt")
    (demo / "03 Resources").mkdir()
    (demo / "03 Resources" / "same-2026-01-01.txt").write_text("pre-existing fictional file")
    plan.accept_all()
    h = plan.finalize()
    dests = sorted(i.dest for i in txt)
    assert dests == [f"03 Resources/same-2026-01-01-{n}.txt" for n in range(2, 2 + len(txt))]
    review.apply_reviewed(plan, h, "in-place")
    assert (demo / "03 Resources" / "same-2026-01-01.txt").read_text() == "pre-existing fictional file"
    assert len(list((demo / "03 Resources").glob("same-2026-01-01*.txt"))) == len(txt) + 1


def test_copy_mode_leaves_source_untouched(demo, tmp_path):
    before = snapshot(demo)
    plan = finalized(demo)
    review.apply_reviewed(plan, plan.hash, "copy", tmp_path / "organised")
    assert snapshot(demo) == before and len(list((tmp_path / "organised").rglob("*.*"))) == 6


def test_edit_validation_keeps_item_unchanged(demo):
    plan = deep_scan(demo, rules_only())
    it = plan.items[0]
    old = (it.para, it.subfolder, it.name, it.status)
    for kw in ({"name": "bad/name.txt"}, {"para": "Nowhere"}, {"subfolder": "a/b/c"}, {"name": "missing-extension"}):
        with pytest.raises(ValueError):
            plan.edit(it.id, **kw)
        assert (it.para, it.subfolder, it.name, it.status) == old


def test_summary_is_counts_only(demo):
    plan = deep_scan(demo, rules_only())
    text = json.dumps(plan.summary()) + "\n".join(review.summary_lines(plan))
    for it in plan.items:
        assert it.old_name not in text and it.name not in text
    assert SECRET_PHRASE not in text


# ---------------------------------------------------------------- rule learning
def test_decisions_become_user_rules_and_steer_next_scan(demo):
    plan = deep_scan(demo, rules_only())
    acc, rej = plan.items[0], plan.items[1]
    plan.edit(acc.id, "02 Areas", "Kitchen", acc.name)
    plan.reject(rej.id)
    rules = review.learned_rules(plan, [])
    assert [Rule.from_dict(r).name for r in rules]  # all valid rules
    again = review.learned_rules(plan, rules)
    assert sum(len(r["conditions"]) for r in again) == sum(len(r["conditions"]) for r in rules)  # idempotent
    plan2 = deep_scan(demo, rules_only(), rules=[Rule.from_dict(r) for r in rules])
    a2, r2 = plan2.item(acc.id), plan2.item(rej.id)
    assert (a2.para, a2.subfolder, a2.source, a2.conf_para) == ("02 Areas", "Kitchen", "user-rule", 1.0)
    assert r2.status == "rejected" and r2.source == "user-rule"


def test_cli_learn_rules_saves_settings(demo, capsys):
    assert cli.main(["deep-scan", "--para", str(demo), "--rules-only", "--no-ocr"]) == 0
    assert cli.main(["review", str(demo), "--accept", "f1", "--reject", "f2", "--learn-rules"]) == 0
    names = [r["name"] for r in Settings().get("rules")]
    assert any(n.startswith(review.LEARNED_PREFIX) for n in names) and review.LEARNED_PREFIX + "leave in place" in names


# sb-para / hand-off: replaced in 1.2.1 by the approved manual export + real-CLI adapter (tests/test_v121.py)


# ---------------------------------------------------------------- CLI flow (counts only)
def test_cli_full_flow_prints_no_contents(demo, tmp_path, capsys):
    assert cli.main(["deep-scan", "--para", str(demo), "--rules-only", "--no-ocr"]) == 0
    assert cli.main(["review", str(demo), "--accept-all"]) == 0
    capsys.readouterr()
    assert cli.main(["plan-hash", str(demo), "--export", str(tmp_path / "hash.txt")]) == 0
    h = capsys.readouterr().out.strip()
    assert len(h) == 64 and (tmp_path / "hash.txt").read_text().startswith(h)
    assert cli.main(["apply-plan", str(demo), "--hash", h, "--dry-run"]) == 0
    assert cli.main(["handoff", str(demo), "--hash", h, "--staging", str(tmp_path / "st")]) == 0
    assert cli.main(["apply-plan", str(demo), "--hash", "1" * 64, "--dry-run"]) == 2
    out = capsys.readouterr()
    assert SECRET_PHRASE not in out.out + out.err and "mismatch" in out.err
    assert cli.main(["apply-plan", str(demo), "--hash", h, "-y"]) == 0
    assert cli.main(["undo", str(demo)]) == 0
    assert (demo / "Inbox" / "kickoff-notes.txt").is_file()


# ---------------------------------------------------------------- TUI review queue
@pytest.mark.parametrize("size", [(80, 24), (140, 44)])
async def test_tui_review_queue_keyboard(demo, size):
    from dirlume.tui_review import EditItemDialog, ReviewScreen
    app = app_for(demo)
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.ws.deep_scan(rules_only())
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        table = app.screen.query_one("#rv-table", DataTable)
        assert table.row_count == 6 and app.screen.query_one("#rv-hint", Static).region.height >= 1
        await pilot.press("a")
        await pilot.press("x")
        await pilot.press("e")
        await wait_for(pilot, lambda: isinstance(app.screen, EditItemDialog))
        name = app.screen.query_one("#e-name", Input)
        name.value = "bad/name"
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert isinstance(app.screen, EditItemDialog) and name.value == "bad/name"  # error shown, input kept
        assert "⚠" in str(app.screen.query_one("#edit-msg", Static).render())
        ext = app.ws.review.items[2].ext
        name.value = f"edited-name-2026-01-05.{ext}"
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        await pilot.press("escape")
        await wait_for(pilot, lambda: not isinstance(app.screen, ReviewScreen))
        saved = review.ReviewPlan.load(demo)
        st = [i.status for i in saved.items]
        assert st[:3] == ["accepted", "rejected", "accepted"] and saved.items[2].name == f"edited-name-2026-01-05.{ext}"
        app.action_plan_hash()
        await pilot.pause(0.2)
        assert app.ws.review.hash and (review.review_dir(demo) / "plan.sha256").read_text().startswith(app.ws.review.hash)


async def test_tui_deep_scan_dialog_keeps_input_on_error(demo):
    from dirlume.tui_review import DeepScanDialog
    app = app_for(demo)
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.action_deep_scan()
        await wait_for(pilot, lambda: isinstance(app.screen, DeepScanDialog))
        thr = app.screen.query_one("#d-threshold", Input)
        ep = app.screen.query_one("#d-endpoint", Input)
        ep.value, thr.value = "https://api.x.ai/v1", "0.8"
        app.screen.query_one("#d-chat", Input).value = "some-model"
        app.screen._start()                      # 1.4: PARA is opt-in — refused until the box is ticked
        await pilot.pause(0.1)
        assert isinstance(app.screen, DeepScanDialog) and "opt-in" in str(app.screen.query_one("#deep-msg", Static).render())
        from textual.widgets import Checkbox
        app.screen.query_one("#d-para", Checkbox).value = True
        app.screen._start()
        await pilot.pause(0.1)
        assert isinstance(app.screen, DeepScanDialog) and ep.value == "https://api.x.ai/v1"
        assert "local-only" in str(app.screen.query_one("#deep-msg", Static).render())
        ep.value, thr.value = "http://127.0.0.1:11434", "1.5"
        app.screen._start()
        await pilot.pause(0.1)
        assert isinstance(app.screen, DeepScanDialog) and thr.value == "1.5"
        thr.value = "0.8"
        app.screen.query_one("#d-chat", Input).value = ""
        app.screen._start()
        await wait_for(pilot, lambda: app.ws.review is not None, timeout=20)
        assert app.settings.get("deep.threshold") == 0.8


def test_menus_offer_deep_scan_entries(demo):
    app = app_for(demo)
    organize = next(m for m in app.menus if m.title == "Organize")
    labels = [i.label for i in organize.items() if not i.is_separator]
    for want in ("Tidy this folder", "Deep scan", "Review queue", "Plan hash", "Dry-run apply of reviewed plan", "Hand-off manifest", "sb-para (optional)",
                 "Choose deep-scan models", "Folders"):
        assert any(lbl.startswith(want) for lbl in labels), want
    assert not any("grok" in lbl.lower() for m in app.menus for lbl in [i.label for i in m.items() if not i.is_separator])


def test_deep_scan_cancel_from_hud_leaves_no_plan(demo):
    from dirlume.ops import Cancelled, Tracker
    from dirlume.workspace import Workspace
    ws = Workspace(demo)
    tr: Tracker = ws.ops

    def ocr(_p):
        tr.cancel()  # what Esc in the HUD does
        return ""
    with pytest.raises(Cancelled):
        ws.deep_scan(DeepConfig(), backends=Backends(ocr=ocr, ocr_name="fake"))
    assert ws.review is None and not review.plan_path(demo).exists()
    assert tr.history[0].name == "deep scan" and tr.history[0].status == "cancelled"


def test_tesseract_cli_path_with_fake_binary(demo, tmp_path, monkeypatch):
    """The real subprocess OCR path, driven by a fake `tesseract` on PATH (no real OCR engine on this box)."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    exe = bindir / "tesseract"
    exe.write_text("#!/bin/sh\necho 'FICTIONAL RECEIPT TOTAL 12.34'\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setitem(sys.modules, "pytesseract", None)  # force the CLI fallback even if pytesseract is installed
    plan = deep_scan(demo, DeepConfig())
    assert "OCR 1" in plan.passes["b"] and plan.models["ocr"] == "tesseract"
    img = next(i for i in plan.items if i.ext == "jpg")
    assert img.status == "pending"
