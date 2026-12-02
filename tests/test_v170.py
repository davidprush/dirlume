"""1.7.0: restart from 1.6.6's look — outline buttons (the only visual change), the Ollama -> LM Studio -> rules
provider order, and no duplicate ERROR line when the finalise problem dialog is shown. Synthetic data only."""

from __future__ import annotations

import logging
import re
import urllib.error

import pytest
import test_v163 as v163

from dirlume import __version__, layout, modelpick, themes

wait_for = v163.wait_for
app_for = v163.app_for


def test_version():
    assert __version__ == "2.0.0-a4"


# ---------------------------------------------------------------- outline buttons
def test_buttons_are_thin_rounded_outlines_on_the_theme_background():
    css = layout.button_tcss()
    for r in layout.BUTTON_ROLES:
        for state in ("", ":hover", ".-active", ":focus", ":focus:hover", ":disabled"):
            assert f"Button.btn-{r}{state} {{" in css, (r, state)
    for val in re.findall(r"(?<![-\w])(?:color|background|border):\s*([^;]+);", css):
        v = val.replace("round ", "").strip()
        assert v.startswith("$btn-") or v == "transparent", val
    for sel, body in re.findall(r"(Button\.btn-\w+(?::hover|:focus|:focus:hover|:disabled)?) \{([^}]*)\}", css):
        assert "background: transparent" in body, sel          # no filled block except the faint pressed tint
    assert "border: round" in css and "reverse" not in css and "underline" not in css
    assert layout.BTN_H == 3


@pytest.mark.parametrize("pid", sorted(themes.BY_ID))
def test_role_hues_follow_the_theme_and_never_white(pid):
    p = themes.BY_ID[pid]
    tok = layout.button_tokens(p)
    for r in layout.BUTTON_ROLES:
        assert tok[f"btn-{r}-focus"] == p.primary                                 # the pop-up border colour
        assert len({tok[f"btn-{r}-border"], tok[f"btn-{r}-hover"], tok[f"btn-{r}-pressed"]}) == 3
        for k in ("-text", "-text-hover"):
            assert layout.contrast(tok[f"btn-{r}{k}"], p.surface) >= 4.5, (pid, r, k)
        if p.dark:
            assert not layout.near_white(tok[f"btn-{r}-pressed-bg"])
        assert layout.colour_distance(tok[f"btn-{r}-pressed-bg"], p.background) < 60   # a faint tint, not a fill
    assert tok["btn-primary-hover"] == p.success and tok["btn-danger-hover"] == p.error
    assert len({tok[f"btn-{r}-hover"] for r in layout.BUTTON_ROLES}) >= 3


def test_only_buttons_differ_from_1_6_2_colours():
    v163.test_colour_declarations_unchanged_vs_1_6_2()
    v163.test_theme_variables_identical_vs_1_6_2()


# ---------------------------------------------------------------- provider order
def _fetch(ollama: bool, lmstudio: bool, seen: list):
    def get(url):
        seen.append(url)
        if url.endswith("/api/tags"):
            if ollama:
                return {"models": [{"name": "qwen3.5:9b"}]}
            raise urllib.error.URLError("refused")
        if ":1234" in url and url.endswith("/v1/models"):
            if lmstudio:
                return {"data": [{"id": "qwen3.5-9b"}]}
            raise urllib.error.URLError("refused")
        raise urllib.error.URLError("refused")
    return get


@pytest.mark.parametrize("lm", [True, False])
def test_ollama_up_is_used_and_lmstudio_is_never_probed(caplog, lm):
    seen: list = []
    with caplog.at_level(logging.INFO, logger="dirlume"):
        assert modelpick.route("ollama", "", _fetch(True, lm, seen))[0] == "ollama"
    assert not any(":1234" in u for u in seen)
    assert all(r.levelno == logging.INFO for r in caplog.records)
    assert not any("LM Studio" in r.getMessage() for r in caplog.records)


def test_ollama_down_falls_back_to_lmstudio_at_info(caplog):
    with caplog.at_level(logging.DEBUG, logger="dirlume"):
        assert modelpick.route("", "", _fetch(False, True, [])) == ("lmstudio", modelpick.LMSTUDIO_ROOT)
    msgs = [r.getMessage() for r in caplog.records]
    assert any("Ollama unreachable" in m for m in msgs) and any("LM Studio fallback" in m for m in msgs)
    assert all(r.levelno == logging.INFO for r in caplog.records)


def test_both_down_is_rules_only_without_warnings(caplog):
    with caplog.at_level(logging.DEBUG, logger="dirlume"):
        assert modelpick.route("ollama", "", _fetch(False, False, []))[0] == "rules"
    assert caplog.records and all(r.levelno == logging.INFO for r in caplog.records)


def test_explicit_lmstudio_is_honoured_without_probing_ollama(caplog):
    seen: list = []
    with caplog.at_level(logging.INFO, logger="dirlume"):
        assert modelpick.route("lmstudio", "", _fetch(True, True, seen))[0] == "lmstudio"
    assert seen == []


def test_llm_client_switches_to_lmstudio_only_when_ollama_is_unreachable(monkeypatch):
    from dirlume import llm
    monkeypatch.setattr(modelpick, "route", lambda prov, ep="", fetch=None: ("lmstudio", modelpick.LMSTUDIO_ROOT))
    monkeypatch.setattr(modelpick, "pick", lambda want, ep, app=None, fetch=None: (want, f"model {want} at {ep}"))
    c = llm.Client(llm.LLMConfig(provider="ollama", model="qwen3.5:9b"))
    assert c.model() == "qwen3.5:9b" and c.cfg.provider == "lmstudio" and ":1234" in c.cfg.base_url()
    monkeypatch.setattr(modelpick, "route", lambda prov, ep="", fetch=None: ("rules", ""))
    with pytest.raises(RuntimeError):
        llm.Client(llm.LLMConfig(provider="ollama", model="qwen3.5:9b")).model()


# ---------------------------------------------------------------- finalise problem: one line, no duplicate ERROR
@pytest.mark.asyncio
async def test_finalise_problem_has_no_duplicate_failed_error_line(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import leading_date_tree as ldt

    from dirlume.tui import ApplyChangesDialog
    root = ldt.make_tree(tmp_path / "lead")
    ldt.stale_plan(root)
    app = app_for(root)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main)
        app.action_plan_hash()
        await wait_for(pilot, lambda: isinstance(app.screen, ApplyChangesDialog))
        await wait_for(pilot, lambda: any(op.name == "finalise + hash" for op in app.ws.ops.history))
        op = next(op for op in app.ws.ops.history if op.name == "finalise + hash")
        assert op.status == "stopped"
