import pytest

from dirlume.proposal import Proposal, Spec, build
from dirlume.rules import analyse
from dirlume.scan import scan


@pytest.fixture
def tp(small_tree):
    t = scan(small_tree)
    return t, build(t, analyse(t), Spec("para"))


def fid(t, name):
    return next(f.id for f in t.files if f.name == name)


def test_rename_file_keeps_extension(tp):
    t, p = tp
    i = fid(t, "notes.txt")
    assert p.rename_file(i, "my notes").endswith("/my notes.txt")
    with pytest.raises(ValueError):
        p.rename_file(i, "  ")


def test_rename_collision_renames_only_the_edited_file(tp):
    t, p = tp
    a, b = fid(t, "notes.txt"), fid(t, "sourdough recipe.md")
    p.move_file(a, "Resources/x")
    p.move_file(b, "Resources/x")
    p.rename_file(b, "same.txt")
    p.rename_file(a, "same.txt")
    assert p.targets[b] == "Resources/x/same.txt"
    assert p.targets[a] == "Resources/x/same-2.txt"


def test_case_insensitive_collision(tp):
    t, p = tp
    a, b = fid(t, "notes.txt"), fid(t, "sourdough recipe.md")
    p.move_file(a, "R")
    p.move_file(b, "R")
    p.rename_file(a, "Doc.txt")
    p.rename_file(b, "doc.TXT")
    assert p.targets[b].lower() != p.targets[a].lower()


def test_rename_folder_updates_all(tp):
    _t, p = tp
    before = [x for x in p.targets.values() if x.startswith("Areas/")]
    p.rename_folder("Areas", "Responsibilities")
    assert len([x for x in p.targets.values() if x.startswith("Responsibilities/")]) == len(before)
    with pytest.raises(KeyError):
        p.rename_folder("Nope", "x")


def test_move_folder_and_cycle_guard(tp):
    _t, p = tp
    p.move_folder("Areas/home", "Projects")
    assert any(x.startswith("Projects/home/") for x in p.targets.values())
    with pytest.raises(ValueError):
        p.move_folder("Projects", "Projects/home")


def test_rebucket(tp):
    t, p = tp
    i = fid(t, "notes.txt")
    assert p.rebucket(i, "Archives").startswith("Archives/")


def test_move_into_file_path_refused(tp):
    t, p = tp
    a, b = fid(t, "notes.txt"), fid(t, "sourdough recipe.md")
    with pytest.raises(ValueError):
        p.move_file(a, p.targets[b])


def test_file_cannot_shadow_folder(tp):
    t, p = tp
    i = fid(t, "notes.txt")
    p.move_file(i, "")
    p.rename_file(i, "Areas")
    assert p.targets[i] != "Areas"


def test_stats_and_roundtrip(tp):
    t, p = tp
    st = p.stats(t)
    assert st["files"] == len(t.files) and st["folders"] >= 4 and st["max_depth"] == 2
    assert Proposal.from_dict(p.to_dict()).targets == p.targets


def test_duplicate_names_in_build(tmp_path):
    root = tmp_path / "r"
    for d in ("a", "b", "c"):
        (root / d).mkdir(parents=True)
        (root / d / "report.txt").write_text("same")
    (root / "b" / "Report.TXT").write_text("same")
    if len(list((root / "b").iterdir())) == 1:
        pytest.skip("case-insensitive filesystem (macOS APFS default): report.txt and Report.TXT are one file")
    t = scan(root)
    p = build(t, analyse(t), Spec("type"))
    targets = sorted(p.targets.values())
    assert len({x.lower() for x in targets}) == 4
    assert "Documents/report-2.txt" in targets


def test_rebucket_folder_and_unsafe_targets(small_tree):
    from dirlume.proposal import Spec
    from dirlume.workspace import Workspace
    ws = Workspace(small_tree)
    ws.scan()
    p = ws.propose([Spec("para")])[0]
    sub = next(f for f in p.folders() if "/" in f)
    top, rest = sub.split("/", 1)
    other = next(b for b in {t.split("/")[0] for t in p.targets.values() if "/" in t} | {"Elsewhere"} if b != top)
    n = len(p.files_under(sub))
    new = p.rebucket_folder(sub, other)
    assert new == f"{other}/{rest}" and len(p.files_under(new)) == n and not p.files_under(sub)
    import pytest
    for bad in ("../x", "/etc", "a/../../b"):
        with pytest.raises(ValueError):
            p.rebucket(next(iter(p.targets)), bad)
        with pytest.raises(ValueError):
            p.move_file(next(iter(p.targets)), bad)
    with pytest.raises(ValueError):
        p.rebucket_folder(new, new)
    assert all(".." not in t.split("/") and not t.startswith("/") for t in p.targets.values())
