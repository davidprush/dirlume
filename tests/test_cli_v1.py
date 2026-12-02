"""Headless CLI: every subcommand and the naming / algorithm / settings flags."""
import json

import pytest
from fakellm import FakeLLM

from dirlume.cli import SUBCOMMANDS, build_parser, main
from dirlume.settings import Settings


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_every_subcommand_has_help(capsys):
    p = build_parser()
    for cmd in sorted(SUBCOMMANDS):
        with pytest.raises(SystemExit) as e:
            p.parse_args([cmd, "--help"])
        assert e.value.code == 0
        assert capsys.readouterr().out


def test_propose_with_naming_flags(small_tree, capsys):
    code, out, _ = run(capsys, "propose", str(small_tree), "--naming", "date-name-version", "--version-format", "v001",
                       "--method", "chrono")
    assert code == 0 and "naming=date-name-version" in out
    code, out, _ = run(capsys, "dump", str(small_tree), "--which", "1", "--method", "keep", "--template", "{name}_{version}",
                       "--case", "snake")
    assert code == 0 and "Downloads/tax_return_v01.txt" not in out and any(ln.endswith(".txt") and "_" in ln for ln in out.splitlines())


def test_cluster_methods_and_algorithms(small_tree, capsys):
    code, out, _ = run(capsys, "propose", str(small_tree), "--method", "@tfidf", "--method", "@date")
    assert code == 0 and "Content clusters" in out and "Date events" in out and out.count("\n") == 2
    code, out, _ = run(capsys, "propose", str(small_tree), "--algorithm", "tfidf")
    assert code == 0 and out.count("\n") >= 8
    code, out, _ = run(capsys, "methods")
    assert "@tfidf" in out and "agglomerative" in out


def test_dupes_merge_and_undo(small_tree, capsys):
    (small_tree / "again.txt").write_text("random notes")
    code, out, _ = run(capsys, "dupes", str(small_tree), "--similar")
    assert code == 0 and "1 duplicate groups" in out
    code, out, _ = run(capsys, "dupes", str(small_tree), "--merge", "--yes")
    assert code == 0 and "Journal" in out
    assert (small_tree / "again.txt").exists() != (small_tree / "notes.txt").exists()  # exactly one copy left in place
    code, out, _ = run(capsys, "undo", str(small_tree))
    assert code == 0 and (small_tree / "again.txt").exists() and (small_tree / "notes.txt").exists()


def test_stats_search_report(small_tree, capsys, tmp_path):
    code, out, _ = run(capsys, "stats", str(small_tree))
    assert code == 0 and "6 files" in out
    code, out, _ = run(capsys, "stats", str(small_tree), "--json")
    assert json.loads(out)["files"] == 6
    code, out, err = run(capsys, "search", str(small_tree), "ext:md")
    assert code == 0 and "2 match" in err and "sourdough recipe.md" in out
    code, out, _ = run(capsys, "report", str(small_tree), "--format", "json", "--out", str(tmp_path / "r.json"))
    assert code == 0 and json.loads((tmp_path / "r.json").read_text())["files"]
    code, out, err = run(capsys, "search", str(small_tree), "size>lots")
    assert code == 2 and "error" in err


def test_watch_reports_new_files(small_tree, capsys):
    import threading
    import time

    def later():
        time.sleep(0.4)
        (small_tree / "Downloads" / "fresh invoice 2026.txt").write_text("invoice 2026")
    threading.Thread(target=later).start()
    code, out, _ = run(capsys, "watch", str(small_tree), "--interval", "0.8", "--rounds", "2")
    assert code == 0 and "new      Downloads/fresh invoice 2026.txt" in out
    assert (small_tree / "Downloads" / "fresh invoice 2026.txt").exists()  # never moved


def test_naming_preview_and_save(capsys):
    code, out, _ = run(capsys, "naming", "Report FINAL v2 (1).docx", "--naming", "name-version-date", "--version-format", "v1.0")
    assert code == 0 and "report_v2.0.docx" in out
    code, out, _ = run(capsys, "naming", "--list")
    assert "johnny" in out and "v001" in out
    code, out, _ = run(capsys, "naming", "--naming", "snake", "--target-os", "windows", "--save")
    assert Settings().get("naming.preset") == "snake" and Settings().get("naming.target_os") == "windows"
    code, out, err = run(capsys, "naming", "--template", "{bogus}")
    assert code == 2 and "bogus" in err


def test_models_command_with_fake_server(capsys, monkeypatch):
    f = FakeLLM()
    monkeypatch.setenv("OLLAMA_HOST", f.url)
    try:
        code, out, _ = run(capsys, "models", "--no-grok")
        assert code == 0 and "★ qwen2.5:7b-instruct" in out and "too big" in out
        code, out, _ = run(capsys, "models", "--no-grok", "--use", "qwen2.5:7b-instruct")
        st = Settings()
        assert st.get("llm.model") == "qwen2.5:7b-instruct" and st.get("model_chosen")
        code, out, _ = run(capsys, "models", "--no-grok", "--json")
        assert len(json.loads(out)["models"]) == 3
        code, _, _ = run(capsys, "models", "--no-grok", "--use", "nope")
        assert code == 2
        code, out, _ = run(capsys, "models", "--rules-only", "--no-grok")
        assert Settings().get("llm.rules_only") is True
    finally:
        f.close()


def test_saved_model_used_by_headless_commands(small_tree, capsys, monkeypatch):
    f = FakeLLM()
    try:
        st = Settings()
        st.data["llm"].update({"provider": "ollama", "endpoint": f.url + "/v1", "model": "qwen2.5:7b-instruct"})
        st.save()
        code, out, _ = run(capsys, "dump", str(small_tree), "--format", "facts", "--saved-model")
        facts = json.loads(out)
        assert code == 0 and all(v["engine"] != "rules" for v in facts.values())
    finally:
        f.close()


def test_rules_and_settings_commands(small_tree, capsys, tmp_path):
    _, out, _ = run(capsys, "rules", "--example")
    rules = json.loads(out)
    p = tmp_path / "r.json"
    p.write_text(json.dumps(rules))
    assert run(capsys, "rules", "--load", str(p))[0] == 0
    assert len(Settings().get("rules")) == len(rules)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"name": "x", "actions": [{"type": "move", "to": "../out"}]}]))
    assert run(capsys, "rules", "--load", str(bad))[0] == 2
    assert run(capsys, "settings", "--set", "scan.workers=3")[0] == 0
    assert Settings().get("scan.workers") == 3
    _, out, _ = run(capsys, "settings", "--get", "scan.workers")
    assert out.strip() == "3"
    assert run(capsys, "settings", "--reset")[0] == 0 and Settings().get("rules") == []


def test_recover_and_themes_set(small_tree, capsys):
    code, out, _ = run(capsys, "recover", str(small_tree))
    assert code == 0 and "Nothing to recover" in out
    code, out, _ = run(capsys, "themes", "--set", "rose-pine")
    assert "Theme set to Rosé Pine" in out or "rose-pine" in out
    code, out, _ = run(capsys, "themes")
    assert "● rose-pine" in out


def test_errors_are_clean(capsys, tmp_path):
    code, _, err = run(capsys, "scan", str(tmp_path / "missing"))
    assert code == 2 and err.startswith("error:")
    code, _, err = run(capsys, "apply", str(tmp_path), "--mode", "copy", "--proposal", "99", "--yes")
    assert code == 2
