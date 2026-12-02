"""A fake Ollama / OpenAI-compatible server for tests: model listing, chat, embeddings.

mode: "ok" | "slow" | "badjson" | "error" | "garbage" (chat returns prose without JSON)
      1.2.1 thinking-model modes:
      "think"       replies wrap the JSON in a long <think>…</think> block (qwen3-style)
      "cliwrap"     replies use the `Thinking... / ...done thinking.` wrapper
      "thinkonly"   /api/chat without "think": false returns only reasoning (empty content); with it, JSON
      "nothinkflag" /api/chat rejects the "think" field with HTTP 400 (older server / non-thinking model)
      "empty"       valid JSON with zero proposals
      "native404"   no /api/chat (an OpenAI-compatible server only)
      "slowbig"     requests with more than one file sleep `delay` s (timeouts only on big batches)"""
from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler

from dirlume.web import LocalHTTPServer

TAGS = {"models": [
    {"name": "qwen2.5:7b-instruct", "size": 4_700_000_000,
     "details": {"parameter_size": "7.6B", "quantization_level": "Q4_K_M", "family": "qwen2"}},
    {"name": "llama3.1:70b", "size": 40_000_000_000,
     "details": {"parameter_size": "70.6B", "quantization_level": "Q4_K_M", "family": "llama"}},
    {"name": "nomic-embed-text:latest", "size": 274_000_000,
     "details": {"parameter_size": "137M", "quantization_level": "F16", "family": "nomic-bert"}},
]}
SHOW = {"qwen2.5:7b-instruct": {"model_info": {"general.architecture": "qwen2", "qwen2.block_count": 28,
                                               "qwen2.attention.head_count": 28, "qwen2.attention.head_count_kv": 4,
                                               "qwen2.embedding_length": 3584, "qwen2.context_length": 32768},
                                "capabilities": ["completion", "tools"]}}


class FakeLLM:
    def __init__(self, mode: str = "ok", delay: float = 3.0):
        self.mode, self.delay, self.calls = mode, delay, []
        self.para_batches: list[list[str]] = []
        self.bodies: list[dict] = []
        self.unloads: list[str] = []          # 1.2.2: models unloaded with keep_alive 0 (what `ollama stop` sends)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, raw=None):
                body = raw if raw is not None else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:  # client gave up (timeout tests)
                    pass

            def do_GET(self):
                outer.calls.append(("GET", self.path))
                if self.path == "/api/tags":
                    return self._send(200, TAGS)
                if self.path == "/api/ps":
                    return self._send(200, {"models": [{"name": "qwen2.5:7b-instruct"}]})
                if self.path.endswith("/models"):
                    return self._send(200, {"data": [{"id": m["name"]} for m in TAGS["models"]]})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                outer.calls.append(("POST", self.path))
                msgs = body.get("messages") or []
                outer.bodies.append({k: v for k, v in body.items() if k != "messages"} | {
                    "path": self.path, "n_messages": len(msgs), "chars": sum(len(str(m.get("content") or "")) for m in msgs),
                    "user": str(msgs[-1].get("content") or "") if msgs else ""})
                if self.path == "/api/generate" and body.get("keep_alive") == 0 and "prompt" not in body:
                    outer.unloads.append(str(body.get("model")))
                    return self._send(200, {"model": body.get("model"), "done": True, "done_reason": "unload"})
                if self.path == "/api/show":
                    return self._send(200, SHOW.get(body.get("model"), {"model_info": {}}))
                if outer.mode == "slow":
                    time.sleep(outer.delay)
                if outer.mode == "error":
                    return self._send(500, {"error": "boom"})
                if outer.mode == "badjson":
                    return self._send(200, raw=b"{not json")
                if (self.path.endswith("/embeddings") or self.path == "/api/embed") and body.get("model") == "kw-embed":
                    kw = ("antenna", "dipole", "radio", "coax", "recipe", "cake", "flour", "oven")   # 1.4: keyword "meaning"
                    vecs = [[str(t).lower().count(k) + 0.0 for k in kw] + [0.05] for t in body.get("input") or []]
                    if self.path == "/api/embed":
                        return self._send(200, {"embeddings": vecs})
                    return self._send(200, {"data": [{"embedding": v, "index": i} for i, v in enumerate(vecs)]})
                if self.path.endswith("/embeddings") or self.path == "/api/embed":
                    inp = body.get("input") or []
                    vecs = [[(hash(w) % 97) / 97 for w in (str(t) + " pad pad pad")[:64].split()[:4]] for t in inp]
                    vecs = [(v + [0.0] * 4)[:4] for v in vecs]
                    if self.path == "/api/embed":
                        return self._send(200, {"embeddings": vecs})
                    return self._send(200, {"data": [{"embedding": v, "index": i} for i, v in enumerate(vecs)]})
                if self.path == "/api/generate":  # Ollama vision caption
                    return self._send(200, {"response": "synthetic caption of a test image", "done": True})
                if self.path == "/api/chat":
                    if outer.mode == "native404":
                        return self._send(404, {"error": "not found"})
                    if outer.mode == "nothinkflag" and "think" in body:
                        return self._send(400, {"error": "\"fake\" does not support thinking"})
                    msgs = body.get("messages") or []
                    system = str(msgs[0].get("content", "")) if msgs else ""
                    user = str(msgs[-1].get("content", "")) if msgs else ""
                    if outer.mode == "slowbig" and len(re.findall(r'"id": "([fu]\d+)"', user)) > 1:
                        time.sleep(outer.delay)
                    if outer.mode == "thinkonly" and body.get("think") is not False:
                        return self._send(200, {"message": {"role": "assistant", "content": "", "thinking": "Let me think " * 200},
                                                "done": True})
                    content = outer.answer(system, user)
                    return self._send(200, {"message": {"role": "assistant", "content": content}, "done": True,
                                            "prompt_eval_count": len(user) // 4, "eval_count": len(content) // 4})
                if self.path.endswith("/chat/completions"):
                    msgs = body.get("messages") or []
                    system = str(msgs[0].get("content", "")) if msgs else ""
                    user = str(msgs[-1].get("content", "")) if msgs else ""
                    content = outer.answer(system, user)
                    return self._send(200, {"choices": [{"message": {"role": "assistant", "content": content}}],
                                            "usage": {"prompt_tokens": len(user) // 4, "completion_tokens": len(content) // 4}})
                return self._send(404, {"error": "not found"})

        self.server = LocalHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, system: str, user: str) -> str:
        if self.mode in ("think", "cliwrap"):
            inner = self._plain(system, user)
            pre = "Okay, the user wants JSON {\"files\": [\"not this\"]} " * 30
            return f"<think>{pre}</think>\n{inner}" if self.mode == "think" else f"Thinking...\n{pre}\n...done thinking.\n\n{inner}"
        return self._plain(system, user)

    def _plain(self, system: str, user: str) -> str:
        if self.mode == "garbage":
            return "Sure! Here are my thoughts about your files, in prose only."
        if self.mode == "empty" and '"para_confidence"' in system:
            return json.dumps({"files": []})
        if system.startswith("You name files"):   # 1.3 tidy titles
            return json.dumps({"title": "Fictional Harbour Survey", "confidence": 0.8})
        if '"strategies"' in system:
            ids = re.findall(r'"id": "([^"]+)"', user)
            return json.dumps({"strategies": [{"id": i, "score": 90 if "johnny" in i else 40, "reason": "fake model says so"} for i in ids]})
        if '"folders"' in system:
            paths = re.findall(r'"path": "([^"]*)"', user)
            return json.dumps({"folders": [{"path": p, "name": "renamed-" + p.split("/")[-1].lower().replace(" ", "-")} for p in paths]})
        ids = re.findall(r'"id": "(f\d+)"', user)
        if '"para_confidence"' in system:  # 1.2 deep scan: even ids confident, odd ids below threshold
            self.para_batches.append(ids)
            uids = re.findall(r'"id": "(u\d+)"', user)
            if uids:  # project folders: confident Projects, folder name kept
                return json.dumps({"files": [{"id": i, "para": "01 Projects", "para_confidence": 0.9 if int(i[1:]) % 2 else 0.95,
                                              "para_reason": "fake model: one project", "subfolder": "", "subfolder_confidence": 0.0,
                                              "subfolder_reason": "", "name": "", "name_confidence": 0.5, "name_reason": ""}
                                             for i in uids] + json.loads(self._para_rows(ids))["files"]})
            return self._para_rows(ids)
        if "name stem" in system:
            return json.dumps({"files": [{"id": i, "stem": f"fake stem {i}"} for i in ids]})
        return self._default_rows(ids)

    def _para_rows(self, ids: list[str]) -> str:
        return json.dumps({"files": [{"id": i, "para": "01 Projects", "para_confidence": 0.9 if int(i[1:]) % 2 == 0 else 0.3,
                                          "para_reason": "fake model", "subfolder": "Fake Sub", "subfolder_confidence": 0.85,
                                          "subfolder_reason": "fake cluster", "name": f"fake model name {i}", "name_confidence": 0.8,
                                          "name_reason": "fake words"} for i in ids]})

    def _default_rows(self, ids: list[str]) -> str:
        return json.dumps({"files": [{"id": i, "name": f"fake-{i}.txt", "stem": f"model words {i}", "topic": "Fake Topic",
                                      "project": "Fake Project", "para": "Projects", "hierarchy": "Work", "date": "2024-05-06",
                                      "reason": "from the fake model", "confidence": 0.9} for i in ids]})

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
