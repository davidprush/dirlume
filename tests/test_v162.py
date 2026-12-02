"""1.6.2: tighter sensitive-file rules (strong = proposed, weak = report-only, every hit has a reason code), reason counts
in --json and the TUI, Tidy in the strategies popup, the menu drop-down rows, the installed-model check + fallback, and
no `grep -q` in shipped scripts. Every fixture is synthetic and generated at test time (no key material in this file)."""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest
from textual.widgets import Button, Static

from dirlume import cli, modelpick, review
from dirlume import sensitive as sens
from dirlume.menubar import MenuScreen
from dirlume.tidy import TidyConfig, tidy_scan

RND = random.Random(162)
D5 = "-" * 5
ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def rnd(n: int, alphabet: str = ALNUM) -> str:
    return "".join(RND.choice(alphabet) for _ in range(n))


def pem(kind: str = "RSA ") -> str:
    body = "\n".join(rnd(64, ALNUM + "+/") for _ in range(5))
    return f"{D5}BEGIN {kind}PRIVATE KEY{D5}\n{body}\n{D5}END {kind}PRIVATE KEY{D5}\n"


def w(root: Path, rel: str, data) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


GH = "gh" + "p_" + rnd(36)
AWS = "AKIA" + rnd(16, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
CARD = "4539 1488 " + "0343 6467"


# ---------------------------------------------------------------- false-positive corpus -> report-only or nothing
FALSE_POSITIVES = {
    "app/config.yaml": "database:\n  user: admin\n  password: changeme\n  secret: ${DB_SECRET}\n",
    "app/settings.json": '{"password": "<your password here>", "api_key": "YOUR_API_KEY", "token": null}',
    "app/settings.py": "PASSWORD = os.environ['PASSWORD']\ntoken = get_token()\nsecret_key = settings.SECRET_KEY\n",
    "web/login.js": "const token = req.headers.authorization;\nlet password = form.password.value;\n",
    "web/auth.ts": "export const apiKey = process.env.API_KEY;\nconst accessToken: string = await fetchToken();\n",
    "Notes/prose.txt": "Remember to change your password and keep the secret token safe. Passwords matter.\n",
    "Notes/aws docs.md": "Example key: AKIAIOSFODNN7EXAMPLE and the secret is wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY\n",
    "Shop/test card.txt": "Use the Visa test card 4111 1111 1111 1111 exp 12/30\n",
    "Code/key snippet.py": f'KEY = """{D5}BEGIN PRIVATE KEY{D5}\n...\n{D5}END PRIVATE KEY{D5}"""\n',
}
WEAK = {   # rel -> reason code of the report-only hit
    "Old/credentials.json": ('{"installed": {"client_id": "synthetic"}}', "filename_only"),
    "Old/credentials.txt": ("nothing in here\n", None),          # an ordinary name match is not even a hit
    "Old/passport scan.pdf": (b"%PDF-1.4 synthetic binary", "filename_only"),
    "Old/id_rsa": ("synthetic bytes under a key-like name\n", "filename_only"),
    "Cfg/.env": ("API_KEY=" + rnd(10) + "9aZ\n", "keyword_kv"),
    "Cfg/app.ini": ("[db]\npassword = " + rnd(10) + "7Qx!\n", "keyword_kv"),
    "src/tests/fixture_token.py": ("TOKEN = '" + GH + "'\n", "example_or_test"),
}
STRONG = {  # rel -> (category, reason)
    "Keys/server.key": (pem(), ("Keys", "pem_private_key")),
    "Keys/deploy": (pem("OPENSSH "), ("Keys", "openssh_private_key")),
    "Ops/deploy.sh": ("export GITHUB_TOKEN=" + GH + "\n", ("Credentials", "github_token")),
    "Ops/aws.cfg": ("aws_access_key_id = " + AWS + "\n", ("Credentials", "aws_access_key")),
    "Notes/logins.txt": ("mail password: " + rnd(9) + "7#Qz\n", ("Credentials", "keyword_kv")),
    "Money/card.txt": ("Visa card " + CARD + " exp 01/30\n", ("Financial", "luhn_card")),
    "People/ssn.txt": ("SSN: 219-09-" + "9998\n", ("Identity", "ssn_valid")),
}


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    root = tmp_path / "Docs"
    for rel, text in FALSE_POSITIVES.items():
        w(root, rel, text)
    for rel, (data, _r) in WEAK.items():
        w(root, rel, data)
    for rel, (data, _c) in STRONG.items():
        w(root, rel, data)
    # a detected project folder: even a real key there is report-only (in_project)
    w(root, "Proj/pyproject.toml", "[project]\nname = 'synthetic'\n")
    w(root, "Proj/.git/HEAD", "ref: refs/heads/main\n")
    w(root, "Proj/keys/real.pem", pem())
    # vendor / lock / minified: never scanned
    w(root, "Site/node_modules/pkg/id_rsa", pem())
    w(root, "Site/package-lock.json", '{"token": "' + GH + '"}')
    w(root, "Site/app.min.js", "var t='" + GH + "';")
    return root


def test_false_positives_are_never_proposed(tmp_path):
    for rel, text in FALSE_POSITIVES.items():
        h = sens.detect(w(tmp_path, rel, text), Path(rel).name, rel=rel)
        assert h is None or not h.strong, (rel, h)


def test_weak_hits_carry_reason_and_are_report_only(tmp_path):
    for rel, (data, reason) in WEAK.items():
        h = sens.detect(w(tmp_path, rel, data), Path(rel).name, rel=rel)
        if reason is None:
            assert h is None, rel
        else:
            assert h is not None and not h.strong and h.code == reason and h.strength == "weak", (rel, h)


def test_strong_real_format_hits(tmp_path):
    for rel, (data, (cat, reason)) in STRONG.items():
        h = sens.detect(w(tmp_path, rel, data), Path(rel).name, rel=rel)
        assert h is not None and h.strong and (h.category, h.code) == (cat, reason), (rel, h)
    assert "matched text is never shown" in h.why() and "reason " in h.why()


def test_context_rules():
    assert sens.context_of("x.js", "node_modules/a/x.js") == "skip"
    assert sens.context_of("yarn.lock") == "skip" and sens.context_of("app.min.js") == "skip"
    assert sens.context_of("conf.py", "tests/conf.py") == "example"
    assert sens.context_of("notes.txt", "Docs/notes.txt") == ""       # a personal 'Docs' folder is not a docs tree
    assert sens.context_of("Blood test results.pdf", "Health/tests/Blood test results.pdf") == ""   # documents keep their hits
    assert sens.kind_of("a.yaml") == "config" and sens.kind_of("a.py") == "code" and sens.kind_of("a.pdf") == "doc"
    assert sens.kind_of(".env.local") == "config"
    assert not sens.plausible_secret("changeme") and not sens.plausible_secret("os.environ['X']")
    assert not sens.plausible_secret("my_variable_name") and sens.plausible_secret("q7Rt!x2Lm9")
    h = sens.Hit("Keys", "pem-private", 0.99, "pem_private_key")
    assert h.weak("in_project").code == "in_project" and not h.weak().strong and h.weak().code == "pem_private_key"
    assert sens.best([h.weak(), sens.Hit("Credentials", "secret-assignment", 0.75, "keyword_kv")]).code == "keyword_kv"


def test_tidy_counts_by_reason_and_category(corpus):
    plan = tidy_scan(corpus, TidyConfig())
    prop = {i.src for i in plan.items if i.change == "sensitive"}
    assert prop == set(STRONG)
    t = review.tidy_summary(plan)
    assert t["sensitive"] == len(STRONG)
    assert t["sensitive_proposed_by_reason"] == {"keyword_kv": 1, "aws_access_key": 1, "github_token": 1, "luhn_card": 1,
                                                 "openssh_private_key": 1, "pem_private_key": 1, "ssn_valid": 1}
    ro = t["sensitive_report_only_by_reason"]
    assert ro["filename_only"] == 3 and ro["keyword_kv"] == 2 and ro["example_or_test"] == 1 and ro["in_project"] >= 1
    assert ro["pem_header_only"] == 1                                   # the code snippet with a bare header
    assert t["sensitive_weak"] == 7 and t["sensitive_weak_by_category"]["Credentials"] == 4
    assert t["sensitive_split"]["Credentials"]["proposed"] == 3
    assert t["sensitive_report_only_total"] == sum(v["report_only"] for v in t["sensitive_split"].values())
    reasons = t["sensitive_reasons"]
    assert reasons["keyword_kv"] == 3 and sum(reasons.values()) == t["sensitive"] + sum(ro.values())
    blob = json.dumps(t)
    for rel in list(STRONG) + list(WEAK):     # counts only: no names in the summary
        assert Path(rel).name not in blob
    assert GH not in blob and "BEGIN" not in blob
    rep = plan.report["sensitive"]
    assert all(set(x) == {"src", "category", "reason"} for x in rep["weak_files"])    # stays inside .dirlume, no contents


def test_weak_duplicates_left_alone_and_not_deleted(tmp_path):
    root = tmp_path / "R"
    w(root, "A/id_rsa", "synthetic bytes\n")
    w(root, "B/copy.txt", "synthetic bytes\n")
    plan = tidy_scan(root, TidyConfig(identical="permanent"))
    assert not [i for i in plan.items if i.deletes or i.change in ("identical", "sensitive")]
    assert plan.report["sensitive"]["weak_groups"] == 1


def test_cli_json_has_reason_keys(corpus, capsys):
    rc = cli.main(["tidy", str(corpus), "--json"])
    assert rc in (0, None)
    d = json.loads(capsys.readouterr().out)
    for k in ("sensitive_reasons", "sensitive_report_only_by_reason", "sensitive_proposed_by_reason", "sensitive_split",
              "sensitive_ai_report_only_by_category"):
        assert k in d
    assert d["sensitive_report_only_by_reason"]["filename_only"] == 3


def test_classifier_cache_survives_version_and_rule_entries_are_rechecked(tmp_path, monkeypatch):
    root = tmp_path / "R"
    w(root, "Docs/a.txt", "alpha synthetic text for the classifier " * 5)
    w(root, "Docs/b.txt", "bravo synthetic text, password: hunter2 old rule bait " * 3)
    asked: list[str] = []

    def ask(text):
        asked.append(text[:5])
        return sens.Hit("Medical", "local-classifier", 0.85) if text.startswith("alpha") else None
    kw = {"ask_sensitive": ask, "extract_text": lambda p, e, s: p.read_text()}
    plan = tidy_scan(root, TidyConfig(sensitive_ai=True), **kw)
    assert {i.src for i in plan.items if i.change == "sensitive"} == {"Docs/a.txt"} and len(asked) == 2
    import dirlume
    monkeypatch.setattr(dirlume, "__version__", "9.9.9")     # the cache key holds sha + model + AI_VERSION, not the version
    asked.clear()
    plan = tidy_scan(root, TidyConfig(sensitive_ai=True), **kw)
    assert asked == [] and review.tidy_summary(plan)["sensitive_ai"]["cached"] == 2
    # an entry an OLD rule wrote (1.6.1 keyword rule) is re-checked with today's rules, not trusted
    from dirlume.deepscan import DeepCache
    cache = DeepCache(root)
    from dirlume.identical import sha256_file
    k = DeepCache.key(sha256_file(root / "Docs/b.txt"), "sensitive-ai", "phi4-mini", sens.AI_VERSION)
    cache.put(k, ["Credentials", 0.75, "secret-assignment"])
    cache.close()
    plan = tidy_scan(root, TidyConfig(sensitive_ai=True), **kw)
    assert "Docs/b.txt" not in {i.src for i in plan.items if i.change == "sensitive"}


# ---------------------------------------------------------------- installed-model check + fallback (mocked /api/tags)
def tags(*names):
    def fetch(url):
        if url.endswith("/api/tags"):
            return {"models": [{"name": n} for n in names]}
        raise OSError("404")
    return fetch


def test_pick_requested_then_app_then_defaults_then_rules():
    ep = "http://127.0.0.1:11434"
    assert modelpick.pick("deepseek-r1:8b", ep, app="", fetch=tags("deepseek-r1:8b", "phi4-mini:latest"))[0] == "deepseek-r1:8b"
    m, note = modelpick.pick("deepseek-r1:8b", ep, app="", fetch=tags("qwen3.5:9b", "phi4-mini:latest"))
    assert m == "qwen3.5:9b" and "fallback" in note and "deepseek-r1:8b" in note
    assert modelpick.pick("deepseek-r1:8b", ep, app="gemma3:4b", fetch=tags("gemma3:4b", "qwen3.5:9b"))[0] == "gemma3:4b"
    assert modelpick.pick("deepseek-r1:8b", ep, app="", fetch=tags("phi4-mini:latest"))[0] == "phi4-mini"
    m, note = modelpick.pick("deepseek-r1:8b", ep, app="", fetch=tags("llama3.2"))
    assert m is None and "rules only" in note and "never pulled" in note
    assert modelpick.pick("x", ep, app="", fetch=lambda url: (_ for _ in ()).throw(OSError("down")))[0] == "x"   # unlistable
    lm = modelpick.pick("y", "http://127.0.0.1:1234/v1", app="",
                        fetch=lambda url: {"data": [{"id": "phi4-mini"}]} if url.endswith("/v1/models") else (_ for _ in ()).throw(OSError()))
    assert lm[0] == "phi4-mini"
    from dirlume.localonly import LocalOnlyError
    with pytest.raises(LocalOnlyError):
        modelpick.pick("x", "https://api.x.ai/v1", fetch=tags("x"))      # local-only: never listed


def test_rank_strategies_falls_back_and_reports_model(monkeypatch, small_tree):
    from dirlume import strategy
    from dirlume.llm import LLMConfig
    from dirlume.workspace import Workspace
    monkeypatch.setattr(modelpick, "installed", lambda ep, fetch=None, fresh=False: frozenset({"qwen3.5:9b"}))
    seen = {}

    def fake_post(url, payload, auth, timeout):
        seen["model"] = payload["model"]
        return {"choices": [{"message": {"content": json.dumps({"strategies": [{"id": k, "score": 50, "reason": "r"}
                                                                             for k in strategy.CANDIDATES]})}}]}
    monkeypatch.setattr("dirlume.llm._post", fake_post)
    ws = Workspace(small_tree)
    ws.scan()
    ws.llm = LLMConfig(provider="ollama", model="deepseek-r1:8b")
    errors = ws.rank_strategies()
    assert seen["model"] == "qwen3.5:9b" and ws.rank_model == "qwen3.5:9b"
    assert any("fallback" in e and "deepseek-r1:8b" in e for e in errors)
    assert not any("ranking failed" in e for e in errors)
    monkeypatch.setattr(modelpick, "installed", lambda ep, fetch=None, fresh=False: frozenset())
    errors = ws.rank_strategies()
    assert ws.rank_model == "" and any("rules only" in e for e in errors)


def test_sensitive_classifier_model_fallback(monkeypatch, tmp_path):
    root = tmp_path / "R"
    w(root, "a.txt", "synthetic words for a classifier check " * 5)
    monkeypatch.setattr(modelpick, "installed", lambda ep, fetch=None, fresh=False: frozenset({"qwen3.5:9b"}))
    used = []
    monkeypatch.setattr(sens, "classify_ai", lambda text, model, *a, **k: used.append(model))
    monkeypatch.setattr(sens, "unload", lambda *a, **k: True)
    plan = tidy_scan(root, TidyConfig(sensitive_ai=True, sensitive_model="phi4-mini"),
                     extract_text=lambda p, e, s: p.read_text())
    assert used == ["qwen3.5:9b"] and plan.report["sensitive"]["ai"]["model"] == "qwen3.5:9b"
    assert any("fallback" in x for x in plan.warnings)


# ---------------------------------------------------------------- TUI
@pytest.mark.asyncio
async def test_strategies_popup_has_tidy_and_menu_rows_fit(small_tree):
    from test_tui_v1 import app_for, scanned

    from dirlume.tui import StrategyScreen
    from dirlume.tui_tidy import TidyDialog
    app = app_for(small_tree)
    async with app.run_test(size=(160, 48)) as pilot:
        await scanned(pilot, app)
        app.action_strategies()
        await pilot.pause(0.2)
        assert isinstance(app.screen, StrategyScreen)
        assert app.screen.query_one("#tidy", Button)
        assert "Tidy (z)" in str(app.screen.query_one("#strat-tidy-help", Static).render())
        await pilot.press("z")
        await pilot.pause(0.3)
        assert isinstance(app.screen, TidyDialog)
        await pilot.press("escape")
        await pilot.pause(0.2)
        for i in range(len(app.menus)):
            app.action_open_menu(i)
            await pilot.pause(0.1)
            scr = app.screen
            assert isinstance(scr, MenuScreen)
            rows = [r for r in scr.rows() if r is not None]
            assert len({r.cell_len for r in rows}) == 1 and rows[0].cell_len <= MenuScreen.MAX_WIDTH
            assert not any(g in r.plain for r in rows for g in "⏎↵↩")
            await pilot.press("escape")
            await pilot.pause(0.05)


@pytest.mark.asyncio
async def test_review_shows_reason_column_and_counts(corpus):
    from test_tui_v1 import app_for

    from dirlume.tui_review import ReviewScreen, sensitive_counts_text, sensitive_reason
    plan = tidy_scan(corpus, TidyConfig())
    txt = sensitive_counts_text(plan).plain
    assert "Credentials 3/" in txt and "filename_only 3" in txt and "pem_private_key 1" in txt
    for rel in list(STRONG) + list(WEAK):
        assert Path(rel).name not in txt
    reasons = {sensitive_reason(i) for i in plan.items if i.sensitive}
    assert reasons == {"pem_private_key", "openssh_private_key", "github_token", "aws_access_key", "keyword_kv", "luhn_card",
                       "ssn_valid"}
    app = app_for(corpus)
    async with app.run_test(size=(140, 44)) as pilot:
        app.ws.review = plan
        app.push_screen(ReviewScreen(plan))
        await pilot.pause(0.3)
        assert "sensitive (proposed/report-only)" in str(app.screen.query_one("#rv-sens", Static).render())
        assert "Accept (a)" in str(app.screen.query_one("#rv-buttons").query_one("#rv-accept").label)   # 1.6.5: buttons


def test_no_grep_q_in_shipped_scripts():
    tools = Path(__file__).resolve().parent.parent / "tools"
    for p in sorted(tools.glob("*.sh")):
        assert not re.search(r"\bgrep(\s+-[A-Za-z]+)*\s+-[A-Za-z]*q", p.read_text()), p.name
