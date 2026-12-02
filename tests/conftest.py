import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dirlume.testtree import make_tree

# 1.7.2: process-wide environment some code paths write (remote.force_truecolor sets COLORTERM, `dirlume --graphics`
# sets DIRLUME_GRAPHICS): every test starts from the values the session started with
_ENV_KEYS = ("COLORTERM", "DIRLUME_GRAPHICS", "OLLAMA_HOST", "SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "TMUX", "TERM",
             "TERM_PROGRAM", "KITTY_WINDOW_ID")
_ENV0 = {k: os.environ.get(k) for k in _ENV_KEYS}


@pytest.fixture(autouse=True)
def isolated_config(tmp_path_factory, monkeypatch):
    """Never read or write the developer's real settings, cache or model servers."""
    base = tmp_path_factory.mktemp("xdg")
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:  # Playwright finds its browsers via XDG_CACHE_HOME
        default = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright"
        monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(default))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(base / "cache"))
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    from dirlume import memguard  # 1.3: swap protection is process-wide; every test starts at the defaults
    monkeypatch.setattr(memguard, "PROTECTION", memguard.Protection())
    memguard.reset_adhoc()
    monkeypatch.setattr(memguard, "_runs", [])          # 1.7.2: no guarded run / history leaks from an earlier test
    monkeypatch.setattr(memguard, "HISTORY", [])
    for k, v in _ENV0.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    from dirlume import termgfx
    monkeypatch.setattr(termgfx, "_CACHE", None)
    # 1.6.2: the installed-model check lists the server's models; fake servers in older tests list other names, so by
    # default the list is "unavailable" (the requested model is used, as before). test_v162 tests it with fetch= mocks.
    from dirlume import modelpick
    monkeypatch.setattr(modelpick, "_CACHE", {})
    monkeypatch.setattr(modelpick, "LAST_TRIED", ("", ""))
    real = modelpick.installed
    monkeypatch.setattr(modelpick, "installed",
                        lambda endpoint, fetch=None, fresh=False: real(endpoint, fetch, fresh) if fetch is not None else None)


@pytest.fixture
def small_tree(tmp_path):
    root = tmp_path / "desk"
    (root / "Downloads").mkdir(parents=True)
    (root / "Documents" / "Old Stuff").mkdir(parents=True)
    (root / "Pictures").mkdir()
    (root / "Downloads" / "tax_return_2024.txt").write_text("Filed federal tax return for tax year 2024.")
    (root / "Downloads" / "Lease Renewal 2026.txt").write_text("Apartment lease renewal, rent due monthly.")
    (root / "Documents" / "Old Stuff" / "sourdough recipe.md").write_text("Sourdough recipe 75% hydration.")
    (root / "Documents" / "meeting minutes.md").write_text("Board meeting minutes 2026-09-01.")
    (root / "Pictures" / "IMG_0042.jpg").write_bytes(b"not really a jpeg")
    (root / "notes.txt").write_text("random notes")
    return root


@pytest.fixture(scope="session")
def big_tree(tmp_path_factory):
    return make_tree(tmp_path_factory.mktemp("big") / "desk", 300)


@pytest.fixture
def fresh_big(tmp_path):
    return make_tree(tmp_path / "desk", 200)


def snapshot(root: Path) -> dict:
    """rel path -> bytes for every file (incl. hidden) under root, excluding .dirlume state."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".dirlume" not in p.relative_to(root).parts:
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out
