import json
import urllib.error
import urllib.request

import pytest
from conftest import snapshot

from dirlume.cli import main
from dirlume.web import WebServer
from dirlume.workspace import Workspace


@pytest.fixture
def served(small_tree):
    ws = Workspace(small_tree)
    ws.scan()
    ws.propose()
    srv = WebServer(ws, port=0).start()
    yield ws, srv.url.rstrip("/")
    srv.stop()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.headers.get("Content-Type"), r.read()


def post(url, body, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers=headers or {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.loads(e.read())


def get_status(url):
    """HTTP status for a GET that may fail (closes the error response)."""
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        with e:
            return e.code


def test_index_and_bundled_cytoscape(served):
    _, base = served
    s, ct, body = get(base + "/")
    assert s == 200 and b"cytoscape" in body and "text/html" in ct
    s, ct, body = get(base + "/static/cytoscape.min.js")
    assert s == 200 and len(body) > 100_000  # bundled: works offline


def test_state_and_graph(served):
    ws, base = served
    st = json.loads(get(base + "/api/state")[2])
    assert len(st["proposals"]) == len(ws.proposals) and st["selected"] == ws.selected
    g = json.loads(get(base + "/api/graph?which=current")[2])
    assert sum(1 for n in g["nodes"] if n["data"]["type"] == "file") == len(ws.tree.files)
    g2 = json.loads(get(base + f"/api/graph?which={ws.selected}&files=0")[2])
    assert all(n["data"]["type"] != "file" for n in g2["nodes"])
    ids = {n["data"]["id"] for n in g["nodes"]}
    assert all(e["data"]["source"] in ids and e["data"]["target"] in ids for e in g["edges"])
    pv = json.loads(get(base + f"/api/preview?which={ws.selected}")[2])
    assert "->" in pv["text"]


def test_edits_sync_back(served):
    ws, base = served
    pid = ws.selected
    v0 = ws.version
    s, r = post(base + "/api/rename", {"proposal": pid, "fid": "f1", "name": "renamed-in-browser"})
    assert s == 200 and r["result"].endswith("renamed-in-browser.md") and ws.version > v0
    assert ws.get(pid).targets["f1"].endswith("renamed-in-browser.md")
    s, r = post(base + "/api/move", {"proposal": pid, "fid": "f1", "to": "Projects/web"})
    assert ws.get(pid).targets["f1"] == "Projects/web/renamed-in-browser.md"
    s, r = post(base + "/api/rename", {"proposal": pid, "path": "Projects/web", "name": "site"})
    assert ws.get(pid).targets["f1"] == "Projects/site/renamed-in-browser.md"
    s, r = post(base + "/api/rebucket", {"proposal": pid, "fid": "f1", "bucket": "Archives"})
    assert ws.get(pid).targets["f1"].startswith("Archives/")
    other = ws.proposals[1].id
    assert post(base + "/api/select", {"proposal": other})[0] == 200 and ws.selected == other


def test_web_errors_and_csrf(served):
    ws, base = served
    assert post(base + "/api/rename", {"proposal": "nope", "fid": "f1", "name": "x"})[0] == 400
    s, _ = post(base + "/api/rename", {"proposal": ws.selected, "fid": "f1", "name": ""})
    assert s == 400
    s, _ = post(base + "/api/rename", {"x": 1}, headers={"Content-Type": "text/plain"})
    assert s == 415
    s, _ = post(base + "/api/select", {"proposal": ws.selected},
                headers={"Content-Type": "application/json", "Origin": "http://evil.example"})
    assert s == 403
    assert get_status(base + "/api/nothing") == 404


def test_cli_scan_propose_dump(small_tree, tmp_path, capsys):
    assert main(["scan", str(small_tree)]) == 0
    assert "Scanned 6 files" in capsys.readouterr().out
    s = tmp_path / "s.json"
    assert main(["propose", str(small_tree), "--session", str(s), "--show", "1"]) == 0
    out = capsys.readouterr().out
    assert "PARA" in out and "Johnny.Decimal" in out and s.exists()
    assert main(["dump", str(small_tree), "--session", str(s), "--which", "1"]) == 0
    assert "Archives/" in capsys.readouterr().out
    assert main(["dump", str(small_tree), "--format", "graph"]) == 0
    assert json.loads(capsys.readouterr().out)["nodes"]
    assert main(["methods"]) == 0
    assert "access" in capsys.readouterr().out


def test_cli_apply_dry_run_inplace_undo_copy(small_tree, tmp_path, capsys):
    before = snapshot(small_tree)
    assert main(["apply", str(small_tree), "--method", "para>chrono", "--mode", "in-place", "--dry-run"]) == 0
    assert snapshot(small_tree) == before
    assert main(["apply", str(small_tree), "--method", "para>chrono", "--mode", "in-place", "-y"]) == 0
    assert snapshot(small_tree) != before
    assert main(["undo", str(small_tree), "--list"]) == 0
    assert main(["undo", str(small_tree)]) == 0
    assert snapshot(small_tree) == before
    dest = tmp_path / "copy"
    assert main(["apply", str(small_tree), "--method", "type", "--mode", "copy", "--dest", str(dest), "-y"]) == 0
    assert snapshot(small_tree) == before and len(snapshot(dest)) == len(before)
    assert main(["apply", str(small_tree), "--mode", "copy", "-y"]) == 2  # dest required
    assert main(["scan", str(tmp_path / "missing")]) == 2


def test_cli_hybrid_and_max_files(small_tree, capsys):
    assert main(["propose", str(small_tree), "--method", "para,Archives=chrono", "--max-files", "3"]) == 0
    out = capsys.readouterr().out
    assert "Archives: Chronological" in out


def test_web_static_3d_bundle_and_page(served):
    _, base = served
    s, ct, body = get(base + "/static/3d-force-graph.min.js")
    assert s == 200 and "javascript" in ct and len(body) > 1_000_000
    page = get(base + "/")[2].decode()
    assert "/static/3d-force-graph.min.js" in page and "ForceGraph3D" in page and "http" not in page.split("<script>")[0]
    assert get_status(base + "/static/../web.py") == 404
    assert get_status(base + "/static/nothing.js") == 404


def test_web_themes_endpoint_and_sync(served):
    ws, base = served
    ts = json.loads(get(base + "/api/themes")[2])
    assert [t["id"] for t in ts] == __import__("dirlume.themes", fromlist=["x"]).NAMES
    st = json.loads(get(base + "/api/state")[2])
    assert st["theme"] == st["palette"]["id"] == "huddy"
    for t in ts:
        v0 = ws.version
        s, _r = post(base + "/api/theme", {"theme": t["id"]})
        assert s == 200 and ws.theme == t["id"] and ws.version > v0
        st = json.loads(get(base + "/api/state")[2])
        assert st["palette"]["background"] == t["background"]
    assert post(base + "/api/theme", {"theme": "textual-dark"})[0] == 400


def test_web_bad_bodies(served):
    ws, base = served
    req = urllib.request.Request(base + "/api/rename", data=b"[1,2]", headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    with e.value as err:
        assert err.code == 400
    req = urllib.request.Request(base + "/api/rename", data=b"{bad", headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    with e.value as err:
        assert err.code == 400
    assert post(base + "/api/move", {"proposal": ws.selected, "fid": "f1", "to": "../escape"})[0] == 400
    assert post(base + "/api/rename", {"proposal": ws.selected, "fid": "f1", "name": 5})[0] == 400


def test_web_before_scan():
    ws = Workspace()
    srv = WebServer(ws, port=0).start()
    try:
        st = json.loads(get(srv.url + "api/state")[2])
        assert st["proposals"] == []
        assert get_status(srv.url + "api/graph") == 409
    finally:
        srv.stop()


def test_cli_themes_render_and_flags(small_tree, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert main(["themes"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") >= 10 and "● huddy" in out and "← active" in out and "solarized-light" in out
    png = tmp_path / "m.png"
    rc = main(["render", str(small_tree), "--out", str(png), "--theme", "nord", "--yaw", "30", "--width", "640",
               "--height", "400"])
    try:
        from PIL import Image
    except ImportError:  # minimal install: clean error, Braille still works
        assert rc == 2 and "needs Pillow" in capsys.readouterr().err
    else:
        assert rc == 0
        with Image.open(png) as im:
            assert im.size == (640, 400) and im.getpixel((1, 1))[:3] == (0x2e, 0x34, 0x40)
    assert main(["render", str(small_tree), "--which", "1", "--plain", "--cols", "60", "--rows", "20"]) == 0
    out = capsys.readouterr().out
    assert any(0x2800 <= ord(c) <= 0x28FF for c in out)
    with pytest.raises(SystemExit):
        main(["render", str(small_tree), "--theme", "textual-dark"])
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0
    from dirlume import __version__
    assert __version__ in capsys.readouterr().out
    for sub in ("tui", "scan", "propose", "apply", "undo", "serve", "dump", "render", "methods", "themes", "demo-tree"):
        with pytest.raises(SystemExit):
            main([sub, "--help"])
    assert "--graphics" in capsys.readouterr().out
    assert main([str(tmp_path / "no-such-dir")]) == 2  # TUI refuses a missing folder before starting


def test_cli_apply_without_tty_cancels(small_tree, monkeypatch, capsys):
    before = snapshot(small_tree)

    def eof(*a):
        raise EOFError
    monkeypatch.setattr("builtins.input", eof)
    rc = main(["apply", str(small_tree), "--mode", "in-place"])
    cap = capsys.readouterr()
    assert rc == 1, cap.err
    assert snapshot(small_tree) == before and "Cancelled" in cap.out


def test_cli_serve_port_in_use(small_tree, capsys):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        assert main(["serve", str(small_tree), "--port", str(s.getsockname()[1])]) == 2
    finally:
        s.close()


def test_cli_demo_tree(tmp_path, capsys):
    assert main(["demo-tree", str(tmp_path / "d"), "--files", "40"]) == 0
    assert sum(1 for p in (tmp_path / "d").rglob("*") if p.is_file()) >= 40


def test_numeric_looking_proposal_ids_resolve(small_tree, tmp_path, capsys):
    """Regression: ids were 8 hex chars, so '12345678' was read as an index and crashed apply (1 in ~25 runs)."""
    ws = Workspace(small_tree)
    ws.scan()
    ws.propose()
    assert all(p.id[0].isalpha() for p in ws.proposals)
    ws.proposals[0].id = "12345678"  # an id from an older session
    ws.selected = "12345678"
    s = tmp_path / "s.json"
    ws.save(s)
    assert main(["dump", str(small_tree), "--session", str(s), "--which", "12345678"]) == 0
    assert main(["dump", str(small_tree), "--session", str(s), "--which", "2"]) == 0
    assert main(["dump", str(small_tree), "--session", str(s), "--which", "99"]) == 2
    assert main(["propose", str(small_tree), "--show", "0"]) == 2
    assert main(["apply", str(small_tree), "--session", str(s), "--mode", "in-place", "--dry-run"]) == 0
