"""All persistent settings in one JSON file ($XDG_CONFIG_HOME/dirlume/settings.json,
default ~/.config/dirlume/settings.json). API keys are never written: only the *name* of
the environment variable that holds one."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "theme": "huddy",               # 2.0.0-a3: HUDdy (App Design Template 1.0); "gods-eye-hud" loads as huddy
    "theme_migrated_200a3": True,   # 2.0.0-a3: a file without this flag (2.0.0-a2 or earlier) lands on HUDdy once
    "llm": {"provider": "", "endpoint": "", "model": "qwen3.5:9b", "api_key_env": "", "context": 8192,
            "rules_only": False, "extra_servers": {}, "timeout": 120.0, "batch": 12,
            # 1.7.2: model servers on another machine (LAN), e.g. when Dirlume runs locally and the models run elsewhere.
            # Empty = this machine. Ollama stays first; LM Studio is only the fallback (or used when selected).
            "ollama_url": "", "lmstudio_url": ""},
    "model_chosen": False,          # True once the user has picked a model or rules-only mode
    "algorithm": "hybrid",          # rules | llm | hybrid | tfidf | embed | date | dupes
    "cluster": {"k": 0, "method": "kmeans", "embed_model": ""},
    "naming": {"preset": "keep"},   # see naming.NamingConvention
    "methods": ["para", "type", "date"],
    "method": "",
    "last_strategy": "",         # last chosen strategy id (para, chrono, flatten, @tfidf, …)
    "apply_mode": "copy",           # copy | inplace
    "dest": "",
    "scan": {"include_hidden": False, "max_files": 200000, "workers": 0, "cache": True, "ignore": []},
    "rules": [],                    # user rule engine (userrules.Rule dicts)
    "view": {"strategies_after_scan": True, "actions_after_scan": True, "tab": "tree", "activity": True, "hud": True, "graphics": "auto", "files_in_3d": True,
             "tree_width": 38, "detail_width": 48, "show_hidden": False},
    "recent_folders": [],
    "migrations": {},               # 1.6.5: one-time migrations that already ran (e.g. default_model_1_6_5)
    "web": {"port": 8765},
    # 1.2.0 — local-only AI (enforced: forced back to True on every load and save)
    "ai": {"local_only": True},
    "deep": {"endpoint": "http://127.0.0.1:11434", "chat_model": "qwen3.5:9b", "vision_model": "", "embed_model": "",
             "ocr": "auto", "threshold": 0.7, "vault": "", "batch": 4, "timeout": 300.0, "max_text": 1500, "clusters": 0,
             "use_rules": True, "api": "auto", "num_ctx": 2048,
             # 1.2.2 memory: runner recycling and the macOS used-swap guard (MB of growth; 0 = off)
             "recycle_every": 25, "runner_growth_mb": 1536.0, "swap_warn_mb": 512.0, "swap_stop_mb": 1024.0,
             "context_v122": True},
    # 1.3 — swap protection for EVERY local-model request (protects the Apple Silicon SSD from swap writes); on by default.
    # Growth of *used* swap (MB) above the start of a model run: warn = recycle the runner, stop = stop the run (exit 4).
    "swap": {"enabled": True, "warn_mb": 512.0, "stop_mb": 1024.0},
    # 1.3 — tidy: keep the folder structure, rename only bad names (see tidyname.py)
    "tidy": {"rename_files": True, "rename_folders": True, "duplicates": True, "move_dates": True, "separator": "auto",
             "stray": False, "stray_threshold": 0.25, "titles": False, "depth": 0, "dup_folder": "_Duplicates",
             "identical": "consolidate", "sensitive": True, "sensitive_ai": False, "sensitive_model": "phi4-mini",
             "sensitive_ai_other": False, "sensitive_ai_min": 0.8},
    # 1.2.1 — every path is typed by the user; empty = generic default (never a personal path)
    "handoff": {"vault": "", "files_dir": "", "staging": "", "front_matter": False, "large_mb": 25.0},
    "sbpara": {"path": "", "staging": "", "remote": "", "allow_ssh": False, "args": {},
               "env": {"SB_PARA_STAGING": "{staging}", "SB_PARA_REMOTE": "{remote}"}, "timeout": 300},
}
MAX_RECENT = 12


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "dirlume"


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "dirlume"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        elif (k in out and v is not None and (type(v) is type(out[k]) or (isinstance(out[k], float) and isinstance(v, int)))) or k not in out:
            out[k] = v
    return out


_SECRET_KEYS = {"api_key", "key", "token", "password", "secret"}


def _scrub(d: Any) -> Any:
    if isinstance(d, dict):
        return {k: _scrub(v) for k, v in d.items() if k.lower() not in _SECRET_KEYS}
    if isinstance(d, list):
        return [_scrub(x) for x in d]
    return d


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or settings_path()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self.error = ""
        self.theme_migrated = False     # 2.0.0-a3: True when this load switched an older settings file to HUDdy
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                deep = raw.get("deep")
                if isinstance(deep, dict) and not deep.get("context_v122") and deep.get("num_ctx") == 8192:
                    # 1.2.2: settings saved by 1.2.0/1.2.1 carry the old 8192 default, which let the runner's memory
                    # balloon on 24 GB Macs; a value chosen after 1.2.2 carries the marker and is kept
                    deep["num_ctx"] = DEFAULTS["deep"]["num_ctx"]
                self.data = _merge(DEFAULTS, raw)
                self.data.get("view", {}).pop("transparent", None)  # removed experimental 1.1.0 option
                self._enforce()
                self._migrate_theme(raw)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            self.error = f"settings unreadable, using defaults: {exc}"

    def _migrate_theme(self, raw: dict) -> None:
        """2.0.0-a3, once per settings file: a file saved by 2.0.0-a2 or earlier (no ``theme_migrated_200a3``) is
        switched to HUDdy and flagged, so every later theme choice is kept. ``gods-eye-hud`` is stored as ``huddy``.
        A missing file (fresh install) already defaults to HUDdy and carries the flag. Local file only."""
        from .themes import ALIASES, DEFAULT, MIGRATION_FLAG
        theme = str(self.data.get("theme") or "")
        if theme in ALIASES:
            self.data["theme"] = ALIASES[theme]
        if raw.get(MIGRATION_FLAG) is True:
            return
        self.theme_migrated = self.data.get("theme") != DEFAULT
        self.data["theme"] = DEFAULT
        self.data[MIGRATION_FLAG] = True
        self.save()

    def _enforce(self) -> None:
        """1.2.0 is local-only: no setting can turn cloud models back on, and a saved cloud model is dropped."""
        self.data.setdefault("ai", {})["local_only"] = True
        from .models import snap_timeout  # 1.2.1: timeouts are 1, 3, 5 or 10 minutes
        for sect in ("deep", "sbpara"):
            d = self.data.get(sect)
            if isinstance(d, dict) and "timeout" in d:
                d["timeout"] = float(snap_timeout(d["timeout"])) if sect == "deep" else snap_timeout(d["timeout"])
        llm = self.data.get("llm") or {}
        if str(llm.get("provider") or "").lower() == "grok" or str(llm.get("api_key_env") or "") == "XAI_API_KEY":
            llm.update({"provider": "", "endpoint": "", "model": "", "api_key_env": ""})

    def save(self) -> bool:
        self.data.get("view", {}).pop("transparent", None)
        self._enforce()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".settings.", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(_scrub(self.data), f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
            return True
        except OSError as exc:
            self.error = f"could not save settings: {exc}"
            return False

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, dotted: str, value: Any, save: bool = True) -> None:
        parts = dotted.split(".")
        cur = self.data
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = value
        if save:
            self.save()

    def add_recent(self, folder: str, save: bool = True) -> None:
        folder = str(Path(folder).expanduser().resolve())
        rec = [f for f in self.data.get("recent_folders", []) if f != folder]
        self.data["recent_folders"] = [folder, *rec][:MAX_RECENT]
        if save:
            self.save()

    def reset(self) -> None:
        self.data = copy.deepcopy(DEFAULTS)
        self.save()
