"""Model servers through a real (fake) HTTP server: probe, analysis, strategy re-rank, name stems,
embeddings, and every failure mode (down, slow, bad JSON, HTTP 500, prose instead of JSON)."""
import time

import pytest
from fakellm import FakeLLM

from dirlume import models, sysinfo
from dirlume.llm import LLMConfig
from dirlume.workspace import Workspace


@pytest.fixture
def fake():
    f = FakeLLM()
    yield f
    f.close()


def cfg(f, timeout=5.0):
    c = LLMConfig(provider="ollama", endpoint=f.url + "/v1", model="qwen2.5:7b-instruct")
    c.timeout = timeout
    return c


def test_probe_reads_sizes_arch_and_recommends(fake):
    res = models.probe_all({"ollama": fake.url}, sysinfo.Memory(32 * models.GiB, 24 * models.GiB, True, "t", 22 * models.GiB),
                           include_grok=False)
    by = {m.id: m for m in res.models}
    q = by["qwen2.5:7b-instruct"]
    assert q.layers == 28 and q.kv_heads == 4 and q.loaded and q.tools
    assert q.recommended and q.fit == "fits"
    assert by["llama3.1:70b"].fit == "too big"
    assert by["nomic-embed-text:latest"].kind == "embedding"
    assert res.servers["ollama"].startswith("ok")


def test_full_llm_pipeline(fake, small_tree):
    ws = Workspace(small_tree, llm=cfg(fake))
    ws.scan()
    assert ws.analyse_llm() == []
    assert all(fa.engine != "rules" for fa in ws.facts.values())
    assert ws.rank_strategies() == []
    assert ws.strategies[0].llm_score is not None
    n, errs = ws.llm_name_stems()
    assert n == len(ws.tree.files) and not errs
    ws.set_algorithm("llm")
    p = ws.add_proposal("para")
    assert any("fake" in t for t in p.targets.values())
    snap = ws.ops.snapshot()
    assert snap["llm"]["tokens_in"] >= 0


def test_embeddings_algorithm(fake, small_tree):
    ws = Workspace(small_tree, llm=cfg(fake))
    ws.embed_model = "nomic-embed-text:latest"
    ws.scan()
    p = ws.add_proposal("@embed")
    assert set(p.targets) == {f.id for f in ws.tree.files}


@pytest.mark.parametrize("mode,msg", [("badjson", "not JSON"), ("error", "500"), ("garbage", "JSON"), ("slow", "timeout")])
def test_failures_fall_back_to_rules(small_tree, mode, msg):
    f = FakeLLM(mode, delay=3)
    try:
        ws = Workspace(small_tree, llm=cfg(f, timeout=1))
        ws.scan()
        t = time.monotonic()
        errs = ws.analyse_llm()
        assert errs and msg in " ".join(errs)
        assert time.monotonic() - t < 15
        assert all(fa.engine == "rules" for fa in ws.facts.values())
        ws.propose()
        assert ws.proposals  # still usable
        assert ws.rank_strategies() and all(s.llm_score is None for s in ws.strategies)
    finally:
        f.close()


def test_server_down(small_tree):
    ws = Workspace(small_tree, llm=LLMConfig(provider="ollama", endpoint="http://127.0.0.1:9/v1", model="m"))
    ws.scan()
    errs = ws.analyse_llm()
    assert errs and "reach" in errs[0]
    res = models.probe_all({"ollama": "http://127.0.0.1:9"}, None, include_grok=False)
    assert "not reachable" in res.servers["ollama"] and not res.models


def test_grok_never_probed_even_with_a_key_and_never_stored(monkeypatch, tmp_path):
    """1.2 local-only: a (dummy) XAI_API_KEY changes nothing; Grok is not probed, listed or saved."""
    from dirlume.settings import Settings
    calls = []
    assert models.probe_grok(lambda *a: calls.append(a) or {"data": [{"id": "grok-4"}]}) == []
    monkeypatch.setenv("XAI_API_KEY", "xai-dummy-not-real")
    assert models.probe_grok(lambda *a: calls.append(a) or {"data": [{"id": "grok-4"}]}) == [] and calls == []
    st = Settings(tmp_path / "s.json")
    st.set("llm.api_key_env", "XAI_API_KEY")
    text = (tmp_path / "s.json").read_text()
    assert "xai-dummy-not-real" not in text and "XAI_API_KEY" not in text
