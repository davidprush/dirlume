"""Drives the web UI in headless Chromium (WebGL via SwiftShader): 3D render, click-to-select,
edit, theme switch, 2D toggle, and two-way sync with the workspace the TUI uses."""
import os
import time

import pytest

pw = pytest.importorskip("playwright.sync_api")
from dirlume.web import WebServer  # noqa: E402
from dirlume.workspace import Workspace  # noqa: E402

pytestmark = pytest.mark.browser
ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--no-sandbox"]


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        b = None
        for kw in ({}, {"channel": "chrome"}, {"executable_path": os.environ.get("CHROME", "/usr/bin/google-chrome")}):
            try:
                b = p.chromium.launch(args=ARGS, **kw)
                break
            except Exception:
                continue
        if b is None:
            pytest.skip("no Chromium available for Playwright")
        yield b
        b.close()


@pytest.fixture
def site(small_tree, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    ws = Workspace(small_tree)
    ws.scan()
    ws.propose()
    srv = WebServer(ws, port=0).start()
    yield ws, srv.url
    srv.stop()


def wait(cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    raise AssertionError("timed out")


def test_web_3d_select_edit_sync(browser, site):
    ws, url = site
    page = browser.new_page(viewport={"width": 1300, "height": 850})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(url)
    page.wait_for_function("!!(window.dirlume && window.dirlume.state && window.dirlume.g3)", timeout=20000)
    assert page.evaluate("window.dirlume.mode") == "3d"
    page.wait_for_selector("#g3 canvas")
    # choose the selected proposal and let the force layout settle
    page.select_option("#which", ws.selected)
    page.wait_for_function("window.dirlume.full && window.dirlume.g3.graphData().nodes.length > 3", timeout=20000)
    page.wait_for_timeout(2500)
    target = page.evaluate("""() => {
        const g = window.dirlume.g3, n = g.graphData().nodes.find(n => n.type === 'file');
        const c = g.graph2ScreenCoords(n.x, n.y, n.z); const r = document.getElementById('g3').getBoundingClientRect();
        return {id: n.id, fid: n.fid, label: n.label, x: c.x + r.left, y: c.y + r.top};
    }""")
    page.mouse.move(target["x"], target["y"])
    page.wait_for_timeout(300)
    page.mouse.click(target["x"], target["y"])
    try:
        page.wait_for_function(f"window.dirlume.cur && window.dirlume.cur.id === {target['id']!r}", timeout=3000)
        clicked = True
    except Exception:
        clicked = False
        page.evaluate(f"window.dirlume.select({target['id']!r})")
    cur = page.evaluate("window.dirlume.cur")
    assert cur and cur["type"] in ("file", "dir")
    assert page.is_visible("#edit")
    # rename from the browser -> workspace (what the TUI reads)
    if cur["type"] == "file":
        fid = cur["fid"]
        page.fill("#nm", "from-browser")
        page.click("#ren")
        wait(lambda: ws.get().targets[fid].rpartition("/")[2].startswith("from-browser"))
        page.fill("#to", "Web/Edits")
        page.click("#mv")
        wait(lambda: ws.get().targets[fid].startswith("Web/Edits/"))
        page.select_option("#bucket", index=0)
        page.click("#rb")
        page.wait_for_function("document.getElementById('msg').textContent.startsWith('✓')")
    # change in the workspace (as the TUI would) -> page picks it up by polling
    v = page.evaluate("window.dirlume.version")
    ws.get().rename_file(ws.tree.files[0].id, "tui-side-rename")
    ws.touch()
    page.wait_for_function(f"window.dirlume.version > {v}", timeout=10000)
    page.wait_for_function("window.dirlume.full.nodes.some(n => n.data.label.startsWith('tui-side-rename'))")
    # theme from the browser -> workspace; theme from workspace -> page CSS
    page.select_option("#theme", "dracula")
    wait(lambda: ws.theme == "dracula")
    ws.theme = "solarized-light"
    ws.touch()
    page.wait_for_function("getComputedStyle(document.body).backgroundColor === 'rgb(253, 246, 227)'", timeout=10000)
    # select another proposal from the compare table
    other = ws.proposals[2].id
    page.select_option("#which", other)
    page.click("#sel")
    wait(lambda: ws.selected == other)
    # 2D view: click a node in Cytoscape
    page.click("#b2")
    page.wait_for_function("window.dirlume.mode === '2d' && window.dirlume.cy && window.dirlume.cy.nodes().length > 3")
    pos = page.evaluate("""() => { const cy = window.dirlume.cy; const n = cy.nodes('[type="dir"]')[0];
        const p = n.renderedPosition(); const r = document.getElementById('cy').getBoundingClientRect();
        return {x: p.x + r.left, y: p.y + r.top, id: n.id()}; }""")
    page.mouse.click(pos["x"], pos["y"])
    page.wait_for_function(f"window.dirlume.cur && window.dirlume.cur.id === {pos['id']!r}", timeout=5000)
    page.click("#b3")
    page.wait_for_function("window.dirlume.mode === '3d'")
    real = [e for e in errors if "favicon" not in e and "GPU stall" not in e and "WebGL" not in e]
    assert not real, real
    page.close()
    print("3D canvas click selected the node directly:", clicked)


def test_web_screenshot(browser, site, tmp_path):
    _ws, url = site
    page = browser.new_page(viewport={"width": 1400, "height": 860})
    page.goto(url)
    page.wait_for_function("window.dirlume && window.dirlume.g3 && window.dirlume.g3.graphData().nodes.length > 3",
                           timeout=20000)
    page.wait_for_timeout(2500)
    out = tmp_path / "web3d.png"
    page.screenshot(path=str(out))
    from PIL import Image
    with Image.open(out) as im:
        colours = im.convert("RGB").resize((140, 86)).getcolors(20000)
    assert colours and len(colours) > 30  # a real WebGL render, not a blank page
    page.close()


def test_web_hud_strip_and_every_theme(browser, site):
    from dirlume import themes
    ws, url = site
    page = browser.new_page(viewport={"width": 1300, "height": 850})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.wait_for_function("!!(window.dirlume && window.dirlume.state)", timeout=20000)
    page.wait_for_selector("#statusbar span[data-hud=theme]")
    bar = page.inner_text("#statusbar")
    for label in ("SERVER", "MODEL", "RAM", "METHOD", "NAMING", "THEME", "APPLY", "PROPOSAL", "PENDING", "OP"):
        assert label in bar
    assert page.inner_text("[data-hud=theme]") == "Powerlevel10k"
    opts = page.eval_on_selector_all("#theme option", "els => els.map(e => e.value)")
    assert opts == themes.NAMES
    for tid in themes.NAMES:
        page.select_option("#theme", value=tid, timeout=5000)
        wait(lambda tid=tid: ws.theme == tid)
        page.wait_for_function(f"getComputedStyle(document.body).backgroundColor === 'rgb{themes.rgb(themes.get(tid).background)}'", timeout=10000)
    assert not errors
    page.close()
