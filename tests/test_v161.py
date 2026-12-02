"""1.6.1: classifier-only sensitive hits — 'Other' report-only by default, confidence threshold, proposed vs report-only
counts. Synthetic files and a fake classifier only."""
from __future__ import annotations

from pathlib import Path

import pytest

from dirlume import cli, review
from dirlume import sensitive as sens
from dirlume.settings import Settings
from dirlume.tidy import TidyConfig, tidy_scan

FILLER = " synthetic filler text for the classifier, nothing real here." * 3
_R = __import__("random").Random(161)
_B = "\n".join("".join(_R.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/") for _ in range(64)) for _ in range(4))
PEM = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + _B + "\n-----END " + "OPENSSH PRIVATE KEY-----\n"   # synthetic, made at run time
ANSWERS = {"note-other": ("Other", 0.85), "note-medical-hi": ("Medical", 0.85), "note-medical-lo": ("Medical", 0.7),
           "note-identity-hi": ("Identity", 0.8), "note-plain": None}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    r = tmp_path / "root"
    (r / "Docs").mkdir(parents=True)
    for n in ANSWERS:
        (r / "Docs" / f"{n}.txt").write_text(n + FILLER)
    (r / "Docs" / "deploy.txt").write_text(PEM)        # deterministic hit (Keys)
    return r


def ask(text: str):
    for n, ans in ANSWERS.items():
        if text.startswith(n) and ans:
            return sens.Hit(ans[0], "local-classifier", ans[1])
    return None


def scan(tree, **kw):
    return tidy_scan(tree, TidyConfig(sensitive_ai=True, **kw), ask_sensitive=ask,
                     extract_text=lambda p, e, s: p.read_text(errors="replace"))


def proposed(plan):
    return {i.src.rsplit("/", 1)[-1]: i.sensitive for i in plan.items if i.change == "sensitive"}


def test_defaults_other_report_only_and_threshold(tree):
    plan = scan(tree)
    p = proposed(plan)
    assert p == {"deploy.txt": "Keys", "note-medical-hi.txt": "Medical", "note-identity-hi.txt": "Identity"}
    t = review.tidy_summary(plan)
    assert t["sensitive_ai_report_only"] == 2
    assert t["sensitive_ai_report_only_by_category"] == {"Other": 1, "Medical": 1}
    sp = t["sensitive_split"]
    assert sp["Other"] == {"proposed": 0, "report_only": 1}
    assert sp["Medical"] == {"proposed": 1, "report_only": 1}
    assert sp["Keys"] == {"proposed": 1, "report_only": 0}
    assert t["sensitive_ai"]["report_only"] == 2 and t["sensitive_ai"]["other"] is False
    line = review.sensitive_line(plan)
    assert "classifier report-only (not proposed) 2" in line and "Other 1" in line
    assert "note-" not in line and "deploy" not in line and "note-" not in str(t)   # counts only, never names


def test_cached_answers_keep_the_split(tree):
    scan(tree)
    plan = scan(tree)                                   # second run answers from the cache
    assert review.tidy_summary(plan)["sensitive_ai"]["cached"] >= 4
    assert set(proposed(plan)) == {"deploy.txt", "note-medical-hi.txt", "note-identity-hi.txt"}


def test_opt_in_other_and_lower_threshold(tree):
    p = proposed(scan(tree, sensitive_ai_other=True))
    assert p.get("note-other.txt") == "Other" and "note-medical-lo.txt" not in p
    p = proposed(scan(tree, sensitive_ai_other=True, sensitive_ai_min=0.6))
    assert {"note-other.txt", "note-medical-lo.txt", "deploy.txt"} <= set(p)
    assert review.tidy_summary(scan(tree, sensitive_ai_min=0.6))["sensitive_ai_report_only_by_category"] == {"Other": 1}


def test_deterministic_hits_ignore_ai_threshold(tree):
    p = proposed(scan(tree, sensitive_ai_min=1.0))
    assert p == {"deploy.txt": "Keys"}


def test_threshold_validation():
    with pytest.raises(ValueError):
        TidyConfig(sensitive_ai_min=1.5).validate()
    assert TidyConfig().sensitive_ai_other is False and TidyConfig().sensitive_ai_min == 0.8


def test_cli_flags(tmp_path):
    st = Settings(tmp_path / "s.json")
    a = cli.build_parser().parse_args(["tidy", str(tmp_path), "--sensitive-ai", "--sensitive-ai-other", "--sensitive-ai-min", "0.7"])
    cfg = cli._tidy_config(a, st)
    assert cfg.sensitive_ai and cfg.sensitive_ai_other and cfg.sensitive_ai_min == 0.7
    cfg = cli._tidy_config(cli.build_parser().parse_args(["tidy", str(tmp_path), "--sensitive-ai"]), st)
    assert cfg.sensitive_ai_other is False and cfg.sensitive_ai_min == 0.8


def test_no_classifier_no_ai_counts(tree):
    t = review.tidy_summary(tidy_scan(tree, TidyConfig()))
    assert t["sensitive_ai_report_only"] == 0 and t["sensitive_split"]["Keys"]["proposed"] == 1
