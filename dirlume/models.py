"""Model discovery and RAM-fit recommendations, run before any scan.

Servers probed (each best-effort, short timeouts):
  * Ollama       GET /api/tags, POST /api/show (parameters, quantization, layers, context), GET /api/ps
  * LM Studio    GET /api/v0/models (type, quantization, state, context), fallback GET /v1/models
  * any OpenAI-compatible server  GET /v1/models
  * Grok (xAI)   never in 1.2.0: local-only mode refuses cloud servers and never reads XAI_API_KEY.
                 probe_grok() is kept only for API compatibility and returns nothing while
                 local_only is on (the enforced default).
Every server URL (defaults, OLLAMA_HOST, extra servers) must be localhost or LAN; others are
listed as "refused (not local)" and never contacted.

RAM estimate per model = weights + KV cache + runtime overhead, where
  weights  = file size if the server reports it, else parameters x bytes-per-weight(quantization)
  KV cache = 2 (K,V) x layers x kv_heads x head_dim x context x 2 bytes (fp16) when the
             architecture is known, else ~16 KiB per billion parameters per context token
  overhead = 0.6 GiB (runtime, compute buffers)
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from .localonly import is_local_url
from .sysinfo import Memory

GiB = 1024 ** 3
# Standard timeouts (seconds) offered wherever Dirlume waits on something: 1, 3, 5 or 10 minutes.
TIMEOUTS = (60, 180, 300, 600)
DEFAULT_TIMEOUT = 300
VISION_HINTS = ("llava", "vision", "-vl", "vl:", "moondream", "minicpm-v", "bakllava", "gemma3", "gemma4", "qwen2.5vl", "llama4")
THINKING_HINTS = ("qwen3", "deepseek-r1", "qwq", "gpt-oss", "magistral", "phi4-reasoning", "-thinking")
# Beyond the free-memory budget, a model may still use up to this share of the memory a model may use
# (macOS GPU budget = ~2/3-3/4 of RAM); above that it is "too big" and never offered.
SAFE_SHARE = 0.9


def snap_timeout(value, default: int = DEFAULT_TIMEOUT) -> int:
    """Nearest standard timeout (60/180/300/600 s) for any number of seconds; junk -> default."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v <= 0:
        return default
    return min(TIMEOUTS, key=lambda t: (abs(t - v), -t))  # ties go to the longer wait


def timeout_label(seconds) -> str:
    m = snap_timeout(seconds) // 60
    return f"{m} minute" + ("" if m == 1 else "s")
OVERHEAD = int(0.6 * GiB)
DEFAULT_CTX = 8192

# approximate bytes per weight for common quantizations (llama.cpp / MLX)
BPW = {
    "F32": 4.0, "F16": 2.0, "BF16": 2.0, "Q8_0": 1.0625, "Q8": 1.0625, "8BIT": 1.06,
    "Q6_K": 0.82, "Q5_K_M": 0.71, "Q5_K_S": 0.69, "Q5_0": 0.69, "Q5_1": 0.75, "6BIT": 0.81, "5BIT": 0.69,
    "Q4_K_M": 0.60, "Q4_K_S": 0.57, "Q4_0": 0.5625, "Q4_1": 0.625, "IQ4_XS": 0.53, "IQ4_NL": 0.56, "4BIT": 0.56,
    "Q3_K_L": 0.53, "Q3_K_M": 0.49, "Q3_K_S": 0.44, "IQ3_M": 0.45, "3BIT": 0.44, "Q2_K": 0.41, "IQ2_M": 0.34,
}


@dataclass
class ModelInfo:
    server: str                  # ollama | lmstudio | openai | grok
    endpoint: str                # OpenAI-compatible base URL (…/v1)
    id: str
    size_bytes: int = 0          # file size when known
    params_b: float = 0.0        # billions of parameters
    quant: str = ""
    context: int = 0             # model's maximum context
    family: str = ""
    kind: str = "chat"           # chat | embedding
    loaded: bool = False
    tools: bool | None = None
    vision: bool = False         # can read images (Ollama capability "vision" or a known vision family)
    thinking: bool = False       # prints reasoning first (Ollama capability "thinking"); Dirlume turns it off
    remote: bool = False
    layers: int = 0
    kv_heads: int = 0
    head_dim: int = 0
    # filled by assess()
    ram_bytes: int = 0
    fit: str = ""                # fits | tight | too big | remote | unknown
    note: str = ""
    recommended: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def label(self) -> str:
        bits = [self.id]
        if self.params_b:
            bits.append(f"{self.params_b:g}B")
        if self.quant:
            bits.append(self.quant)
        return " · ".join(bits)


@dataclass
class Probe:
    models: list[ModelInfo] = field(default_factory=list)
    servers: dict[str, str] = field(default_factory=dict)   # server -> "ok (n models)" | error text
    memory: Memory | None = None


Fetch = Callable[[str, dict | None, float], dict]


def http_json(url: str, body: dict | None = None, timeout: float = 2.0) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    if not is_local_url(url):
        raise RuntimeError("refused (not local)")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise RuntimeError(f"HTTP {code}") from None


def parse_params(text: str) -> float:
    """'8.0B' -> 8.0, '70B' -> 70, '135M' -> 0.135, 'qwen2.5-7b-instruct' -> 7, 'mixtral-8x7b' -> 46.7."""
    t = str(text or "").lower()
    m = re.search(r"(\d+)x(\d+(?:\.\d+)?)b", t)
    if m:  # mixture of experts: total parameters ~ 0.83 x n x size
        return round(int(m.group(1)) * float(m.group(2)) * 0.83, 1)
    m = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([bm])(?![a-z])", t) or re.search(r"[-_:](\d+(?:\.\d+)?)([bm])(?![a-z])", t)
    if not m:
        return 0.0
    v = float(m.group(1))
    return round(v / 1000, 3) if m.group(2) == "m" else v


def parse_quant(text: str) -> str:
    t = str(text or "").upper().replace("-", "_")
    for q in sorted(BPW, key=len, reverse=True):
        if re.search(r"(?<![A-Z0-9])" + re.escape(q) + r"(?![A-Z0-9])", t):
            return q
    m = re.search(r"(\d)\s*_?BIT", t)
    return f"{m.group(1)}BIT" if m and f"{m.group(1)}BIT" in BPW else ""


def estimate_ram(m: ModelInfo, context: int = DEFAULT_CTX) -> int:
    ctx = min(context, m.context) if m.context else context
    if m.size_bytes:
        weights = m.size_bytes
    elif m.params_b:
        weights = int(m.params_b * 1e9 * BPW.get(m.quant.upper(), 0.6))
    else:
        return 0
    if m.layers and m.kv_heads and m.head_dim:
        kv = 2 * m.layers * m.kv_heads * m.head_dim * ctx * 2
    else:
        params = m.params_b or weights / 0.6 / 1e9
        kv = int(16 * 1024 * params * ctx)
    if m.kind == "embedding":
        kv = kv // 8
    return int(weights + kv + OVERHEAD)


def assess(models: list[ModelInfo], mem: Memory | None, context: int = DEFAULT_CTX) -> list[ModelInfo]:
    """Fill ram_bytes/fit/note and mark the best chat model that fits."""
    budget = 0
    if mem and mem.total:
        budget = min(mem.gpu_budget or mem.total, mem.available) if mem.available else (mem.gpu_budget or mem.total)
        hard = mem.gpu_budget or mem.total
    for m in models:
        if m.remote:
            m.fit, m.note = "remote", "runs on the provider's servers"
            continue
        m.ram_bytes = estimate_ram(m, context)
        if not m.ram_bytes or not budget:
            m.fit, m.note = "unknown", "size not reported"
            continue
        if m.loaded:
            m.fit, m.note = "fits", "already loaded"
        elif m.ram_bytes <= 0.8 * budget:
            m.fit, m.note = "fits", f"{m.ram_bytes / GiB:.1f} of {budget / GiB:.1f} GiB free"
        elif m.ram_bytes <= budget or m.ram_bytes <= SAFE_SHARE * hard:
            m.fit, m.note = "tight", "close other apps first" if m.ram_bytes > budget else "little headroom"
        else:
            m.fit, m.note = "too big", f"needs ~{m.ram_bytes / GiB:.0f} GB, more than this computer can safely give it"
    chat = [m for m in models if m.kind == "chat"]
    rank = {"fits": 0, "tight": 1, "unknown": 2, "remote": 3, "too big": 4}

    def score(m: ModelInfo) -> tuple:
        # prefer: fits > tight; bigger models (quality) up to 32B; tool support; instruct tunes
        size = min(m.params_b or (m.ram_bytes / GiB), 32)
        return (rank.get(m.fit, 5), -size, 0 if m.tools else 1, 0 if "instruct" in m.id.lower() else 1, m.id)
    for m in models:
        m.recommended = False
    if chat:
        from .modelpick import APP_DEFAULT  # 1.6.5: the app default is recommended whenever it is installed and fits
        default = next((m for m in chat if m.id.removesuffix(":latest") == APP_DEFAULT and m.fit in ("fits", "tight")), None)
        best = default or min(chat, key=score)
        if best.fit in ("fits", "tight", "unknown", "remote"):
            best.recommended = True
    models.sort(key=lambda m: (m.kind != "chat", not m.recommended, rank.get(m.fit, 5), -(m.params_b or 0), m.id))
    return models


# ------------------------------------------------------------------ servers
def probe_ollama(base: str, fetch: Fetch = http_json) -> list[ModelInfo]:
    root = base.rstrip("/").removesuffix("/v1")
    tags = fetch(root + "/api/tags", None, 2.0)
    loaded = set()
    try:
        loaded = {str(x.get("name")) for x in fetch(root + "/api/ps", None, 1.5).get("models") or []}
    except Exception:
        pass
    out = []
    for t in tags.get("models") or []:
        name = str(t.get("name") or t.get("model") or "")
        if not name:
            continue
        d = t.get("details") or {}
        m = ModelInfo("ollama", root + "/v1", name, size_bytes=int(t.get("size") or 0),
                      params_b=parse_params(d.get("parameter_size") or name), quant=parse_quant(d.get("quantization_level", "")),
                      family=str(d.get("family") or ""), loaded=name in loaded)
        try:
            show = fetch(root + "/api/show", {"model": name}, 3.0)
            info = show.get("model_info") or {}
            caps = show.get("capabilities") or []
            for k, v in info.items():
                if k.endswith(".context_length"):
                    m.context = int(v)
                elif k.endswith(".block_count"):
                    m.layers = int(v)
                elif k.endswith(".attention.head_count_kv"):
                    m.kv_heads = int(v) if not isinstance(v, list) else int(max(v))
                elif k == "general.parameter_count" and v:
                    m.params_b = round(int(v) / 1e9, 2)
            emb = next((int(v) for k, v in info.items() if k.endswith(".embedding_length")), 0)
            heads = next((v for k, v in info.items() if k.endswith(".attention.head_count")), 0)
            heads = int(max(heads)) if isinstance(heads, list) else int(heads or 0)
            if emb and heads:
                m.head_dim = emb // heads
            if caps:
                m.tools = "tools" in caps
                m.vision = "vision" in caps
                m.thinking = "thinking" in caps
                if "embedding" in caps and "completion" not in caps:
                    m.kind = "embedding"
        except Exception:
            pass
        if "embed" in name.lower() or (m.family or "").lower() in ("bert", "nomic-bert"):
            m.kind = "embedding"
        low = name.lower()
        if not m.vision and any(v in low for v in VISION_HINTS):
            m.vision = True
        if not m.thinking and any(v in low for v in THINKING_HINTS):
            m.thinking = True
        out.append(m)
    return out


def probe_lmstudio(base: str, fetch: Fetch = http_json) -> list[ModelInfo]:
    root = base.rstrip("/").removesuffix("/v1")
    try:
        rows = fetch(root + "/api/v0/models", None, 2.0).get("data") or []
        out = []
        for r in rows:
            mid = str(r.get("id") or "")
            kind = "embedding" if str(r.get("type", "")).startswith("embed") else "chat"
            out.append(ModelInfo("lmstudio", root + "/v1", mid, params_b=parse_params(mid),
                                 quant=parse_quant(r.get("quantization") or mid), context=int(r.get("max_context_length") or 0),
                                 family=str(r.get("arch") or ""), kind=kind, loaded=r.get("state") == "loaded"))
        return out
    except RuntimeError:
        return probe_openai(base, "lmstudio", fetch)


def probe_openai(base: str, server: str = "openai", fetch: Fetch = http_json) -> list[ModelInfo]:
    url = base.rstrip("/")
    url = url if url.endswith("/v1") else url + "/v1"
    rows = fetch(url + "/models", None, 2.0).get("data") or []
    out = []
    for r in rows:
        mid = str(r.get("id") or "")
        if mid:
            out.append(ModelInfo(server, url, mid, params_b=parse_params(mid), quant=parse_quant(mid),
                                 kind="embedding" if "embed" in mid.lower() else "chat"))
    return out


def probe_grok(fetch: Fetch = http_json, local_only: bool = True) -> list[ModelInfo]:
    if local_only:  # 1.2.0: never probe, list or offer cloud models; XAI_API_KEY is not read
        return []
    if not os.environ.get("XAI_API_KEY", "").strip():
        return []
    try:
        ids = [str(r.get("id")) for r in fetch("https://api.x.ai/v1/models", None, 4.0).get("data") or [] if r.get("id")]
    except Exception:
        ids = ["grok-4"]
    return [ModelInfo("grok", "https://api.x.ai/v1", i, remote=True, tools=True) for i in ids]


DEFAULT_SERVERS = {"ollama": "http://127.0.0.1:11434", "lmstudio": "http://127.0.0.1:1234"}


def configured_servers(llm: dict | None) -> dict[str, str]:
    """1.7.2: the extra servers to probe from the ``llm`` settings: ``extra_servers`` plus the remote (LAN) Ollama and
    LM Studio roots from ``ollama_url`` / ``lmstudio_url``. Ollama keeps its first place (``DEFAULT_SERVERS`` order)."""
    llm = llm or {}
    out = {k: v for k, v in dict(llm.get("extra_servers") or {}).items() if v}
    for key, name in (("ollama_url", "ollama"), ("lmstudio_url", "lmstudio")):
        url = str(llm.get(key) or "").strip()
        if url and name not in out:
            out[name] = url if "://" in url else "http://" + url
    return out


def probe_all(extra: dict[str, str] | None = None, mem: Memory | None = None, context: int = DEFAULT_CTX,
              fetch: Fetch = http_json, include_grok: bool = False, local_only: bool = True) -> Probe:
    """extra: {"openai": "http://host:8000/v1", "ollama": "http://otherhost:11434", ...}
    local_only (enforced default): non-local servers are refused without contact; Grok is never probed."""
    servers = dict(DEFAULT_SERVERS)
    host = os.environ.get("OLLAMA_HOST", "").strip()
    if host:  # same variable the ollama CLI honours
        servers["ollama"] = host if "://" in host else "http://" + host
    servers.update({k: v for k, v in (extra or {}).items() if v})
    res = Probe(memory=mem)
    for name, url in servers.items():
        if local_only and not is_local_url(url):
            res.servers[name] = f"refused (not local) · {url}"
            continue
        try:
            fn = {"ollama": probe_ollama, "lmstudio": probe_lmstudio}.get(name)
            found = fn(url, fetch) if fn else probe_openai(url, name, fetch)
            res.models += found
            res.servers[name] = f"ok · {len(found)} models · {url}"
        except Exception as exc:
            res.servers[name] = f"not reachable ({type(exc).__name__}) · {url}"
    if include_grok and not local_only:
        g = probe_grok(fetch, local_only=False)
        res.servers["grok"] = f"ok · {len(g)} models" if g else "XAI_API_KEY not set"
        res.models += g
    assess(res.models, mem, context)
    return res


# ------------------------------------------------------------------ friendly choices (picker + checks)
def usable(m: ModelInfo) -> bool:
    """Offered in the picker: local and not too big for this computer's memory."""
    return not m.remote and m.fit != "too big"


def choices(models: list[ModelInfo], role: str) -> list[ModelInfo]:
    """Models offered for a role: chat | embed | vision. Oversized models are never offered."""
    ok = [m for m in models if usable(m)]
    if role == "embed":
        return [m for m in ok if m.kind == "embedding"]
    if role == "vision":
        return [m for m in ok if m.kind == "chat" and m.vision]
    return [m for m in ok if m.kind == "chat"]


def friendly(m: ModelInfo) -> str:
    """One plain line for a model: size, how it fits, what it can do."""
    bits = [m.id]
    if m.params_b:
        bits.append(f"{m.params_b:g}B")
    fit = {"fits": "fits easily", "tight": "fits, close other apps", "unknown": "size unknown"}.get(m.fit, m.fit)
    if m.loaded:
        fit = "ready (loaded)"
    bits.append(fit)
    if m.vision:
        bits.append("sees images")
    if m.thinking:
        bits.append("thinking model (thinking turned off for proposals)")
    if m.recommended:
        bits.append("recommended")
    return " · ".join(bits)


def hidden_summary(models: list[ModelInfo]) -> str:
    big = [m for m in models if m.fit == "too big"]
    return (f"{len(big)} model{'s' if len(big) != 1 else ''} hidden: too big for this computer's memory." if big else "")


class ModelTooBig(ValueError):
    pass


def check_choice(probe: Probe, model: str, role: str = "chat") -> ModelInfo | None:
    """Refuse a model that would not fit in memory. Unknown models (not listed) pass with None."""
    if not model:
        return None
    for m in probe.models:
        if m.id == model or m.id == model + ":latest":
            if m.fit == "too big":
                raise ModelTooBig(f"{m.id} is too big for this computer: it needs about {m.ram_bytes / GiB:.0f} GB. "
                                  "Pick a smaller model (the picker shows only models that fit).")
            if role == "vision" and not m.vision:
                raise ValueError(f"{m.id} does not report image support. Pick a vision model or leave vision empty.")
            return m
    return None


def probe_endpoint(url: str, mem: Memory | None = None, fetch: Fetch = http_json, context: int = DEFAULT_CTX) -> Probe:
    """Models of ONE local server (Ollama first, else OpenAI-compatible), assessed against memory. Never raises."""
    res = Probe(memory=mem)
    if not is_local_url(url):
        res.servers["server"] = "refused (not local)"
        return res
    probes: list[tuple[str, Callable[[], list[ModelInfo]]]] = [
        ("ollama", lambda: probe_ollama(url, fetch)), ("openai", lambda: probe_openai(url, "openai", fetch))]
    for name, fn in probes:
        try:
            res.models = fn()
            res.servers[name] = f"ok · {len(res.models)} models"
            break
        except Exception as exc:
            res.servers[name] = f"not reachable ({type(exc).__name__})"
    assess(res.models, mem, context)
    return res


def fit_table(models: list[ModelInfo]) -> str:
    lines = [f"{'':2}{'model':44} {'server':9} {'params':>7} {'quant':8} {'RAM est':>8}  fit"]
    for m in models:
        mark = "★ " if m.recommended else "  "
        ram = f"{m.ram_bytes / GiB:.1f}G" if m.ram_bytes else "-"
        lines.append(f"{mark}{m.id[:44]:44} {m.server:9} {(f'{m.params_b:g}B' if m.params_b else '-'):>7} "
                     f"{(m.quant or '-'):8} {ram:>8}  {m.fit}{' (' + m.kind + ')' if m.kind != 'chat' else ''} {m.note}")
    return "\n".join(lines)
