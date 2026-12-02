"""1.7.2: remote-session (SSH) detection with a persistent Status-pane warning, the 3D fallback over SSH (Braille or a
short message, never '?' glyphs), remote Ollama / LM Studio URLs (Ollama first). Synthetic data only."""

from __future__ import annotations

import logging
import urllib.error

import pytest
import test_v163 as v163

from dirlume import __version__, modelpick, models, remote, termgfx
from dirlume.llm import LLMConfig
from dirlume.localonly import LocalOnlyError
from dirlume.settings import DEFAULTS, Settings
from dirlume.termgfx import Graphics

wait_for = v163.wait_for
tree = v163.tree


def test_version():
    assert __version__ == "2.0.0-a4"


# ---------------------------------------------------------------- detection
SSH = {"SSH_CONNECTION": "10.0.0.2 50000 10.0.0.1 22"}


@pytest.mark.parametrize("env,mode,ssh,kind", [
    ({}, "kitty", False, ""),                                                    # local, full terminal
    ({}, "braille", False, ""),                                                  # local, no graphics: no message
    ({"COLORTERM": "truecolor"}, "kitty", False, ""),
    (SSH, "braille", True, "colour"),                                            # (a) SSH, no COLORTERM
    ({**SSH, "COLORTERM": "truecolor"}, "braille", True, "graphics"),            # (b) SSH, truecolor, no graphics
    ({**SSH, "COLORTERM": "24bit"}, "braille", True, "graphics"),
    ({**SSH, "COLORTERM": "truecolor"}, "kitty", True, ""),                      # (c) DIRLUME_GRAPHICS=kitty + truecolor
    ({**SSH, "COLORTERM": "24bit"}, "sixel", True, ""),
    ({**SSH}, "kitty", True, "colour"),                                          # SSH, graphics but 256 colours
    ({"SSH_TTY": "/dev/ttys004"}, "braille", True, "colour"),                    # SSH_TTY alone counts
    ({"SSH_TTY": "  ", "SSH_CONNECTION": ""}, "braille", False, ""),             # blank values do not
])
def test_remote_detection_env_combinations(env, mode, ssh, kind):
    s = remote.detect(env, mode)
    assert s.ssh is ssh and s.kind == kind and s.remote is bool(kind)
    assert s.messages() == {"colour": (remote.WARNING, remote.WARNING_SHORT),
                            "graphics": (remote.NOTE, remote.NOTE_SHORT)}.get(kind, ())
    assert s.truecolor is (env.get("COLORTERM") in ("truecolor", "24bit"))


def test_warning_text_says_why_and_what_to_do():
    w = remote.WARNING
    for words in ("SSH", "full-colour", "limited palette", "3D", "locally", "Ollama", "LM Studio"):
        assert words in w
    assert w.lower().count("mount") == w.lower().count("pre-mounted")    # only a pre-mounted directory; no mounting
    assert "?" not in remote.WARNING_ASCII and remote.WARNING_ASCII.isascii()
    assert "full-colour" in remote.WARNING_SHORT and "limited colours" in remote.WARNING_SHORT
    for note in (remote.NOTE, remote.NOTE_SHORT):     # (b) never claims colour is lost
        assert "colour" not in note.lower() and "palette" not in note.lower()
        assert "Braille" in note and "3D" in note and "locally" in note
    for t in (remote.WARNING, remote.WARNING_SHORT, remote.NOTE, remote.NOTE_SHORT):
        assert "remote Ollama or LM Studio server" in t and "pre-mounted directory" in t and "install Dirlume locally" in t.replace("Install", "install")
        assert t.lower().count("mount") == t.lower().count("pre-mounted")
    assert all(t.isascii() for t in remote.Session(True, False, False).messages(ascii_only=True))


def test_utf8_detection():
    assert remote.utf8({}, "utf-8") and remote.utf8({}, "UTF8")
    assert not remote.utf8({}, "ascii") and not remote.utf8({}, "ANSI_X3.4-1968")
    assert remote.utf8({"LANG": "en_US.UTF-8"}) and not remote.utf8({"LANG": "C"})


def _ssh_env(monkeypatch, env):
    for k in ("SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT", "COLORTERM", "TERM", "TERM_PROGRAM", "KITTY_WINDOW_ID",
              "GHOSTTY_RESOURCES_DIR", "TMUX", "DIRLUME_GRAPHICS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def fresh_gfx():
    termgfx.reset()
    yield
    termgfx.reset()


def _app(root, graphics, monkeypatch, env):
    _ssh_env(monkeypatch, env)
    remote.force_truecolor()                            # as tui.run() does before the App exists
    app = v163.app_for(root)
    app.graphics = graphics
    app.session = remote.detect(graphics_mode=graphics.mode)
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("text_ok", [True, False])
async def test_3d_tab_over_ssh_has_no_question_marks(tree, monkeypatch, text_ok):
    from dirlume.view3d import View3D
    g = Graphics("braille", "over SSH", text_ok=text_ok)
    app = _app(tree, g, monkeypatch, SSH)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None and app.screen is app.main, 20)
        app.main.query_one("#tree").focus()
        await pilot.press("1")
        v = app.main.query_one(View3D)
        await wait_for(pilot, lambda: v.render_count > 0, 20)
        assert v.graphics is g and v.mode == "braille"
        canvas = str(v.query_one("#v3d-canvas").render())
        assert "?" not in canvas
        if text_ok:
            assert any("\u2800" <= ch <= "\u28ff" for ch in canvas)     # Braille fallback
        else:
            assert canvas == remote.NO_3D and canvas.isascii()


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(140, 45), (140, 40), (80, 24)])
@pytest.mark.parametrize("variant", ["colour", "graphics"])
async def test_status_pane_shows_persistent_warning_over_ssh(tree, monkeypatch, size, variant):
    env = SSH if variant == "colour" else {**SSH, "COLORTERM": "truecolor"}
    app = _app(tree, Graphics("braille", "over SSH"), monkeypatch, env)
    assert app.session.kind == variant
    async with app.run_test(size=size) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None, 20)
        await pilot.pause(0.6)
        box = app.main.query_one("#activity")
        txt = str(box.render())
        assert txt.startswith("⚠ SSH session")
        warn_text = " ".join(app._remote_rows(box, app.ws.ops.snapshot()))
        # the whole message, remote-server advice included, is visible (after the startup scan, at 80x24 too)
        assert "…" not in warn_text and "remote Ollama or LM Studio server" in warn_text, warn_text
        assert warn_text in (" ".join(t.split()) for t in app.session.messages())
        if variant == "colour":
            assert "full-colour" in warn_text
        else:
            assert "colour" not in warn_text.lower() and "Braille" in warn_text
        rows = txt.rstrip("\n").split("\n")
        assert len(rows) <= box.content_size.height                          # the pane keeps its height
        warn = app._remote_rows(box, app.ws.ops.snapshot())
        assert warn and rows[:len(warn)] == warn and all(len(r) <= box.content_size.width for r in warn)
        for _ in range(3):                                                     # persistent: still there later
            await pilot.pause(0.6)
        assert str(box.render()).startswith("⚠ SSH session")
        assert any("SSH session" in e.line() for e in app.ws.ops.tail(50))     # also in the log, once


@pytest.mark.asyncio
async def test_no_warning_locally(tree, monkeypatch):
    app = _app(tree, Graphics("braille", "not a terminal"), monkeypatch, {})
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.ws.tree is not None, 20)
        await pilot.pause(0.6)
        assert "SSH" not in str(app.main.query_one("#activity").render())


# ---------------------------------------------------------------- remote Ollama / LM Studio URLs
def test_settings_have_remote_urls_and_ollama_first(tmp_path, monkeypatch):
    assert DEFAULTS["llm"]["ollama_url"] == "" and DEFAULTS["llm"]["lmstudio_url"] == ""
    st = Settings()
    st.set("llm.ollama_url", "http://modelbox.local:11434")
    st.set("llm.lmstudio_url", "http://192.168.1.20:1234")
    st.save()
    st2 = Settings()
    assert st2.get("llm.ollama_url") == "http://modelbox.local:11434"
    srv = models.configured_servers(st2.get("llm"))
    assert srv == {"ollama": "http://modelbox.local:11434", "lmstudio": "http://192.168.1.20:1234"}
    seen: list = []

    def fetch(url, timeout=0):
        seen.append(url)
        raise urllib.error.URLError("refused")
    res = models.probe_all(srv, None, fetch=fetch)
    assert next(iter(res.servers)) == "ollama" and "modelbox.local" in res.servers["ollama"]


def test_llm_config_uses_remote_urls():
    cfg = LLMConfig.from_dict({"provider": "ollama", "model": "m", "ollama_url": "http://modelbox.local:11434"})
    assert cfg.base_url() == "http://modelbox.local:11434/v1"
    cfg = LLMConfig.from_dict({"provider": "lmstudio", "model": "m", "lmstudio_url": "http://modelbox.local:1234"})
    assert cfg.base_url() == "http://modelbox.local:1234/v1"
    assert LLMConfig.from_dict({"provider": "ollama", "model": "m"}).base_url().startswith("http://localhost:11434")
    with pytest.raises(LocalOnlyError):     # local-only still refuses an internet host
        LLMConfig.from_dict({"provider": "ollama", "model": "m", "ollama_url": "http://models.example.com:11434"}).base_url()


def _fetch(ollama: bool, lmstudio: bool, seen: list):
    def get(url):
        seen.append(url)
        if url.endswith("/api/tags") and ollama:
            return {"models": [{"name": "qwen3.5:9b"}]}
        if url.endswith("/v1/models") and ":1234" in url and lmstudio:
            return {"data": [{"id": "qwen3.5-9b"}]}
        raise urllib.error.URLError("refused")
    return get


def test_remote_ollama_first_lmstudio_never_probed_while_it_works(caplog):
    seen: list = []
    with caplog.at_level(logging.DEBUG, logger="dirlume"):
        assert modelpick.route("ollama", "http://modelbox.local:11434", _fetch(True, False, seen),
                               lmstudio="http://modelbox.local:1234") == ("ollama", "http://modelbox.local:11434")
    assert seen == ["http://modelbox.local:11434/api/tags"]
    assert all(r.levelno == logging.INFO for r in caplog.records)          # a missing LM Studio is never an error


def test_remote_lmstudio_is_the_fallback(caplog):
    with caplog.at_level(logging.DEBUG, logger="dirlume"):
        got = modelpick.route("ollama", "http://modelbox.local:11434", _fetch(False, True, []),
                              lmstudio="http://modelbox.local:1234")
    assert got == ("lmstudio", "http://modelbox.local:1234")
    assert all(r.levelno == logging.INFO for r in caplog.records)
    assert modelpick.route("lmstudio", "", _fetch(True, True, []), lmstudio="http://modelbox.local:1234") == \
        ("lmstudio", "http://modelbox.local:1234")


# ---------------------------------------------------------------- buttons: exactly 1.7.1's (3 rows, label + 4, focus bold)
@pytest.mark.asyncio
async def test_button_label_style_per_state_is_1_7_1(tree):
    from dirlume import layout
    from dirlume.tui import PlanHashDialog
    app = v163.app_for(tree)
    async with app.run_test(size=(140, 45)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main, 20)
        app.push_screen(PlanHashDialog("ab" * 32, str(tree), str(tree / "plan.sha256")))
        await pilot.pause(0.3)
        dlg = app.screen
        acc, edit, close = (dlg.query_one(f"#{i}", layout.Button) for i in ("accept", "edit", "cancel"))
        for b in (acc, edit, close):
            assert b.region.height == layout.BTN_H == 3                        # 1.7.1's three rows
            assert b.region.width == len(str(b.label)) + 4                     # 1.7.1: label + 1 cell each side + border
            assert str(b.styles.border_top[0]) == "round" and str(b.styles.border_bottom[0]) == "round"
        assert acc.has_focus and not acc.styles.text_style.bold                # 2.0.0-a3: focus = border only, no bold
        assert not edit.styles.text_style.bold and not close.styles.text_style.bold      # default: regular
        await pilot.hover(edit)
        await pilot.pause(0.1)
        assert edit.mouse_hover and not edit.styles.text_style.bold                     # hover: regular
        edit.disabled = True
        await pilot.pause(0.1)
        assert not edit.styles.text_style.bold                                          # disabled: regular
        bar = dlg.query_one(layout.ButtonRow)
        assert bar.styles.margin.top == 0 and bar.region.height == 3                    # no blank row round the bar
        # the menu bar: titles regular, only the open one bold (what the focus style mirrors)
        mb = app.main.query_one("MenuBar")
        t = mb.render()
        first = mb.spans[0][0]                                                           # past the brand
        assert not any("bold" in str(s.style) for s in t.spans if s.start >= first)


# ---------------------------------------------------------------- "no local model server" only when none answers
def _ollama_stub(chat_status: int):
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: dict | None = None) -> None:
            data = _json.dumps(body or {}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send(200, {"models": [{"name": "qwen3.5:9b"}]}) if self.path == "/api/tags" else self._send(404)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._send(404 if self.path == "/api/show" else chat_status, {"error": "stub"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_ollama_host_reachable_but_call_fails_logs_the_real_cause(monkeypatch, caplog):
    """Testing's stub (OLLAMA_HOST, 404 on /api/show): before the fix the ranking probed the default port, ignored
    OLLAMA_HOST and said "no local model server" although the picker listed that server."""
    from dirlume import modelpick
    from dirlume.llm import Client
    real = next(c.cell_contents for c in modelpick.installed.__closure__ or () if callable(c.cell_contents))
    monkeypatch.setattr(modelpick, "installed", real)   # conftest hides real servers; this test talks to its own stub
    srv = _ollama_stub(500)
    try:
        monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{srv.server_address[1]}")
        c = Client(LLMConfig(provider="ollama", model="qwen3.5:9b"))
        with caplog.at_level(logging.INFO, logger="dirlume"):
            assert c.model() == "qwen3.5:9b"
        assert c.cfg.base_url().startswith(f"http://127.0.0.1:{srv.server_address[1]}")   # talks to that server
        with pytest.raises(Exception) as exc:
            c.chat([{"role": "user", "content": "hi"}])
        assert "no local model server" not in str(exc.value) and "500" in str(exc.value)
        assert "no local model server" not in caplog.text
    finally:
        srv.shutdown()
        srv.server_close()


def test_no_local_model_server_only_when_nothing_answers(monkeypatch, caplog):
    import socket

    from dirlume.llm import Client
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                            # a closed port: nothing listens
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{port}")
    with caplog.at_level(logging.INFO, logger="dirlume"), pytest.raises(RuntimeError, match="no local model server"):
        Client(LLMConfig(provider="ollama", lmstudio_url=f"http://127.0.0.1:{port}")).model()
    assert "no local model server" in caplog.text


def test_no_model_server_warning_names_the_addresses_tried(monkeypatch):
    """Testing's FAIL 2: the warning named no address. It names Ollama's first, then LM Studio's, without the scheme so
    the whole line fits the Status pane at 80x24."""
    import socket

    from dirlume.llm import Client
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{port}")
    with pytest.raises(RuntimeError) as exc:
        Client(LLMConfig(provider="ollama", lmstudio_url=f"http://127.0.0.1:{port + 1}")).model()
    msg = str(exc.value)
    assert msg == f"no local model server (Ollama 127.0.0.1:{port}, LM Studio 127.0.0.1:{port + 1} unreachable); rules only"
    assert msg.index("Ollama") < msg.index("LM Studio") and "http" not in msg
    from dirlume import modelpick
    row = modelpick.tried_text()                         # the Status-pane row (LM Studio host shortened when needed)
    assert row.startswith(f"rules only: no Ollama 127.0.0.1:{port} or LM Studio ") and row.endswith(f":{port + 1}")
    assert modelpick.tried_text("http://192.168.1.20:11434", "http://192.168.1.21:1234") == \
        "rules only: no Ollama 192.168.1.20:11434 or LM Studio 192.168.1.21:1234"
    for o, lm in (("", ""), ("http://192.168.1.20:11434", "http://192.168.1.20:1234")):
        assert len(modelpick.tried_text(o, lm)) <= modelpick.STATUS_ROW


@pytest.mark.asyncio
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")   # a socket an earlier test left to gc
async def test_no_model_server_rows_fit_the_status_pane_at_80x24(tree, monkeypatch):
    """The no-server row is never cut at the right edge of the Status pane at 80x24 (no ellipsis)."""
    from textual.widgets import Static

    from dirlume import modelpick
    monkeypatch.setattr(modelpick, "LAST_TRIED", ("http://127.0.0.1:11434", "http://127.0.0.1:1234"))
    app = v163.app_for(tree)
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: app.screen is app.main and app.ws.tree is not None, 20)
        app.log_msg(f"[yellow]{modelpick.tried_text()}[/]")
        await pilot.pause(0.3)
        app._render_activity()
        await pilot.pause(0.1)
        box = app.main.query_one("#activity", Static)
        entry = next(e for e in reversed(app.ws.ops.tail(5)) if "rules only: no Ollama" in e.msg)
        row = "  " + entry.line()                         # exactly how _render_activity writes a log row
        assert len(row) <= box.content_region.width, (len(row), box.content_region.width)
        assert row.endswith("rules only: no Ollama 127.0.0.1:11434 or LM Studio :1234")


