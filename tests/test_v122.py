"""1.2.2 memory-efficiency regressions: 2048-token default context and --context, fresh stateless requests packed
to fit the context, embed/vision unloaded before the chat pass, chat-runner recycling, and the macOS used-swap guard
(a clean no-op on Linux). Synthetic fixtures only (fictional names and contents)."""
import json
import random
import re
from pathlib import Path

import pytest
from fakellm import FakeLLM

from dirlume import cli, memguard, review
from dirlume.deepscan import (
    CHARS_PER_TOKEN,
    DEFAULT_CONTEXT,
    MIN_TEXT,
    SYSTEM,
    Backends,
    DeepConfig,
    deep_scan,
    default_backends,
    est_tokens,
    fits,
    pack,
    prompt_tokens,
    reply_tokens,
    shrink_to_fit,
    targets_brief,
)
from dirlume.para import ParaTargets, skeleton
from dirlume.settings import DEFAULTS, Settings

SECRET = "wombat-teapot-synthetic-phrase"
WORDS = ["garden", "invoice", "lease", "recipe", "meeting", "notes", "river", "budget", "harbour", "violin",
         "quarterly", "lantern"]


def text(n_chars: int, seed: int) -> str:
    rnd = random.Random(seed)
    out = []
    while sum(len(w) + 1 for w in out) < n_chars:
        out.append(rnd.choice(WORDS))
    return " ".join(out)[:n_chars]


@pytest.fixture
def demo(tmp_path):
    root = tmp_path / "demo"
    (root / "Inbox").mkdir(parents=True)
    (root / "Inbox" / "kickoff-notes.txt").write_text(f"Kickoff for the fictional Wombat garden. {SECRET}")
    (root / "Inbox" / "plum-cake.md").write_text("# Plum cake\nA fictional recipe.")
    (root / "Inbox" / "widget-invoice.txt").write_text("Invoice 42 for fictional Acme Widgets, 2025-03-04.")
    (root / "notes.md").write_text("Loose fictional notes.")
    return root


def long_tree(root: Path, n: int, chars: int) -> Path:
    (root / "Docs").mkdir(parents=True)
    for i in range(n):
        (root / "Docs" / f"doc-{i:02d}.txt").write_text(text(chars, i))
    return root


def chat_bodies(fake: FakeLLM) -> list[dict]:
    return [b for b in fake.bodies if b["path"] == "/api/chat"]


def scan(fake: FakeLLM, root: Path, **kw):
    kw.setdefault("timeout", 10)
    return deep_scan(root, DeepConfig(endpoint=fake.url, chat_model="fake-chat", ocr="off", **kw))


@pytest.fixture
def no_swap(monkeypatch):
    """Tests never read the real machine's swap or runner processes."""
    monkeypatch.setattr(memguard, "used_swap_mb", lambda: None)
    monkeypatch.setattr(memguard, "runner_rss_mb", lambda: None)


# ---------------------------------------------------------------- 1) default context 2048 + --context
def test_default_context_is_2048_everywhere():
    assert DEFAULT_CONTEXT == 2048 and DeepConfig().num_ctx == 2048
    assert DEFAULTS["deep"]["num_ctx"] == 2048
    assert DeepConfig.from_dict(DEFAULTS["deep"]).num_ctx == 2048


def test_old_saved_8192_migrates_but_a_chosen_value_stays(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"deep": {"num_ctx": 8192, "chat_model": "phi4-mini"}}))
    st = Settings(p)
    assert st.get("deep.num_ctx") == 2048 and st.get("deep.chat_model") == "phi4-mini"
    st.set("deep.num_ctx", 8192)                     # chosen after 1.2.2: kept
    assert Settings(p).get("deep.num_ctx") == 8192
    q = tmp_path / "s2.json"
    q.write_text(json.dumps({"deep": {"num_ctx": 4096}}))
    assert Settings(q).get("deep.num_ctx") == 4096   # a non-default old value is the user's choice


def test_requests_carry_num_ctx_and_fresh_two_message_chats(demo, no_swap):
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, demo, batch=1)
    finally:
        fake.close()
    bodies = chat_bodies(fake)
    assert plan.stats["model_ok"] == 4 and len(bodies) == 4
    seen: set[str] = set()
    for b in bodies:
        assert b["options"]["num_ctx"] == 2048 and b["n_messages"] == 2       # system + this batch only
        ids = set(re.findall(r'"id": "(f\d+)"', b["user"]))
        assert len(ids) == 1 and not ids & seen                                # no earlier batch carried along
        seen |= ids
    assert "context 2048" in plan.passes["e"] and plan.stats["context"] == 2048


def test_cli_context_flag_and_header(demo, no_swap, capsys):
    fake = FakeLLM("ok")
    try:
        rc = cli.main(["deep-scan", "--para", str(demo), "--endpoint", fake.url, "--chat-model", "fake-chat", "--no-ocr",
                       "--context", "3072", "--recycle-every", "7", "--strict-model"])
    finally:
        fake.close()
    out = capsys.readouterr().out
    assert rc == 0
    head = out.splitlines()[0]
    assert "context 3072" in head and "chat fake-chat" in head
    assert "recycle every 7 requests" in out and "unloaded before the chat pass" in out
    assert all(b["options"]["num_ctx"] == 3072 for b in chat_bodies(fake))
    assert SECRET not in out


@pytest.mark.parametrize("flags,msg", [(["--context", "512"], "context must be between"),
                                       (["--swap-warn-mb", "900", "--swap-stop-mb", "100"], "at least"),
                                       (["--recycle-every", "-1"], "0 (off) or positive")])
def test_cli_refuses_bad_memory_flags(demo, capsys, flags, msg):
    assert cli.main(["deep-scan", "--para", str(demo), "--chat-model", "fake-chat", "--no-ocr", *flags]) == 2
    assert msg in capsys.readouterr().err


def test_version_is_at_least_122(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    v = capsys.readouterr().out.split()[-1]
    assert tuple(int(x) for x in v.split("-")[0].split(".")) >= (1, 2, 2)   # 1.3.0 keeps every 1.2.2 safeguard


# ---------------------------------------------------------------- 2) every request fits the context (packing)
def test_long_texts_are_sent_one_per_request_untrimmed_and_fit(tmp_path, no_swap):
    root = long_tree(tmp_path / "t", 10, 1600)            # longer than max_text (1500): the 1.2.1 per-file text
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root, batch=4)
    finally:
        fake.close()
    bodies = chat_bodies(fake)
    assert plan.stats["model_ok"] == 10 and not plan.warnings
    for b in bodies:
        prompt = int(b["chars"] / CHARS_PER_TOKEN) + 1
        assert prompt + b["options"]["num_predict"] <= 2048 + 16, (prompt, b["options"]["num_predict"])
        for t in re.findall(r'"text": "([^"]*)"', b["user"]):
            assert len(t) == 1500                           # quality kept: full text, fewer files per request
    assert plan.stats["texts_trimmed"] == 0
    assert len(bodies) == 10                                # 1500-char texts at 2048: one file per request (measured)


def test_short_texts_still_batch_four(tmp_path, no_swap):
    root = long_tree(tmp_path / "t", 8, 80)
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root, batch=4)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 8 and len(chat_bodies(fake)) == 2


def test_8192_context_allows_the_old_batches(tmp_path, no_swap):
    root = long_tree(tmp_path / "t", 8, 1600)
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root, batch=4, num_ctx=8192)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 8 and len(chat_bodies(fake)) == 2


def test_pack_and_shrink_helpers():
    tgt = targets_brief(skeleton(), 2048)
    big = {"id": "f1", "current_name": "x.txt", "kind": "document", "date": "", "text": text(9000, 1), "caption": "",
           "cluster": "", "rule_hint": ""}
    assert not fits([big], tgt, 2048)
    small = shrink_to_fit(big, tgt, 2048)
    assert fits([small], tgt, 2048) and MIN_TEXT <= len(small["text"]) < len(big["text"]) and big["text"] != small["text"]
    jobs = [(f"f{i}", dict(big, id=f"f{i}"), f"k{i}") for i in range(3)]
    batches, trimmed = pack(jobs, 4, tgt, 2048)
    assert trimmed == 3 and [len(b) for b in batches] == [1, 1, 1]
    assert all(fits([j[1] for j in b], tgt, 2048) for b in batches)
    unit = {"id": "u1", "current_name": "proj", "kind": "project folder", "project": {"readme": text(9000, 2), "markers": []}}
    su = shrink_to_fit(unit, tgt, 2048)
    assert fits([su], tgt, 2048) and len(su["project"]["readme"]) < 9000
    assert reply_tokens(4) > reply_tokens(1) and prompt_tokens([], tgt) >= est_tokens(SYSTEM)


def test_large_vault_folder_list_is_trimmed_to_a_quarter_of_the_context():
    subs = {b: [f"Fictional Subfolder Number {i:03d}" for i in range(60)] for b in ("10 Projects", "20 Areas", "30 Resources", "40 Archives")}
    t = ParaTargets(buckets=["00 Inbox", *subs], subfolders=subs, source="vault")
    small = targets_brief(t, 2048)
    assert est_tokens(json.dumps(small)) <= 2048 * 0.25 and all(len(v) >= 1 for b, v in small.items() if b in subs)
    assert all(len(v) == 40 for b, v in targets_brief(t, 32768).items() if b in subs)   # unchanged with room


# ---------------------------------------------------------------- 3) embed / vision unloaded before the chat pass
def test_embed_and_vision_unloaded_before_first_chat_request(demo, no_swap):
    from PIL import Image
    Image.new("RGB", (8, 8), "white").save(demo / "pic.png")
    fake = FakeLLM("ok")
    try:
        plan = deep_scan(demo, DeepConfig(endpoint=fake.url, chat_model="fake-chat", embed_model="nomic-embed-text",
                                          vision_model="fake-vision", ocr="off", timeout=10))
    finally:
        fake.close()
    assert "embed model unloaded" in plan.passes["d"] and "vision model unloaded" in plan.passes["c"]
    order = [(b["path"], b.get("model"), b.get("keep_alive")) for b in fake.bodies]
    first_chat = next(i for i, o in enumerate(order) if o[0] == "/api/chat")
    unload_embed = order.index(("/api/generate", "nomic-embed-text", 0))
    unload_vision = order.index(("/api/generate", "fake-vision", 0))
    assert unload_embed < first_chat and unload_vision < first_chat
    assert fake.unloads[-1] == "fake-chat"                  # nothing left resident after the scan


def test_same_model_for_embed_and_chat_is_not_unloaded_midway(demo, no_swap):
    fake = FakeLLM("ok")
    try:
        deep_scan(demo, DeepConfig(endpoint=fake.url, chat_model="fake-chat", embed_model="fake-chat", ocr="off", timeout=10))
    finally:
        fake.close()
    assert fake.unloads == ["fake-chat"]                    # only the final unload


def test_openai_servers_get_no_ollama_unload(demo, no_swap):
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, demo, api="openai", embed_model="nomic-embed-text")
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 4 and fake.unloads == []


# ---------------------------------------------------------------- 4) runner recycling
def test_recycle_every_n_requests(tmp_path, no_swap):
    root = long_tree(tmp_path / "t", 7, 1600)               # 7 single-file requests
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root, recycle_every=3)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 7 and plan.stats["model_requests"] == 7
    assert plan.stats["runner_recycles"] == 2 and fake.unloads.count("fake-chat") == 3   # after 3, after 6, final
    assert "2 runner recycles" in plan.passes["e"]


def test_runner_growth_triggers_a_recycle(tmp_path, monkeypatch):
    root = long_tree(tmp_path / "t", 6, 1600)
    rss = iter([4000, 4300, 6000, 4100, 4200, 4250, 4300, 4300])  # MB: grows 2000 after the baseline -> recycle
    monkeypatch.setattr(memguard, "runner_rss_mb", lambda: next(rss, 4300))
    monkeypatch.setattr(memguard, "used_swap_mb", lambda: None)
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root, recycle_every=0, runner_growth_mb=1536)
    finally:
        fake.close()
    assert plan.stats["runner_recycles"] == 1 and plan.stats["runner_rss_peak_mb"] == 6000
    assert plan.stats["model_ok"] == 6


# ---------------------------------------------------------------- 5) swap guard (used swap only)
@pytest.mark.parametrize("out,want", [
    ("vm.swapusage: total = 1024.00M  used = 75.88M  free = 948.12M  (encrypted)", 75.88),
    ("vm.swapusage: total = 0.00M  used = 0.00M  free = 0.00M  (encrypted)", 0.0),
    ("total = 3072.00M  used = 1.50G  free = 1.50G", 1536.0),
    ("total = 2048.00M  used = 512K  free = 2047.50M", 0.5),
    ("", None), ("no swap info", None),
])
def test_parse_swapusage_reads_used_not_total(out, want):
    got = memguard.parse_swapusage(out)
    assert got == pytest.approx(want) if want is not None else got is None


def test_swap_reader_is_macos_only(monkeypatch):
    calls = []
    monkeypatch.setattr(memguard.platform, "system", lambda: "Linux")
    monkeypatch.setattr(memguard.subprocess, "run", lambda *a, **k: calls.append(a) or None)
    assert memguard.used_swap_mb() is None and not calls

    class R:
        returncode, stdout = 0, "vm.swapusage: total = 1024.00M  used = 328.19M  free = 695.81M  (encrypted)"
    monkeypatch.setattr(memguard.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(memguard.subprocess, "run", lambda *a, **k: R())
    assert memguard.used_swap_mb() == pytest.approx(328.19)


def test_parse_runner_rss():
    ps = ("  1200 /opt/homebrew/bin/ollama serve\n"
          "4300000 /opt/homebrew/Cellar/ollama/0.40.16/libexec/lib/ollama/llama-server --model /x --port 1 -c 2048\n"
          " 90000 /usr/bin/python3 -m dirlume\n")
    assert memguard.parse_runner_rss(ps) == pytest.approx(4300000 / 1024)
    assert memguard.parse_runner_rss("  12 /bin/zsh\n") is None


def test_guard_reserved_total_with_little_used_is_not_a_halt():
    vals = iter([0.0, 75.88, 200.5, 309.9])               # the field readings; total was 1024M throughout
    g = memguard.SwapGuard(512, 1024, reader=lambda: next(vals), every=0)
    assert [g.check(), g.check(), g.check()] == ["ok", "ok", "ok"] and g.peak == pytest.approx(309.9)


def test_guard_warns_once_then_stops_and_counts_growth_from_start():
    vals = iter([300.0, 600.0, 900.0, 1000.0, 1400.0])
    g = memguard.SwapGuard(512, 1024, reader=lambda: next(vals), every=0)
    assert g.baseline == 300.0 and "used 300 MB at start" in g.describe()
    assert [g.check(), g.check(), g.check(), g.check()] == ["ok", "warn", "ok", "stop"]
    assert g.growth == pytest.approx(1100.0)


def test_guard_off_and_idle():
    assert memguard.SwapGuard(0, 0, reader=lambda: 5000.0).check() == "off"
    idle = memguard.SwapGuard(512, 1024, reader=lambda: None)
    assert not idle.active and idle.check(force=True) == "off" and "idle" in idle.describe()


def test_guard_rate_limits_readings():
    t = [0.0]
    reads = []
    g = memguard.SwapGuard(512, 1024, reader=lambda: reads.append(1) or 0.0, every=5, clock=lambda: t[0])
    g.check()
    g.check()
    t[0] = 6.0
    g.check()
    assert len(reads) == 2                                   # baseline + one after 5 s


def swap_seq(monkeypatch, values):
    it = iter(values)
    last = [values[-1]]

    def read():
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]
    monkeypatch.setattr(memguard, "used_swap_mb", read)
    monkeypatch.setattr(memguard, "runner_rss_mb", lambda: None)
    monkeypatch.setattr(memguard, "CHECK_EVERY", 0.0)


def test_swap_warn_recycles_and_is_a_visible_warning(tmp_path, monkeypatch):
    root = long_tree(tmp_path / "t", 5, 1600)
    swap_seq(monkeypatch, [0.0, 10.0, 600.0, 610.0, 620.0, 630.0])
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root, recycle_every=0)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 5 and plan.stats["runner_recycles"] == 1
    assert any(w.startswith("Memory: used swap grew") for w in plan.warnings)
    assert "warn +512 MB" in plan.stats["swap_guard"]


def test_swap_stop_exits_4_keeps_answers_cached_and_writes_no_plan(tmp_path, monkeypatch, capsys):
    root = long_tree(tmp_path / "t", 6, 1600)
    swap_seq(monkeypatch, [0.0, 0.0, 0.0, 1200.0])
    fake = FakeLLM("ok")
    try:
        rc = cli.main(["deep-scan", "--para", str(root), "--endpoint", fake.url, "--chat-model", "fake-chat", "--no-ocr", "--strict-model"])
        done = len(chat_bodies(fake))
    finally:
        fake.close()
    err = capsys.readouterr().err
    assert rc == memguard.SWAP_STOP_EXIT == 4
    assert "STOPPED (swap guard)" in err and "re-run the same command" in err and "ollama stop fake-chat" in err
    assert 0 < done < 6 and "fake-chat" in fake.unloads
    assert not (root / ".dirlume" / "review" / "plan.json").exists()
    # the rerun reuses the cached answers and finishes
    monkeypatch.setattr(memguard, "used_swap_mb", lambda: None)
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, root)
    finally:
        fake.close()
    assert plan.stats["model_cached"] == done and plan.stats["model_ok"] == 6 - done


def test_linux_guard_is_a_clean_noop(demo, monkeypatch):
    monkeypatch.setattr(memguard.platform, "system", lambda: "Linux")
    monkeypatch.setattr(memguard, "runner_rss_mb", lambda: None)
    b = default_backends(DeepConfig(chat_model="fake-chat", ocr="off"))
    assert b.swap is memguard.used_swap_mb and b.swap() is None and b.unload is not None
    fake = FakeLLM("ok")
    try:
        plan = scan(fake, demo, swap_warn_mb=1, swap_stop_mb=2)
    finally:
        fake.close()
    assert plan.stats["model_ok"] == 4 and "idle" in plan.stats["swap_guard"] and not plan.warnings


def test_injected_backends_without_memory_hooks_still_work(demo):
    rows = lambda batch, targets: [{"id": b["id"], "para": "01 Projects", "para_confidence": 0.9} for b in batch]  # noqa: E731
    plan = deep_scan(demo, DeepConfig(chat_model="x", ocr="off"), backends=Backends(propose=rows))
    assert plan.stats["model_ok"] == 4 and plan.stats["runner_recycles"] == 0


def test_strict_model_exit_3_unchanged(demo, no_swap, capsys):
    fake = FakeLLM("empty")
    try:
        rc = cli.main(["deep-scan", "--para", str(demo), "--endpoint", fake.url, "--chat-model", "fake-chat", "--no-ocr", "--strict-model"])
    finally:
        fake.close()
    assert rc == 3 and "STRICT" in capsys.readouterr().err
    assert review.ReviewPlan.load(demo).warnings


# ---------------------------------------------------------------- 6) docs + qualify
def test_docs_and_qualify_mention_122_and_memory():
    here = Path(__file__).parents[1]
    q = (here / "tools" / "qualify_1_6.sh").read_text()
    assert "Dirlume 2.0.0-a4 qualify" in q and "--context" in q and "swap" in q
    readme = (here / "README.md").read_text()
    assert "1.2.2" in readme and "--context" in readme and "LLAMA_ARG_CACHE_RAM" in readme
    assert "/Users/" not in q and "Documents/03" not in q   # no real paths or names
