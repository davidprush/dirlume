#!/usr/bin/env python3
"""Benchmarks on generated trees: scan (cold / incremental / cached), proposals, every algorithm,
duplicates, search, apply + undo. Usage: bench.py [sizes...] [--json out.json]"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dirlume import apply as applymod
from dirlume.proposal import Spec
from dirlume.testtree import make_tree
from dirlume.workspace import Workspace


def t(fn):
    s = time.perf_counter()
    r = fn()
    return round(time.perf_counter() - s, 3), r


def bench(n: int) -> dict:
    base = Path(tempfile.mkdtemp(prefix="dlbench-"))
    os.environ["XDG_CACHE_HOME"] = str(base / "cache")
    root = make_tree(base / "tree", n)
    out: dict = {"files": n}
    ws = Workspace(root)
    out["scan_cold"], _ = t(ws.scan)
    out["files_found"] = len(ws.tree.files)
    out["scan_incremental"], _ = t(ws.scan)
    out["scan_cached_new_session"], _ = t(Workspace(root).scan)
    out["propose_defaults"], _ = t(ws.propose)  # 11 default specs including flatten
    def _switches():
        for sid in ("type", "chrono", "flatten", "para"):
            ws.select_strategy(sid)
    out["select_strategy_x4"], _ = t(_switches)
    for algo in ("@tfidf", "@agglomerative", "@date"):
        out[algo], _ = t(lambda a=algo: ws.add_proposal(a))
    out["strategies"], _ = t(ws.rank_strategies)
    out["duplicates"], g = t(ws.find_dupes)
    out["dup_groups"] = len(g)
    out["search"], _ = t(lambda: ws.search("ext:pdf invoice"))
    ws.propose([Spec.parse("para")])
    out["apply_in_place"], _ = t(lambda: applymod.apply_in_place(ws.tree, ws.get()))
    out["undo"], _ = t(lambda: applymod.undo(root))
    shutil.rmtree(base, ignore_errors=True)
    return out


if __name__ == "__main__":
    sizes = [int(a) for a in sys.argv[1:] if a.isdigit()] or [1000, 10000]
    res = []
    for n in sizes:
        res.append(bench(n))
        print(json.dumps(res[-1]), flush=True)
    if "--json" in sys.argv:
        Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(res, indent=1))
