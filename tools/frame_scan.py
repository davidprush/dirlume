#!/usr/bin/env python3
"""1.6.6: scan plain-text captures for broken frames.

  tools/frame_scan.py DIR [DIR ...]      -> one line per problem, exit 1 when any

Checks every row of every ``*.txt`` capture:
  * doubled frame: a rounded corner touching another corner or a vertical border in the same row (``╭╭``, ``╮╮``,
    ``│╯``, ``╰│`` …): two frames one column apart. 1.6.8: a corner just OUTSIDE a box side (``╮│`` where ``│`` is the
    left side of its box) is a box drawn over another — e.g. a dialog over a bordered button — not a doubled frame;
    a corner INSIDE touching its box side (a button flush against its dialog) still counts;
  * open box: a ``╭ … ╮`` top edge whose two sides both stop (no ``│``) before a ``╰ … ╯`` bottom edge, or the
    mirror for a bottom edge with no top. A side that keeps going while the other stops, or an edge cut by another
    box's border, is another box drawn on top (a dialog or menu over a pane), not an open box.
"""
from __future__ import annotations

import sys
from pathlib import Path

CORNERS = set("╭╮╰╯")
VERT = set("│")


def _at(rows: list[str], y: int, x: int) -> str:
    return rows[y][x] if 0 <= y < len(rows) and 0 <= x < len(rows[y]) else " "


def _side(rows: list[str], y: int, x: int) -> str:
    """Whether the vertical border at (y, x) is the "left" or "right" side of its box (walk up to its top corner;
    "" when the line is cut by something else)."""
    for yy in range(y - 1, -1, -1):
        c = _at(rows, yy, x)
        if c in "│├┤":
            continue
        return {"╭": "left", "┌": "left", "╮": "right", "┐": "right"}.get(c, "")
    return ""


def _bottom(rows: list[str], y: int, x: int) -> int:
    """For a top corner at (y, x), the row where its side ends (-1 for a bottom corner or a cut side)."""
    if _at(rows, y, x) not in "╭╮":
        return -1
    for yy in range(y + 1, len(rows)):
        c = _at(rows, yy, x)
        if c in "│├┤":
            continue
        return yy if c in "╰╯" else -1
    return -1


def _doubled(rows: list[str]) -> list[str]:
    out = []
    for y, row in enumerate(rows):
        for x in range(len(row) - 1):
            a, b = row[x], row[x + 1]
            bad = (a in CORNERS and (b in CORNERS or b in VERT)) or (a in VERT and b in CORNERS)
            # 1.6.8: a corner next to a vertical line counts only when the corner is INSIDE that line's box. Outside
            # ("left" side with the corner to its left) is a box drawn over another; a line that never reaches a box
            # corner ("") is content such as tree guides, not a frame.
            if bad and a in CORNERS and b in VERT and _side(rows, y, x + 1) != "right":
                bad = False
            if bad and a in VERT and b in CORNERS and _side(rows, y, x) != "left":
                bad = False
            if bad and a + b in ("╮╭", "╯╰") and _bottom(rows, y, x) != _bottom(rows, y, x + 1):
                bad = False     # 1.6.8: two boxes of different heights touching at a corner: a menu dropped over a pane
            if bad:
                out.append(f"doubled frame {a + b!r} at row {y + 1} col {x + 1}")
    return out


def _edge_end(row: str, x: int, corner: str) -> int | None:
    """From a left corner at x, the column of the matching right corner on the same row (None when the row is cut)."""
    for j in range(x + 1, len(row)):
        if row[j] == corner:
            return j
        if row[j] in CORNERS or row[j] in VERT:
            return None
    return None


def _open(rows: list[str]) -> list[str]:
    out = []
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch not in "╭╰":
                continue
            down = ch == "╭"
            right = _edge_end(row, x, "╮" if down else "╯")
            if right is None:
                continue
            want_l, want_r = ("╰", "╯") if down else ("╭", "╮")
            yy = y + (1 if down else -1)
            while True:
                lc, rc = _at(rows, yy, x), _at(rows, yy, right)
                if lc == want_l and rc == want_r:
                    break                                   # closed
                if lc in VERT or rc in VERT:
                    if lc in VERT and rc in VERT:
                        yy += 1 if down else -1
                        continue
                    break                                   # one side covered by another box: not judged
                same = (lc, rc) == (("╭", "╮") if down else ("╰", "╯"))     # a new box starts right where this one should close
                frame = set("╭╮╰╯─━")
                if not same and (lc in frame or rc in frame):
                    break                                   # another box (a menu) drawn over this edge: not judged
                out.append(f"open box {'top' if down else 'bottom'} edge at row {y + 1} cols {x + 1}-{right + 1}")
                break
    return out


def scan_text(text: str) -> list[str]:
    rows = text.splitlines()
    return _doubled(rows) + _open(rows)


def main(argv: list[str]) -> int:
    bad = 0
    files = sorted(p for d in argv for p in Path(d).glob("*.txt") if p.name not in ("dialog-rows.txt", "menu-widths.txt"))
    for p in files:
        for problem in scan_text(p.read_text()):
            print(f"{p.name}: {problem}")
            bad += 1
    print(f"frame scan: {len(files)} captures, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
