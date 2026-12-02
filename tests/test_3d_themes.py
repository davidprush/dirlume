"""3D scene (layout, level of detail, picking, renderers, speed), graphics detection and the 22 themes."""
import math
import time

import pytest

from dirlume import termgfx, themes
from dirlume.graph3d import Camera, Scene, render_braille, render_image
from dirlume.testtree import make_tree
from dirlume.workspace import Workspace

OFFICIAL = {  # background/foreground from the published palettes (Nord: nord0/nord6, Solarized: base03/base1, base3/base01)
    "tokyo-night": ("#1a1b26", "#c0caf5"), "nord": ("#2e3440", "#eceff4"), "gruvbox": ("#282828", "#ebdbb2"),
    "catppuccin": ("#1e1e2e", "#cdd6f4"), "one-dark": ("#282c34", "#abb2bf"), "dracula": ("#282a36", "#f8f8f2"),
    "solarized-dark": ("#002b36", "#93a1a1"), "solarized-light": ("#fdf6e3", "#586e75"), "monokai": ("#272822", "#f8f8f2"),
    "tomorrow-night": ("#1d1f21", "#c5c8c6"), "github-dark": ("#0d1117", "#e6edf3"), "github-light": ("#ffffff", "#1f2328"),
    "catppuccin-latte": ("#eff1f5", "#4c4f69"), "rose-pine": ("#191724", "#e0def4"), "kanagawa": ("#1f1f28", "#dcd7ba"),
    "everforest": ("#2d353b", "#d3c6aa"), "material-dark": ("#212121", "#eeffff"),
}


def tree(n_dirs=3, files_per=4):
    kids = {"": []}
    for d in range(n_dirs):
        k = f"D{d}"
        kids[""].append(k)
        kids[k] = [f"D{d}/S"] + [f"#{d}-{i}" for i in range(files_per)]
        kids[f"D{d}/S"] = [f"#{d}-s{i}" for i in range(files_per)]
    counts = {"": n_dirs * files_per * 2}
    for d in range(n_dirs):
        counts[f"D{d}"] = files_per * 2
        counts[f"D{d}/S"] = files_per
    return kids, counts, (lambda k: k.rpartition("/")[2].lstrip("#"))


def test_theme_set_with_official_colours():
    assert [p.id for p in themes.PALETTES] == [
        "tokyo-night", "solarized-dark", "solarized-light", "gruvbox", "dracula", "monokai", "tomorrow-night", "material-dark",
        "github-dark", "github-light", "pride", "lux-marble", "koi", "starship", "powerlevel10k", "catppuccin",
        "catppuccin-latte", "nord", "one-dark", "rose-pine", "everforest", "kanagawa", "huddy"]   # 2.0.0-a3: + HUDdy
    assert themes.DEFAULT == "huddy"
    for tid, (bg, fg) in OFFICIAL.items():
        p = themes.get(tid)
        assert (p.background.lower(), p.foreground.lower()) == (bg, fg), tid
    light = {p.id for p in themes.PALETTES if not p.dark}
    assert light == {"solarized-light", "github-light", "lux-marble", "catppuccin-latte"}
    pride = themes.get("pride")
    assert len({b.lower() for b in pride.branches}) >= 6  # the rainbow
    assert themes.get("nope").id == "huddy"


def _contrast(a: str, b: str) -> float:
    def lum(h):
        c = [x / 255 for x in themes.rgb(h)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("tid", themes.NAMES)
def test_theme_text_is_readable(tid):
    p = themes.get(tid)
    assert _contrast(p.foreground, p.background) >= 4.5, tid       # WCAG AA body text
    assert _contrast(p.foreground, p.surface) >= 4.0, tid    # official Solarized base01 on base2 is 4.39
    assert _contrast(p.muted, p.background) >= 2.5, tid


@pytest.mark.parametrize("tid", themes.NAMES)
def test_each_theme_builds_and_renders(tid, tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    p = themes.get(tid)
    t = p.textual()
    assert t.name == tid and t.dark == p.dark and len(p.branches) == 8
    d = p.to_dict()
    assert d["id"] == tid and d["background"] == p.background
    kids, counts, label = tree()
    sc = Scene.build(kids, counts, label, "root")
    img = render_image(sc, Camera(), 320, 200, p)
    assert img.getpixel((2, 2))[:3] == themes.rgb(p.background)
    txt = render_braille(sc, Camera(), 60, 20, p)
    assert txt.plain.count("\n") == 19
    themes.save_theme(tid)
    assert themes.load_theme() == tid


def test_theme_settings_file_corrupt(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from dirlume.settings import settings_path
    settings_path().parent.mkdir(parents=True, exist_ok=True)
    settings_path().write_text("{broken")
    assert themes.load_theme() == "huddy"


def test_scene_layout_lod_and_pick():
    kids, counts, label = tree()
    sc = Scene.build(kids, counts, label, "root")
    assert len(sc.nodes) == 1 + 6 + 24 and sum(n.hidden for n in sc.nodes) == 0
    for n in sc.nodes:
        assert all(math.isfinite(c) for c in n.pos)
    branches = {n.branch for n in sc.nodes if n.kind != "root"}
    assert branches == {0, 1, 2}
    small = Scene.build(kids, counts, label, "root", max_nodes=10)
    assert all(n.kind != "file" for n in small.nodes) and sum(n.hidden for n in small.nodes) == 24
    exp = Scene.build(kids, counts, label, "root", expanded={"D1"}, max_nodes=10)
    assert sum(1 for n in exp.nodes if n.kind == "file") == 4
    cam = Camera()
    proj = sc.project(cam, 400, 300)
    x, y, _ = proj[5]
    assert sc.pick(x / 400, y / 300) == 5
    assert sc.pick(-5, -5) is None
    order = sc.order()
    assert order[0] == 0 and sorted(order) == list(range(len(sc.nodes)))


def test_camera_controls():
    c = Camera()
    c.rotate(0.3, 0.2)
    c.zoom_by(2)
    c.pan(0.1, 0.1)
    assert c.zoom == 2 and c.pan_x and c.yaw == pytest.approx(0.3 + Camera().yaw)
    for _ in range(50):
        c.rotate(0, 1)
        c.zoom_by(3)
    assert abs(c.pitch) <= math.pi / 2 and c.zoom <= 50
    c.reset()
    assert c.zoom == 1 and c.pan_x == 0


def test_render_unicode_and_tiny_viewports():
    pytest.importorskip("PIL")
    kids = {"": ["Ünïcødé 文件夹", "#a"], "Ünïcødé 文件夹": ["#b"]}
    counts = {"": 2, "Ünïcødé 文件夹": 1}
    sc = Scene.build(kids, counts, lambda k: {"#a": "résumé.pdf", "#b": "写真.jpg"}.get(k, k), "root")
    pal = themes.get(None)
    for w, h in ((1, 1), (10, 4), (800, 600)):
        render_image(sc, Camera(), w, h, pal, 1)
    for cols, rows in ((1, 1), (10, 4), (80, 24)):
        t = render_braille(sc, Camera(), cols, rows, pal, 1)
        from rich.cells import cell_len
        assert all(cell_len(line) == max(cols, 10) for line in t.plain.split("\n"))
    # labels forced over wide characters keep every row the exact width
    from dirlume.graph3d import _Canvas
    cv = _Canvas(20, 2)
    cv.put_text(0, 0, "文件夹文件夹", "#ffffff")
    cv.put_text(1, 0, "abc", "#ffffff", force=True)
    cv.put_text(4, 0, "x", "#ffffff", force=True)
    assert all(cell_len(line) == 20 for line in cv.to_text(pal).plain.split("\n"))


def test_thousand_node_performance(tmp_path):
    pytest.importorskip("PIL")
    root = make_tree(tmp_path / "big", 1000)
    ws = Workspace(root)
    ws.scan()
    ws.propose()
    for which in ("current", ws.selected):
        kids, counts, label, title = ws.children(which)
        t0 = time.perf_counter()
        sc = Scene.build(kids, counts, label, title)
        t1 = time.perf_counter()
        render_image(sc, Camera(), 1400, 900, themes.get(None))
        t2 = time.perf_counter()
        render_braille(sc, Camera(), 160, 48, themes.get(None))
        t3 = time.perf_counter()
        assert len(sc.nodes) >= 1000 or sum(n.hidden for n in sc.nodes)
        assert t1 - t0 < 0.5 and t2 - t1 < 1.0 and t3 - t2 < 0.5, (t1 - t0, t2 - t1, t3 - t2)
    # 5000 files: level of detail folds files, still fast
    kids = {"": [f"D{i}" for i in range(50)]}
    for i in range(50):
        kids[f"D{i}"] = [f"#{i}-{j}" for j in range(100)]
    counts = {"": 5000, **{f"D{i}": 100 for i in range(50)}}
    t0 = time.perf_counter()
    sc = Scene.build(kids, counts, lambda k: k, "big")
    render_braille(sc, Camera(), 160, 48, themes.get(None))
    assert len(sc.nodes) == 51 and time.perf_counter() - t0 < 0.5


def test_graphics_detection(monkeypatch):
    termgfx.reset()
    monkeypatch.setenv("DIRLUME_GRAPHICS", "braille")
    g = termgfx.detect()
    assert g.mode == "braille" and not g.pixels
    termgfx.reset()
    assert termgfx.detect("braille").mode == "braille"
    termgfx.reset()
    monkeypatch.setenv("DIRLUME_GRAPHICS", "auto")
    g = termgfx.detect()  # pytest's stdout is not a TTY
    assert g.mode == "braille"
    pytest.importorskip("textual_image")
    for force, mode in (("kitty", "kitty"), ("tgp", "kitty"), ("sixel", "sixel")):
        termgfx.reset()
        g = termgfx.detect(force)
        assert g.mode == mode and g.pixels and g.cell[0] > 0
    termgfx.reset()
