"""1.6.2: check that a named local model is installed BEFORE calling it, and fall back in a fixed order.

Order: the requested model -> the app's chat model (settings deep.chat_model) -> qwen3.5:9b -> phi4-mini -> rules only (None).
Installed models come from Ollama's GET /api/tags (LM Studio / OpenAI-style servers: GET /v1/models). Nothing is ever pulled
or downloaded. If the server cannot be listed at all the requested model is used as is (the call itself then fails and the
caller falls back to rules, as before). Results are cached per endpoint for a short time so a scan lists models once."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable

APP_DEFAULT = "qwen3.5:9b"                       # 1.6.5: THE default chat model everywhere
MIGRATION_FLAG = "default_model_1_6_5"         # settings["migrations"][flag]: the one-time model migration ran
FALLBACKS = (APP_DEFAULT, "phi4-mini")
TTL = 30.0
_CACHE: dict[str, tuple[float, frozenset[str] | None]] = {}


def _get(url: str, timeout: float = 2.0):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def default_ollama() -> str:
    """1.7.2: this machine's Ollama root: ``OLLAMA_HOST`` (the variable the ollama CLI and the model picker honour) or
    http://127.0.0.1:11434. Before 1.7.2 the strategy ranking ignored ``OLLAMA_HOST`` and reported "no local model
    server" while the picker listed that very server."""
    import os
    host = os.environ.get("OLLAMA_HOST", "").strip()
    if not host:
        return "http://127.0.0.1:11434"
    return (host if "://" in host else "http://" + host).rstrip("/")


def _root(endpoint: str) -> str:
    e = (endpoint or default_ollama()).strip().rstrip("/")
    for suffix in ("/v1/chat/completions", "/chat/completions", "/api/chat", "/api/generate", "/v1", "/api"):
        if e.endswith(suffix):
            e = e[: -len(suffix)]
    return e


def installed(endpoint: str, fetch: Callable[[str], dict] | None = None, fresh: bool = False) -> frozenset[str] | None:
    """Model names the local server has (Ollama /api/tags, else /v1/models); None if it cannot be listed."""
    from .localonly import check_endpoint
    root = _root(endpoint)
    now = time.monotonic()
    hit = _CACHE.get(root)
    if fetch is None and not fresh and hit and now - hit[0] < TTL:
        return hit[1]
    get = fetch or _get
    names: frozenset[str] | None = None
    check_endpoint(root + "/api/tags", "model server")       # local-only: a cloud endpoint is refused, never listed
    try:
        data = get(root + "/api/tags")
        names = frozenset(str(m.get("name") or m.get("model") or "") for m in (data.get("models") or []) if isinstance(m, dict))
    except (OSError, ValueError, urllib.error.URLError, AttributeError):
        try:
            data = get(root + "/v1/models")
            names = frozenset(str(m.get("id") or "") for m in (data.get("data") or []) if isinstance(m, dict))
        except (OSError, ValueError, urllib.error.URLError, AttributeError):
            names = None
    if names is not None:
        names = frozenset(n for n in names if n)
    if fetch is None:
        _CACHE[root] = (now, names)
    return names


def has(name: str, names: frozenset[str]) -> bool:
    n = name.strip()
    if not n:
        return False
    base = n.removesuffix(":latest")
    return n in names or base in names or f"{base}:latest" in names


def app_model() -> str:
    try:
        from .settings import Settings
        return str((Settings().get("deep") or {}).get("chat_model") or "").strip()
    except Exception:
        return ""


def chain(requested: str, app: str | None = None) -> list[str]:
    out: list[str] = []
    for m in (requested, app_model() if app is None else app, *FALLBACKS):
        m = (m or "").strip()
        if m and m not in out:
            out.append(m)
    return out


def pick(requested: str, endpoint: str, app: str | None = None, fetch: Callable[[str], dict] | None = None) -> tuple[str | None, str]:
    """(model to use or None for rules only, a short note for the log/UI). Never pulls a model."""
    names = installed(endpoint, fetch)
    order = chain(requested, app)
    if names is None:
        return (requested or None), (f"model list unavailable; using {requested}" if requested else "no model named; rules only")
    for m in order:
        if has(m, names):
            if m == (requested or "").strip():
                return m, f"model {m}"
            return m, f"model {m} (fallback: {requested or 'none'} is not installed)"
    return None, f"none of {', '.join(order)} is installed; rules only (models are never pulled)"


# ---------------------------------------------------------------- 1.7.0 provider order: Ollama -> LM Studio -> rules
LMSTUDIO_ROOT = "http://127.0.0.1:1234"


def _listable(url: str, key: str, fetch: Callable[[str], dict] | None) -> bool:
    from .localonly import check_endpoint
    check_endpoint(url, "model server")
    try:
        data = (fetch or _get)(url)
        return isinstance(data, dict) and isinstance(data.get(key), list)
    except (OSError, ValueError, urllib.error.URLError, AttributeError):
        return False


LAST_TRIED: tuple[str, str] = ("", "")    # 1.7.2: (Ollama, LM Studio) roots of the last route() that found neither


def _short(url: str) -> str:
    """``http://127.0.0.1:11434`` -> ``127.0.0.1:11434`` (the scheme is dropped so the warning fits at 80 columns)."""
    return url.split("://", 1)[-1].rstrip("/")


def no_server_text(ollama: str = "", lmstudio: str = "") -> str:
    """1.7.2: the "no local model server" warning naming the addresses tried, Ollama first, then LM Studio."""
    o, lm = (ollama, lmstudio) if (ollama or lmstudio) else LAST_TRIED
    o = o or default_ollama()
    lm = lm or LMSTUDIO_ROOT
    return f"no local model server (Ollama {_short(o)}, LM Studio {_short(lm)} unreachable); rules only"


STATUS_ROW = 61    # characters a log message has in the Status pane at 80x24 (78 inside the frame - "  HH:MM:SS WARN  ")


def tried_text(ollama: str = "", lmstudio: str = "") -> str:
    """1.7.2: the Status-pane row (<= STATUS_ROW, so whole at 80x24) naming the addresses tried, Ollama first; LM
    Studio's host is shortened to ``:port`` when it is Ollama's and the row would not fit."""
    o, lm = (ollama, lmstudio) if (ollama or lmstudio) else LAST_TRIED
    o, lm = _short(o or default_ollama()), _short(lm or LMSTUDIO_ROOT)
    row = f"rules only: no Ollama {o} or LM Studio {lm}"
    if len(row) > STATUS_ROW and lm.rsplit(":", 1)[0] == o.rsplit(":", 1)[0] and ":" in lm:
        row = f"rules only: no Ollama {o} or LM Studio :{lm.rsplit(':', 1)[1]}"
    return row


def route(provider: str, endpoint: str = "", fetch: Callable[[str], dict] | None = None,
          lmstudio: str = "") -> tuple[str, str]:
    """(provider, root endpoint) to use: ``ollama`` | ``lmstudio`` | ``rules``. Ollama is the default and is probed
    first (GET /api/tags); LM Studio is probed ONLY when Ollama is unreachable, or used directly when it was explicitly
    selected. A missing LM Studio is never probed — so never warned about — while Ollama answers. Every step is logged
    at INFO; nothing here logs a warning or raises. 1.7.2: ``endpoint`` / ``lmstudio`` may name servers on another
    machine on the LAN (settings ``llm.ollama_url`` / ``llm.lmstudio_url``); "" = this machine."""
    import logging
    log = logging.getLogger("dirlume")
    prov = (provider or "ollama").strip().lower()
    if prov == "lmstudio":
        root = _root(endpoint or lmstudio) if (endpoint or lmstudio) else LMSTUDIO_ROOT
        log.info("Model provider: LM Studio (selected in settings) at %s", root)
        return "lmstudio", root
    if prov not in ("ollama", "auto"):
        return prov, _root(endpoint)
    root = _root(endpoint) if endpoint else default_ollama()
    try:
        up = installed(root, fetch) is not None
    except Exception:          # a non-local endpoint is refused: never probed
        up = False
    if up:
        log.info("Model provider: Ollama at %s", root)
        return "ollama", root
    log.info("Model provider: Ollama unreachable at %s; trying LM Studio", root)
    lm = _root(lmstudio) if lmstudio else LMSTUDIO_ROOT
    try:
        lm_up = _listable(lm + "/v1/models", "data", fetch)
    except Exception:          # a non-local LM Studio URL is refused: never probed
        lm_up = False
    if lm_up:
        log.info("Model provider: LM Studio fallback at %s", lm)
        return "lmstudio", lm
    log.info("Model provider: no local model server (Ollama at %s, LM Studio at %s unreachable); rules only", root, lm)
    global LAST_TRIED
    LAST_TRIED = (root, lm)
    return "rules", ""


# ---------------------------------------------------------------- 1.6.5 one-time migration of saved model names
MIGRATE_KEYS = (("llm", "model"), ("deep", "chat_model"), ("tidy", "chat_model"))


def migrate(settings, fetch: Callable[[str], dict] | None = None) -> list[str]:
    """Once: every saved chat-model name that the local server does not have becomes APP_DEFAULT.

    Installed models come from Ollama's /api/tags (never pulled). If the server cannot be listed nothing changes and the
    flag stays unset, so the migration runs on a later start instead. Returns INFO lines for the log (empty: no change)."""
    import logging
    data = settings.data
    done = data.setdefault("migrations", {})
    if done.get(MIGRATION_FLAG):
        return []
    llm = data.get("llm") or {}
    endpoint = (llm.get("endpoint") if llm.get("provider") == "ollama" else "") or (data.get("deep") or {}).get("endpoint") or ""
    try:
        names = installed(endpoint, fetch, fresh=True)
    except Exception:          # a non-local endpoint is refused: never migrate against it
        names = None
    if names is None:
        return []
    out: list[str] = []
    for section, key in MIGRATE_KEYS:
        sec = data.get(section)
        if not isinstance(sec, dict):
            continue
        if section == "llm" and sec.get("provider") not in ("ollama", "", None):
            continue           # LM Studio / OpenAI-style servers name models differently; not listed by /api/tags
        old = str(sec.get(key) or "").strip()
        if old and old != APP_DEFAULT and not has(old, names):
            sec[key] = APP_DEFAULT
            out.append(f"Model migration: {section}.{key} {old} is not installed → {APP_DEFAULT} (once; nothing pulled)")
    done[MIGRATION_FLAG] = True
    settings.save()
    log = logging.getLogger("dirlume")
    for line in out:
        log.info(line)
    return out


def clear() -> None:
    _CACHE.clear()
