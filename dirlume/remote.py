"""1.7.2: remote-session detection (Dirlume running over SSH).

Over SSH the terminal's full-colour setting (``COLORTERM=truecolor``) is usually not forwarded and the Kitty graphics
protocol rarely survives the hop, so the TUI falls back to a limited palette and the 3D tab cannot show pixel images.
``detect()`` reads only the environment (and, optionally, the graphics mode already found by ``termgfx``); it never
probes the terminal and never mounts or touches anything remote. 1.7.3: no part of Dirlume queries the terminal."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass

TRUECOLOR = ("truecolor", "24bit")
PIXEL_MODES = ("kitty", "sixel")

WARNING = ("⚠ SSH session: the look differs from local use. SSH doesn't forward the terminal's full-colour setting, "
           "so the TUI falls back to a limited palette and the 3D graphics may not render. For the full look, install "
           "Dirlume locally and point it at a remote Ollama or LM Studio server, or at a pre-mounted directory "
           "(README: Full fidelity over SSH).")
# narrow panes (80 columns) get the same message in fewer words, so the advice is never cut
WARNING_SHORT = ("⚠ SSH session: limited colours (full-colour setting not forwarded); 3D may not render. Install "
                 "Dirlume locally; point it at a remote Ollama or LM Studio server, or a pre-mounted directory.")
# SSH with confirmed full colour but unconfirmed Kitty graphics: a note that does not claim colour is lost
NOTE = ("⚠ SSH session: 3D graphics weren't confirmed in this terminal, so the 3D tab uses Braille. For the full "
        "experience, install Dirlume locally and point it at a remote Ollama or LM Studio server, or at a pre-mounted "
        "directory (README: Full fidelity over SSH).")
NOTE_SHORT = ("⚠ SSH session: 3D graphics not confirmed, so the 3D tab uses Braille. Install Dirlume locally; "
              "point it at a remote Ollama or LM Studio server, or a pre-mounted directory.")
WARNING_ASCII = WARNING.replace("⚠", "!")

NO_3D = ("3D graph not shown: this SSH session has no terminal graphics and no Unicode Braille. "
         "Run Dirlume locally (pointed at a remote Ollama or LM Studio server) to see the 3D graph.")


def is_ssh(env: Mapping[str, str] | None = None) -> bool:
    e = os.environ if env is None else env
    return bool((e.get("SSH_CONNECTION") or "").strip() or (e.get("SSH_TTY") or "").strip())


KITTY_TERMS = ("xterm-ghostty", "xterm-kitty")


def kitty_env(env: Mapping[str, str] | None = None) -> bool:
    """1.7.3: the environment names a Kitty-graphics (and 24-bit colour) terminal: TERM xterm-ghostty / xterm-kitty,
    TERM_PROGRAM ghostty, or KITTY_WINDOW_ID set. Nothing is asked of the terminal."""
    e = os.environ if env is None else env
    return ((e.get("TERM") or "").strip().lower() in KITTY_TERMS
            or (e.get("TERM_PROGRAM") or "").strip().lower() == "ghostty"
            or bool((e.get("KITTY_WINDOW_ID") or "").strip()))


def truecolor(env: Mapping[str, str] | None = None) -> bool:
    """24-bit colour from the environment: COLORTERM truecolor / 24bit, a TERM naming ``direct`` or ``truecolor``, or a
    Kitty-graphics terminal (``kitty_env``)."""
    e = os.environ if env is None else env
    term = (e.get("TERM") or "").strip().lower()
    return ((e.get("COLORTERM") or "").strip().lower() in TRUECOLOR or "direct" in term or "truecolor" in term
            or kitty_env(e))


def utf8(env: Mapping[str, str] | None = None, encoding: str | None = None) -> bool:
    """Whether Braille / box-drawing characters reach the terminal intact: the output encoding is UTF-8, or (no
    stream given) the locale variables name UTF-8. Python's UTF-8 mode coerces a C locale, so the stream wins."""
    e = os.environ if env is None else env
    if encoding is None and env is None:
        encoding = getattr(sys.__stdout__, "encoding", None) if sys.__stdout__ else None
    if encoding:
        return encoding.replace("-", "").replace("_", "").lower() == "utf8"
    loc = e.get("LC_ALL") or e.get("LC_CTYPE") or e.get("LANG") or ""
    return "utf-8" in loc.lower() or "utf8" in loc.lower()


@dataclass(frozen=True)
class Session:
    ssh: bool
    truecolor: bool
    pixels: bool            # Kitty / Sixel graphics available (termgfx found one)

    @property
    def degraded(self) -> bool:
        return not self.truecolor or not self.pixels

    @property
    def kind(self) -> str:
        """1.7.2 fix 1: ``colour`` (SSH without truecolor: ``WARNING``), ``graphics`` (SSH with truecolor but no
        Kitty/Sixel: ``NOTE``, colour is fine) or "" (local, or nothing degraded: no message)."""
        if not self.ssh:
            return ""
        if not self.truecolor:
            return "colour"
        return "" if self.pixels else "graphics"

    @property
    def remote(self) -> bool:
        """Over SSH with a degraded terminal: the Status pane shows ``messages()`` for the whole session."""
        return bool(self.kind)

    def messages(self, ascii_only: bool = False) -> tuple[str, ...]:
        """The Status-pane message for this session, long form first, then the compact form for narrow panes."""
        texts = {"colour": (WARNING, WARNING_SHORT), "graphics": (NOTE, NOTE_SHORT)}.get(self.kind, ())
        return tuple(t.replace("⚠", "!") for t in texts) if ascii_only else texts


def detect(env: Mapping[str, str] | None = None, graphics_mode: str | None = None) -> Session:
    return Session(ssh=is_ssh(env), truecolor=truecolor(env), pixels=(graphics_mode or "").lower() in PIXEL_MODES)


def force_truecolor(env: dict | None = None) -> bool:
    """1.7.3: when the environment says 24-bit colour (``truecolor``) but ``COLORTERM`` does not, set
    ``COLORTERM=truecolor`` in this process before the App (and its console) is created, so Textual renders true
    colour. Returns whether truecolor is in force; nothing changes otherwise."""
    e = os.environ if env is None else env
    if not truecolor(e):
        return False
    if (e.get("COLORTERM") or "").strip().lower() not in TRUECOLOR:
        e["COLORTERM"] = "truecolor"
    return True
