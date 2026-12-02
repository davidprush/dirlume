"""LLM client for Ollama, LM Studio and any OpenAI-compatible endpoint on this machine or the LAN.

Uses only the standard library. The model may call tools (read_file, list_files)
to read more of a file. Every failure falls back to rules; keys are read from the
environment and never stored.

1.2.0 is local-only (see localonly.py): Grok/x.ai and every other remote endpoint are refused
before any request is built, and XAI_API_KEY is never read. The "grok" entry below is kept only
so old settings files load; it can never be called.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from .localonly import CLOUD_PROVIDERS, check_endpoint, check_provider
from .names import safe_relative, standardize_folder, standardize_name
from .rules import HIERARCHY, PARA, Facts
from .scan import FileNode

PROVIDERS = {
    "ollama": "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
    "openai": "http://localhost:8000/v1",
    "grok": "https://api.x.ai/v1",
}
GROK_DEFAULT_MODEL = "grok-4"
LOCAL_PROVIDERS = tuple(k for k in PROVIDERS if k not in CLOUD_PROVIDERS)


@dataclass
class LLMConfig:
    provider: str = "rules"  # rules | ollama | lmstudio | openai | grok
    endpoint: str = ""
    model: str = ""
    api_key_env: str = ""  # name of env var holding a key, e.g. OPENAI_API_KEY
    timeout: float = 90
    batch: int = 15
    context: int = 8192
    local_only: bool = True  # enforced in 1.2.0: content goes only to localhost / LAN endpoints
    ollama_url: str = ""     # 1.7.2: remote (LAN) Ollama root, e.g. http://host.local:11434 ("" = this machine)
    lmstudio_url: str = ""   # 1.7.2: remote (LAN) LM Studio root, e.g. http://host.local:1234 ("" = this machine)

    def to_dict(self) -> dict:
        return {"provider": self.provider, "endpoint": self.endpoint, "model": self.model,
                "api_key_env": self.api_key_env, "timeout": self.timeout, "batch": self.batch,
                "context": self.context, "ollama_url": self.ollama_url, "lmstudio_url": self.lmstudio_url}

    @classmethod
    def from_dict(cls, d: dict | None) -> LLMConfig:
        d = d or {}
        known = {"provider", "endpoint", "model", "api_key_env", "timeout", "batch", "context", "ollama_url", "lmstudio_url"}
        cfg = cls(**{k: v for k, v in d.items() if k in known and v not in (None, "")})
        if d.get("rules_only") or not cfg.provider:
            cfg.provider = "rules"
        if cfg.provider in CLOUD_PROVIDERS:  # an old cloud choice loads as rules-only, never as a remote call
            cfg.provider, cfg.endpoint, cfg.api_key_env = "rules", "", ""
        if cfg.api_key_env == "XAI_API_KEY":
            cfg.api_key_env = ""
        return cfg

    @property
    def active(self) -> bool:
        return self.provider != "rules"

    def base_url(self) -> str:
        if self.local_only:
            check_provider(self.provider)
        url = normalize_endpoint(self.endpoint or self.server_url() or PROVIDERS.get(self.provider, PROVIDERS["openai"]))
        return check_endpoint(url) if self.local_only else url

    def server_url(self) -> str:
        """1.7.2: the configured remote root of the selected server ("" = the default on this machine)."""
        return {"ollama": self.ollama_url, "lmstudio": self.lmstudio_url}.get(self.provider, "").strip()

    def auth(self) -> str | None:
        if self.local_only:
            check_provider(self.provider)
        env = self.api_key_env or ("XAI_API_KEY" if self.provider == "grok" else "")
        if not env or (self.local_only and env == "XAI_API_KEY"):
            return None
        key = os.environ.get(env, "").strip()
        if not key:
            if self.provider == "grok":
                raise RuntimeError("Grok needs XAI_API_KEY in the environment.")
            return None
        return f"Bearer {key}"

    def model_name(self) -> str:
        if self.model.strip():
            return self.model.strip()
        if self.provider == "grok":
            return GROK_DEFAULT_MODEL
        raise RuntimeError("Name the model to use, e.g. llama3.2 or qwen2.5.")


SYSTEM = f"""You are Dirlume, a careful file librarian. For each file decide:
- name: one standard filename: optional ISO date, then 2-6 lowercase kebab-case words, then the original extension. Example: 2026-lease-renewal.pdf. No spaces, no folder names.
- topic: a short meaningful folder name (1-3 words) for the subject.
- project: the project or client it belongs to, or "General".
- para: one of {', '.join(PARA)} (Tiago Forte: Projects have a goal and deadline; Areas are ongoing responsibilities; Resources are reference; Archives are inactive).
- hierarchy: one of {', '.join(HIERARCHY)}.
- date: the most relevant date (YYYY-MM-DD, YYYY-MM or YYYY) if the content shows one, else "".
- stem: 2-6 plain words that say what the file is about, from its content (no dates, versions or extension).
- reason: one concrete sentence (max 160 chars). confidence: 0..1.
Use the evaluation and text given. Call read_file only if you need more text. Do not invent facts.
Return only JSON: {{"files":[{{"id":"","name":"","stem":"","topic":"","project":"","para":"","hierarchy":"","date":"","reason":"","confidence":0.0}}]}}
Every input id must appear exactly once."""

FOLDER_SYSTEM = """You are Dirlume. Suggest a clear, meaningful folder name for each folder, based on the files inside.
Use 1-4 lowercase kebab-case words. Keep a good existing name. Return only JSON:
{"folders":[{"path":"","name":""}]}"""

TOOLS = [
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read more extracted text from one file when the excerpt is not enough.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relative path exactly as given."},
            "offset": {"type": "integer", "description": "Character offset. Default 0."}},
            "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "list_files",
        "description": "List every file in the batch with its path and short evaluation.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
]


def normalize_endpoint(value: str) -> str:
    v = value.strip().rstrip("/")
    if not (v.startswith(("http://", "https://"))):
        raise ValueError("The model address must start with http:// or https://.")
    for suffix in ("/chat/completions", "/models"):
        if v.endswith(suffix):
            v = v[: -len(suffix)]
    return v if v.endswith("/v1") else v + "/v1"


def _post(url: str, payload: dict, auth: str | None, timeout: float) -> dict:
    from .memguard import before_request
    before_request(str(payload.get("model") or ""), url)   # 1.3: swap protection on every model request
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    if auth:
        req.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()  # release the socket held by the error response
        raise RuntimeError(f"The model returned an error ({code}).") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError) or "timed out" in str(reason):
            raise RuntimeError(f"The model did not answer within {timeout:g} s (timeout).") from exc
        raise RuntimeError("Could not reach the model.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError("The model reply was not JSON.") from exc


_THINK_BLOCKS = [
    re.compile(r"<(think|thinking|reasoning|thought)>.*?</\1>", re.S | re.I),
    re.compile(r"^\s*Thinking\.\.\..*?\.\.\.done thinking\.?", re.S | re.I),   # `ollama run` wrapper text
    re.compile(r"<\|channel\|>analysis.*?<\|end\|>", re.S),                      # harmony-style analysis channel
]
_THINK_OPEN = re.compile(r"<(think|thinking|reasoning|thought)>.*", re.S | re.I)


def strip_thinking(text: str) -> str:
    """Remove the reasoning a thinking model prints before (or instead of) its answer.

    Handles <think>…</think> (qwen3/qwen3.5, deepseek-r1), <thinking>/<reasoning>, the `Thinking... /
    ...done thinking.` wrapper of the Ollama CLI and an unclosed <think> block (a reply cut off while
    still thinking: nothing usable is left)."""
    out = str(text or "")
    for rx in _THINK_BLOCKS:
        out = rx.sub("", out)
    out = re.sub(r"^\s*</(think|thinking|reasoning|thought)>", "", out, flags=re.I)  # template ate the opening tag
    return _THINK_OPEN.sub("", out).strip()


def _objects(raw: str):
    """Yield every balanced top-level {...} substring (string-aware), last first."""
    found, depth, start, in_str, esc = [], 0, -1, False, False
    for i, ch in enumerate(raw):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = depth > 0
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                found.append(raw[start:i + 1])
    return reversed(found)


def extract_json(text: str, want: str = "") -> dict:
    """The JSON object in a model reply: thinking blocks and code fences removed; with several objects,
    the last one (that contains `want`, when given) wins."""
    raw = strip_thinking(text)
    if not raw:
        raise RuntimeError("The model reply had no answer after its thinking (thinking used the whole reply).")
    if "```" in raw:
        chunk = raw[raw.find("```") + 3:]
        if chunk.startswith("json"):
            chunk = chunk[4:]
        end = chunk.rfind("```")
        raw = chunk[:end] if end >= 0 else chunk
    raw = raw.strip()
    if raw.startswith("["):  # a bare list of rows
        try:
            rows = json.loads(raw)
            if isinstance(rows, list):
                return {want or "files": rows}
        except json.JSONDecodeError:
            pass

    for cand in _objects(raw):
        try:
            parsed = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and (not want or want in parsed):
            return parsed
        if isinstance(parsed, dict) and want and len(parsed) and "id" in parsed:
            return {want: [parsed]}  # a single row instead of {"files": [row]}
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("The model did not return JSON.")
    try:
        parsed = json.loads(raw[start:end + 1])
    except json.JSONDecodeError as exc:
        raise RuntimeError("The model returned broken JSON.") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("The model did not return an object.")
    return parsed


def evaluation(f: FileNode) -> str:
    kind = f.ext.upper() or "FILE"
    meta = ", ".join(f"{k}={v}" for k, v in list(f.meta.items())[:5])
    return f"{kind}, {f.size} bytes, modified {f.mtime}. {meta}".strip()[:300]


def _tool(name: str, arguments: str, files: list[FileNode]) -> str:
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        args = {}
    if name == "list_files":
        return json.dumps([{"id": f.id, "path": f.rel, "evaluation": evaluation(f)} for f in files])
    if name == "read_file":
        rel = safe_relative(str(args.get("path") or ""))
        f = next((x for x in files if x.rel == rel), None)
        if f is None:
            return "That file is not in this batch."
        try:
            off = max(0, int(args.get("offset") or 0))
        except (TypeError, ValueError):
            off = 0
        return json.dumps({"path": rel, "text": f.excerpt[off:off + 3000]})
    return "Unknown tool."


class Client:
    def __init__(self, cfg: LLMConfig, tracker=None, op=None):
        self.cfg = cfg
        self.tracker = tracker
        self.op = op
        self.queue = 0
        self._model: str | None = None
        self.model_note = ""

    def model(self) -> str:
        """1.6.2: the model actually used — the configured one if the local server has it, else the first installed of
        the app chat model -> qwen3.5:9b -> phi4-mini (modelpick). None installed: RuntimeError (callers use rules)."""
        if self._model is None:
            from . import modelpick
            if self.cfg.provider == "ollama" and not self.cfg.endpoint:      # 1.7.0: Ollama -> LM Studio -> rules
                if self.cfg.lmstudio_url:       # 1.7.2: remote (LAN) LM Studio as the fallback
                    prov, root = modelpick.route("ollama", self.cfg.ollama_url, lmstudio=self.cfg.lmstudio_url)
                else:
                    prov, root = modelpick.route("ollama", self.cfg.ollama_url)
                if prov == "rules":     # neither Ollama nor LM Studio answered: only then "no local model server"
                    raise RuntimeError(modelpick.no_server_text())
                import dataclasses
                if prov == "lmstudio":
                    self.cfg = dataclasses.replace(self.cfg, provider="lmstudio", endpoint=root + "/v1")
                elif root:          # 1.7.2: talk to the Ollama that answered (OLLAMA_HOST / llm.ollama_url)
                    self.cfg = dataclasses.replace(self.cfg, endpoint=root + "/v1")
            want = self.cfg.model_name()
            picked, note = modelpick.pick(want, self.cfg.base_url())
            if picked is None:
                raise RuntimeError(note)
            self._model, self.model_note = picked, note
        return self._model

    def chat(self, messages: list, tools: list | None = None) -> dict:
        payload = {"model": self.model(), "temperature": 0.2, "max_tokens": 4096, "messages": messages}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if self.op is not None:
            self.op.check()
        chars = sum(len(str(m.get("content") or "")) for m in messages)
        if self.tracker:
            self.tracker.llm_begin(self.op, payload["model"], chars, self.queue)
        try:
            reply = _post(self.cfg.base_url() + "/chat/completions", payload, self.cfg.auth(), self.cfg.timeout)
        except Exception:
            if self.tracker:
                self.tracker.llm_end(self.op, False)
            raise
        if not isinstance(reply, dict):
            if self.tracker:
                self.tracker.llm_end(self.op, False)
            raise RuntimeError("The model reply was not a JSON object.")
        usage = reply.get("usage") or {}
        if self.tracker:
            self.tracker.llm_end(self.op, True, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        return reply

    def ask(self, system: str, user: dict, files: list[FileNode]) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(user, ensure_ascii=False)}]
        tools = TOOLS
        try:
            reply = self.chat(messages, tools)
        except RuntimeError as exc:
            if "(400)" not in str(exc) and "(404)" not in str(exc) and "(422)" not in str(exc):
                raise
            tools = None
            reply = self.chat(messages, None)
        content, calls, message = _parse(reply)
        rounds = 0
        while calls and tools and rounds < 4:
            rounds += 1
            messages.append(message)
            for call in calls[:8]:
                fn = call.get("function") or {}
                messages.append({"role": "tool", "tool_call_id": call.get("id") or fn.get("name") or "tool",
                                 "content": _tool(fn.get("name") or "", fn.get("arguments") or "{}", files)})
            content, calls, message = _parse(self.chat(messages, tools))
        if not content.strip():
            raise RuntimeError("The model reply was empty.")
        return extract_json(content)

    def ping(self) -> str:
        req = urllib.request.Request(self.cfg.base_url() + "/models")
        auth = self.cfg.auth()
        if auth:
            req.add_header("Authorization", auth)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                payload = json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            exc.close()
            raise RuntimeError(f"The model server answered {exc.code}. Check the endpoint.") from None
        except Exception as exc:
            raise RuntimeError("No answer. Check that the model server is running.") from exc
        names = [str(i["id"]) for i in (payload.get("data") or []) if isinstance(i, dict) and i.get("id")]
        return "Connected. " + (", ".join(names[:6]) if names else "No models listed.")


def _parse(payload: dict):
    msg = ((payload.get("choices") or [{}])[0]).get("message") or {}
    content = msg.get("content") or ""
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return str(content), msg.get("tool_calls") or [], msg


def merge(f: FileNode, base: Facts, row: dict, engine: str) -> Facts:
    def pick(key, allowed=None):
        v = str(row.get(key) or "").strip()
        if allowed is not None:
            match = next((a for a in allowed if a.lower() == v.lower()), None)
            return match
        return v or None
    name = pick("name")
    new_name = standardize_name(name, f.ext, f.name) if name else base.new_name
    try:
        conf = max(0.0, min(1.0, float(row.get("confidence", base.confidence))))
    except (TypeError, ValueError):
        conf = base.confidence
    topic = pick("topic")
    date = pick("date")
    from .names import find_date
    return Facts(id=f.id, rel=f.rel, name=f.name, ext=f.ext, new_name=new_name,
                 para=pick("para", PARA) or base.para, hierarchy=pick("hierarchy", HIERARCHY) or base.hierarchy,
                 topic=(topic[:40] if topic else base.topic), project=(pick("project") or base.project)[:40],
                 kind=base.kind, date=(find_date(date) if date else None) or base.date,
                 reason=(pick("reason") or base.reason)[:200], confidence=conf, engine=engine,
                 stem=(pick("stem") or base.stem)[:80], tags=list(base.tags))


def enrich(cfg: LLMConfig, files: list[FileNode], facts: dict[str, Facts], progress=None,
           tracker=None, op=None) -> tuple[dict[str, Facts], list[str]]:
    """Overlay LLM suggestions onto rule facts batch by batch. Failed batches keep rules.
    Stops early when the server is down (two failures in the first two batches)."""
    if cfg.provider == "rules":
        return facts, []
    client = Client(cfg, tracker, op)
    out = dict(facts)
    errors: list[str] = []
    size = max(1, cfg.batch)
    batches = [files[i:i + size] for i in range(0, len(files), size)]
    for n, batch in enumerate(batches):
        client.queue = len(batches) - n
        brief = [{"id": f.id, "name": f.name, "path": f.rel, "evaluation": evaluation(f), "text": f.excerpt[:700],
                  "rule_guess": {"topic": facts[f.id].topic, "para": facts[f.id].para}} for f in batch]
        try:
            parsed = client.ask(SYSTEM, {"files": brief}, batch)
            rows = parsed.get("files") or parsed.get("placements") or []
            byid = {str(r.get("id")): r for r in rows if isinstance(r, dict)}
            for f in batch:
                if f.id in byid:
                    out[f.id] = merge(f, facts[f.id], byid[f.id], cfg.provider)
        except Exception as exc:
            if type(exc).__name__ == "Cancelled":
                raise
            errors.append(f"batch {n + 1}: {exc}")
            if tracker:
                tracker.warn(f"LLM batch {n + 1} failed, rules kept: {exc}")
            if len(errors) >= 2 and n <= 1:  # endpoint is down: stop early
                errors.append("Stopped calling the model; rules used for the rest.")
                break
        done = min((n + 1) * size, len(files))
        if op is not None:
            op.done, op.item = done, batch[-1].rel
        if progress:
            progress(done, len(files))
    return out, errors


STEM_SYSTEM = """You are Dirlume. For each file, read its text and propose a short, meaningful name stem:
2-6 plain lowercase words saying what the document is (who/what/subject), e.g. "acme website kickoff notes".
No dates, no version numbers, no extension, no punctuation. Keep a good existing name.
Return only JSON: {"files":[{"id":"","stem":""}]}"""


def suggest_stems(cfg: LLMConfig, files: list[FileNode], facts: dict[str, Facts], tracker=None, op=None) -> tuple[int, list[str]]:
    """Naming stage: the model reads contents and fills Facts.stem. Returns (updated, errors)."""
    if cfg.provider == "rules":
        return 0, []
    client = Client(cfg, tracker, op)
    size = max(1, cfg.batch * 2)
    errors: list[str] = []
    updated = 0
    batches = [files[i:i + size] for i in range(0, len(files), size)]
    for n, batch in enumerate(batches):
        client.queue = len(batches) - n
        brief = [{"id": f.id, "name": f.name, "text": f.excerpt[:500]} for f in batch]
        try:
            rows = client.ask(STEM_SYSTEM, {"files": brief}, batch).get("files") or []
            for r in rows:
                if isinstance(r, dict) and str(r.get("id")) in facts and str(r.get("stem") or "").strip():
                    facts[str(r["id"])].stem = str(r["stem"]).strip()[:80]
                    updated += 1
        except Exception as exc:
            if type(exc).__name__ == "Cancelled":
                raise
            errors.append(f"stems batch {n + 1}: {exc}")
            if len(errors) >= 2 and n <= 1:
                break
        if op is not None:
            op.done = min((n + 1) * size, len(files))
    return updated, errors


def suggest_folders(cfg: LLMConfig, folders: dict[str, list[str]]) -> dict[str, str]:
    """folders: {path: [child names]} -> {path: new kebab name}. Empty dict on failure."""
    if cfg.provider == "rules" or not folders:
        return {}
    try:
        parsed = Client(cfg).ask(FOLDER_SYSTEM, {"folders": [{"path": p, "contains": c[:20]} for p, c in folders.items()]}, [])
    except Exception:
        return {}
    out = {}
    for r in parsed.get("folders") or []:
        if isinstance(r, dict) and r.get("path") in folders and r.get("name"):
            out[r["path"]] = standardize_folder(str(r["name"]))
    return out
