#!/usr/bin/env python3
"""1.6.7: a synthetic leading-date tree (every date shape Dirlume knows, plus identical copies whose names start with a
date) and, optionally, a "stale" tidy plan like the ones 1.6.6 saved: accepted identical-copy moves that keep a
leading-date name, so Finalise + hash fails until the problem rows are fixed.

  tools/leading_date_tree.py ROOT                 # the tree only (20 synthetic files)
  tools/leading_date_tree.py ROOT --stale-plan    # + ROOT/.dirlume/review/plan.json with 1.6.6's problem rows

Synthetic names and bodies only."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]

FILES: dict[str, str] = {
    "Notes/2024-03-01 Kickoff Notes.md": "a", "Notes/20240302 Standup.md": "b", "Notes/2024_03_03 Retro Notes.md": "c",
    "Notes/2024.03.04 Plan.md": "d", "Notes/04-03-2024 Board Minutes.md": "e", "Notes/03-05-2024 Budget Review.md": "f",
    "Notes/06.03.2024 Weekly Sync.md": "g", "Notes/2024-03 Monthly Report.md": "h",
    "Shots/2024-03-07 10.22.11 Whiteboard.png": "i", "Shots/2024-03-08 at 10.22.11 Sketch.png": "j",
    "Shots/20240309_101112 Garden.jpg": "k", "Shots/IMG_20240310 Beach Day.jpg": "l", "Shots/IMG_20240311_101112.jpg": "m",
    "Docs/2024-03-12   Spaced   Out.txt": "n", "Docs/2024-03-13__under__score.txt": "o", "Docs/2024-03-14--dash--name.txt": "p",
    # identical copies whose names start with a date: 1.6.6 moved them to _Duplicates under the unchanged name
    "Docs/2024-03-15 Shared Agenda.txt": "same agenda body", "Archive/2024-03-15 Shared Agenda.txt": "same agenda body",
    "Archive/2024-03-16 Copy Two.txt": "dup two body", "Other/2024-03-16 Copy Two (1).txt": "dup two body",
}


def make_tree(root: Path) -> Path:
    for rel, body in FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return root


def stale_plan(root: Path) -> int:
    """Tidy-scan ``root``, accept everything, then put back 1.6.6's leading-date names on the identical-copy moves (what
    a plan saved by 1.6.6 holds) and save it. Returns the number of problem rows."""
    sys.path.insert(0, str(HERE))
    from dirlume.tidy import TidyConfig, tidy_scan
    plan = tidy_scan(root, TidyConfig(move_dates=True))
    plan.accept_all()
    try:
        from dirlume.tidyname import leading_date
    except ImportError:          # running on 1.6.6 itself: its own plan already has the problem rows
        plan.save()
        return sum(1 for it in plan.items if it.status == "accepted" and plan.name_problems(it, it.name))
    n = 0
    for it in plan.items:
        base = Path(it.src).name
        if it.change == "identical" and not it.deletes and leading_date(Path(base).stem) and it.name != base:
            it.name = base
            n += 1
    plan.save()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--stale-plan", action="store_true")
    a = ap.parse_args()
    root = make_tree(Path(a.root))
    msg = f"{len(FILES)} files"
    if a.stale_plan:
        msg += f", stale plan with {stale_plan(root)} problem rows"
    print(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
