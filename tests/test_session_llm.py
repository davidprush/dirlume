import json
import threading
from http.server import BaseHTTPRequestHandler

import pytest

from dirlume import llm
from dirlume.llm import Client, LLMConfig, enrich, extract_json, normalize_endpoint, suggest_folders
from dirlume.proposal import Spec
from dirlume.rules import analyse
from dirlume.scan import scan
from dirlume.web import LocalHTTPServer
from dirlume.workspace import Workspace


def test_session_roundtrip(small_tree, tmp_path):
    ws = Workspace(small_tree, llm=LLMConfig(provider="ollama", model="llama3.2"))
    ws.scan()
    ws.propose()
    p = ws.get()
    p.rename_folder("Areas", "Duties")
    path = ws.save(tmp_path / "s.dirlume.json")
    ws2 = Workspace.load(path)
    assert ws2.root == ws.root and ws2.selected == ws.selected
    assert ws2.get().targets == p.targets and ws2.get().edits == 1
    assert ws2.tree.to_dict() == ws.tree.to_dict()
    assert ws2.facts.keys() == ws.facts.keys()
    assert ws2.llm.model == "llama3.2"
    assert "key" not in json.dumps(ws2.llm.to_dict()).lower().replace("api_key_env", "")


def test_session_never_stores_key(small_tree, tmp_path, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "sekrit-123")
    ws = Workspace(small_tree, llm=LLMConfig(provider="grok"))
    ws.scan()
    ws.save(tmp_path / "s.json")
    assert "sekrit" not in (tmp_path / "s.json").read_text()


def test_bad_session_rejected(tmp_path):
    (tmp_path / "x.json").write_text("{}")
    with pytest.raises(ValueError):
        Workspace.load(tmp_path / "x.json")


class Mock(BaseHTTPRequestHandler):
    calls: list = []
    mode = "tools"

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "mock-model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Mock.calls.append({"req": req, "auth": self.headers.get("Authorization")})
        if Mock.mode == "slow":
            import time
            time.sleep(3)
        if Mock.mode == "badjson":
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "sure! here {not json"}}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
            return
        if Mock.mode == "garbage":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>not json</html>")
            return
        if Mock.mode == "error":
            self.send_response(500)
            self.end_headers()
            return
        if Mock.mode == "notools" and "tools" in req:
            self.send_response(400)
            self.end_headers()
            return
        msgs = req["messages"]
        user = json.loads(msgs[1]["content"])
        if "folders" in user:
            reply = {"content": json.dumps({"folders": [{"path": f["path"], "name": "Better Name"} for f in user["folders"]]})}
        elif Mock.mode == "tools" and not any(m.get("role") == "tool" for m in msgs):
            first = user["files"][0]["path"]
            reply = {"content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "read_file", "arguments": json.dumps({"path": first})}}]}
        else:
            rows = [{"id": f["id"], "name": "LLM Chosen Name " + f["id"], "topic": "Smart Topic",
                     "project": "Apollo", "para": "projects", "hierarchy": "Work", "date": "2026-01-02",
                     "reason": "mock", "confidence": 0.9} for f in user["files"]]
            reply = {"content": "```json\n" + json.dumps({"files": rows}) + "\n```"}
        body = json.dumps({"choices": [{"message": {"role": "assistant", **reply}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def mock_server():
    Mock.calls = []
    srv = LocalHTTPServer(("127.0.0.1", 0), Mock)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()
    th.join(5)


def test_normalize_and_extract():
    assert normalize_endpoint("http://x:1/") == "http://x:1/v1"
    assert normalize_endpoint("http://x:1/v1/chat/completions") == "http://x:1/v1"
    with pytest.raises(ValueError):
        normalize_endpoint("ftp://x")
    assert extract_json('blah ```json\n{"a":1}\n``` end') == {"a": 1}
    with pytest.raises(RuntimeError):
        extract_json("no json here")


def test_enrich_with_tool_call(small_tree, mock_server):
    Mock.mode = "tools"
    t = scan(small_tree)
    cfg = LLMConfig(provider="openai", endpoint=mock_server, model="m", batch=50)
    facts, errors = enrich(cfg, t.files, analyse(t))
    assert not errors
    f = facts["f1"]
    assert f.engine == "openai" and f.para == "Projects" and f.topic == "Smart Topic" and f.project == "Apollo"
    assert f.new_name.startswith("2026-") or f.new_name.startswith("llm-chosen-name")
    assert any(m.get("role") == "tool" for m in Mock.calls[-1]["req"]["messages"])
    tool_msg = next(m for m in Mock.calls[-1]["req"]["messages"] if m.get("role") == "tool")
    assert t.files[0].rel in tool_msg["content"]


def test_enrich_falls_back_when_tools_unsupported(small_tree, mock_server):
    Mock.mode = "notools"
    t = scan(small_tree)
    facts, errors = enrich(LLMConfig(provider="lmstudio", endpoint=mock_server, model="m"), t.files, analyse(t))
    assert not errors and facts["f1"].engine == "lmstudio"


def test_enrich_falls_back_to_rules_when_down(small_tree):
    t = scan(small_tree)
    base = analyse(t)
    cfg = LLMConfig(provider="ollama", endpoint="http://127.0.0.1:9", model="m", batch=2, timeout=2)
    facts, errors = enrich(cfg, t.files, base)
    assert errors and all(f.engine == "rules" for f in facts.values())
    assert "Stopped" in errors[-1]


def test_server_error_falls_back(small_tree, mock_server):
    Mock.mode = "error"
    t = scan(small_tree)
    facts, errors = enrich(LLMConfig(provider="openai", endpoint=mock_server, model="m"), t.files, analyse(t))
    assert errors and facts["f1"].engine == "rules"


def test_grok_is_refused_and_key_never_sent(small_tree, mock_server, monkeypatch):
    """1.2 local-only: even pointed at a local server with a (dummy) key set, the grok provider sends nothing."""
    from dirlume.localonly import LocalOnlyError
    Mock.mode = "plain"
    Mock.calls.clear()
    monkeypatch.setenv("XAI_API_KEY", "xai-dummy-not-real")
    cfg = LLMConfig(provider="grok", endpoint=mock_server)
    assert cfg.model_name() == llm.GROK_DEFAULT_MODEL  # kept in code for compatibility only
    t = scan(small_tree)
    _facts, errors = enrich(cfg, t.files, analyse(t))
    assert errors and Mock.calls == []
    with pytest.raises(LocalOnlyError):
        cfg.auth()
    assert LLMConfig.from_dict({"provider": "grok", "api_key_env": "XAI_API_KEY"}).provider == "rules"
    assert LLMConfig(provider="openai", endpoint=mock_server, api_key_env="XAI_API_KEY").auth() is None


def test_ping_and_model_required(mock_server):
    assert "mock-model" in Client(LLMConfig(provider="openai", endpoint=mock_server, model="m")).ping()
    with pytest.raises(RuntimeError):
        LLMConfig(provider="ollama").model_name()


def test_llm_folder_names(small_tree, mock_server):
    Mock.mode = "plain"
    ws = Workspace(small_tree, llm=LLMConfig(provider="openai", endpoint=mock_server, model="m"))
    ws.scan()
    p = ws.propose([Spec("para")])[0]
    n = ws.llm_folder_names(p)
    assert n >= 1 and any("/better-name" in x for x in p.targets.values())
    assert suggest_folders(LLMConfig(), {"a": []}) == {}


def test_tool_router_refuses_traversal():
    from dirlume.scan import FileNode
    files = [FileNode("f1", "a/b.txt", "b.txt", "txt", 1, "2026-01-01", "hello")]
    assert "not in this batch" in llm._tool("read_file", json.dumps({"path": "../etc/passwd"}), files)
    assert "hello" in llm._tool("read_file", json.dumps({"path": "a/b.txt"}), files)
    assert "a/b.txt" in llm._tool("list_files", "{}", files)


@pytest.mark.parametrize("mode", ["badjson", "garbage", "slow"])
def test_bad_replies_fall_back_to_rules(small_tree, mock_server, mode):
    Mock.mode = mode
    t = scan(small_tree)
    cfg = LLMConfig(provider="openai", endpoint=mock_server, model="m", batch=50, timeout=1)
    facts, errors = enrich(cfg, t.files, analyse(t))
    assert errors, mode
    assert all(f.engine == "rules" for f in facts.values())
