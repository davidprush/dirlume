"""Deep scan (1.2.0): a multi-pass, local-only pipeline that proposes, for every file, a PARA
bucket, a subfolder and a new name — each with a confidence 0..1 and a short reason.

Passes
  a  metadata + the user's rules (rules.py facts, userrules.py outcomes)
  b  text: existing PDF/Office/EXIF extraction, plus OCR via optional tesseract (pytesseract
     or the `tesseract` binary; scanned PDFs via `pdftoppm` when present) — skipped, never faked,
     when missing
  c  photo captions via an Ollama vision model, only when one is configured
  d  embeddings (nomic-embed-text or compatible) + k-means clusters; TF-IDF clusters otherwise
  e  the local chat model proposes PARA bucket / subfolder / name; rules are the fallback

1.2.2 keeps the chat pass's memory flat (see memguard.py): a 2048-token context by default, every request a fresh
two-message chat packed to fit that context, the embedding/vision model unloaded before the chat pass, the chat runner
recycled every N requests or when it grows, and a used-swap guard on macOS.

Every model call goes to a localhost/LAN endpoint (localonly.check_endpoint). Results are cached
by SHA-256 of the file bytes plus model and prompt-version keys in `<folder>/.dirlume/deep-cache.sqlite`
(mode 600). iCloud placeholders / dataless files are never opened: they are listed as skipped.
Reports and logs carry counts only — never file contents.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import apply as applymod
from . import cluster, memguard
from .extract import IMAGE_EXT, READ_CAP, extract
from .localonly import DEFAULT_OLLAMA, check_endpoint
from .names import find_date, split_ext
from .ops import Operation, Tracker
from .para import INBOX, ParaTargets, category_of, clean_folder, clean_name, folder_issues, load_targets, name_issues, validate_destination
from .projects import Unit, classify, detect_units, root_markers, unit_digest
from .review import PlanItem, ReviewPlan, sha256_file
from .rules import Facts, guess
from .scan import FileNode, ScanConfig, Tree, placeholder_reason, scan
from .tidyname import check_name, move_date_to_end
from .userrules import Rule, evaluate

PROMPT_VERSION = "para-1.2.1"   # unchanged in 1.2.2 on purpose: cached proposals stay valid
TEXT_VERSION = "text-1"
OCR_VERSION = "ocr-1"
CAPTION_VERSION = "caption-1"
CACHE_NAME = "deep-cache.sqlite"
MAX_IMAGE_BYTES = 20_000_000
DEFAULT_CONTEXT = 2048      # 1.2.2: was 8192; the runner's KV cache and prompt cache scale with it
MIN_CONTEXT = 1536          # the system prompt + one file + its reply must fit
MAX_CONTEXT = 131072
CHARS_PER_TOKEN = 3.0       # deliberately pessimistic (JSON, file names, non-English text)
REPLY_BASE, REPLY_PER_ITEM = 60, 260   # tokens reserved for the JSON answer (a real row is ~160 tokens)
MIN_TEXT = 200              # a file's text is never trimmed below this many characters to make it fit
TARGETS_SHARE = 0.25        # at most this share of the context goes to the vault's folder list
SWAP_STOP_EXIT = memguard.SWAP_STOP_EXIT

SYSTEM = """You are Dirlume, a careful local file librarian using the PARA method (Tiago Forte):
Projects have a goal and a deadline; Areas are ongoing responsibilities; Resources are reference material;
Archives are inactive. For EACH file choose:
- para: exactly one of the allowed PARA folders listed in "targets" (copy the folder name exactly)
- subfolder: an existing subfolder of that PARA folder from "targets", or ONE short new folder name (1-4 words), or ""
- name: 2-8 descriptive words for a new file name (no date, no extension, no slashes)
- para_confidence, subfolder_confidence, name_confidence: numbers 0..1 (be honest; below 0.7 means unsure)
- para_reason, subfolder_reason, name_reason: one short sentence each (max 100 characters), no personal details
Use the text, caption, cluster and rule_hint given. Do not invent facts.
Return only JSON: {"files":[{"id":"","para":"","para_confidence":0.0,"para_reason":"","subfolder":"","subfolder_confidence":0.0,"subfolder_reason":"","name":"","name_confidence":0.0,"name_reason":""}]}
Some inputs are whole project folders (kind "project folder", with markers and file types): classify the folder as ONE
unit (a coding project stays a coding project; research/reference material stays together); for those, name is the
folder name (keep the existing one unless it is meaningless).
Every input id must appear exactly once. Answer with the JSON only — no thinking, no prose."""

CAPTION_PROMPT = ("Describe this image in one short factual sentence (max 20 words) for filing it: what kind of picture or "
                  "document it is and its subject. No names of people.")


# ---------------------------------------------------------------- configuration
@dataclass
class DeepConfig:
    endpoint: str = DEFAULT_OLLAMA     # Ollama (or any OpenAI-compatible server) on localhost / LAN
    chat_model: str = ""               # e.g. gemma4:12b; "" = rules propose (most files land in 00 Inbox)
    vision_model: str = ""             # captions only when set
    embed_model: str = ""              # e.g. nomic-embed-text; "" = TF-IDF clusters
    ocr: str = "auto"                  # auto | off
    threshold: float = 0.7
    vault: str = ""                    # existing PARA vault (read-only listing); "" = built-in skeleton
    batch: int = 4                     # files per model request; halved automatically after a timeout
    timeout: float = 300.0             # per model request; the app offers 1, 3, 5 or 10 minutes
    api: str = "auto"                  # auto (Ollama native, then OpenAI-compatible) | ollama | openai
    num_ctx: int = DEFAULT_CONTEXT     # Ollama context window (num_ctx) for proposals; `deep-scan --context N`
    recycle_every: int = 25            # unload the chat runner after this many requests (0 = never); frees its caches
    runner_growth_mb: float = 1536     # also recycle when local runner RSS grew this much since the last load (0 = off)
    swap_warn_mb: float = 512          # macOS: used-swap growth that warns and recycles the runner (0 = off)
    swap_stop_mb: float = 1024         # macOS: used-swap growth that stops the chat pass, exit 4 (0 = off)
    max_text: int = 1500
    clusters: int = 0                  # 0 = auto
    use_rules: bool = True
    sensitive: bool = True             # 1.6: sensitive files go to _Sensitive_Data/<category> and never reach a model

    @classmethod
    def from_dict(cls, d: dict | None) -> DeepConfig:
        d = d or {}
        known = set(cls.__dataclass_fields__)
        cfg = cls(**{k: v for k, v in d.items() if k in known and v is not None})
        return cfg

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> None:
        if not 0.0 <= float(self.threshold) <= 1.0:
            raise ValueError("The confidence threshold must be between 0 and 1, e.g. 0.7.")
        if self.api not in ("auto", "ollama", "openai"):
            raise ValueError("api must be auto, ollama or openai.")
        if float(self.timeout) <= 0:
            raise ValueError("The timeout must be positive (the app offers 1, 3, 5 or 10 minutes).")
        if self.ocr not in ("auto", "off"):
            raise ValueError("ocr must be 'auto' or 'off'.")
        if not MIN_CONTEXT <= int(self.num_ctx) <= MAX_CONTEXT:
            raise ValueError(f"The context must be between {MIN_CONTEXT} and {MAX_CONTEXT} tokens, e.g. --context 2048.")
        if int(self.recycle_every) < 0 or float(self.runner_growth_mb) < 0:
            raise ValueError("--recycle-every and the runner growth limit must be 0 (off) or positive.")
        if float(self.swap_warn_mb) < 0 or float(self.swap_stop_mb) < 0:
            raise ValueError("Swap thresholds must be 0 (off) or a positive number of MB, e.g. --swap-stop-mb 1024.")
        if self.swap_warn_mb and self.swap_stop_mb and float(self.swap_stop_mb) < float(self.swap_warn_mb):
            raise ValueError("--swap-stop-mb must be at least --swap-warn-mb.")
        if self.chat_model or self.vision_model or self.embed_model:
            check_endpoint(self.endpoint)

    @property
    def root_url(self) -> str:
        u = self.endpoint.strip().rstrip("/")
        return u[:-3] if u.endswith("/v1") else u


# ---------------------------------------------------------------- cache
class DeepCache:
    """SHA-256-keyed results under the scanned folder's .dirlume (never in reports)."""

    def __init__(self, root: Path):
        self.path = root / applymod.STATE_DIR / CACHE_NAME
        self.hits = self.misses = 0
        self.db: sqlite3.Connection | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.path.exists()
            self.db = sqlite3.connect(str(self.path), check_same_thread=False)
            self.db.execute("CREATE TABLE IF NOT EXISTS c (k TEXT PRIMARY KEY, v TEXT, used REAL)")
            if new:
                os.chmod(self.path, 0o600)
        except (OSError, sqlite3.Error):
            self.db = None

    @staticmethod
    def key(sha: str, stage: str, model: str = "", version: str = "") -> str:
        return f"{sha}:{stage}:{model}:{version}"

    def get(self, k: str):
        if self.db is None:
            return None
        try:
            row = self.db.execute("SELECT v FROM c WHERE k=?", (k,)).fetchone()
        except sqlite3.Error:
            row = None
        if row is None:
            self.misses += 1
            return None
        self.hits += 1
        return json.loads(row[0])

    def put(self, k: str, v) -> None:
        if self.db is None:
            return
        try:
            self.db.execute("INSERT OR REPLACE INTO c VALUES (?, ?, ?)", (k, json.dumps(v, ensure_ascii=False), time.time()))
            self.db.commit()
        except sqlite3.Error:
            pass

    def close(self) -> None:
        if self.db is not None:
            self.db.close()
            self.db = None


# ---------------------------------------------------------------- backends (all injectable for tests)
OcrFn = Callable[[Path], str]
CaptionFn = Callable[[Path], str]
EmbedFn = Callable[[list[str]], list[list[float]]]
ProposeFn = Callable[[list[dict], ParaTargets], list[dict]]


@dataclass
class Backends:
    ocr: OcrFn | None = None
    caption: CaptionFn | None = None
    embed: EmbedFn | None = None
    propose: ProposeFn | None = None
    unload: Callable[[str], bool] | None = None        # 1.2.2: free a model's runner (Ollama keep_alive 0)
    swap: memguard.SwapReader | None = None            # 1.2.2: used swap in MB (macOS); None = no guard
    rss: memguard.RssReader | None = None              # 1.2.2: resident MB of local model runners
    ocr_name: str = ""
    notes: dict = field(default_factory=dict)   # pass -> why it is skipped


def find_ocr() -> tuple[OcrFn | None, str]:
    """pytesseract (optional extra) or the tesseract binary; (None, why) when neither is present."""
    exe = shutil.which("tesseract")
    if not exe:
        return None, "tesseract not installed (brew install tesseract)"
    try:
        import pytesseract
        from PIL import Image

        def ocr_py(path: Path) -> str:
            with Image.open(path) as im:
                return str(pytesseract.image_to_string(im))[:READ_CAP]
        return _with_pdf(ocr_py), "pytesseract"
    except Exception:
        pass

    def ocr_cli(path: Path) -> str:
        r = subprocess.run([exe, str(path), "stdout"], capture_output=True, timeout=180, check=False)
        return r.stdout.decode("utf-8", "replace")[:READ_CAP]
    return _with_pdf(ocr_cli), "tesseract"


def _with_pdf(fn: OcrFn) -> OcrFn:
    """Images directly; PDFs by rendering the first pages with pdftoppm (poppler) when present."""
    def run(path: Path) -> str:
        if path.suffix.lower() != ".pdf":
            return fn(path)
        exe = shutil.which("pdftoppm")
        if not exe:
            return ""
        with tempfile.TemporaryDirectory(prefix="dirlume-ocr-") as tmp:
            subprocess.run([exe, "-r", "150", "-l", "2", "-png", str(path), str(Path(tmp) / "p")], capture_output=True, timeout=180, check=False)
            return " ".join(fn(p) for p in sorted(Path(tmp).glob("p*.png")))[:READ_CAP]
    return run


def ollama_caption(cfg: DeepConfig) -> CaptionFn:
    url = check_endpoint(cfg.root_url + "/api/generate", "vision server")

    def caption(path: Path) -> str:
        body = {"model": cfg.vision_model, "prompt": CAPTION_PROMPT, "stream": False,
                "images": [base64.b64encode(path.read_bytes()).decode()]}
        memguard.before_request(cfg.vision_model, url)    # 1.3: swap protection on every model request
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=cfg.timeout) as r:
            return " ".join(str(json.loads(r.read()).get("response") or "").split())[:300]
    return caption


def ollama_embed(cfg: DeepConfig) -> EmbedFn:
    base = check_endpoint(cfg.root_url + "/v1", "embedding server")
    return lambda texts: cluster.embed(base, cfg.embed_model, texts, timeout=cfg.timeout)


def ollama_unload(cfg: DeepConfig) -> Callable[[str], bool]:
    """Unload a model now: POST /api/generate {"model": m, "keep_alive": 0} — exactly what `ollama stop` sends.
    The runner process exits, so its KV cache and llama-server's host-RAM prompt cache go with it. The next request
    loads the model again (a few seconds; the weights are usually still in the OS file cache). Never raises."""
    url = check_endpoint(cfg.root_url + "/api/generate", "model server")

    def unload(model: str) -> bool:
        if not model:
            return False
        req = urllib.request.Request(url, data=json.dumps({"model": model, "keep_alive": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=min(60.0, float(cfg.timeout))) as r:
                r.read()
            return True
        except urllib.error.HTTPError as exc:
            exc.close()
            return False
        except (OSError, ValueError):
            return False
    return unload


# ---------------------------------------------------------------- 1.2.2: fit every request inside the context
def est_tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN) + 1


def targets_brief(targets: ParaTargets, num_ctx: int) -> dict[str, list[str]]:
    """The vault's PARA folders and their subfolders for the prompt, trimmed (fewer subfolders per bucket) so the
    list never takes more than TARGETS_SHARE of the context."""
    full = {b: list(targets.subfolders.get(b, [])[:40]) for b in targets.buckets}
    limit, k = int(num_ctx * TARGETS_SHARE), 40
    tgt = full
    while k > 0 and est_tokens(json.dumps(tgt, ensure_ascii=False)) > limit:
        k = k // 2 if k > 8 else k - 1
        tgt = {b: v[:k] for b, v in full.items()}
    return tgt


def prompt_tokens(batch: list[dict], tgt: dict) -> int:
    return est_tokens(SYSTEM) + est_tokens(json.dumps({"targets": tgt, "files": batch}, ensure_ascii=False)) + 24


def reply_tokens(n: int) -> int:
    return REPLY_BASE + REPLY_PER_ITEM * max(1, n)


def fits(batch: list[dict], tgt: dict, num_ctx: int) -> bool:
    return prompt_tokens(batch, tgt) + reply_tokens(len(batch)) <= num_ctx


def shrink_to_fit(brief: dict, tgt: dict, num_ctx: int) -> dict:
    """A copy of one item's brief whose text (or project README) is cut just enough to fit alone; never below MIN_TEXT."""
    over = prompt_tokens([brief], tgt) + reply_tokens(1) - num_ctx
    if over <= 0:
        return brief
    out = dict(brief)
    cut = int(over * CHARS_PER_TOKEN) + 40
    if isinstance(out.get("project"), dict):
        proj = dict(out["project"])
        rd = str(proj.get("readme") or "")
        proj["readme"] = rd[:max(MIN_TEXT, len(rd) - cut)]
        out["project"] = proj
    else:
        tx = str(out.get("text") or "")
        out["text"] = tx[:max(MIN_TEXT, len(tx) - cut)]
        if not fits([out], tgt, num_ctx) and out.get("caption"):
            out["caption"] = str(out["caption"])[:120]
    return out


def pack(jobs: list[tuple[str, dict, str]], size: int, tgt: dict, num_ctx: int) -> tuple[list[list[tuple[str, dict, str]]], int]:
    """Greedy batches of at most `size` items whose prompt + reserved reply fit `num_ctx`. Items keep their full text
    whenever it fits alone (fewer items per request rather than less text). Returns (batches, items trimmed)."""
    batches: list[list[tuple[str, dict, str]]] = []
    cur: list[tuple[str, dict, str]] = []
    trimmed = 0
    for jid, brief, key in jobs:
        if not fits([brief], tgt, num_ctx):
            brief = shrink_to_fit(brief, tgt, num_ctx)
            trimmed += 1
        if cur and (len(cur) >= size or not fits([b for _, b, _ in cur] + [brief], tgt, num_ctx)):
            batches.append(cur)
            cur = []
        cur.append((jid, brief, key))
    if cur:
        batches.append(cur)
    return batches, trimmed


class ModelError(RuntimeError):
    """A model request failed; `kind` is one of timeout | unreachable | http | thinking | json | empty."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _post_json(url: str, body: dict, timeout: float) -> dict:
    memguard.before_request(str(body.get("model") or ""), url)   # 1.3: swap protection on every model request
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        try:
            detail = str(json.loads(exc.read().decode("utf-8", "replace")).get("error") or "")[:160]
        except Exception:
            detail = ""
        exc.close()
        raise ModelError("http", f"HTTP {exc.code}" + (f": {detail}" if detail else "")) from None
    except TimeoutError as exc:
        raise ModelError("timeout", f"no answer within {timeout:g} s") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)) or "timed out" in str(exc.reason):
            raise ModelError("timeout", f"no answer within {timeout:g} s") from exc
        raise ModelError("unreachable", "model server not reachable") from exc
    except OSError as exc:
        raise ModelError("unreachable", f"connection failed ({type(exc).__name__})") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ModelError("json", "server reply was not JSON") from exc


def chat_propose(cfg: DeepConfig, tracker: Tracker | None = None, op: Operation | None = None) -> ProposeFn:
    """Structured PARA proposals from a local chat model.

    Root cause of 1.2.0's `model 0 … rules N`: thinking models (qwen3.x, gemma with thinking, deepseek-r1)
    spent the request reasoning — via /v1/chat/completions the reply was a long <think>… block, the 4096
    max_tokens ran out before any JSON and/or the single 8-file request hit the 180 s timeout, so every batch
    failed and rules silently took over. Now: Ollama's native /api/chat with "think": false and
    "format": "json" (structured output, no reasoning), temperature 0, a bounded num_predict, thinking blocks
    stripped from any reply, smaller batches split on timeout, and a visible warning when nothing came back."""
    from .llm import extract_json, strip_thinking

    root = check_endpoint(cfg.root_url, "model server")
    state = {"api": cfg.api, "think_flag": True}

    def track_begin(chars: int) -> None:
        if tracker is not None:
            tracker.llm_begin(op, cfg.chat_model, chars, 0)

    def track_end(ok: bool, p: int = 0, c: int = 0) -> None:
        if tracker is not None:
            tracker.llm_end(op, ok, p, c)

    def predict(msgs: list[dict], n: int) -> int:
        """Reply budget: generous for the batch, but never past the end of the context window."""
        room = int(cfg.num_ctx) - est_tokens(msgs[0]["content"]) - est_tokens(msgs[-1]["content"]) - 24
        return max(reply_tokens(n), min(400 + 350 * n, room))

    def native(msgs: list[dict], n: int) -> str:
        # 1.2.2: a fresh, stateless request — only the system prompt and this batch, no history — with an explicit
        # num_ctx (Ollama starts the runner with -c num_ctx). The batch was packed to fit (pack()), so the runner
        # never needs --context-shift to drop tokens.
        body: dict = {"model": cfg.chat_model, "messages": msgs, "stream": False, "format": "json", "keep_alive": "15m",
                      "options": {"temperature": 0, "num_ctx": int(cfg.num_ctx), "num_predict": predict(msgs, n)}}
        if state["think_flag"]:
            body["think"] = False
        try:
            r = _post_json(root + "/api/chat", body, cfg.timeout)
        except ModelError as exc:
            if exc.kind == "http" and "think" in str(exc).lower() and state["think_flag"]:
                state["think_flag"] = False   # an older Ollama / non-thinking model that rejects the flag
                return native(msgs, n)
            raise
        msg = r.get("message") or {}
        content = str(msg.get("content") or "")
        if not strip_thinking(content) and (msg.get("thinking") or "<think" in content.lower()):
            raise ModelError("thinking", "the model only produced thinking, no answer")
        track_end(True, int(r.get("prompt_eval_count") or 0), int(r.get("eval_count") or 0))
        return content

    def openai(msgs: list[dict], n: int) -> str:
        url = check_endpoint(root + "/v1/chat/completions", "model server")
        body: dict = {"model": cfg.chat_model, "messages": msgs, "temperature": 0, "max_tokens": max(600 + 350 * n, predict(msgs, n)),
                      "response_format": {"type": "json_object"}}
        try:
            r = _post_json(url, body, cfg.timeout)
        except ModelError as exc:
            if exc.kind != "http" or "400" not in str(exc):
                raise
            body.pop("response_format")
            r = _post_json(url, body, cfg.timeout)
        msg = ((r.get("choices") or [{}])[0]).get("message") or {}
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = "".join(x.get("text", "") for x in content if isinstance(x, dict))
        usage = r.get("usage") or {}
        track_end(True, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        return str(content)

    def propose(batch: list[dict], targets: ParaTargets) -> list[dict]:
        if op is not None:
            op.check()
        tgt = targets_brief(targets, int(cfg.num_ctx))
        msgs = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps({"targets": tgt, "files": batch}, ensure_ascii=False)}]
        track_begin(sum(len(m["content"]) for m in msgs))
        try:
            if state["api"] in ("auto", "ollama"):
                try:
                    content = native(msgs, len(batch))
                    state["api"] = "ollama"
                except ModelError as exc:
                    if state["api"] == "auto" and exc.kind == "http" and "404" in str(exc):
                        state["api"] = "openai"     # not Ollama: LM Studio / llama.cpp / vLLM
                        content = openai(msgs, len(batch))
                    else:
                        raise
            else:
                content = openai(msgs, len(batch))
        except Exception:
            track_end(False)
            raise
        try:
            parsed = extract_json(content, "files")
        except RuntimeError as exc:
            kind = "thinking" if "thinking" in str(exc) else "json"
            raise ModelError(kind, str(exc)) from None
        rows = parsed.get("files")
        if not isinstance(rows, list):
            raise ModelError("json", "reply has no files list")
        rows = [r for r in rows if isinstance(r, dict)]
        if len(batch) == 1 and len(rows) == 1 and str(rows[0].get("id", "")) != str(batch[0]["id"]):
            rows[0]["id"] = batch[0]["id"]  # one file, one answer: a model that garbles the id still counts
        return rows
    return propose


def default_backends(cfg: DeepConfig, tracker: Tracker | None = None, op: Operation | None = None) -> Backends:
    b = Backends()
    if cfg.ocr == "off":
        b.notes["ocr"] = "off in settings"
    else:
        b.ocr, why = find_ocr()
        b.ocr_name = why if b.ocr else ""
        if not b.ocr:
            b.notes["ocr"] = why
    if cfg.vision_model:
        b.caption = ollama_caption(cfg)
    else:
        b.notes["captions"] = "no vision model configured"
    if cfg.embed_model:
        b.embed = ollama_embed(cfg)
    else:
        b.notes["embed"] = "no embedding model; TF-IDF clusters used"
    if cfg.chat_model and cfg.api != "openai":     # 1.6.2: check it is installed first; fall back, never pull
        from . import modelpick
        prov, root = modelpick.route("ollama", cfg.endpoint)    # 1.7.0: Ollama -> LM Studio (only if unreachable) -> rules
        if prov == "lmstudio":
            cfg.api, cfg.endpoint = "openai", root
            b.notes["provider"] = "Ollama unreachable; LM Studio fallback"
        elif prov == "rules":
            b.notes["provider"] = modelpick.no_server_text()
    if cfg.chat_model and cfg.api != "openai":
        from . import modelpick
        picked, note = modelpick.pick(cfg.chat_model, cfg.endpoint)
        b.notes["chat_model"] = note
        cfg.chat_model = picked or ""
    if cfg.chat_model:
        b.propose = chat_propose(cfg, tracker, op)
    else:
        b.notes["propose"] = "no chat model; rules propose"
    if (cfg.chat_model or cfg.vision_model or cfg.embed_model) and cfg.api != "openai":
        b.unload = ollama_unload(cfg)
    b.swap = memguard.used_swap_mb
    b.rss = memguard.runner_rss_mb
    return b


# ---------------------------------------------------------------- helpers
def _date_last(stem: str, date: str) -> str:
    """1.3 policy: a date is never at the start of a name; it may be a suffix."""
    m = re.match(r"^(\d{4}(?:-\d{2}){0,2})(?!\d)[-_ ]*(.*)$", stem)
    if m and m.group(2):
        date, stem = date or m.group(1), m.group(2)
    elif m:
        return stem
    if date and date not in stem:
        stem = f"{stem}-{date}"
    return stem


def default_name(f: FileNode, fa: Facts) -> str:
    """Descriptive name from the existing rules naming (propose_rule_name), with the date as a SUFFIX (1.3)."""
    stem, _ = split_ext(fa.new_name or f.name)
    date = find_date(stem) or fa.date or ""
    return clean_name(_date_last(stem, date), f.ext)


def model_name(words: str, f: FileNode, fa: Facts) -> str:
    stem, ext = split_ext(str(words or "").strip())
    if ext and ext.lower() == f.ext.lower():
        words = stem
    slug = "-".join(w for w in re.split(r"[^\w]+", str(words).lower(), flags=re.UNICODE) if w)[:90].strip("-")
    if not slug:
        return ""
    date = find_date(slug) or fa.date or ""
    return clean_name(_date_last(slug, date), f.ext)


def _conf(v, default: float = 0.0) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return default


def _short(text: str, n: int = 140) -> str:
    return " ".join(str(text or "").split())[:n]


def rules_row(f: FileNode, fa: Facts, targets: ParaTargets, cluster_label: str) -> dict:
    bucket = targets.bucket_for(fa.para) or targets.inbox
    sub = clean_folder(fa.topic if fa.topic and fa.topic.lower() not in ("general", "other") else cluster_label)
    return {"para": bucket, "para_confidence": fa.confidence, "para_reason": f"rules: {fa.reason}",
            "subfolder": sub, "subfolder_confidence": round(fa.confidence * 0.9, 3), "subfolder_reason": "rules: topic from path or content",
            "name": "", "name_confidence": 0.75, "name_reason": "date-prefixed name from rules"}


def decide(f: FileNode, fa: Facts, row: dict, targets: ParaTargets, threshold: float, source: str) -> dict:
    """Validate a proposal and apply the confidence rules. Returns PlanItem fields."""
    inbox = targets.inbox
    cp, cs, cn = _conf(row.get("para_confidence")), _conf(row.get("subfolder_confidence")), _conf(row.get("name_confidence"))
    wp, ws, wn = _short(row.get("para_reason")), _short(row.get("subfolder_reason")), _short(row.get("name_reason"))
    bucket = targets.bucket_for(str(row.get("para") or ""))
    if bucket is None:
        bucket, cp, wp, source = inbox, 0.0, "proposed folder is not a known PARA folder", "inbox"
    elif cp < threshold and bucket != inbox:
        bucket, wp, source = inbox, f"confidence {cp:.2f} < {threshold:g}: {wp}"[:160], "inbox"
    sub = clean_folder(str(row.get("subfolder") or "")) if bucket != inbox else ""
    if sub and cs < threshold:
        sub, ws = "", f"subfolder confidence {cs:.2f} < {threshold:g}"
    if sub:
        try:
            bucket, sub = validate_destination(targets, bucket, sub)
        except ValueError as exc:
            sub, ws = "", _short(f"subfolder refused: {exc}", 160)
    if sub and folder_issues(sub):
        sub = ""
    name = model_name(str(row.get("name") or ""), f, fa) if row.get("name") else ""
    if not name or cn < threshold or name_issues(name, f.ext):
        why = "no model name" if not row.get("name") else (f"name confidence {cn:.2f} < {threshold:g}" if cn < threshold else "model name invalid")
        name, wn = default_name(f, fa), (wn if not row.get("name") else f"{why}; rules name used")
        cn = max(cn, 0.75) if not row.get("name") else cn
    if name_issues(name, f.ext):
        name = clean_name(f.name.rsplit(".", 1)[0] if f.ext else f.name, f.ext)
    # 1.3 naming policy: a good existing name is kept as it is; a bad one gets the tidy clean-up (casing kept, date suffix)
    chk = check_name(f.name)
    if not chk.bad and not name_issues(f.name, f.ext):
        name, cn, wn = f.name, 1.0, "name already good: kept"
    elif chk.new and not name_issues(chk.new, f.ext) and not chk.needs_title:
        name, cn, wn = chk.new, max(cn, 0.9), "tidied: " + chk.reason()
    moved = move_date_to_end(name)           # 1.6.7: a model / rules name never starts with a date (Title-Date)
    if moved != name and not name_issues(moved, f.ext):
        name, wn = moved, f"{wn}; leading date moved to the end"
    return {"para": bucket, "subfolder": sub, "name": name, "conf_para": round(cp, 3), "conf_subfolder": round(cs if sub else 0.0, 3),
            "conf_name": round(cn, 3), "why_para": wp, "why_subfolder": ws if sub else (ws if "refused" in ws or "<" in ws else ""),
            "why_name": wn, "source": source}


def unit_rules_row(u: Unit, targets: ParaTargets) -> dict:
    """Rules for a whole project folder: code -> Projects, research -> Resources, mixed -> Inbox (review)."""
    if u.kind == "code":
        b, c, why = targets.bucket_for("Projects"), 0.8, f"rules: coding project ({', '.join(u.markers)})"
    elif u.kind == "research":
        b, c, why = targets.bucket_for("Resources"), 0.75, "rules: research/reference folder kept together"
    else:
        b, c, why = None, 0.0, "mixed project folder: review it"
    return {"para": b or targets.inbox, "para_confidence": c if b else 0.0, "para_reason": why, "subfolder": "",
            "subfolder_confidence": 0.0, "subfolder_reason": "", "name": u.name, "name_confidence": 1.0, "name_reason": "folder name kept"}


def decide_unit(u: Unit, row: dict, targets: ParaTargets, threshold: float, source: str) -> dict:
    """Confidence rules for a project folder. Mixed/unclear units always go to the Inbox — never split."""
    inbox = targets.inbox
    cp, cs = _conf(row.get("para_confidence")), _conf(row.get("subfolder_confidence"))
    wp, ws = _short(row.get("para_reason")), _short(row.get("subfolder_reason"))
    bucket = targets.bucket_for(str(row.get("para") or ""))
    if u.kind == "mixed":
        bucket, wp, source = inbox, ("mixed/unclear project folder: kept whole in the Inbox for review; " + wp)[:160], "inbox"
    elif bucket is None:
        bucket, cp, wp, source = inbox, 0.0, "proposed folder is not a known PARA folder", "inbox"
    elif cp < threshold and bucket != inbox:
        bucket, wp, source = inbox, f"confidence {cp:.2f} < {threshold:g}: {wp}"[:160], "inbox"
    sub = clean_folder(str(row.get("subfolder") or "")) if bucket != inbox else ""
    if sub and cs < threshold:
        sub, ws = "", f"subfolder confidence {cs:.2f} < {threshold:g}"
    if sub:
        try:
            bucket, sub = validate_destination(targets, bucket, sub)
        except ValueError as exc:
            sub, ws = "", _short(f"subfolder refused: {exc}", 160)
    name, wn = u.name, "folder name kept"
    proposed = clean_folder(str(row.get("name") or ""))
    if u.kind != "code" and proposed and proposed != u.name and _conf(row.get("name_confidence")) >= threshold \
            and not name_issues(proposed, ""):
        name, wn = proposed, _short(row.get("name_reason")) or "model name"
    if name_issues(name, ""):
        name = clean_folder(name) or "project"
    return {"para": bucket, "subfolder": sub, "name": name, "conf_para": round(cp, 3), "conf_subfolder": round(cs if sub else 0.0, 3),
            "conf_name": 1.0, "why_para": wp, "why_subfolder": ws if sub else "", "why_name": wn, "source": source}


# ---------------------------------------------------------------- the pipeline
@dataclass
class MemStats:
    """1.2.2 chat-pass memory bookkeeping (counts only)."""
    requests: int = 0
    since_load: int = 0
    recycles: int = 0
    rss_base: float | None = None
    rss_peak: float = 0.0
    trimmed: int = 0
    batches: int = 0
    swap: str = ""


def deep_scan(root: str | Path, cfg: DeepConfig | None = None, rules: list[Rule] | None = None, backends: Backends | None = None,
              tracker: Tracker | None = None, op: Operation | None = None, scan_config: ScanConfig | None = None,
              tree: Tree | None = None) -> ReviewPlan:
    """Run passes a–e and return a ReviewPlan with every item pending. Never moves or writes user files.

    1.3: every model request of every pass (captions, embeddings, chat) runs under the swap protection guard."""
    cfg = cfg or DeepConfig()
    cfg.validate()
    from . import extract as extractmod
    logged = extractmod.WARNINGS_LOGGED
    with memguard.guarded("deep scan", unload=backends.unload if backends is not None else None,
                          warn_mb=cfg.swap_warn_mb, stop_mb=cfg.swap_stop_mb, recycle_every=0, managed=True):
        plan = _deep_scan(root, cfg, rules, backends, tracker, op, scan_config, tree)
    plan.stats["extract_warnings"] = extractmod.WARNINGS_LOGGED - logged   # 1.4: counted, written to the log file only
    return plan


def _deep_scan(root: str | Path, cfg: DeepConfig, rules: list[Rule] | None, backends: Backends | None,
               tracker: Tracker | None, op: Operation | None, scan_config: ScanConfig | None, tree: Tree | None) -> ReviewPlan:
    root = Path(root).expanduser().resolve()
    targets = load_targets(cfg.vault)
    if cfg.vault:
        vault = Path(cfg.vault).expanduser().resolve()
        if vault == root or root in vault.parents or vault in root.parents:
            raise ValueError("The PARA vault and the scanned folder must not contain each other.")
    tracker = tracker or Tracker()
    own = op is None
    op = op or tracker.start("deep scan")
    backends = backends if backends is not None else default_backends(cfg, tracker, op)
    cache = DeepCache(root)
    passes: dict[str, str] = {}
    try:
        # ---- pass a: walk (no content read yet) + metadata + user rules
        tracker.phase(op, "deep a · metadata + rules")
        sc = scan_config or ScanConfig()
        sc = ScanConfig(skip_dirs=list(sc.skip_dirs), skip_files=list(sc.skip_files), include_hidden=sc.include_hidden,
                        max_files=sc.max_files, extract_content=False, ignore=list(sc.ignore), workers=sc.workers, cache=False)
        tree = tree if tree is not None and tree.root == str(root) else scan(root, sc, tracker=tracker, op=op)
        warnings: list[str] = []
        rm = root_markers(root)
        root_is_project = bool(rm) and classify(rm, Counter(f.ext or f.name.lower() for f in tree.files)) != "mixed"
        if root_is_project:
            warnings.append(f"The chosen folder is itself a project ({', '.join(rm)}). Projects are kept whole, so nothing "
                            "inside it is reorganised. Choose the folder that contains it to file the project as one piece.")
            tree = Tree(root=str(root), files=[], stats=dict(tree.stats))
        elif rm:
            warnings.append(f"The chosen folder has project markers ({', '.join(rm)}) but holds mostly ordinary files, so it is "
                            "organised normally; project folders inside it are still kept whole.")
        tracker.phase(op, "deep a · project folders")
        units = detect_units(root, set(sc.skip_dirs)) if not root_is_project else []
        unit_pfx = tuple(u.rel + "/" for u in units)
        inner = sum(1 for f in tree.files if f.rel.startswith(unit_pfx)) if unit_pfx else 0
        files = [f for f in tree.files if not f.meta.get("placeholder") and not (unit_pfx and f.rel.startswith(unit_pfx))]
        skipped = [{"src": f.rel, "reason": f.meta["placeholder"]} for f in tree.files
                   if f.meta.get("placeholder") and not (unit_pfx and f.rel.startswith(unit_pfx))]
        skipped += [{"src": "", "reason": "icloud-stub"}] * int(tree.stats.get("icloud_stubs", 0))
        tracker.phase(op, "deep a · hashing", len(files))
        shas: dict[str, str] = {}
        for f in files:
            op.check()
            p = root / f.rel
            try:
                st = p.lstat()
                why = placeholder_reason(f.name, st)
                if why:
                    skipped.append({"src": f.rel, "reason": why})
                    continue
                shas[f.id] = sha256_file(p)
            except OSError:
                skipped.append({"src": f.rel, "reason": "unreadable"})
            tracker.step(op, f.rel)
        files = [f for f in files if f.id in shas]
        # 1.6: sensitive files (PII, keys, credentials) win over PARA placement. They are taken out here, BEFORE any text
        # extraction, OCR, embedding or model pass, and proposed into _Sensitive_Data/<category> with their own name.
        sens_items: list = []
        if cfg.sensitive:
            from . import sensitive as sensmod
            tracker.phase(op, "deep a · sensitive files", len(files))
            keep_f = []
            for f in files:
                op.check()
                h = sensmod.detect(root / f.rel, f.name)
                if h is None or h.confidence < sensmod.MIN_CONFIDENCE:
                    keep_f.append(f)
                    continue
                sens_items.append((f, h))
            files = keep_f
            passes["sensitive"] = f"ran ({len(sens_items)} files kept away from every model)"
        udig: dict[str, tuple[str, int, int]] = {}
        for n, u in enumerate(units):
            op.check()
            udig[f"u{n + 1}"] = unit_digest(root / u.rel)
        passes["a"] = "ran" + (f" ({len(units)} project folders kept whole, {inner} files inside)" if units else "")

        # ---- pass b: text + OCR
        tracker.phase(op, "deep b · text + OCR", len(files))
        texts: dict[str, str] = {}
        ocr_done = 0
        for f in files:
            op.check()
            sha = shas[f.id]
            k = DeepCache.key(sha, "text", "", TEXT_VERSION)
            got = cache.get(k)
            if got is None:
                ex, meta = extract(root / f.rel, f.ext, f.size)
                got = {"text": ex, "meta": {k2: v for k2, v in meta.items() if isinstance(v, (str, int, float))}}
                cache.put(k, got)
            f.excerpt, f.meta = got["text"], dict(got["meta"])
            if backends.ocr and (f.ext in IMAGE_EXT or (f.ext == "pdf" and len(f.excerpt.strip()) < 40)):
                ko = DeepCache.key(sha, "ocr", backends.ocr_name or "ocr", OCR_VERSION)
                o = cache.get(ko)
                if o is None:
                    try:
                        o = " ".join(backends.ocr(root / f.rel).split())[:READ_CAP]
                    except Exception as exc:
                        tracker.warn(f"OCR failed for one file ({type(exc).__name__})")
                        o = ""
                    cache.put(ko, o)
                if o:
                    ocr_done += 1
                    f.excerpt = (f.excerpt + " " + o).strip()[:READ_CAP]
            texts[f.id] = f.excerpt
            tracker.step(op, f.rel)
        passes["b"] = "ran" + (f" (OCR {ocr_done})" if backends.ocr else f" (OCR skipped: {backends.notes.get('ocr', 'unavailable')})")

        # ---- pass c: captions
        op.check()
        captions: dict[str, str] = {}
        images = [f for f in files if f.ext in IMAGE_EXT and f.size <= MAX_IMAGE_BYTES]
        if backends.caption and images:
            tracker.phase(op, "deep c · captions", len(images))
            for f in images:
                op.check()
                kc = DeepCache.key(shas[f.id], "caption", cfg.vision_model or "vision", CAPTION_VERSION)
                c = cache.get(kc)
                if c is None:
                    try:
                        c = backends.caption(root / f.rel)
                        cache.put(kc, c)
                    except Exception as exc:
                        tracker.warn(f"caption failed ({type(exc).__name__}); continuing without it")
                        c = ""
                if c:
                    captions[f.id] = c
                tracker.step(op, f.rel)
            passes["c"] = f"ran ({len(captions)} captions)"
            if backends.unload and cfg.vision_model and cfg.vision_model != cfg.chat_model and backends.unload(cfg.vision_model):
                passes["c"] += "; vision model unloaded"
        else:
            passes["c"] = "skipped: " + (backends.notes.get("captions") or "no images")

        # ---- pass d: embeddings + clusters
        op.check()
        tracker.phase(op, "deep d · embed + cluster", len(files))
        facts = {f.id: guess(f) for f in files}
        clusters: dict[str, str] = {}
        if len(files) >= 2:
            docs = [cluster.doc_text(f, facts[f.id]) + " " + captions.get(f.id, "") for f in files]
            labels: list[int] | None = None
            if backends.embed:
                vecs: list[list[float] | None] = []
                todo = []
                for i, f in enumerate(files):
                    ke = DeepCache.key(shas[f.id], "embed", cfg.embed_model or "embed", "1")
                    v = cache.get(ke)
                    vecs.append(v)
                    if v is None:
                        todo.append(i)
                try:
                    if todo:
                        fresh = backends.embed([docs[i] for i in todo])
                        if len(fresh) != len(todo):
                            raise RuntimeError("wrong number of vectors")
                        for i, v in zip(todo, fresh, strict=True):
                            vecs[i] = list(v)
                            cache.put(DeepCache.key(shas[files[i].id], "embed", cfg.embed_model or "embed", "1"), list(v))
                    sparse = [cluster._normalise({j: x for j, x in enumerate(v or []) if x}) for v in vecs]
                    labels = cluster.kmeans(sparse, cluster.choose_k(len(files), cfg.clusters))
                    passes["d"] = f"ran (embeddings, {len(set(labels))} clusters)"
                except Exception as exc:
                    tracker.warn(f"embeddings unavailable ({type(exc).__name__}); TF-IDF clusters used")
                    labels = None
            if labels is None:
                vecs_t, _ = cluster.tfidf([cluster.tokens(d) for d in docs])
                labels = cluster.kmeans(vecs_t, cluster.choose_k(len(files), cfg.clusters))
                passes["d"] = f"ran (TF-IDF, {len(set(labels))} clusters)" + (
                    f"; embeddings skipped: {backends.notes['embed']}" if "embed" in backends.notes else "")
            names = cluster.label_clusters(labels, [cluster.tokens(d) for d in docs])
            clusters = {f.id: names[lab].replace("-", " ") for f, lab in zip(files, labels, strict=True)}
        else:
            passes["d"] = "skipped: fewer than 2 files"
        # 1.2.2: the embedding runner must not stay resident next to the chat runner
        if backends.embed and backends.unload and cfg.embed_model and cfg.embed_model != cfg.chat_model \
                and backends.unload(cfg.embed_model):
            passes["d"] += "; embed model unloaded"
        op.done = len(files)

        # ---- pass a (rules part) + pass e: proposals
        op.check()
        tracker.phase(op, "deep e · proposals", len(files))
        rows: dict[str, tuple[dict, str]] = {}
        rule_hint: dict[str, str] = {}
        rejected_by_rule: set[str] = set()
        for f in files:
            fa = facts[f.id]
            if cfg.use_rules and rules:
                out = evaluate(rules, f, fa)
                if out.ignore:
                    rejected_by_rule.add(f.id)
                elif out.folder:
                    dest = "/".join(out.folder)
                    bucket = targets.bucket_for(out.folder[0]) if category_of(out.folder[0]) or out.folder[0] in targets.buckets else None
                    if bucket:
                        try:
                            b, s = validate_destination(targets, bucket, "/".join(out.folder[1:]))
                            rows[f.id] = ({"para": b, "para_confidence": 1.0, "para_reason": f"user rule: {out.rules[0]}"[:120],
                                           "subfolder": s, "subfolder_confidence": 1.0, "subfolder_reason": "user rule",
                                           "name": "", "name_confidence": 0.75, "name_reason": "date-prefixed name from rules"}, "user-rule")
                        except ValueError:
                            rule_hint[f.id] = dest
                    else:
                        rule_hint[f.id] = dest
        need = [f for f in files if f.id not in rows and f.id not in rejected_by_rule]
        unit_ids = list(udig)
        ubyid = dict(zip(unit_ids, units, strict=True))
        jobs: list[tuple[str, dict, str]] = []          # (id, brief for the model, cache key)
        fp = targets.fingerprint()
        mk = cfg.chat_model or "model"
        for f in need:
            jobs.append((f.id, {"id": f.id, "current_name": f.name, "kind": facts[f.id].kind, "date": facts[f.id].date,
                                "text": texts.get(f.id, "")[: cfg.max_text], "caption": captions.get(f.id, ""),
                                "cluster": clusters.get(f.id, ""), "rule_hint": rule_hint.get(f.id, "")},
                         DeepCache.key(shas[f.id], "propose", mk, f"{PROMPT_VERSION}:{fp}")))
        for uid in unit_ids:
            u = ubyid[uid]
            jobs.append((uid, {"id": uid, "current_name": u.name, "kind": "project folder", "project": {**u.brief(), "readme": u.readme[: cfg.max_text]}},
                         DeepCache.key(udig[uid][0], "propose-unit", mk, f"{PROMPT_VERSION}:{fp}")))
        model_ok = model_cached = failed_batches = 0
        last_error = ""
        mem = MemStats()
        guard = memguard.SwapGuard(cfg.swap_warn_mb, cfg.swap_stop_mb, backends.swap) if backends.swap else None
        if backends.propose and jobs:
            pending: list[tuple[str, dict, str]] = []
            for job in jobs:
                hit = cache.get(job[2])
                if isinstance(hit, dict):
                    rows[job[0]] = (hit, "model")
                    model_cached += 1
                else:
                    pending.append(job)
            size = max(1, int(cfg.batch))
            # 1.2.2: batches are packed so each fresh request (system prompt + this batch + its reply) fits num_ctx
            queue, mem.trimmed = pack(pending, size, targets_brief(targets, int(cfg.num_ctx)), int(cfg.num_ctx))
            mem.batches = len(queue)
            streak = 0

            def recycle(why: str) -> None:
                """Unload the chat runner: its KV cache and host-RAM prompt cache are freed; the next request reloads."""
                if backends.unload and cfg.chat_model and mem.since_load and backends.unload(cfg.chat_model):
                    mem.recycles += 1
                    if why != "every":
                        tracker.warn(f"chat runner recycled ({why})")
                mem.since_load, mem.rss_base = 0, None

            grun = memguard.current()
            if grun is not None:          # the chat pass checks swap itself (below) per batch; the run shows its readings
                grun.paused = True
                if guard is not None:
                    grun.guard = guard
            while queue:
                op.check()
                state = guard.check() if guard else "off"
                if state == "stop":
                    recycle("swap stop")
                    raise memguard.SwapStop(
                        f"used swap grew by {guard.growth:.0f} MB during the chat pass (stop limit {guard.stop_mb:g} MB; "
                        f"used {guard.last:.0f} MB now, {guard.baseline:.0f} MB at the start). {model_ok + model_cached} model "
                        "answers so far are cached: run the same command again to continue from there.")
                if state == "warn":
                    tracker.warn(f"used swap grew by {guard.growth:.0f} MB (warn limit {guard.warn_mb:g} MB); recycling the chat runner")
                    warnings.append(f"Memory: used swap grew by {guard.growth:.0f} MB during the chat pass; the chat runner was "
                                    "recycled. If it keeps growing, try --context 2048 (or lower --batch) and see README "
                                    "'Memory on 16-24 GB Macs'.")
                    recycle("swap warn")
                if cfg.recycle_every and mem.since_load >= int(cfg.recycle_every):
                    recycle("every")
                if backends.rss and cfg.runner_growth_mb and mem.since_load:
                    rss = backends.rss()
                    if rss is not None:
                        mem.rss_peak = max(mem.rss_peak, rss)
                        if mem.rss_base is None:
                            mem.rss_base = rss            # measured after the first request since the load
                        elif rss - mem.rss_base >= float(cfg.runner_growth_mb):
                            recycle(f"runner grew by {rss - mem.rss_base:.0f} MB")
                batch = queue.pop(0)
                mem.requests += 1
                mem.since_load += 1
                try:
                    got_rows = backends.propose([j[1] for j in batch], targets)
                    byid = {str(r.get("id")): r for r in got_rows}
                    hits = 0
                    for jid, _b, key in batch:
                        r = byid.get(jid)
                        if r is not None:
                            rows[jid] = (r, "model")
                            model_ok += 1
                            hits += 1
                            cache.put(key, r)
                    if hits:
                        streak = 0
                    else:
                        failed_batches += 1
                        streak += 1
                        last_error = "the reply listed none of the requested ids"
                except Exception as exc:
                    if type(exc).__name__ == "Cancelled":
                        raise
                    kind = getattr(exc, "kind", "error")
                    last_error = (str(exc) or type(exc).__name__)[:100]
                    if kind == "timeout" and len(batch) > 1:   # too much for one request: split and retry
                        half = len(batch) // 2
                        queue[:0] = [batch[:half], batch[half:]]
                        tracker.warn(f"model timed out on {len(batch)} items; retrying in smaller requests")
                        continue
                    failed_batches += 1
                    streak += 1
                    tracker.warn(f"model request failed ({last_error}); rules used for {len(batch)} items")
                    if kind == "unreachable" or (streak >= 3 and model_ok == 0):
                        tracker.warn("model not answering usefully; rules propose the rest")
                        break
                op.done = min(len(files), op.done + len(batch))
            total = len(jobs)
            by_model = model_ok + model_cached
            if backends.unload and cfg.chat_model and mem.requests:
                backends.unload(cfg.chat_model)     # leave nothing resident after the scan
            if guard is not None:
                mem.swap = guard.describe() + (f", peak {guard.peak:.0f} MB" if guard.active else "")
            passes["e"] = (f"ran (model {model_ok}, cached {model_cached}, rules {total - by_model}; context {int(cfg.num_ctx)}, "
                           f"{mem.requests} requests, {mem.recycles} runner recycles"
                           + (f", {mem.trimmed} texts trimmed to fit" if mem.trimmed else "") + ")")
            if by_model == 0:
                warnings.append(f"The chat model ({cfg.chat_model or 'configured'}) produced NO usable proposals"
                                + (f" ({last_error})" if last_error else "") + "; rules decided every item and low-confidence "
                                "items went to the Inbox. Try a longer timeout, a smaller or non-thinking model, or check the server.")
            elif by_model < total:
                warnings.append(f"The chat model answered for {by_model} of {total} items"
                                + (f" (last problem: {last_error})" if last_error else "") + "; rules decided the rest.")
        else:
            passes["e"] = "ran (rules only: " + (backends.notes.get("propose") or "every file decided by a user rule") + ")"

        grun = memguard.current()
        if grun is not None:
            grun.paused = False
        # ---- build the plan
        op.check()
        items: list[PlanItem] = []
        for f in files:
            fa = facts[f.id]
            if f.id in rejected_by_rule:
                d = decide(f, fa, rules_row(f, fa, targets, clusters.get(f.id, "")), targets, cfg.threshold, "user-rule")
                it = PlanItem(id=f.id, src=f.rel, sha256=shas[f.id], size=f.size, ext=f.ext, old_name=f.name, cluster=clusters.get(f.id, ""), **d)
                it.status, it.why_para = "rejected", "user rule: leave in place"
                items.append(it)
                continue
            row, source = rows.get(f.id) or (rules_row(f, fa, targets, clusters.get(f.id, "")), "rules")
            d = decide(f, fa, row, targets, cfg.threshold, source)
            folder = "/".join(x for x in (d["para"], d["subfolder"]) if x).lower() + "/"
            if unit_pfx and any(folder.startswith(u.lower()) for u in unit_pfx):
                d["subfolder"], d["why_subfolder"], d["conf_subfolder"] = "", "subfolder is a project folder; not split", 0.0
            items.append(PlanItem(id=f.id, src=f.rel, sha256=shas[f.id], size=f.size, ext=f.ext, old_name=f.name,
                                  cluster=clusters.get(f.id, ""), **d))
        if sens_items and sensmod.FOLDER not in targets.buckets:   # added only now: no model ever sees this target
            targets = ParaTargets([*targets.buckets, sensmod.FOLDER], dict(targets.subfolders), targets.source, targets.vault)
        for f, h in sens_items:
            nm = f.name if not name_issues(f.name, f.ext) else (clean_name(f.name.rpartition(".")[0] or f.name, f.ext) or f.name)
            items.append(PlanItem(id=f.id, src=f.rel, sha256=shas[f.id], size=f.size, ext=f.ext, old_name=f.name,
                                  para=sensmod.FOLDER, subfolder=h.category, name=nm, conf_para=h.confidence,
                                  conf_subfolder=h.confidence, conf_name=1.0, why_para=h.why(), why_subfolder="sensitive category",
                                  why_name="name kept", source="rules", change="sensitive", sensitive=h.category))
        for uid in unit_ids:
            u = ubyid[uid]
            row, source = rows.get(uid) or (unit_rules_row(u, targets), "rules")
            d = decide_unit(u, row, targets, cfg.threshold, source)
            folder = "/".join(x for x in (d["para"], d["subfolder"]) if x).lower() + "/"
            if any(folder.startswith(x.lower()) for x in unit_pfx):
                d["subfolder"], d["why_subfolder"], d["conf_subfolder"] = "", "subfolder is a project folder; not split", 0.0
            dig, nfiles, nbytes = udig[uid]
            items.append(PlanItem(id=uid, src=u.rel, sha256=dig, size=nbytes, ext="", old_name=u.name, kind="unit",
                                  unit_kind=u.kind, files=nfiles, markers=list(u.markers), **d))
        plan = ReviewPlan(root=str(root), targets=targets, threshold=cfg.threshold, items=items, skipped=skipped,
                          models={"chat": cfg.chat_model, "vision": cfg.vision_model, "embed": cfg.embed_model,
                                  "endpoint": cfg.endpoint if (cfg.chat_model or cfg.vision_model or cfg.embed_model) else "",
                                  "ocr": backends.ocr_name},
                          passes=passes, created=time.strftime("%Y-%m-%d %H:%M:%S"),
                          warnings=warnings,
                          stats={"files": len(tree.files), "proposed": len(items), "skipped": len(skipped), "units": len(units),
                                 "files_in_units": inner, "model_ok": model_ok, "model_cached": model_cached,
                                 "model_failed_requests": failed_batches, "context": int(cfg.num_ctx),
                                 "model_requests": mem.requests, "runner_recycles": mem.recycles,
                                 "texts_trimmed": mem.trimmed, "runner_rss_peak_mb": round(mem.rss_peak),
                                 "swap_guard": mem.swap,
                                 "cache_hits": cache.hits, "cache_misses": cache.misses, "inbox": sum(1 for i in items if i.para == INBOX or i.para == targets.inbox)})
    except BaseException as exc:
        if own:
            tracker.finish(op, "cancelled" if type(exc).__name__ == "Cancelled" else "failed", "" if type(exc).__name__ == "Cancelled" else type(exc).__name__)
        raise
    finally:
        cache.close()
    if own:
        tracker.finish(op, "done", f"{len(plan.items)} proposals, {len(plan.skipped)} skipped")
    return plan
