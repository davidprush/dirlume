"""1.7.3: no terminal queries at all; full colour / Kitty graphics from the environment only. Synthetic data only."""

from __future__ import annotations

import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dirlume import __version__, remote, termgfx

ROOT = Path(__file__).resolve().parents[1]
SSH = {"SSH_CONNECTION": "10.0.0.2 50000 10.0.0.1 22"}
SIGNALS = ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "COLORTERM", "TERM", "TERM_PROGRAM", "KITTY_WINDOW_ID",
           "GHOSTTY_RESOURCES_DIR", "TMUX", "DIRLUME_GRAPHICS")


def test_version():
    assert __version__ == "2.0.0-a4"
    assert 'version = "2.0.0-a4"' in (ROOT / "pyproject.toml").read_text()


def test_no_query_code_left():
    assert not (ROOT / "dirlume" / "inputfilter.py").exists()
    src = (ROOT / "dirlume" / "termgfx.py").read_text() + (ROOT / "dirlume" / "tui.py").read_text()
    for gone in ("probe_kitty", "tty_exchange", "PROBE_QUERY", "import inputfilter", "x1b[c"):
        assert gone not in src, gone


# ---------------------------------------------------------------- the environment matrix
@pytest.mark.parametrize("env,kitty,truecolor", [
    ({}, False, False),
    ({"TERM": "xterm-256color"}, False, False),
    ({"TERM": "xterm-ghostty"}, True, True),
    ({"TERM": "xterm-kitty"}, True, True),
    ({"TERM": "xterm-256color", "TERM_PROGRAM": "ghostty"}, True, True),
    ({"TERM": "xterm-256color", "TERM_PROGRAM": "Ghostty"}, True, True),
    ({"TERM": "xterm-256color", "KITTY_WINDOW_ID": "1"}, True, True),
    ({"TERM": "xterm-256color", "KITTY_WINDOW_ID": " "}, False, False),
    ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, False, True),
    ({"TERM": "xterm-256color", "COLORTERM": "24bit"}, False, True),
    ({"TERM": "xterm-256color", "COLORTERM": "yes"}, False, False),
    ({"TERM": "xterm-direct"}, False, True),
    ({"TERM": "foot-direct"}, False, True),
    ({"TERM": "xterm-truecolor"}, False, True),
    ({"TERM": "xterm-256color", "TERM_PROGRAM": "iTerm.app"}, False, False),
    ({"TERM": "xterm-256color", "TERM_PROGRAM": "Apple_Terminal"}, False, False),
])
def test_env_signals(env, kitty, truecolor):
    assert remote.kitty_env(env) is kitty
    assert remote.truecolor(env) is truecolor


@pytest.fixture
def clean_env(monkeypatch):
    for k in SIGNALS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(termgfx, "_stdout_tty", lambda: True)
    monkeypatch.setattr(termgfx, "_winsize_cell", lambda: (9, 18))
    termgfx.reset()
    yield monkeypatch
    termgfx.reset()


@pytest.mark.parametrize("env,mode,kind", [
    ({"TERM": "xterm-256color"}, "braille", ""),                                       # local, no signals: as 1.7.1
    ({"TERM": "xterm-ghostty"}, "kitty", ""),                                          # local Ghostty
    ({"TERM": "xterm-256color", "KITTY_WINDOW_ID": "3"}, "kitty", ""),
    ({**SSH, "TERM": "xterm-ghostty"}, "kitty", ""),                                   # SSH, Ghostty terminfo
    ({**SSH, "TERM": "xterm-kitty"}, "kitty", ""),
    ({**SSH, "TERM": "xterm-256color", "TERM_PROGRAM": "ghostty"}, "kitty", ""),       # Ghostty ssh-env
    ({**SSH, "TERM": "xterm-256color"}, "braille", "colour"),                          # SSH, no signals: warning
    ({"SSH_TTY": "/dev/ttys004", "TERM": "xterm-256color"}, "braille", "colour"),
    ({**SSH, "TERM": "xterm-256color", "COLORTERM": "truecolor"}, "braille", "graphics"),
    ({**SSH, "TERM": "xterm-direct"}, "braille", "graphics"),
    ({**SSH, "TERM": "xterm-ghostty", "TMUX": "/tmp/t,1,0"}, "braille", "graphics"),   # tmux: no pixels, colour ok
    ({**SSH, "TERM": "xterm-256color", "DIRLUME_GRAPHICS": "kitty"}, "kitty", "colour"),
    ({**SSH, "TERM": "xterm-ghostty", "DIRLUME_GRAPHICS": "braille"}, "braille", "graphics"),
    ({"TERM": "xterm-256color", "DIRLUME_GRAPHICS": "sixel"}, "sixel", ""),
])
def test_detection_matrix(clean_env, env, mode, kind):
    for k, v in env.items():
        clean_env.setenv(k, v)
    g = termgfx.detect()
    assert g.mode == mode, g.reason
    if mode == "kitty":
        assert g.cell == (9, 18) and g.widget is not None
    s = remote.detect(graphics_mode=g.mode)
    assert s.ssh is remote.is_ssh() and s.kind == kind
    from textual_image import _terminal as tit
    caps = tit.probe_terminal._result                       # textual-image never probes: the answer is preset
    assert caps.tgp is (mode == "kitty") and caps.sixel is (mode == "sixel")


def test_force_truecolor():
    env: dict = {"TERM": "xterm-256color"}
    assert remote.force_truecolor(env) is False and "COLORTERM" not in env
    env = {"TERM": "xterm-ghostty"}
    assert remote.force_truecolor(env) is True and env["COLORTERM"] == "truecolor"
    env = {"TERM": "xterm-direct"}
    assert remote.force_truecolor(env) is True and env["COLORTERM"] == "truecolor"
    env = {"COLORTERM": "24bit"}
    assert remote.force_truecolor(env) is True and env["COLORTERM"] == "24bit"


def test_forced_truecolor_reaches_rich(monkeypatch):
    from rich.console import ColorSystem, Console
    monkeypatch.delenv("COLORTERM", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("TERM_PROGRAM", "ghostty")
    assert Console(force_terminal=True)._detect_color_system() != ColorSystem.TRUECOLOR
    assert remote.force_truecolor()
    assert Console(force_terminal=True)._detect_color_system() == ColorSystem.TRUECOLOR


# ---------------------------------------------------------------- the app writes no query to the tty
QUERIES = {
    "kitty graphics query": re.compile(rb"\x1b_G[^\x1b]*a=q"),
    "kitty graphics APC": re.compile(rb"\x1b_G"),
    "primary DA": re.compile(rb"\x1b\[0?c"),
    "secondary DA": re.compile(rb"\x1b\[>0?c"),
    "tertiary DA": re.compile(rb"\x1b\[=0?c"),
    "DECRQSS": re.compile(rb"\x1bP\$q"),
    "XTGETTCAP": re.compile(rb"\x1bP\+q"),
    "window / cell size report": re.compile(rb"\x1b\[(?:11|13|14|15|16|18|19|21)(?:;\d+)?t"),
    "XTVERSION": re.compile(rb"\x1b\[>0?q"),
    "cursor position report": re.compile(rb"\x1b\[\??6n"),
    "OSC colour query": re.compile(rb"\x1b\](?:4;\d+|1[0-9]);\?"),
}


def _run_in_pty(tmp_path: Path, env_extra: dict, seconds: float = 6.0) -> bytes:
    import fcntl
    import pty
    import struct
    import termios
    tree = tmp_path / "tree"
    for rel in ("Notes/a.md", "Docs/b.txt", "Photos/IMG_0001.jpg"):
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text("synthetic " * 5)
    home = tmp_path / "home"
    (home / "config" / "dirlume").mkdir(parents=True)
    (home / "config" / "dirlume" / "settings.json").write_text('{"model_chosen": true, "view": {"strategies_after_scan": false}}')
    env = {k: v for k, v in os.environ.items() if k not in SIGNALS}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"),
               DIRLUME_SWAP_PROBE="0", OLLAMA_HOST="127.0.0.1:9", LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8",
               PYTHONPATH=str(ROOT), **env_extra)
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 140, 1400, 800))
    p = subprocess.Popen([sys.executable, "-m", "dirlume", "tui", str(tree), "--no-model-picker"], stdin=slave,
                         stdout=slave, stderr=slave, env=env, close_fds=True, start_new_session=True)
    os.close(slave)
    out = b""
    t0 = time.monotonic()
    quit_sent = False
    while time.monotonic() - t0 < seconds + 6:
        if not quit_sent and time.monotonic() - t0 > seconds:
            os.write(master, b"q")
            quit_sent = True
        r, _, _ = select.select([master], [], [], 0.1)
        if r:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        if p.poll() is not None and not r:
            break
    if p.poll() is None:
        p.kill()
    p.wait(timeout=10)
    os.close(master)
    return out


@pytest.mark.parametrize("case,env", [
    ("ssh-ghostty", {**SSH, "TERM": "xterm-ghostty"}),
    ("ssh-plain", {**SSH, "TERM": "xterm-256color"}),
    ("local-plain", {"TERM": "xterm-256color"}),
    ("local-kitty", {"TERM": "xterm-kitty", "KITTY_WINDOW_ID": "1"}),
    ("forced-sixel", {"TERM": "xterm-256color", "DIRLUME_GRAPHICS": "sixel"}),
])
def test_app_writes_no_terminal_queries(tmp_path, case, env):
    out = _run_in_pty(tmp_path, env)
    assert b"Dirlume" in out and len(out) > 2000, out[-500:]          # the app really drew its screen
    found = {name: m.group(0) for name, rx in QUERIES.items() if (m := rx.search(out))}
    assert not found, found
