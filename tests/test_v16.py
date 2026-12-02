"""1.6 sensitive files: deterministic detectors (keys, credentials, PII) with false-positive checks, proposals into
_Sensitive_Data/<category>/<old folder>/, precedence over renames and identical files (never deleted), project folders
report-only, mode 700 + undo, second run 0, the optional local classifier (fake), no matched text anywhere, deep scan,
CLI flag, TUI. Every fixture is synthetic and generated at test time (no key material is stored in this file)."""
import json
import os
import random
import stat
from pathlib import Path

import pytest
from conftest import snapshot
from textual.widgets import Checkbox, DataTable, Static

from dirlume import cli, review
from dirlume import sensitive as sens
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.tidy import TidyConfig, tidy_scan
from dirlume.tui import DirlumeApp
from dirlume.workspace import Workspace

BRAILLE = Graphics("braille", "test", None, (10, 20))
RND = random.Random(16)
D5 = "-" * 5


def b64(n: int) -> str:
    return "".join(RND.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789") for _ in range(n))


def pem(kind: str = "OPENSSH ") -> str:
    body = "\n".join(b64(64) for _ in range(4))       # 1.6.2: a believable body (header, base64 lines, matching END)
    return f"{D5}BEGIN {kind}PRIVATE KEY{D5}\n{body}\n{D5}END {kind}PRIVATE KEY{D5}\n"


def pgp() -> str:
    return f"{D5}BEGIN PGP PRIVATE KEY BLOCK{D5}\nVersion: synthetic\n\n" + "\n".join(b64(64) for _ in range(3)) + "\n"


CARD = "4539 1488 " + "0343 6467"              # Luhn + IIN valid, synthetic (1.6.2 ignores the well-known test numbers)
SSN = "219-09-" + "9998"                      # a valid-format number from the published example range
GH = "gh" + "p_" + b64(36)
AWS = "AKIA" + "QZSYNTHETIC7TEST"
SLACK = "xox" + "b-" + "1234567890-" + b64(24)
ROUTING = "0110" + "00015"                    # passes the ABA checksum


def w(root: Path, rel: str, data) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "Docs"
    key = pem()
    w(root, "Keys/deploy key.txt", key)
    w(root, "Archive/old deploy key.txt", key)
    w(root, "Notes/id_rsa", "synthetic bytes under a key-like name\n")
    w(root, "Archive/random.txt", "synthetic bytes under a key-like name\n")     # copy of a weak (name-only) hit: left alone
    w(root, "Archive/tests/key copy.txt", key)      # 1.6.2: a test-tree copy is weak by itself -> identical copy of a strong hit
    w(root, "Notes/id_ed25519.pub", "ssh-ed25519 " + b64(68) + " synthetic\n")
    w(root, "Config/.env", "API_" + "KEY=" + b64(24) + "\n")
    w(root, "Config/token.cfg", "token = " + GH + "\n")
    w(root, "People/2024-01-05 Passport.txt", "Passport\nPassport No: X" + "1234567\n")
    w(root, "People/record.txt", "SSN: " + SSN + "\n")
    w(root, "Money/card.txt", "Visa " + CARD + " exp 01/30\n")
    w(root, "Misc/order.txt", "Order " + "4111" * 3 + "1112 shipped\n")          # fails Luhn
    w(root, "Misc/meeting.txt", "Meeting 123-11-2024 room 4\n")                   # SSN-looking date
    w(root, "Misc/prose.txt", "Change your password often; a long password is a good password.\n")
    w(root, "Misc/2023-05-01 Plan.txt", "a bad name")                            # an ordinary rename
    w(root, "Proj/pyproject.toml", "[project]\nname='x'\n")
    w(root, "Proj/.env", "PASS" + "WORD=" + b64(16) + "\n")
    return root


def items(plan, change="sensitive"):
    return [i for i in plan.items if i.change == change]


# ---------------------------------------------------------------- detectors
def test_luhn_iin_ssn_routing_rules():
    assert sens.luhn_ok("4111111111111111") and not sens.luhn_ok("4111111111111112")
    assert sens.is_card(CARD) and not sens.is_card("4111 1111 1111 1112") and not sens.is_card("1234 5678 9012 3452")
    assert sens.is_card("378282246310005") and not sens.is_card("0000000000000000")
    assert not sens.ssn_ok("000", "12", "3456") and not sens.ssn_ok("666", "12", "3456") and not sens.ssn_ok("901", "12", "3456")
    assert not sens.ssn_ok("219", "00", "3456") and not sens.ssn_ok("219", "09", "0000") and sens.ssn_ok("219", "09", "9998")
    assert sens.routing_ok(ROUTING) and not sens.routing_ok("011000016") and not sens.routing_ok("111111111")


@pytest.mark.parametrize("text,cat,rule", [
    (pem("RSA "), "Keys", "pem-private"), (pem(), "Keys", "pem-private"),
    (pgp(), "Keys", "pgp-private"),
    ("token = " + GH, "Credentials", "github-token"), ("id " + AWS, "Credentials", "aws-access-key"),
    ("bot " + SLACK, "Credentials", "slack-token"), ("OPENAI=sk-" + "proj-" + b64(40) + "9", "Credentials", "openai-key"),
    ("db_password = " + b64(12) + "7", "Credentials", "secret-assignment"),
    ("SSN: " + SSN, "Identity", "us-ssn"), ("Visa " + CARD + " exp 01/30", "Financial", "luhn-card"),
    (f"Routing number {ROUTING} Account 12345678901", "Financial", "bank-routing-account"),
    ("Form W-2 Wage and Tax Statement 2025", "Financial", "form-w2"),
    ("Patient: X\nDOB: 1900-01-01\nDiagnosis: synthetic", "Medical", "medical-record"),
])
def test_text_rules_hit(tmp_path, text, cat, rule):
    h = sens.detect(w(tmp_path, "f.txt", text))
    assert h is not None and (h.category, h.rule) == (cat, rule) and h.confidence >= sens.MIN_CONFIDENCE
    assert text not in h.why() and "never shown" in h.why()


@pytest.mark.parametrize("name,text", [
    ("order.txt", "Order 4111111111111112 shipped"),                  # 16 digits failing Luhn
    ("meeting.txt", "Meeting 123-11-2024 in room 4"),                # SSN-looking date
    ("bank.txt", "Routing number 011000016 account 1234567"),        # routing number failing the checksum
    ("id_ed25519.pub", "ssh-ed25519 AAAAC3Nza synthetic"),           # public key
    ("prose.txt", "Remember to change your password. A password manager helps."),
    ("conf.txt", "password = ${DB_PASSWORD}\napi_key: <your-key-here>\n"),
    ("phone.txt", "Call 555-123-4567"), ("isbn.txt", "ISBN 978-3-16-148410-0"),
    ("Room 1040.jpg", "not text"), (".env.example", "API_KEY=changeme"),
])
def test_false_positives(tmp_path, name, text):
    assert sens.detect(w(tmp_path, name, text)) is None


def test_names_extensions_keynote_and_placeholders(tmp_path):
    assert sens.detect(w(tmp_path, "vault.kdbx", os.urandom(64))).category == "Keys"
    assert sens.detect(w(tmp_path, "id_ed25519", "synthetic")).rule == "ssh-key-name"
    assert sens.detect(w(tmp_path, ".netrc", "machine x login y")).category == "Credentials"
    assert sens.detect(w(tmp_path, "Slides.key", b"PK\x03\x04" + os.urandom(64))) is None          # Keynote, not a key
    assert sens.detect(w(tmp_path, "server.key", pem("EC "))).rule == "pem-private"
    assert sens.detect(w(tmp_path, "Tax 2024 W-2.pdf", b"%PDF-1.4 binary")).category == "Financial"  # binary: name only
    assert sens.detect(w(tmp_path, "scan.pdf", b"%PDF-1.4 " + CARD.encode())) is None              # binary content unread
    big = w(tmp_path, "late.txt", "x" * (sens.WINDOW + 10) + " SSN: " + SSN)
    assert sens.detect(big) is None                                                                 # bounded window

    class St:   # a dataless placeholder is never opened
        st_mode, st_size, st_blocks, st_flags = stat.S_IFREG | 0o644, 10, 0, 0x40000000
    assert sens.detect(w(tmp_path, "id_rsa2.txt", pem()), st=St()) is None


# ---------------------------------------------------------------- tidy plans
def test_tidy_proposes_with_precedence_and_project_report_only(tree):
    plan = tidy_scan(tree, TidyConfig())
    s = {i.src: i for i in items(plan)}
    assert s["Keys/deploy key.txt"].target == "_Sensitive_Data/Keys/Keys/deploy key.txt"
    assert s["Archive/tests/key copy.txt"].sensitive == "Keys" and "identical copy" in s["Archive/tests/key copy.txt"].why_name
    assert s["People/2024-01-05 Passport.txt"].name == "2024-01-05 Passport.txt"     # wins over the rename rules
    assert s["Config/token.cfg"].target == "_Sensitive_Data/Credentials/Config/token.cfg"
    # 1.6.2: name-only (Notes/id_rsa) and key=value in a config file (Config/.env) are report-only
    assert "Notes/id_rsa" not in s and "Config/.env" not in s and "Archive/random.txt" not in s
    assert not any(x.startswith(("Misc/", "Proj/")) or x.endswith(".pub") for x in s)
    assert [i.src for i in items(plan, "rename")] == ["Misc/2023-05-01 Plan.txt"]
    assert not items(plan, "identical")                                               # sensitive groups are not copies
    t = review.tidy_summary(plan)
    assert t["sensitive_by_category"] == {"Keys": 3, "Credentials": 1, "Identity": 2, "Financial": 1, "Medical": 0, "Other": 0}
    assert t["sensitive_duplicates"] == 1 and t["sensitive_report_only"] == 1 and t["identical_groups"] == 0
    assert t["sensitive_report_only_by_reason"] == {"filename_only": 1, "keyword_kv": 1, "in_project": 1}
    assert t["sensitive_split"]["Credentials"] == {"proposed": 1, "report_only": 2}
    assert any("sensitive files: 7" in x for x in review.summary_lines(plan))


def test_sensitive_never_deleted_even_in_trash_or_permanent_mode(tree):
    for mode in ("trash", "permanent"):
        plan = tidy_scan(tree, TidyConfig(identical=mode))
        assert not [i for i in plan.items if i.deletes] and len(items(plan)) == 7
    plan = tidy_scan(tree, TidyConfig(identical="trash"))
    plan.items[0].action, plan.items[0].change = "trash", "identical"     # a forged delete of a sensitive file
    plan.items[0].keeper, plan.items[0].dest = "Misc/prose.txt", ""
    plan.accept_all()
    plan.hash = plan.compute_hash()
    with pytest.raises(review.PlanMismatch, match="never deleted"):
        review.verify(plan, plan.hash)


def test_apply_chmod_700_second_run_zero_and_undo(tree):
    before = snapshot(tree)
    os.chmod(tree, 0o755)
    plan = tidy_scan(tree, TidyConfig())
    plan.accept_all()
    h = plan.finalize()
    plan.save()
    journal = review.apply_reviewed(plan, h)
    sd = tree / "_Sensitive_Data"
    assert stat.S_IMODE(sd.stat().st_mode) == 0o700 and (sd / "Keys/Keys/deploy key.txt").is_file()
    assert (tree / "Proj/.env").is_file()
    rows = [json.loads(x) for x in journal.read_text().splitlines()]
    assert any(r.get("kind") == "chmod" and r.get("path") == "_Sensitive_Data" for r in rows)
    again = tidy_scan(tree, TidyConfig())
    assert again.items == []
    from dirlume import apply as applymod
    applymod.undo(tree)
    assert snapshot(tree) == before and not sd.exists()


def test_existing_folder_mode_restored_by_undo(tree):
    (tree / "_Sensitive_Data").mkdir(mode=0o755)
    os.chmod(tree / "_Sensitive_Data", 0o755)
    plan = tidy_scan(tree, TidyConfig())
    plan.accept_all()
    review.apply_reviewed(plan, plan.finalize())
    assert stat.S_IMODE((tree / "_Sensitive_Data").stat().st_mode) == 0o700
    from dirlume import apply as applymod
    applymod.undo(tree)
    assert stat.S_IMODE((tree / "_Sensitive_Data").stat().st_mode) == 0o755


def test_no_matched_text_in_plan_cache_or_output(tree, capsys):
    assert cli.main(["tidy", str(tree), "--json"]) == 0
    assert cli.main(["tidy", str(tree), "--list"]) == 0
    out = capsys.readouterr().out.encode()
    blobs = [out] + [p.read_bytes() for p in (tree / ".dirlume").rglob("*") if p.is_file()]
    for needle in (b"PRIVATE KEY", GH.encode(), SSN.encode(), CARD.encode(), b"X1234567"):
        assert not any(needle in b for b in blobs)


def test_cli_no_sensitive_and_config_key(tree, capsys):
    assert cli.main(["tidy", str(tree), "--no-sensitive", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["sensitive_mode"] == "off" and d["sensitive"] == 0 and d["identical_groups"] == 2
    st = Settings()
    st.data.setdefault("tidy", {})["sensitive"] = False
    st.save()
    assert cli.main(["tidy", str(tree), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sensitive_mode"] == "off"


def test_sensitive_files_never_reach_titles_or_embeddings(tree):
    seen: list[str] = []
    w(tree, "Notes/IMG_0001.txt", "synthetic camera text long enough to be titled by a model " * 2)

    def embed(texts):
        seen.extend(texts)
        return [[1.0, 0.0] for _ in texts]
    plan = tidy_scan(tree, TidyConfig(stray=True, stray_method="embed", titles=True, chat_model="fake"),
                     embed_fn=embed, ask_title=lambda n, t: (seen.append(t) or "Synthetic Title", 0.9),
                     extract_text=lambda p, e, s: p.read_text(errors="replace"))
    assert items(plan)
    for t in seen:
        assert "PRIVATE" not in t and GH not in t and SSN not in t and "deploy key" not in t and "id_rsa" not in t


def test_local_classifier_fake_and_cache(tree):
    w(tree, "Health/letter.txt", "A synthetic letter about an appointment and results, long enough for the classifier.")
    asked: list[str] = []

    def ask(text):
        asked.append(text)
        return sens.Hit("Medical", "local-classifier", 0.8) if "appointment" in text else None
    plan = tidy_scan(tree, TidyConfig(sensitive_ai=True), ask_sensitive=ask,
                     extract_text=lambda p, e, s: p.read_text(errors="replace"))
    hit = next(i for i in items(plan) if i.src == "Health/letter.txt")
    assert hit.sensitive == "Medical" and hit.para == "_Sensitive_Data/Medical/Health"
    assert not any("PRIVATE" in a for a in asked)                       # rule hits never go to the model
    n = len(asked)
    plan2 = tidy_scan(tree, TidyConfig(sensitive_ai=True), ask_sensitive=ask,
                      extract_text=lambda p, e, s: p.read_text(errors="replace"))
    assert len(asked) == n and review.tidy_summary(plan2)["sensitive_ai"]["cached"] >= 1
    with pytest.raises(ValueError):
        TidyConfig(sensitive=False, sensitive_ai=True).validate()


def test_classify_ai_parses_and_never_returns_text():
    def post(url, body, timeout):
        assert url.startswith("http://127.0.0.1") and body["format"] == "json"
        return {"message": {"content": '{"category": "financial", "confidence": 0.95}'}}
    h = sens.classify_ai("synthetic statement", "phi4-mini", "http://127.0.0.1:11434", post=post)
    assert h == sens.Hit("Financial", "local-classifier", 0.85, "ai_classifier") and h.code == "ai_classifier" and h.strong
    assert sens.classify_ai("x", "m", "http://127.0.0.1:11434", post=lambda *a: {"message": {"content": '{"category":"none"}'}}) is None


def test_partition_parts_and_deep_scan(tree, capsys):
    from dirlume import partition as partmod
    w(tree, "_Sensitive_Data/Keys/Old/kept.txt", "already filed")
    p = partmod.build(tree, max_files=20)
    assert all("_Sensitive_Data" not in f for x in p.parts for f in [*(x.files or []), *x.only])
    assert "_Sensitive_Data/Keys/Old/kept.txt" not in {i.src for i in tidy_scan(tree, TidyConfig()).items}
    from dirlume.deepscan import DeepConfig, deep_scan
    plan = deep_scan(tree, DeepConfig(ocr="off"))
    s = [i for i in plan.items if i.sensitive]
    assert s and all(i.para == "_Sensitive_Data" and i.subfolder == i.sensitive for i in s)
    assert "_Sensitive_Data" in plan.targets.buckets
    plan.accept_all()
    plan.finalize()
    assert all(i.dest.startswith("_Sensitive_Data/") for i in s)
    assert not [i for i in deep_scan(tree, DeepConfig(ocr="off", sensitive=False)).items if i.sensitive]


# ---------------------------------------------------------------- TUI
async def wait_for(pilot, cond, timeout=15):
    for _ in range(int(timeout / 0.05)):
        await pilot.pause(0.05)
        if cond():
            return True
    raise AssertionError("condition not met")


def app_for(root):
    st = Settings()
    st.data["model_chosen"] = True
    st.data["view"]["strategies_after_scan"] = False
    st.save()
    return DirlumeApp(Workspace(str(root)), graphics=BRAILLE, settings=st)


@pytest.mark.asyncio
async def test_tui_review_sensitive_filter_accept_and_toggle(tree):
    from dirlume.tui_review import ReviewScreen
    from dirlume.tui_tidy import TidyDialog
    app = app_for(tree)
    async with app.run_test(size=(140, 44)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None)
        app.action_tidy()
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        box = app.screen.query_one("#t-sens", Checkbox)
        assert box.value is True
        app.screen._start()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), 30)
        for _ in range(4):                               # all -> names -> identical -> stray -> sensitive
            await pilot.press("f")
        await pilot.pause(0.1)
        t = app.screen.query_one("#rv-table", DataTable)
        assert t.row_count == 7 and "sensitive files" in str(app.screen.query_one("#rv-title", Static).render())
        detail = str(app.screen.query_one("#rv-detail", Static).render())
        assert "sensitive (" in detail and "never shown" in detail and "PRIVATE" not in detail
        await pilot.press("a", "x")
        await pilot.pause(0.1)
        c = app.ws.review.counts()
        assert c["accepted"] == 1 and c["rejected"] == 1
        await pilot.press("escape")
        await pilot.pause(0.1)
        app.action_tidy()
        await wait_for(pilot, lambda: isinstance(app.screen, TidyDialog))
        app.screen.query_one("#t-sens", Checkbox).value = False
        await pilot.pause(0.05)
        app.screen._start()
        await wait_for(pilot, lambda: isinstance(app.screen, ReviewScreen), 30)
        assert not any(i.sensitive for i in app.ws.review.items)
        assert app.settings.get("tidy")["sensitive"] is False and app._tidy_cfg().sensitive is False
        await pilot.press("escape")
