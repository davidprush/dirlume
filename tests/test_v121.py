"""1.2.1 regressions: thinking-model proposals (the `model 0` root cause), visible zero-proposal warnings,
timeouts and batch splitting, RAM-safe model choices, project-folder integrity, user-entered paths,
the approved manual hand-off, and the sb-para adapter on its real CLI (fake executable only).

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
from textual.widgets import DataTable, Select, Static

from dirlume import cli, handoff, models, para, paths, review, sbpara, sysinfo
from dirlume.deepscan import DeepConfig, deep_scan
from dirlume.llm import extract_json, strip_thinking
from dirlume.projects import classify, detect_units, unit_digest
from dirlume.settings import Settings

SECRET = "quokka-lantern-synthetic-phrase"
GiB = 1024 ** 3


@pytest.fixture
def demo(tmp_path):
    root = tmp_path / "demo"
    (root / "Inbox").mkdir(parents=True)
    (root / "Inbox" / "kickoff-notes.txt").write_text(f"Kickoff for the fictional Quokka garden, deadline 2026-12-01. {SECRET}")
    (root / "Inbox" / "plum-cake.md").write_text("# Plum cake\nA fictional recipe.")
    (root / "Inbox" / "widget-invoice.txt").write_text("Invoice 42 for fictional Acme Widgets, 2025-03-04.")
    (root / "notes.md").write_text("---\ntitle: notes\n---\nLoose fictional notes.")
    return root


def with_projects(root: Path) -> Path:
    code = root / "Dev" / "toy-app"
    (code / ".git").mkdir(parents=True)
    (code / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (code / "pyproject.toml").write_text("[project]\nname='toy'\n")
    (code / "src").mkdir()
    for n in ("main.py", "util.py", "cli.py"):
        (code / "src" / n).write_text("print('fictional')\n")
    (code / "README.md").write_text("# Toy app\nA fictional demo project.")
    (code / "vendor" / "inner-lib").mkdir(parents=True)          # nested project travels with its parent
    (code / "vendor" / "inner-lib" / "package.json").write_text("{}")
    paper = root / "Reading" / "soil-paper"
    paper.mkdir(parents=True)
    (paper / "paper.tex").write_text("\\documentclass{article}")
    (paper / "refs.bib").write_text("@article{x}")
    for n in ("a.pdf", "b.pdf", "notes.md"):
        (paper / n).write_bytes(b"%PDF-1.4 fictional" if n.endswith(".pdf") else b"# notes")
    mixed = root / "Misc" / "odd-bundle"
    mixed.mkdir(parents=True)
    (mixed / "package.json").write_text("{}")
    for n in ("one.pdf", "two.docx", "three.pdf", "four.jpg"):
        (mixed / n).write_bytes(b"fictional bytes")
    return root


def rules_cfg(**kw) -> DeepConfig:
    return DeepConfig(ocr="off", **kw)


def finalized(root, cfg=None) -> review.ReviewPlan:
    plan = deep_scan(root, cfg or rules_cfg())
    plan.accept_all()
    plan.finalize()
    plan.save()
    return plan


# ---------------------------------------------------------------- 1) thinking output -> JSON
@pytest.mark.parametrize("text", [
    '<think>maybe {"files": []} hmm</think>\n{"files":[{"id":"f1"}]}',
    'Thinking...\nlong {"files": []}\n...done thinking.\n\n{"files":[{"id":"f1"}]}',
    '<thinking>x</thinking>```json\n{"files":[{"id":"f1"}]}\n```',
    '</think>{"files":[{"id":"f1"}]}',
    '<|channel|>analysis I think<|end|>{"files":[{"id":"f1"}]}',
    '[{"id":"f1"}]',
    '{"id":"f1","para":"x"}',
    'Sure: {"note": 1} and {"files":[{"id":"f1"}]}',
])
def test_extract_json_handles_thinking_wrappers(text):
    assert extract_json(text, "files")["files"][0]["id"] == "f1"


def test_unclosed_think_block_is_a_clear_error():
    assert strip_thinking("<think>still thinking {\"files\": []}") == ""
    with pytest.raises(RuntimeError, match="thinking"):
        extract_json("<think>never finished", "files")


def deep_with(fake: FakeLLM, root, **kw):
    return deep_scan(root, DeepConfig(endpoint=fake.url, chat_model="fake-chat", ocr="off", timeout=kw.pop("timeout", 10), **kw))


@pytest.mark.parametrize("mode,api", [("ok", "auto"), ("think", "auto"), ("cliwrap", "auto"), ("think", "openai"),
                                      ("thinkonly", "auto"), ("nothinkflag", "auto"), ("native404", "auto")])
def test_thinking_models_now_produce_model_proposals(demo, mode, api):
    fake = FakeLLM(mode)
    try:
        plan = deep_with(fake, demo, api=api)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 4, plan.passes["e"]
    assert "model 4" in plan.passes["e"] and not plan.warnings
    assert sum(1 for i in plan.items if i.source in ("model", "inbox")) == 4
    native = [b for b in fake.bodies if b["path"] == "/api/chat"]
    if api == "auto" and mode not in ("native404",):
        assert native and native[-1]["format"] == "json" and native[-1]["stream"] is False
        assert native[-1]["options"]["temperature"] == 0 and native[-1]["options"]["num_predict"] > 0
        if mode != "nothinkflag":
            assert native[-1]["think"] is False
    if mode == "native404" or api == "openai":
        assert any(b["path"].endswith("/chat/completions") for b in fake.bodies)


def test_zero_proposals_is_a_visible_warning_and_strict_fails(demo, capsys):
    fake = FakeLLM("empty")
    try:
        plan = deep_with(fake, demo)
        assert plan.stats["model_ok"] == 0 and plan.warnings and "NO usable proposals" in plan.warnings[0]
        assert review.summary_lines(plan)[0].startswith("WARNING:")
        rc = cli.main(["deep-scan", "--para", str(demo), "--endpoint", fake.url, "--chat-model", "fake-chat", "--no-ocr", "--strict-model"])
    finally:
        fake.close()
    out = capsys.readouterr()
    assert rc == 3 and "WARNING:" in out.out and "STRICT" in out.err and SECRET not in out.out + out.err
    saved = review.ReviewPlan.load(demo)
    assert saved.warnings  # persisted with the plan


def test_timeout_splits_batches_and_still_uses_the_model(demo):
    fake = FakeLLM("slowbig", delay=1.5)
    try:
        plan = deep_with(fake, demo, timeout=0.6, batch=4)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 4 and not plan.warnings  # 4 -> 2+2 -> 1+1+1+1


def test_model_that_never_answers_stops_early_with_warning(demo):
    fake = FakeLLM("slow", delay=1.0)
    try:
        plan = deep_with(fake, demo, timeout=0.3, batch=1)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 0 and plan.warnings and "no answer within" in plan.warnings[0]
    assert len([b for b in fake.bodies if b["path"] == "/api/chat"]) <= 3


def test_server_error_falls_back_with_warning(demo):
    fake = FakeLLM("error")
    try:
        plan = deep_with(fake, demo)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 0 and plan.warnings and all(i.source in ("rules", "inbox") for i in plan.items)


# ---------------------------------------------------------------- timeouts + RAM-safe choices
@pytest.mark.parametrize("value,want", [(30, 60), (60, 60), (90, 60), (120, 180), (180, 180), (250, 300), (400, 300), (450, 600),
                                        (500, 600), (5000, 600), ("junk", 300), (None, 300), (-1, 300)])
def test_snap_timeout(value, want):
    assert models.snap_timeout(value) == want


def test_settings_snap_timeouts(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"deep": {"timeout": 181}, "sbpara": {"timeout": 1000, "args": ["--manifest", "{manifest}"]}}))
    st = Settings(p)
    assert st.get("deep.timeout") == 180.0 and st.get("sbpara.timeout") == 600
    assert st.get("sbpara.args") == {}  # 1.2.0's guessed flags are dropped
    assert st.get("handoff.vault") == "" and st.get("handoff.files_dir") == "" and st.get("handoff.staging") == ""


def _models():
    mem = sysinfo.Memory(total=16 * GiB, available=10 * GiB, unified=True, source="t", gpu_budget=11 * GiB)
    ms = [models.ModelInfo("ollama", "http://127.0.0.1:11434/v1", "small-vl:4b", params_b=4, quant="Q4_K_M", vision=True),
          models.ModelInfo("ollama", "http://127.0.0.1:11434/v1", "thinker:8b", params_b=8, quant="Q4_K_M", thinking=True),
          models.ModelInfo("ollama", "http://127.0.0.1:11434/v1", "giant:70b", params_b=70, quant="Q4_K_M"),
          models.ModelInfo("ollama", "http://127.0.0.1:11434/v1", "nomic-embed-text", params_b=0.137, quant="F16", kind="embedding")]
    models.assess(ms, mem)
    return models.Probe(models=ms, servers={"ollama": "ok"}, memory=mem)


def test_choices_hide_oversized_and_check_refuses_them():
    pr = _models()
    assert [m.id for m in models.choices(pr.models, "chat")] == ["thinker:8b", "small-vl:4b"] or \
        {m.id for m in models.choices(pr.models, "chat")} == {"thinker:8b", "small-vl:4b"}
    assert [m.id for m in models.choices(pr.models, "vision")] == ["small-vl:4b"]
    assert [m.id for m in models.choices(pr.models, "embed")] == ["nomic-embed-text"]
    assert "1 model hidden" in models.hidden_summary(pr.models)
    with pytest.raises(models.ModelTooBig):
        models.check_choice(pr, "giant:70b")
    with pytest.raises(ValueError, match="image"):
        models.check_choice(pr, "thinker:8b", "vision")
    assert models.check_choice(pr, "unknown-model") is None
    assert "thinking turned off" in models.friendly(next(m for m in pr.models if m.thinking))


def test_ollama_capabilities_parsed():
    def fetch(url, body=None, timeout=2.0):
        if url.endswith("/api/tags"):
            return {"models": [{"name": "seer:9b", "size": 6 * 10 ** 9, "details": {"parameter_size": "9B"}}]}
        if url.endswith("/api/show"):
            return {"model_info": {}, "capabilities": ["completion", "vision", "thinking"]}
        return {"models": []}
    m = models.probe_ollama("http://127.0.0.1:11434", fetch)[0]
    assert m.vision and m.thinking and m.kind == "chat"


def test_cli_refuses_too_big_model(demo, monkeypatch, capsys):
    monkeypatch.setattr(models, "probe_endpoint", lambda url, mem=None, **k: _models())
    rc = cli.main(["deep-scan", "--para", str(demo), "--chat-model", "giant:70b", "--no-ocr"])
    assert rc == 2 and "too big" in capsys.readouterr().err
    assert not review.plan_path(demo).exists()


async def test_model_picker_offers_only_safe_models_and_same_as_chat(demo):
    from dirlume.tui_review import SAME_AS_CHAT, ModelPickerDialog
    app = app_for(demo)
    got = {}
    async with app.run_test(size=(100, 36)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.push_screen(ModelPickerDialog("http://127.0.0.1:11434", "small-vl:4b", "small-vl:4b", "", 180, probe=_models()),
                        lambda r: got.update(r or {}))
        await pilot.pause()
        scr = app.screen
        chat_opts = [v for _l, v in scr.query_one("#mp-chat", Select)._options if isinstance(v, str)]
        assert "giant:70b" not in chat_opts and "small-vl:4b" in chat_opts
        vis = scr.query_one("#mp-vision", Select)
        assert vis.value == SAME_AS_CHAT
        assert "hidden" in str(scr.query_one("#mp-status", Static).render())
        scr.query_one("#mp-embed", Select).value = "nomic-embed-text"
        scr._ok()
        await pilot.pause()
    assert got == {"chat": "small-vl:4b", "vision": "small-vl:4b", "embed": "nomic-embed-text", "timeout": 180}


# ---------------------------------------------------------------- 3) project folders stay whole
def test_detect_units_outermost_and_kinds(tmp_path):
    root = with_projects(tmp_path / "r")
    units = {u.rel: u for u in detect_units(root)}
    assert set(units) == {"Dev/toy-app", "Reading/soil-paper", "Misc/odd-bundle"}
    assert units["Dev/toy-app"].kind == "code" and "git" in units["Dev/toy-app"].markers
    assert units["Reading/soil-paper"].kind == "research"
    assert units["Misc/odd-bundle"].kind == "mixed"
    assert classify(["python"], {"py": 9, "md": 1}) == "code"


def test_deep_scan_never_scatters_project_files(tmp_path):
    root = with_projects(tmp_path / "r")
    (root / "loose.txt").write_text("fictional loose file")
    plan = deep_scan(root, rules_cfg())
    units = [i for i in plan.items if i.is_unit]
    assert len(units) == 3 and plan.stats["units"] == 3
    for i in plan.items:
        if not i.is_unit:
            assert not i.src.startswith(("Dev/toy-app/", "Reading/soil-paper/", "Misc/odd-bundle/"))
    by = {i.src: i for i in units}
    assert para.category_of(by["Dev/toy-app"].para) == "Projects" and by["Dev/toy-app"].name == "toy-app"
    assert para.category_of(by["Reading/soil-paper"].para) == "Resources"
    assert by["Misc/odd-bundle"].para == plan.targets.inbox  # mixed: Inbox, whole


def test_mixed_unit_goes_to_inbox_even_if_model_is_confident(tmp_path):
    root = with_projects(tmp_path / "r")
    fake = FakeLLM("ok")
    try:
        plan = deep_with(fake, root)
    finally:
        fake.close()
    by = {i.src: i for i in plan.items if i.is_unit}
    assert by["Dev/toy-app"].source == "model" and para.category_of(by["Dev/toy-app"].para) == "Projects"
    assert by["Misc/odd-bundle"].para == plan.targets.inbox and by["Misc/odd-bundle"].source == "inbox"


def test_apply_moves_units_whole_and_undo_restores(tmp_path):
    root = with_projects(tmp_path / "r")
    inner_before = snapshot(root / "Dev" / "toy-app")
    before = snapshot(root)
    plan = finalized(root)
    unit = next(i for i in plan.items if i.src == "Dev/toy-app")
    assert "[project]" in review.dry_run(plan, plan.hash)
    review.apply_reviewed(plan, plan.hash)
    moved = root / unit.dest
    assert moved.is_dir() and snapshot(moved) == inner_before and (moved / ".git" / "HEAD").is_file()
    assert not (root / "Dev" / "toy-app").exists()
    cli.main(["undo", str(root)])
    assert snapshot(root) == before


def test_change_inside_unit_refuses_apply(tmp_path):
    root = with_projects(tmp_path / "r")
    plan = finalized(root)
    (root / "Dev" / "toy-app" / "src" / "new.py").write_text("x = 1\n")
    with pytest.raises(review.applymod.ChangedError):
        review.apply_reviewed(plan, plan.hash)


def test_root_that_is_a_project_is_not_reorganised(tmp_path):
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\n")
    for n in ("a.py", "b.py", "c.py"):
        (root / n).write_text("x = 1\n")
    plan = deep_scan(root, rules_cfg())
    assert plan.items == [] and plan.warnings and "itself a project" in plan.warnings[0]


def test_root_with_lone_git_but_documents_is_organised_with_warning(tmp_path):
    root = tmp_path / "papers"
    (root / ".git").mkdir(parents=True)
    for n in ("a.pdf", "b.md", "c.txt"):
        (root / n).write_text("fictional")
    plan = deep_scan(root, rules_cfg())
    assert len(plan.items) == 3 and "mostly ordinary files" in plan.warnings[0]


def test_unit_digest_changes_with_contents(tmp_path):
    d = tmp_path / "u"
    d.mkdir()
    (d / "a").write_text("1")
    h1 = unit_digest(d)[0]
    (d / "b").write_text("2")
    assert unit_digest(d)[0] != h1


async def test_review_lists_project_folders_first(tmp_path):
    from dirlume.tui_review import ReviewScreen
    root = with_projects(tmp_path / "r")
    (root / "loose.txt").write_text("fictional loose file")
    app = app_for(root)
    async with app.run_test(size=(120, 36)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.ws.deep_scan(rules_cfg())
        app.action_review()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen))
        scr = app.screen
        t = scr.query_one("#rv-table", DataTable)
        first = [str(t.get_row_at(i)[2]) for i in range(3)]
        assert all(c.startswith("▣") for c in first)
        assert "project folders" in str(scr.query_one("#rv-title", Static).render())
        assert "ONE piece" in str(scr.query_one("#rv-detail", Static).render())


# ---------------------------------------------------------------- 4) any path, any machine
def test_check_path_refusals(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Desktop").mkdir()
    with pytest.raises(paths.PathRefused, match="Desktop"):
        paths.check_path(tmp_path / "Desktop" / "x", "staging")
    with pytest.raises(paths.PathRefused, match="Desktop"):
        paths.check_path("~/Desktop", "root")
    with pytest.raises(paths.PathRefused, match="placeholder"):
        paths.check_path(tmp_path / ".Report.pdf.icloud", "vault")
    with pytest.raises(paths.PathRefused, match="iCloud Drive"):
        paths.check_path(tmp_path / "Library" / "Mobile Documents" / "x", "export")
    with pytest.raises(paths.PathRefused, match="outside"):
        paths.check_path(tmp_path / "root" / "st", "staging", avoid=[tmp_path / "root"])
    with pytest.raises(paths.PathRefused, match="does not exist"):
        paths.check_path(tmp_path / "nope", "vault", must_exist=True)
    assert paths.check_path("", "files", allow_empty=True) is None
    assert paths.check_path(tmp_path / "work", "staging") == (tmp_path / "work").resolve()


def test_para_names_come_from_the_users_vault(demo, tmp_path):
    vault = tmp_path / "MyVault"
    for n in ("10 Projects", "20 Areas", "30 Resources", "40 Archives", ".obsidian"):
        (vault / n).mkdir(parents=True)
    (vault / "30 Resources" / "Recipes").mkdir()
    before = snapshot(vault)
    plan = deep_scan(demo, rules_cfg(vault=str(vault)))
    assert plan.targets.buckets[1:] == ["10 Projects", "20 Areas", "30 Resources", "40 Archives"]
    assert {i.para for i in plan.items} <= set(plan.targets.buckets)
    assert snapshot(vault) == before  # read-only


def test_cli_rejects_desktop_root(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Desktop" / "x").mkdir(parents=True)
    assert cli.main(["deep-scan", "--para", str(tmp_path / "Desktop" / "x"), "--rules-only", "--no-ocr"]) == 2
    assert "Desktop" in capsys.readouterr().err


def test_no_personal_paths_in_defaults():
    from dirlume.settings import DEFAULTS
    blob = json.dumps(DEFAULTS)
    for bad in ("/Volumes", "AirHub", "SecondBrain", "/Users/"):
        assert bad not in blob
    src = "".join(p.read_text() for p in (Path(handoff.__file__).parent).glob("*.py"))
    assert "/Volumes/Work" not in src and "SecondBrain" not in src


# ---------------------------------------------------------------- 5) approved manual hand-off
def big_file(p: Path, mb: int = 26) -> None:
    p.write_bytes(b"# big fictional note\n" + b"x" * (mb * 1_000_000))  # real blocks: a sparse file looks like a placeholder


def test_manifest_routes_and_hash(demo, tmp_path):
    big_file(demo / "Inbox" / "huge-scan.md")
    plan = finalized(demo)
    m = handoff.manifest(plan, plan.hash, handoff.HandoffConfig(vault=str(tmp_path / "V"), files_dir=str(tmp_path / "F")))
    md = [e for e in m["entries"] if e["rel"].endswith(".md") and e["size"] < 1000]
    assert md and all(e["area"] == "vault" and e["destination"].startswith(str(tmp_path / "V")) for e in md)
    assert all(e["area"] == "files" for e in m["entries"] if e["rel"].endswith(".txt"))
    huge = next(e for e in m["entries"] if e["size"] > 25_000_000)
    assert huge["area"] == "files" and "25 MB" in huge["reason"]
    assert len(m["hash"]) == 64
    m2 = handoff.manifest(plan, plan.hash, handoff.HandoffConfig(vault=str(tmp_path / "V"), files_dir=str(tmp_path / "G")))
    assert m2["hash"] != m["hash"]
    assert "manifest hash" in handoff.summary_lines(m)[-1] and SECRET not in json.dumps(handoff.summary_lines(m))


def test_export_requires_approval_and_writes_nothing_without_it(demo, tmp_path):
    plan = finalized(demo)
    st = tmp_path / "staging"
    cfg = handoff.HandoffConfig(staging=str(st))
    with pytest.raises(handoff.ApprovalError):
        handoff.export(plan, plan.hash, "", cfg)
    with pytest.raises(handoff.ApprovalError):
        handoff.export(plan, plan.hash, "0" * 12, cfg)
    assert not st.exists()


def test_export_copies_verified_private_no_vault_writes(demo, tmp_path):
    vault = tmp_path / "Vault"
    for n in ("00 Inbox", "01 Projects", "02 Areas", "03 Resources", "04 Archives"):
        (vault / n).mkdir(parents=True)
    before_src, before_vault = snapshot(demo), snapshot(vault)
    plan = finalized(demo, rules_cfg(vault=str(vault)))
    cfg = handoff.HandoffConfig(vault=str(vault), files_dir=str(tmp_path / "Files"), staging=str(tmp_path / "st"))
    m = handoff.manifest(plan, plan.hash, cfg)
    res = handoff.export(plan, plan.hash, m["hash"][:12], cfg)
    batch = Path(res.batch)
    assert stat.S_IMODE((tmp_path / "st").stat().st_mode) == 0o700 and stat.S_IMODE(batch.stat().st_mode) == 0o700
    assert res.verified == len(m["entries"]) == res.counts["items"]
    for e in m["entries"]:
        p = batch / e["area"] / e["rel"]
        assert stat.S_IMODE(p.stat().st_mode) == 0o600 and review.sha256_file(p) == e["sha256"]  # no front matter by default
    assert (batch / "PLACEMENT.md").is_file() and json.loads((batch / "dirlume-manifest.json").read_text())["hash"] == m["hash"]
    assert snapshot(demo) == before_src and snapshot(vault) == before_vault and not (tmp_path / "Files").exists()


def test_front_matter_is_opt_in_and_says_manual(demo, tmp_path):
    plan = finalized(demo)
    cfg = handoff.HandoffConfig(staging=str(tmp_path / "st"), front_matter=True)
    m = handoff.manifest(plan, plan.hash, cfg)
    res = handoff.export(plan, plan.hash, m["hash"], cfg)
    for e in (e for e in m["entries"] if e["area"] == "vault"):
        text = (Path(res.batch) / "vault" / e["rel"]).read_text()
        assert text.startswith("---\n") and 'source: "manual"' in text and "dirlume" not in text.split("---\n")[1]
        assert text.count("---\n") == 2  # merged into existing front matter, never a second block


def test_export_project_folder_whole_to_files(tmp_path):
    root = with_projects(tmp_path / "r")
    plan = finalized(root)
    cfg = handoff.HandoffConfig(staging=str(tmp_path / "st"), files_dir=str(tmp_path / "Files"))
    m = handoff.manifest(plan, plan.hash, cfg)
    unit = next(e for e in m["entries"] if e["kind"] == "unit" and e["rel"].endswith("toy-app"))
    assert unit["area"] == "files"
    res = handoff.export(plan, plan.hash, m["hash"], cfg)
    copied = Path(res.batch) / "files" / unit["rel"]
    assert (copied / "src" / "main.py").is_file() and (copied / ".git" / "HEAD").is_file()


def test_export_refuses_staging_in_vault_or_desktop(demo, tmp_path, monkeypatch):
    vault = tmp_path / "Vault"
    for n in ("01 Projects", "03 Resources"):
        (vault / n).mkdir(parents=True)
    plan = finalized(demo)
    m = handoff.manifest(plan, plan.hash, handoff.HandoffConfig(vault=str(vault), staging=str(vault / "st")))
    with pytest.raises(paths.PathRefused, match="outside"):
        handoff.export(plan, plan.hash, m["hash"], handoff.HandoffConfig(vault=str(vault), staging=str(vault / "st")))
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = handoff.HandoffConfig(staging=str(tmp_path / "Desktop" / "x"))
    m = handoff.manifest(plan, plan.hash, cfg)
    with pytest.raises(paths.PathRefused, match="Desktop"):
        handoff.export(plan, plan.hash, m["hash"], cfg)


def test_cli_handoff_flow(demo, tmp_path, capsys):
    plan = finalized(demo)
    assert cli.main(["handoff", str(demo), "--hash", plan.hash, "--staging", str(tmp_path / "st")]) == 0
    out = capsys.readouterr().out
    assert "Nothing was written" in out and not (tmp_path / "st").exists()
    mh = next(ln.split()[-1] for ln in out.splitlines() if ln.startswith("hand-off manifest") is False and "manifest hash" in ln)
    assert cli.main(["handoff", str(demo), "--hash", plan.hash, "--staging", str(tmp_path / "st"), "--approve", mh[:12]]) == 0
    out = capsys.readouterr().out
    assert "Nothing was written to a vault" in out and SECRET not in out
    assert cli.main(["handoff", str(demo), "--hash", plan.hash, "--approve", "deadbeefdeadbeef"]) == 2


# ---------------------------------------------------------------- 5b) sb-para adapter (fake real CLI)
def fake_sbpara(tmp_path) -> Path:
    exe = tmp_path / "bin" / "sb-para"
    exe.parent.mkdir(exist_ok=True)
    log = tmp_path / "sbpara-calls.jsonl"
    exe.write_text(f"#!{sys.executable}\n"
                   "import json, os, sys\n"
                   "cmd = sys.argv[1] if len(sys.argv) > 1 else ''\n"
                   "if cmd not in ('propose', 'list', 'apply', 'pull', 'cleanup'):\n"
                   "    print('usage: sb-para {propose,list,apply N,pull,cleanup}'); sys.exit(64)\n"
                   "if cmd == 'apply' and (len(sys.argv) < 3 or not sys.argv[2].isdigit()):\n"
                   "    print('apply needs N'); sys.exit(64)\n"
                   "rec = {'argv': sys.argv[1:], 'cwd': os.getcwd(), 'xai': 'XAI_API_KEY' in os.environ,\n"
                   "       'remote': os.environ.get('SB_PARA_REMOTE'), 'staging': os.environ.get('SB_PARA_STAGING')}\n"
                   f"open({str(log)!r}, 'a').write(json.dumps(rec) + '\\n')\n"
                   "print(f'fake sb-para {cmd} ok')\n")
    exe.chmod(0o755)
    return exe


def calls(tmp_path) -> list[dict]:
    p = tmp_path / "sbpara-calls.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def test_sbpara_read_commands_run_and_writes_need_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "xai-dummy-not-real")
    cfg = sbpara.SbParaConfig(path=str(fake_sbpara(tmp_path)), staging=str(tmp_path / "stage"))
    for cmd in ("list", "propose"):
        assert sbpara.run(cfg, cmd).returncode == 0
    for cmd in ("pull", "cleanup"):
        with pytest.raises(PermissionError):
            sbpara.run(cfg, cmd)
    with pytest.raises(PermissionError):
        sbpara.run(cfg, "apply", 1)
    assert [c["argv"] for c in calls(tmp_path)] == [["list"], ["propose"]]
    assert sbpara.run(cfg, "apply", 2, approved=True).returncode == 0
    assert sbpara.run(cfg, "pull", approved=True).returncode == 0
    rec = calls(tmp_path)
    assert rec[2]["argv"] == ["apply", "2"] and rec[3]["argv"] == ["pull"]
    stage = str((tmp_path / "stage").resolve())
    for r in rec:
        assert r["xai"] is False and r["cwd"] == stage and r["remote"] == stage and ":" not in r["remote"]
        assert not any(a in r["argv"] for a in ("--manifest", "--dry-run", "--run"))
    assert stat.S_IMODE((tmp_path / "stage").stat().st_mode) == 0o700


def test_sbpara_refuses_ssh_remote_and_bad_args(tmp_path):
    cfg = sbpara.SbParaConfig(path=str(fake_sbpara(tmp_path)), staging=str(tmp_path / "stage"), remote="otherhost:/srv/x")
    with pytest.raises(PermissionError, match="SSH"):
        sbpara.run(cfg, "list")
    assert calls(tmp_path) == []
    cfg.remote = ""
    with pytest.raises(ValueError):
        sbpara.argv(cfg, "apply")
    with pytest.raises(ValueError):
        sbpara.argv(cfg, "list", 3)
    with pytest.raises(ValueError):
        sbpara.argv(cfg, "import-inbox")
    cfg.args = {"pull": ["--into", "{staging}"]}
    args, env, st = sbpara.argv(cfg, "pull")
    assert args[1:] == ["pull", "--into", str(st)] and env["SB_PARA_REMOTE"] == str(st)
    missing = sbpara.SbParaConfig(path=str(tmp_path / "nope"), staging=str(tmp_path / "s"))
    with pytest.raises(FileNotFoundError):
        sbpara.argv(missing, "list")


def test_sbpara_from_settings_drops_old_guesses():
    cfg = sbpara.SbParaConfig.from_dict({"args": ["--manifest", "{manifest}"], "dry_run_flag": "--dry-run", "timeout": 999,
                                         "env": {"XAI_API_KEY": "x", "SB_PARA_REMOTE": "{remote}"}})
    assert cfg.args == {} and cfg.timeout == 600 and "XAI_API_KEY" not in cfg.env


def test_cli_sbpara_write_needs_matching_approval(demo, tmp_path, monkeypatch, capsys):
    exe = fake_sbpara(tmp_path)
    plan = finalized(demo)
    base = ["sb-para", str(demo), "--sb-para", str(exe), "--staging", str(tmp_path / "stage")]
    assert cli.main([*base, "list"]) == 0
    assert cli.main([*base, "pull"]) == 2
    assert cli.main([*base, "pull", "--hash", plan.hash, "--approve", "f" * 16]) == 2
    m = handoff.manifest(plan, plan.hash, handoff.HandoffConfig())
    assert cli.main([*base, "apply", "1", "--hash", plan.hash, "--approve", m["hash"][:12]]) == 0
    assert [c["argv"] for c in calls(tmp_path)] == [["list"], ["apply", "1"]]
    assert SECRET not in capsys.readouterr().out


def test_qualify_script_mentions_no_personal_paths():
    text = (Path(__file__).resolve().parent.parent / "tools" / "qualify_1_6.sh").read_text()
    assert "/Volumes/" not in text and "Desktop" in text  # it refuses Desktop, never uses it
    for name in ("qualify_1_2.sh", "qualify_1_3.sh", "qualify_1_4.sh", "qualify_1_5.sh", "qualify_1_6.sh"):   # older names stay as wrappers
        assert os.access(Path(__file__).resolve().parent.parent / "tools" / name, os.X_OK)


async def test_paths_dialog_validates_and_keeps_input(demo, tmp_path, monkeypatch):
    from textual.widgets import Input

    from dirlume.tui_review import PathsDialog
    monkeypatch.setenv("HOME", str(tmp_path))
    app = app_for(demo)
    got: list = []
    async with app.run_test(size=(100, 40)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.push_screen(PathsDialog({}, str(demo)), got.append)
        await pilot.pause()
        scr = app.screen
        scr.query_one("#p-staging", Input).value = str(tmp_path / "Desktop" / "x")
        scr._save()
        await pilot.pause()
        assert "Desktop" in str(scr.query_one("#paths-msg", Static).render())
        assert scr.query_one("#p-staging", Input).value.endswith("Desktop/x")  # kept
        scr.query_one("#p-staging", Input).value = str(tmp_path / "work" / "stage")
        scr.query_one("#p-sbremote", Input).value = "host:/x"
        scr._save()
        await pilot.pause()
        assert "SSH" in str(scr.query_one("#paths-msg", Static).render())
        scr.query_one("#p-sbremote", Input).value = ""
        scr._save()
        await pilot.pause()
    assert got and got[0]["handoff.staging"] == str((tmp_path / "work" / "stage").resolve())


async def test_handoff_dialog_needs_typed_hash(demo):
    from textual.widgets import Input

    from dirlume.tui_review import HandoffDialog
    plan = finalized(demo)
    m = handoff.manifest(plan, plan.hash, handoff.HandoffConfig())
    app = app_for(demo)
    got: list = []
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.push_screen(HandoffDialog(m, handoff.summary_lines(m), handoff.detail_lines(m)), got.append)
        await pilot.pause()
        scr = app.screen
        scr.query_one("#ho-approve", Input).value = "0000"
        scr._ok()
        await pilot.pause()
        assert "does not match" in str(scr.query_one("#ho-msg", Static).render()) and not got
        scr.query_one("#ho-approve", Input).value = m["hash"][:8]
        scr._ok()
        await pilot.pause()
    assert got == [m["hash"]]
