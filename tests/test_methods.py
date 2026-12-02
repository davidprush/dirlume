import pytest

from dirlume.methods import METHODS
from dirlume.proposal import Spec, build, build_many
from dirlume.rules import analyse, kind_of
from dirlume.scan import scan


@pytest.fixture
def tf(small_tree):
    t = scan(small_tree)
    return t, analyse(t)


def by_name(tree, prop, name):
    fid = next(f.id for f in tree.files if f.name == name)
    return prop.targets[fid]


def test_rules_facts(tf):
    t, facts = tf
    f = {x.name: facts[x.id] for x in t.files}
    assert f["tax_return_2024.txt"].para == "Archives"
    assert f["Lease Renewal 2026.txt"].para == "Areas" and f["Lease Renewal 2026.txt"].hierarchy == "Finance"
    assert f["sourdough recipe.md"].para == "Resources"
    assert f["IMG_0042.jpg"].kind == "Images"
    assert kind_of("XLSX") == "Spreadsheets"


def test_para(tf):
    t, facts = tf
    p = build(t, facts, Spec("para"))
    assert by_name(t, p, "tax_return_2024.txt").startswith("Archives/")
    assert by_name(t, p, "Lease Renewal 2026.txt") == "Areas/home/lease-renewal-2026.txt"
    assert {x.split("/")[0] for x in p.targets.values()} <= {"Projects", "Areas", "Resources", "Archives"}


def test_hierarchy(tf):
    t, facts = tf
    p = build(t, facts, Spec("hierarchy"))
    assert by_name(t, p, "Lease Renewal 2026.txt").startswith("Finance/")


def test_johnny_decimal(tf):
    t, facts = tf
    p = build(t, facts, Spec("johnny"))
    for target in p.targets.values():
        area, cat, _ = target.split("/")
        lo = int(area[:2])
        assert area[2] == "-" and int(area[3:5]) == lo + 9
        assert lo < int(cat[:2]) <= lo + 9


def test_johnny_decimal_overflow(big_tree):
    t = scan(big_tree)
    facts = analyse(t)
    for i, f in enumerate(facts.values()):
        f.hierarchy, f.topic = "Work", f"topic {i % 15}"
    p = build(t, facts, Spec("johnny"))
    cats = {x.split("/")[1] for x in p.targets.values()}
    assert all(10 < int(c[:2]) <= 19 for c in cats)
    assert any(c.startswith("19 other") for c in cats)


def test_chronological(tf):
    t, facts = tf
    p = build(t, facts, Spec("chrono"))
    assert by_name(t, p, "meeting minutes.md").startswith("2026/09-sep/")
    assert by_name(t, p, "tax_return_2024.txt").startswith("2024/")


def test_by_type(tf):
    t, facts = tf
    p = build(t, facts, Spec("type"))
    assert by_name(t, p, "IMG_0042.jpg").startswith("Images/")
    assert by_name(t, p, "notes.txt").startswith("Documents/")


def test_by_project(tf):
    t, facts = tf
    p = build(t, facts, Spec("project"))
    assert by_name(t, p, "tax_return_2024.txt").startswith("downloads/")


def test_access(tf):
    t, facts = tf
    p = build(t, facts, Spec("access"))
    assert {x.split("/")[0] for x in p.targets.values()} <= {"Atlas", "Calendar", "Cards", "Extras", "Sources", "Spaces"}
    assert by_name(t, p, "IMG_0042.jpg").startswith("Extras/")


def test_keep_renames_files_and_folders(tf):
    t, facts = tf
    p = build(t, facts, Spec("keep"))
    assert by_name(t, p, "sourdough recipe.md") == "documents/old-stuff/sourdough-recipe.md"


def test_hybrid_inner(tf):
    t, facts = tf
    p = build(t, facts, Spec("para", "chrono"))
    x = by_name(t, p, "meeting minutes.md")
    assert x.split("/")[0] in ("Areas", "Projects", "Resources", "Archives") and x.split("/")[1:3] == ["2026", "09-sep"]


def test_hybrid_para_johnny_numbering_scoped(tf):
    t, facts = tf
    p = build(t, facts, Spec.parse("para>johnny"))
    for x in p.targets.values():
        assert x.split("/")[0] in ("Projects", "Areas", "Resources", "Archives")
        assert x.split("/")[1][:2].isdigit()


def test_hybrid_overrides(tf):
    t, facts = tf
    spec = Spec.parse("para,Archives=chrono,Resources=type")
    p = build(t, facts, spec)
    assert by_name(t, p, "tax_return_2024.txt").startswith("Archives/2024/")
    assert by_name(t, p, "sourdough recipe.md").startswith("Resources/Documents/")
    assert "Archives: Chronological" in spec.label()


def test_spec_parse_errors():
    with pytest.raises(KeyError):
        Spec.parse("nope")
    with pytest.raises(KeyError):
        Spec.parse("para>nope")


def test_every_method_assigns_every_file(big_tree):
    t = scan(big_tree)
    facts = analyse(t)
    props = build_many(t, facts, [Spec(m) for m in METHODS])
    for p in props:
        assert set(p.targets) == {f.id for f in t.files}
        assert len({x.lower() for x in p.targets.values()}) == len(t.files), p.label
        folders = {x.lower() for x in p.folders()}
        assert not folders & {x.lower() for x in p.targets.values()}
