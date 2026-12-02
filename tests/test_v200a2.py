"""2.0.0-a2 (rules-first step 2): organize simulate + czkawka_cli exact duplicates -> pending plan items.

Synthetic trees only (the published rules corpus, or a few made-up files), real temp paths, real bytes. Every test double
(fake organize events, fake Czkawka JSON) has a sibling real-path test that runs organize simulate / czkawka_cli.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import stat
from pathlib import Path

import pytest
import yaml

from dirlume import __version__, cli, czkawka, indexdb, memguard, paths, review, rulesfirst, testtree
from dirlume.paths import PathRefused
from dirlume.review import PLAN_VERSION, PlanItem, ReviewPlan, plan_path
from dirlume.rulesfirst import BUCKETS, DUPE_ACTION, METHOD_ID, IndexNotReady, RulePackError, propose

HAVE_CZKAWKA = True
try:
    czkawka.find_binary()
except czkawka.CzkawkaMissing:
    HAVE_CZKAWKA = False
needs_czkawka = pytest.mark.skipif(not HAVE_CZKAWKA, reason="czkawka_cli 12.0.2 is not installed on this machine")


def _snapshot(root: Path) -> dict[str, tuple]:
    """Every file under ROOT except Dirlume's own review plan: (size, mtime_ns, sha256)."""
    out = {}
    for dp, _, fns in os.walk(root):
        for fn in fns:
            p = Path(dp) / fn
            rel = p.relative_to(root).as_posix()
            if rel == ".dirlume/review/plan.json":
                continue
            st = p.lstat()
            out[rel] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return out


@pytest.fixture
def corpus(tmp_path) -> Path:
    return testtree.make_rules_corpus(tmp_path / "Rules Corpus")


@pytest.fixture
def three(tmp_path) -> Path:
    """Two identical synthetic files and one unique file (the addendum's planted-duplicate case)."""
    root = tmp_path / "dupe-case"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir()
    body = b"synthetic planted duplicate body\n" * 3
    (root / "a" / "invoice-001.pdf").write_bytes(body)
    (root / "b" / "invoice-001 copy.pdf").write_bytes(body)
    (root / "a" / "notes-002.txt").write_bytes(b"synthetic unique file\n")
    return root


# ---------------------------------------------------------------- version and pins
def test_version_is_200a2(capsys):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--version"])
    assert capsys.readouterr().out.strip() == "dirlume 2.0.0-a4" and __version__ == "2.0.0-a4"   # a3/a4: version string only


def test_pins_and_package_data():
    pp = (Path(__file__).parents[1] / "pyproject.toml").read_text()
    assert '"organize-tool==3.4.0"' in pp and "rulepacks/*.yaml" in pp
    assert rulesfirst.ORGANIZE_PIN == "3.4.0" and czkawka.PIN == "12.0.2"
    assert rulesfirst.organize_version() == "3.4.0"
    assert rulesfirst.DEFAULT_PACK.is_file()
    src = (Path(rulesfirst.__file__)).read_text() + Path(czkawka.__file__).read_text()
    assert "simulate=False" not in src and '"run"' not in src          # organize run is never called
    assert "llm" not in src.replace("filled", "") and "ollama" not in src.lower()   # no model calls in step 2


# ---------------------------------------------------------------- the published corpus: 70-90 %
@needs_czkawka
def test_corpus_rate_and_no_silent_drops(corpus):
    before = _snapshot(corpus)
    res = propose(corpus)
    c = res.counts
    exp = testtree.RULES_CORPUS_EXPECTED
    assert c["files"] == exp["files"] and c["claimed"] == exp["claimed"] and c["leftovers"] == exp["leftovers"]
    assert 70.0 <= c["claimed_pct"] <= 90.0
    assert c["dupe_groups"] == exp["dupe_groups"] and c["surplus"] == exp["surplus"] and c["sensitive"] == exp["sensitive"]
    assert c["organize_errors"] == 0 and c["czkawka_dropped"] == 0
    plan = res.plan
    left = plan.report["leftovers"]
    assert len(left) == c["leftovers"]
    # no silent drops: every indexed file is an item, already in place, or a listed leftover
    item_srcs = {i.src for i in plan.items}
    assert len(item_srcs) == len(plan.items)
    assert len(item_srcs) + len(plan.report["in_place"]) + len(left) == c["files"]
    assert not item_srcs & set(left)
    # leftovers are exactly the unmatched types; nothing typed is left over
    assert all(indexdb.kind_for(indexdb.ext_of(Path(r).name)) == "other" for r in left)
    assert _snapshot(corpus) == before                       # nothing moved, nothing else written
    assert sorted(p.name for p in (corpus / ".dirlume").rglob("*")) == ["plan.json", "review"]


@needs_czkawka
def test_corpus_cli_counts_only(corpus, capsys):
    assert cli.main(["demo-tree", str(corpus.parent / "again"), "--rules-corpus"]) == 0
    capsys.readouterr()
    assert cli.main(["rules-first", str(corpus)]) == 0
    out = capsys.readouterr().out
    assert "169 with a proposal (84.5%)" in out and "10 surplus copies → Trash (action=trash)" in out
    assert "simulate only" in out and "nothing moved" in out
    for name in ("invoice-", "IMG_", "README-", "data-007", "synthetic rules-corpus", "passport"):
        assert name not in out                                 # counts only: no file names or contents
    assert cli.main(["rules-first", str(corpus), "--verbose"]) == 0
    assert "  leftover: " in capsys.readouterr().out          # --verbose lists leftovers (local debugging only)
    assert sorted(p.name for p in (corpus.parent / "again").rglob("*") if p.is_file()).__len__() == 200


# ---------------------------------------------------------------- organize: simulate only, allowed filters only
def test_default_pack_keeps_the_contract():
    pack, label = rulesfirst.load_pack()
    assert label.startswith("default ")
    dests = []
    for r in pack["rules"]:
        for f in r["filters"]:
            assert next(iter(f)) in rulesfirst.ALLOWED_FILTERS
        for a in r["actions"]:
            assert next(iter(a)) in ("move", "echo")
            if "move" in a:
                dests.append(a["move"]["dest"])
        # every extension of a type rule belongs to that bucket's kind in the index's kind table
        bucket = r["actions"][0]["move"]["dest"].rstrip("/")
        kind = {v: k for k, v in rulesfirst.KIND_BUCKET.items()}[bucket]
        for e in r["filters"][0]["extension"]:
            assert indexdb.kind_for(str(e)) == kind, e
    assert [d.rstrip("/") for d in dests] == list(BUCKETS)
    assert BUCKETS == ("Documents", "Spreadsheets", "Presentations", "Images", "Audio", "Video", "Archives", "Code")
    text = rulesfirst.DEFAULT_PACK.read_text()
    for bad in ("filecontent:", "exif:", "duplicate:", "python:", "shell:", "delete:", "trash:", "_Duplicates"):
        assert bad not in text


@pytest.mark.parametrize("flt", ["filecontent", "exif", "duplicate", "python", "not filecontent", "hash", "mimetype"])
def test_forbidden_filters_rejected(flt):
    pack = {"rules": [{"name": "x", "filters": [{flt: "y"}], "actions": [{"move": {"dest": "Documents/"}}]}]}
    with pytest.raises(RulePackError, match="is not allowed"):
        rulesfirst.validate_pack(pack)


@pytest.mark.parametrize("act", [{"delete": {}}, {"trash": {}}, {"python": "print(1)"}, {"shell": "true"}, {"copy": "x/"},
                                 {"move": {"dest": "/abs/"}}, {"move": {"dest": "../out/"}}, {"move": {"dest": "Docs"}},
                                 {"move": {"dest": "{{year}}/"}}])
def test_forbidden_actions_rejected(act):
    pack = {"rules": [{"name": "x", "filters": [{"extension": "pdf"}], "actions": [act]}]}
    with pytest.raises(RulePackError):
        rulesfirst.validate_pack(pack)


def test_pack_locations_and_bad_yaml_rejected(tmp_path):
    with pytest.raises(RulePackError, match="locations"):
        rulesfirst.validate_pack({"rules": [{"name": "x", "locations": "/", "actions": [{"echo": "x"}]}]})
    bad = tmp_path / "bad.yaml"
    bad.write_text("rules: [")
    with pytest.raises(RulePackError, match="not valid YAML"):
        rulesfirst.load_pack(bad)
    with pytest.raises(RulePackError, match="cannot read"):
        rulesfirst.load_pack(tmp_path / "missing.yaml")


def test_organize_events_parser_double(tmp_path):
    """Test double: hand-written organize events. Sibling real-path test: test_organize_simulate_real_path."""
    root = tmp_path / "r"
    root.mkdir()
    r = os.path.realpath(root)
    ev = [{"type": "START", "simulate": True},
          {"type": "MSG", "level": "info", "path": f"{r}/in/a.pdf", "sender": "move", "msg": f"Move to {r}/Documents/a.pdf",
           "rule_nr": 0, "rule_name": "type-Documents"},
          {"type": "MSG", "level": "info", "path": f"{r}/in/a.pdf", "sender": "move", "msg": f"Move to {r}/Code/a.pdf",
           "rule_nr": 7, "rule_name": "type-Code"},
          {"type": "MSG", "level": "info", "path": f"{r}/Images/b.jpg", "sender": "conflict", "msg": "Same resource: Skipped.",
           "rule_nr": 3, "rule_name": "type-Images"},
          {"type": "MSG", "level": "info", "path": f"{r}/c.txt", "sender": "move", "msg": "Move to /elsewhere/c.txt",
           "rule_nr": 0, "rule_name": "type-Documents"},
          {"type": "MSG", "level": "error", "path": f"{r}/d.txt", "sender": "move", "msg": "boom", "rule_nr": 0, "rule_name": "x"},
          {"type": "REPORT", "success_count": 2, "error_count": 1}]
    hits, counts = rulesfirst.parse_organize_events(ev, root)
    assert [(h.rel, h.rule, h.folder, h.in_place) for h in hits] == [
        ("Images/b.jpg", "type-Images", "Images", True), ("in/a.pdf", "type-Documents", "Documents", False)]
    assert counts == {"outside": 1, "error_msgs": 1, "errors": 1}
    with pytest.raises(rulesfirst.OrganizeError, match="simulate"):
        rulesfirst.parse_organize_events([{"type": "START", "simulate": False}], root)


def test_organize_simulate_real_path(tmp_path):
    root = tmp_path / "org"
    (root / "in").mkdir(parents=True)
    (root / "Documents").mkdir()
    (root / ".dirlume").mkdir()
    (root / "in" / "invoice-001.pdf").write_bytes(b"synthetic pdf")
    (root / "in" / "IMG_1001.jpg").write_bytes(b"synthetic jpg")
    (root / "in" / "mystery.zzq").write_bytes(b"synthetic other")
    (root / "Documents" / "filed.txt").write_bytes(b"already filed")
    (root / ".dirlume" / "own.txt").write_bytes(b"dirlume state")
    before = _snapshot(root)
    cwd = os.getcwd()
    pack, _ = rulesfirst.load_pack()
    hits, counts = rulesfirst.organize_simulate(pack, Path(os.path.realpath(root)))
    assert os.getcwd() == cwd                                  # organize's chdir is undone
    got = {(h.rel, h.folder, h.in_place) for h in hits}
    assert got == {("in/invoice-001.pdf", "Documents", False), ("in/IMG_1001.jpg", "Images", False),
                   ("Documents/filed.txt", "Documents", True)}
    assert counts.get("errors", 0) == 0
    assert _snapshot(root) == before                           # simulate: nothing moved


def test_organize_execute_is_only_ever_simulated(tmp_path, monkeypatch):
    from organize import Config
    calls = []
    real = Config.execute

    def spy(self, simulate=True, **kw):
        calls.append(simulate)
        return real(self, simulate=True, **kw)
    monkeypatch.setattr(Config, "execute", spy)
    root = tmp_path / "spy"
    root.mkdir()
    (root / "a.pdf").write_bytes(b"x")
    rulesfirst.organize_simulate(rulesfirst.load_pack()[0], Path(os.path.realpath(root)))
    assert calls == [True]


def test_forbidden_filter_guard_blocks_before_organize(tmp_path, monkeypatch):
    pack = tmp_path / "evil.yaml"
    pack.write_text(yaml.safe_dump({"rules": [{"name": "peek", "filters": [{"filecontent": "x"}],
                                                "actions": [{"move": {"dest": "Documents/"}}]}]}))
    root = tmp_path / "g"
    root.mkdir()
    (root / "a.txt").write_bytes(b"x")
    import organize
    monkeypatch.setattr(organize.Config, "execute", lambda *a, **k: pytest.fail("organize ran with a forbidden filter"))
    with pytest.raises(RulePackError, match="filecontent"):
        propose(root, pack=str(pack))
    assert not plan_path(root).exists()


# ---------------------------------------------------------------- czkawka_cli: real run + parser double
@needs_czkawka
def test_czkawka_real_finds_planted_pair(three):
    groups, info = czkawka.run(three)
    assert info["version"] == "12.0.2" and Path(info["binary"]).name.startswith("czkawka_cli")
    assert len(groups) == 1
    assert groups[0].members == ["a/invoice-001.pdf", "b/invoice-001 copy.pdf"]
    assert all("notes-002.txt" not in g.members for g in groups)    # the unique file is left out
    assert "-s hash" in info["argv"] and "-m 1" in info["argv"] and "ROOT" in info["argv"]


@needs_czkawka
def test_czkawka_plan_items_keeper_and_trash(three):
    before = _snapshot(three)
    res = propose(three)
    by = {i.src: i for i in res.plan.items}
    surplus = by["b/invoice-001 copy.pdf"]
    keeper = by["a/invoice-001.pdf"]
    assert surplus.source == "dupes" and surplus.action == "trash" and surplus.change == "identical"
    assert surplus.keeper == "a/invoice-001.pdf" and surplus.group == keeper.group and surplus.group.startswith("g")
    assert surplus.rule.startswith("czkawka:") and surplus.para == "b" and surplus.name == surplus.old_name
    assert keeper.action == "" and keeper.keeper == keeper.src and keeper.source == "dupes" and keeper.para == "Documents"
    assert by["a/notes-002.txt"].group == "" and by["a/notes-002.txt"].para == "Documents"
    g = res.plan.report["rules_first"]["dupe_groups"][0]
    assert g["keeper"] == "a/invoice-001.pdf" and g["reason"] == "cleanest name"
    assert res.plan.identical == "trash"
    assert _snapshot(three) == before


def test_czkawka_parser_double(tmp_path):
    """Test double: hand-written Czkawka JSON. Sibling real-path test: test_czkawka_real_finds_planted_pair."""
    root = tmp_path / "cz"
    root.mkdir()
    r = os.path.realpath(root)
    data = {"19": [[{"path": f"{r}/a/x.pdf", "size": 19, "hash": "h1"}, {"path": f"{r}/b/x copy.pdf", "size": 19, "hash": "h1"}],
                   [{"path": f"{r}/only.txt", "size": 19, "hash": "h2"}, {"path": "/elsewhere/only.txt", "size": 19, "hash": "h2"}]]}
    gs = czkawka.parse(data, root)
    assert [(g.hash, g.size, g.members) for g in gs] == [("h1", 19, ["a/x.pdf", "b/x copy.pdf"])]
    assert czkawka.parse([data["19"][0]], root)[0].members == ["a/x.pdf", "b/x copy.pdf"]
    with pytest.raises(czkawka.CzkawkaError):
        czkawka.parse("nonsense", root)


def test_czkawka_cross_check_with_index_sha(tmp_path):
    rows = {"a": rulesfirst.Row("a", "a", "", "other", False, 3, 1, 0, 1, 1, "s1", None, ""),
            "b": rulesfirst.Row("b", "b", "", "other", False, 3, 2, 0, 1, 2, "s2", None, ""),
            "c": rulesfirst.Row("c", "c", "", "other", False, 3, 3, 0, 1, 3, "s1", None, "")}
    gs, dropped = rulesfirst.reconcile_groups([czkawka.RawGroup("h", 3, ["a", "b", "c", "gone"])], rows)
    assert [(g.members, g.keeper) for g in gs] == [(["a", "c"], "a")] and dropped == 2


def test_czkawka_missing_says_what_to_type(tmp_path, monkeypatch, capsys, three):
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    monkeypatch.delenv("DIRLUME_CZKAWKA", raising=False)
    monkeypatch.setattr(czkawka, "EXTRA_DIRS", ())
    with pytest.raises(czkawka.CzkawkaMissing, match="brew install czkawka"):
        czkawka.find_binary()
    assert cli.main(["rules-first", str(three)]) == 3
    err = capsys.readouterr().err
    assert "czkawka_cli was not found" in err and "Then run the same command again" in err
    assert not plan_path(three).exists()


def test_only_czkawka_cli_is_ever_run(tmp_path):
    for name in ("krokiet", "czkawka_gui", "cedinia"):
        fake = tmp_path / name
        fake.write_text("#!/bin/sh\n")
        fake.chmod(0o755)
        with pytest.raises(czkawka.CzkawkaMissing, match="only runs czkawka_cli"):
            czkawka.find_binary(str(fake))


# ---------------------------------------------------------------- Trash vs _Duplicates (decision box), sensitive copies
@needs_czkawka
def test_surplus_goes_to_trash_never_delete_never_duplicates_folder(corpus):
    plan = propose(corpus).plan
    dupes = [i for i in plan.items if i.change == "identical"]
    assert len(dupes) == 10 and DUPE_ACTION == "trash"
    assert all(i.action == "trash" for i in dupes)
    assert not any(i.action == "delete" for i in plan.items)
    assert not any("_Duplicates" in i.para for i in plan.items)
    assert all(i.keeper and i.keeper not in {d.src for d in dupes} for i in dupes)   # a keeper always stays


@needs_czkawka
def test_sensitive_copies_are_never_trashed(tmp_path):
    root = tmp_path / "sens"
    (root / "x").mkdir(parents=True)
    (root / "vault-demo.kdbx").write_bytes(b"synthetic stand-in")
    (root / "x" / "vault-demo copy.kdbx").write_bytes(b"synthetic stand-in")
    res = propose(root)
    assert res.counts["report_only_groups"] == 1 and res.counts["surplus"] == 0
    assert all(i.action == "" and i.sensitive == "Keys" and i.para == "_Sensitive_Data/Keys" for i in res.plan.items)


# ---------------------------------------------------------------- plan schema, 1.7.5 loaders, stable hash
@needs_czkawka
def test_plan_schema_and_175_loader(corpus):
    res = propose(corpus)
    p = plan_path(corpus)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    raw = json.loads(p.read_text())
    assert raw["method"] == METHOD_ID and raw["mode"] == "tidy" and raw["identical"] == "trash" and raw["version"] == PLAN_VERSION == 1
    assert {i["source"] for i in raw["items"]} <= {"rules", "dupes", "user-rule"}
    assert all(i["rule"] for i in raw["items"]) and all(i["status"] == "pending" for i in raw["items"])
    assert all(i["group"] and i["keeper"] for i in raw["items"] if i["source"] == "dupes")
    loaded = ReviewPlan.load(corpus)
    assert [i.rule for i in loaded.items] == [i.rule for i in res.plan.items]
    # a 1.7.5 loader knows no `rule` field: it drops unknown keys (from_dict) and hashes the same canonical form
    fields_175 = set(PlanItem.__dataclass_fields__) - {"rule"}
    old_items = [PlanItem(**{k: v for k, v in it.items() if k in fields_175}) for it in raw["items"]]
    assert len(old_items) == len(raw["items"])
    a, b = ReviewPlan.load(corpus), ReviewPlan.load(corpus)
    b.items = old_items
    a.accept_all()
    b.accept_all()
    assert a.finalize() == b.finalize()


@needs_czkawka
def test_finalized_hash_is_stable_and_verifies(corpus):
    h = []
    for _ in range(2):
        propose(corpus)
        plan = ReviewPlan.load(corpus)
        for i in plan.items:
            i.status = "accepted"
        h.append(plan.finalize())
        plan.save()
        assert len(review.verify(plan, plan.hash)) == len(plan.items)      # the step-4 apply checks already pass
        assert cli.main(["plan-hash", str(corpus)]) == 0
    assert h[0] == h[1]


# ---------------------------------------------------------------- incremental / repeated runs
@needs_czkawka
def test_second_run_invents_nothing_and_keeps_decisions(corpus):
    first = propose(corpus)
    plan = ReviewPlan.load(corpus)
    keep = plan.items[0].id
    plan.accept(keep)
    plan.reject(plan.items[1].id)
    plan.save()
    second = propose(corpus)
    assert second.index_lines[0].split(" · ")[2] == "0 hashed"          # the index was current: nothing reread
    strip = lambda its: [(i.id, i.src, i.sha256, i.para, i.name, i.action, i.keeper, i.group, i.rule, i.source) for i in its]  # noqa: E731
    assert strip(first.plan.items) == strip(second.plan.items)
    st = {i.id: i.status for i in second.plan.items}
    assert st[keep] == "accepted" and st[plan.items[1].id] == "rejected"
    assert first.plan.report["leftovers"] == second.plan.report["leftovers"]


@needs_czkawka
def test_no_reindex_refuses_missing_unfinished_stale(tmp_path, three):
    with pytest.raises(IndexNotReady, match="dirlume index"):
        propose(three, reindex=False)
    indexdb.build_index(three)
    res = propose(three, reindex=False)
    assert res.plan.passes["index"].startswith("current")
    (three / "a" / "notes-002.txt").write_bytes(b"changed synthetic bytes, longer\n")
    with pytest.raises(IndexNotReady, match="stale"):
        propose(three, reindex=False)
    ip = indexdb.index_path_for(three)
    db = indexdb.connect(ip)
    db.execute("UPDATE meta SET value='' WHERE key='completed_at'")
    db.commit()
    db.close()
    with pytest.raises(IndexNotReady, match="unfinished"):
        propose(three, reindex=False)
    assert propose(three).counts["files"] == 3                       # default: the index is refreshed first


# ---------------------------------------------------------------- refusals, privacy, swap, models
def test_desktop_and_index_inside_root_refused(tmp_path, monkeypatch):
    desk = tmp_path / "home" / "Desktop"
    (desk / "sub").mkdir(parents=True)
    monkeypatch.setattr(paths, "desktop", lambda: desk.resolve())
    with pytest.raises(PathRefused, match="Desktop"):
        propose(desk / "sub")
    root = tmp_path / "w"
    root.mkdir()
    with pytest.raises(PathRefused, match="outside the folder"):
        propose(root, index=str(root / "idx.sqlite"))
    assert not (root / ".dirlume").exists()


@needs_czkawka
def test_swap_protection_stops_before_writing(three, monkeypatch):
    readings = iter([100.0, 100.0 + 2048.0])
    monkeypatch.setattr(memguard, "used_swap_mb", lambda: next(readings))
    memguard.configure(enabled=True, stop_mb=1024, reader=lambda: 100.0 + 2048.0)
    with pytest.raises(memguard.SwapStop):
        propose(three)
    assert not plan_path(three).exists()


@needs_czkawka
def test_no_network_no_model(three, monkeypatch):
    def no_net(*a, **k):
        raise AssertionError("step 2 must not open a network connection (no model calls)")
    monkeypatch.setattr(socket.socket, "connect", no_net)
    monkeypatch.setattr(socket, "create_connection", no_net)
    assert propose(three).counts["files"] == 3


# ---------------------------------------------------------------- date nest (off by default), user rules
@needs_czkawka
def test_date_nest_off_by_default_and_on_by_toggle(corpus):
    off = propose(corpus, write=False).plan
    assert all(i.para in BUCKETS for i in off.items if i.source == "rules" and not i.sensitive)
    on = propose(corpus, date_nest=True, write=False).plan
    nested = [i for i in on.items if i.change == "folder"]
    assert nested and all(i.para.split("/")[0] in BUCKETS and len(i.para.split("/")) == 3 for i in nested)
    one = next(i for i in nested if i.src.endswith("invoice-001.pdf"))
    y, ym = one.para.split("/")[1:]
    assert len(y) == 4 and ym.startswith(y + "-") and len(ym) == 7
    assert rulesfirst.settings_options({})["date_nest"] is False
    assert not plan_path(corpus).exists()                                # write=False wrote nothing


@needs_czkawka
def test_saved_user_rules_still_apply(corpus):
    rules = [{"name": "Exports to Finance", "conditions": [{"field": "ext", "op": "in", "value": ["csv"]}],
              "actions": [{"type": "move", "to": "Finance/Exports"}]}]
    plan = propose(corpus, user_rules=rules).plan
    ur = [i for i in plan.items if i.source == "user-rule"]
    assert len(ur) == 10 and all(i.para == "Finance/Exports" and i.rule == "Exports to Finance" for i in ur)


def test_corpus_is_deterministic(tmp_path):
    a = _snapshot(testtree.make_rules_corpus(tmp_path / "a"))
    b = _snapshot(testtree.make_rules_corpus(tmp_path / "b"))
    assert a == b and len(a) == 200
