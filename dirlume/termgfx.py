"""Terminal graphics detection for the 3D view.

1.7.3: environment only — Dirlume never queries the terminal (no Kitty ``a=q`` probe, no DA, DECRQSS, XTGETTCAP or
cell-size report), so no terminal reply can ever reach the app as keystrokes. Order: the DIRLUME_GRAPHICS env var
(auto | kitty | sixel | braille); then, for "auto", Kitty graphics when ``remote.kitty_env()`` sees the terminal
(TERM=xterm-ghostty / xterm-kitty, TERM_PROGRAM=ghostty, KITTY_WINDOW_ID set) and the output is a terminal outside
tmux/screen; anything else uses the Braille renderer, which is pure text and SSH-safe. textual-image's own probe is
pre-empted (``_preset``) so importing it sends nothing; the cell size in pixels comes from the tty's window size
(TIOCGWINSZ, a kernel call, not a terminal query) or 10x20. Over SSH, when the output is not UTF-8 (Braille itself
would turn into '?'), ``text_ok`` is False and the 3D tab shows a short message instead.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from . import remote


@dataclass
class Graphics:
    mode: str                 # "kitty" | "sixel" | "braille"
    reason: str
    widget: type | None = None
    cell: tuple[int, int] = (10, 20)
    text_ok: bool = True      # 1.7.2: Braille characters reach the terminal (False: the 3D tab shows a message)

    @property
    def pixels(self) -> bool:
        return self.widget is not None


_CACHE: Graphics | None = None

DEFAULT_CELL = (10, 20)
KITTY_HINTS = ("KITTY_WINDOW_ID", "GHOSTTY_RESOURCES_DIR")


def _winsize_cell() -> tuple[int, int]:
    """Cell size in pixels from the tty's window size (TIOCGWINSZ; no bytes are written), else ``DEFAULT_CELL``."""
    try:
        import fcntl
        import struct
        import termios
        fd = sys.__stdout__.fileno() if sys.__stdout__ else -1
        rows, cols, xpx, ypx = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        if rows and cols and xpx and ypx:
            return max(1, xpx // cols), max(1, ypx // rows)
    except Exception:
        pass
    return DEFAULT_CELL


def _preset(tgp: bool, sixel: bool, cell: tuple[int, int]) -> None:
    """Tell textual-image what the terminal can do, so it never probes (it would write ``ESC _G…a=q``, ``ESC [16t``
    and ``ESC [c`` to the terminal on import)."""
    try:
        from textual_image import _terminal as tit
        tit.probe_terminal._result = tit.TerminalCapabilities(  # type: ignore[attr-defined]
            tit.CellSize(*cell), sixel=sixel, tgp=tgp)
    except Exception:
        pass


def _hints(env=None) -> str:
    e = os.environ if env is None else env
    h = [k for k in KITTY_HINTS if e.get(k)]
    if e.get("TERM", "") == "xterm-kitty":
        h.append("TERM=xterm-kitty")
    if e.get("TERM_PROGRAM"):
        h.append(f"TERM_PROGRAM={e['TERM_PROGRAM']}")
    return ", ".join(h)


def _stdout_tty() -> bool:
    return bool(sys.__stdout__ and sys.__stdout__.isatty())


def _widgets(want: str, cell: tuple[int, int], reason: str, text_ok: bool = True) -> Graphics:
    try:
        import PIL
        del PIL
        from textual_image.widget import SixelImage, TGPImage
    except Exception as exc:  # textual-image or Pillow missing
        return Graphics("braille", f"graphics libraries unavailable ({type(exc).__name__}) - pip install textual-image Pillow",
                        text_ok=text_ok)
    if want == "sixel":
        return Graphics("sixel", reason, SixelImage, cell, text_ok=text_ok)
    return Graphics("kitty", reason, TGPImage, cell, text_ok=text_ok)


def detect(force: str | None = None) -> Graphics:
    global _CACHE
    want = (force or os.environ.get("DIRLUME_GRAPHICS", "auto")).strip().lower()
    if _CACHE is not None and force is None:
        return _CACHE
    ssh = remote.is_ssh()
    text_ok = remote.utf8() if ssh else True
    where = "over SSH: " if ssh else ""
    cell = _winsize_cell() if _stdout_tty() else DEFAULT_CELL
    kitty = remote.kitty_env()
    if want in ("kitty", "tgp", "sixel"):
        _preset(tgp=want != "sixel", sixel=want == "sixel", cell=cell)
        _CACHE = _widgets(want, cell, "forced by DIRLUME_GRAPHICS", text_ok)
        return _CACHE
    _preset(tgp=False, sixel=False, cell=cell)          # nothing below (or later) may probe the terminal
    if want == "braille":
        _CACHE = Graphics("braille", "forced by DIRLUME_GRAPHICS=braille", text_ok=text_ok)
    elif not _stdout_tty():
        _CACHE = Graphics("braille", where + "not a terminal", text_ok=text_ok)
    elif os.environ.get("TMUX") or os.environ.get("TERM", "").startswith(("screen", "tmux")):
        _CACHE = Graphics("braille", where + "inside tmux/screen (graphics are not passed through); set DIRLUME_GRAPHICS to "
                          "override", text_ok=text_ok)
    elif kitty:
        _preset(tgp=True, sixel=False, cell=cell)
        _CACHE = _widgets("kitty", cell, where + f"Kitty-graphics terminal ({_hints()})", text_ok)
    else:
        _CACHE = Graphics("braille", where + "no Kitty-graphics terminal in the environment (TERM / TERM_PROGRAM / "
                          "KITTY_WINDOW_ID); set DIRLUME_GRAPHICS=kitty|sixel to override"
                          + ("" if text_ok else "; output is not UTF-8, 3D shows a message"), text_ok=text_ok)
    return _CACHE


def reset() -> None:
    global _CACHE
    _CACHE = None
