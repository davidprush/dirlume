"""Unit tests: settings, memory, model sizing, naming, ops tracker, clustering, user rules, search,
stats, reports, strategies, duplicates."""
import json
import threading

import pytest

from dirlume import cluster, dupes, insights, models, naming, ops, strategy, sysinfo, themes, userrules
from dirlume.models import GiB, ModelInfo
from dirlume.settings import Settings
from dirlume.workspace import Workspace


# ---------------------------------------------------------------- settings
def test_settings_roundtrip_defaults_and_secret_scrub(tmp_path):
    p = tmp_path / "s.json"
    st = Settings(p)
    assert st.get("theme") == "huddy" and st.get("llm.context") == 8192
    st.set("naming.version_format", "v001")
    st.set("llm.api_key", "sk-secret")
    st.add_recent("/a")
    st.add_recent("/b")
    st.add_recent("/a")
    again = Settings(p)
    assert again.get("naming.version_format") == "v001"
    assert again.get("recent_folders")[:2] == ["/a", "/b"]
    assert "sk-secret" not in p.read_text()


def test_settings_corrupt_file_falls_back(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{oops")
    st = Settings(p)
    assert st.get("theme") == "huddy" and st.error


def test_settings_unknown_keys_kept_and_merge(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"theme": "nord", "future": 1, "llm": {"model": "x"}, "theme_migrated_200a3": True}))   # a3: saved after the HUDdy switch
    st = Settings(p)
    assert st.get("theme") == "nord" and st.get("llm.model") == "x" and st.get("llm.context") == 8192


def test_theme_persisted_via_settings():
    themes.save_theme("kanagawa")
    assert themes.load_theme() == "kanagawa"
    assert Settings().get("theme") == "kanagawa"


def test_all_22_themes_have_complete_palettes():
    assert len(themes.PALETTES) == 23 and len(set(themes.NAMES)) == 23   # 2.0.0-a3: + HUDdy
    for p in themes.PALETTES:
        for k in ("background", "surface", "panel", "foreground", "muted", "primary", "accent", "warning", "error", "success"):
            v = getattr(p, k)
            assert v.startswith("#") and len(v) == 7, (p.id, k)
        assert len(p.branches) >= 6
    assert not themes.get("solarized-light").dark and not themes.get("lux-marble").dark


# ---------------------------------------------------------------- memory + model fit
def test_memory_parsers():
    vm = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 1000.\nPages inactive: 500.\nPages speculative: 100.\nPages purgeable: 50.\n"
    assert sysinfo.parse_vm_stat(vm) == (1000 + 500 + 100 + 50) * 16384
    total, avail = sysinfo.parse_meminfo("MemTotal: 16000000 kB\nMemFree: 1000 kB\nMemAvailable: 8000000 kB\n")
    assert total == 16000000 * 1024 and avail == 8000000 * 1024
    m = sysinfo.memory()
    assert m.total > 0 and 0 < m.available <= m.total
    assert 0.6 * 64 * GiB <= sysinfo.unified_budget(64 * GiB) <= 0.8 * 64 * GiB


@pytest.mark.parametrize("text,b", [("7.6B", 7.6), ("qwen2.5:14b", 14), ("137M", 0.137), ("llama3.1:70b-instruct", 70), ("phi", 0)])
def test_parse_params(text, b):
    assert models.parse_params(text) == pytest.approx(b)


def test_estimate_and_assess():
    mem = sysinfo.Memory(total=16 * GiB, available=12 * GiB, unified=True, source="t", gpu_budget=11 * GiB)
    small = ModelInfo("ollama", "e", "qwen2.5:7b-instruct", params_b=7.6, quant="Q4_K_M", layers=28, kv_heads=4, head_dim=128)
    mid = ModelInfo("ollama", "e", "qwen2.5:14b-instruct", params_b=14.8, quant="Q4_K_M")
    big = ModelInfo("ollama", "e", "llama3.1:70b", params_b=70.6, quant="Q4_K_M")
    emb = ModelInfo("ollama", "e", "nomic-embed-text", params_b=0.137, quant="F16", kind="embedding")
    remote = ModelInfo("grok", "e", "grok-4", remote=True)
    r = models.estimate_ram(small, 8192)
    assert 4 * GiB < r < 7 * GiB
    models.assess([small, mid, big, emb, remote], mem, 8192)
    assert small.fit == "fits" and big.fit == "too big" and remote.fit == "remote"
    assert mid.fit == "tight" and small.recommended and not mid.recommended and not emb.recommended
    assert "fits" in models.fit_table([small, mid])


def test_probe_with_fake_fetch_and_grok_never_probed(monkeypatch):
    def fetch(url, body, timeout):
        if url.endswith("/api/tags"):
            return {"models": [{"name": "m:7b", "details": {"parameter_size": "7B", "quantization_level": "Q4_0"}}]}
        if url.endswith("/api/ps"):
            return {"models": []}
        if url.endswith("/api/show"):
            return {"model_info": {}}
        raise OSError("down")
    res = models.probe_all({}, sysinfo.memory(), fetch=fetch, include_grok=True)  # 1.2: local-only wins over include_grok
    assert [m.id for m in res.models] == ["m:7b"]
    assert "not reachable" in res.servers["lmstudio"] and "grok" not in res.servers
    monkeypatch.setenv("OLLAMA_HOST", "10.1.2.3:11434")
    seen = []
    models.probe_all({}, None, fetch=lambda u, b, t: seen.append(u) or (_ for _ in ()).throw(OSError()), include_grok=False)
    assert any(u.startswith("http://10.1.2.3:11434") for u in seen)


# ---------------------------------------------------------------- naming
def test_version_parse_and_format():
    assert naming.parse_version("report_v2") == (2, 0, 0)
    assert naming.parse_version("Plan rev 3.1") == (3, 1, 0)
    assert naming.parse_version("thesis") is None
    v = (2, 1, 0)
    assert [naming.format_version(v, f) for f in ("v01", "v001", "v1", "V01", "v1.0", "v1.0.0", "1.0", "r01", "rev1", "ver1")] == \
        ["v02", "v002", "v2", "V02", "v2.1", "v2.1.0", "2.1", "r02", "rev2", "ver2"]


@pytest.mark.parametrize("preset,expect", [
    ("iso-kebab", "quarterly-report-v02-2025-03-14.pdf"),
    ("name-version-date", "quarterly-report_v02_2025-03-14.pdf"),
    ("date-name-version", "quarterly_report_v02_20250314.pdf"),
    ("snake", "quarterly_report_v02.pdf"),
    ("camel", "quarterlyReportV02.pdf"),
])
def test_presets_render(preset, expect):
    ctx = naming.NameContext("Quarterly Report FINAL v2 (1).pdf", "pdf", date="2025-03-14")
    assert naming.render(naming.preset(preset), ctx) == expect


def test_template_tokens_and_empty_tokens_drop_separators():
    c = naming.NamingConvention(template="{client}_{project}_{name}_{version}", case="kebab", client="Acme", project="Website")
    assert naming.render(c, naming.NameContext("kickoff notes.docx", "docx")) == "acme_website_kickoff-notes.docx"
    c2 = naming.NamingConvention(template="{seq}-{name}", seq_digits=3)
    assert naming.render(c2, naming.NameContext("a b.txt", "txt", seq=7)) == "007-a-b.txt"
    assert naming.render(c2, naming.NameContext("a b.txt", "txt")) == "a-b.txt"


def test_date_not_repeated_in_name():
    c = naming.preset("iso-kebab")
    out = naming.render(c, naming.NameContext("invoices_2021-07-03.pdf", "pdf", date="2021-07-03"))
    assert out == "invoices-2021-07-03.pdf"  # 1.3: date only as a suffix


def test_os_rules_and_sanitize():
    assert "reserved" in " ".join(naming.issues("CON.txt", "windows"))
    assert naming.sanitize('a:b?"c.txt', "windows") == "a-b-c.txt"
    assert naming.sanitize("a:b.txt", "macos") != "a:b.txt"
    assert naming.sanitize("trailing. ", "windows").rstrip() == naming.sanitize("trailing. ", "windows")
    long = "x" * 400 + ".txt"
    assert len(naming.sanitize(long).encode()) <= 255 and naming.sanitize(long).endswith(".txt")


def test_llm_stem_used_when_enabled():
    c = naming.preset("iso-kebab")
    ctx = naming.NameContext("Scan 0001.pdf", "pdf", stem="acme lease renewal", date="2026-01-02")
    assert naming.render(c, ctx) == "acme-lease-renewal-2026-01-02.pdf"  # 1.3: date only as a suffix


def test_preview_and_validate():
    rows = naming.preview(naming.preset("title"), naming.EXAMPLES)
    assert rows and all(len(r) == 3 for r in rows)
    with pytest.raises(ValueError):
        naming.NamingConvention(version_format="bogus").validate()
    with pytest.raises(ValueError):
        naming.NamingConvention(template="{nope}").validate()


# ---------------------------------------------------------------- ops
def test_tracker_lifecycle_eta_cancel_and_llm():
    tr = ops.Tracker()
    op = tr.start("scan", 100, "walking")
    for _ in range(10):
        tr.step(op, "f")
    assert op.done == 10 and 0 < op.fraction <= 0.1
    tr.llm_begin(op, "m", 4000, queue=3)
    snap = tr.snapshot()
    assert snap["name"] == "scan" and snap["running"] and snap["llm"]["status"] == "waiting" and snap["queue"] == 3
    tr.llm_end(op, True, 100, 20)
    assert tr.cancel() and op.cancelled
    with pytest.raises(ops.Cancelled):
        op.check()
    tr.finish(op)
    assert op.status == "cancelled" and tr.current is None and "cancel" in tr.status_line().lower()
    assert ops.fmt_secs(75) in ("1m15s", "1:15", "75s", "1m 15s")
    assert len(ops.bar(0.5, 10)) == 10


def test_tracker_threadsafe():
    tr = ops.Tracker()
    op = tr.start("x", 4000)

    def work():
        for _ in range(1000):
            tr.step(op)
    ts = [threading.Thread(target=work) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert op.done == 4000


# ---------------------------------------------------------------- clustering
def _docs():
    a = ["invoice payment due amount tax", "invoice tax payment receipt", "receipt amount paid invoice"]
    b = ["holiday beach photo sunset", "beach sunset trip photo", "trip holiday photo album"]
    return [cluster.tokens(t) for t in a + b]


def test_tfidf_kmeans_and_agglomerative_separate_topics():
    vecs, vocab = cluster.tfidf(_docs())
    assert vocab
    for labels in (cluster.kmeans(vecs, 2), cluster.agglomerative(vecs, 2)):
        assert len(set(labels[:3])) == 1 and len(set(labels[3:])) == 1 and labels[0] != labels[3]
    names = cluster.label_clusters(cluster.kmeans(vecs, 2), _docs())
    assert len(set(names.values())) == 2


def test_choose_k_bounds():
    assert cluster.choose_k(1) == 1 and cluster.choose_k(10, 3) == 3 and 2 <= cluster.choose_k(1000) <= 30


def test_cluster_proposals_on_workspace(fresh_big):
    ws = Workspace(fresh_big)
    ws.scan()
    for algo in ("@tfidf", "@agglomerative", "@date"):
        p = ws.add_proposal(algo)
        assert set(p.targets) == {f.id for f in ws.tree.files}
        assert len(set(p.targets.values())) == len(p.targets)


# ---------------------------------------------------------------- user rules
def test_user_rules_engine(small_tree):
    ws = Workspace(small_tree)
    ws.user_rules = [userrules.Rule.from_dict(r) for r in [
        {"name": "Tax", "conditions": [{"field": "name", "op": "contains", "value": "tax"}],
         "actions": [{"type": "move", "to": "Finance/Tax/{year}"}, {"type": "tag", "value": "tax"},
                     {"type": "rename", "template": "{date}-{name}"}]},
        {"name": "Keep pics", "conditions": [{"field": "ext", "op": "in", "value": ["jpg", "png"]}], "actions": [{"type": "ignore"}]},
        {"name": "Big", "conditions": [{"field": "size", "op": "gt", "value": "1MB"}], "actions": [{"type": "tag", "value": "big"}]},
    ]]
    ws.scan()
    ws.propose()
    p = ws.get()
    by = {f.rel: f.id for f in ws.tree.files}
    assert p.targets[by["Downloads/tax_return_2024.txt"]].startswith("Finance/Tax/")
    assert p.targets[by["Pictures/IMG_0042.jpg"]] == "Pictures/IMG_0042.jpg"
    assert "tax" in ws.facts[by["Downloads/tax_return_2024.txt"]].tags


@pytest.mark.parametrize("bad", [
    {"name": "x", "conditions": [{"field": "nope", "op": "is", "value": 1}]},
    {"name": "x", "conditions": [{"field": "name", "op": "matches", "value": "("}]},
    {"name": "x", "actions": [{"type": "move", "to": "../escape"}]},
    {"name": "x", "actions": [{"type": "move", "to": "/abs"}]},
    {"name": "x", "conditions": [{"field": "size", "op": "gt", "value": "lots"}]},
])
def test_user_rules_validation(bad):
    with pytest.raises((ValueError, Exception)):
        userrules.Rule.from_dict(bad)


def test_parse_size():
    assert userrules.parse_size("2MB") == 2 * 1024 ** 2 and userrules.parse_size("1.5 GiB") == 1.5 * 1024 ** 3 and userrules.parse_size(10) == 10


# ---------------------------------------------------------------- search, stats, report
def test_search_query_language(small_tree):
    ws = Workspace(small_tree)
    ws.scan()
    rels = lambda q: {f.rel for f in ws.search(q)}  # noqa: E731
    assert rels("ext:md") == {"Documents/Old Stuff/sourdough recipe.md", "Documents/meeting minutes.md"}
    assert rels("sourdough") == {"Documents/Old Stuff/sourdough recipe.md"}
    assert "Documents/meeting minutes.md" not in rels("ext:md -minutes")
    assert rels("path:Downloads") == {"Downloads/tax_return_2024.txt", "Downloads/Lease Renewal 2026.txt"}
    assert rels("size>1MB") == set()
    ws.tag([next(f.id for f in ws.tree.files if f.rel == "notes.txt")], "todo")
    assert rels("tag:todo") == {"notes.txt"}
    q = insights.parse('kind:Documents "lease renewal" after:2020-01-01')
    assert q.words and q.filters


def test_stats_and_reports(fresh_big):
    ws = Workspace(fresh_big)
    ws.scan()
    ws.propose()
    s = ws.stats()
    assert s["files"] == len(ws.tree.files) and s["kinds"] and s["years"]
    assert "files" in insights.stats_text(s)
    md, csv, js = ws.report(fmt="md"), ws.report(fmt="csv"), ws.report(fmt="json")
    assert md.startswith("#") and csv.splitlines()[0].startswith("id,from,to") and json.loads(js)["files"]
    with pytest.raises(ValueError):
        ws.report(fmt="xml")


# ---------------------------------------------------------------- strategies
def test_strategy_ranking_rules_only(fresh_big):
    ws = Workspace(fresh_big)
    ws.scan()
    st = ws.strategies
    assert len(st) == len(strategy.CANDIDATES)
    assert [s.score for s in st] == sorted((s.score for s in st), reverse=True)
    assert all(s.llm_score is None and s.reasons for s in st)
    p = strategy.profile(ws.tree, ws.facts)
    assert p["files"] == len(ws.tree.files)


# ---------------------------------------------------------------- duplicates
def test_duplicates_find_merge_undo(small_tree):
    from conftest import snapshot
    (small_tree / "copy1.txt").write_text("Filed federal tax return for tax year 2024.")
    (small_tree / "Documents" / "copy2.txt").write_text("Filed federal tax return for tax year 2024.")
    (small_tree / "same-size.txt").write_text("Filed federal tax return for tax year 2025.")  # same size, different bytes
    before = snapshot(small_tree)
    ws = Workspace(small_tree)
    ws.scan()
    groups = ws.find_dupes()
    assert len(groups) == 1 and len(groups[0].ids) == 3
    by = {f.id: f.rel for f in ws.tree.files}
    assert by[groups[0].keep] == "Downloads/tax_return_2024.txt"
    ws.merge_dupes()
    assert len([f for f in ws.tree.files if not f.rel.startswith(".dirlume")]) == len(before) - 2
    from dirlume import apply as applymod
    applymod.undo(small_tree)
    assert snapshot(small_tree) == before


def test_similar_names():
    assert dupes.norm_stem("Report FINAL (2)") == dupes.norm_stem("report_final copy")
