"""Synthetic UI interaction benchmark (no user files/settings).

Run: python tools/ui_bench.py 1000 10000
Includes fixed Pilot pauses; reports real fill CPU time/counts separately.
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from textual.widgets import DataTable

from dirlume.scan import ScanConfig
from dirlume.settings import Settings
from dirlume.termgfx import Graphics
from dirlume.testtree import make_tree
from dirlume.tui import DirlumeApp
from dirlume.workspace import Workspace


async def run(n):
    with tempfile.TemporaryDirectory(prefix="dl-ui-bench-") as b:
        base = Path(b)
        os.environ.update(XDG_CONFIG_HOME=str(base / "cfg"), XDG_CACHE_HOME=str(base / "cache"), OLLAMA_HOST="127.0.0.1:9")
        ws = Workspace(make_tree(base / "tree", n), scan_config=ScanConfig(extract_content=False))
        ws.scan()
        ws.propose()
        st = Settings()
        st.set("model_chosen", True)
        st.set("view.strategies_after_scan", False)
        app = DirlumeApp(ws, settings=st, graphics=Graphics("braille", "benchmark", None, (10, 20)))
        counts = defaultdict(int)
        costs = defaultdict(float)
        for name in ["fill_tree", "fill_graph", "fill_3d", "fill_compare", "fill_preview", "fill_strategies", "fill_insights", "_children"]:
            fn = getattr(app, name)

            def wrapped(*a, _fn=fn, _name=name, **kw):
                t = time.perf_counter()
                counts[_name] += 1
                try:
                    return _fn(*a, **kw)
                finally:
                    costs[_name] += time.perf_counter() - t

            setattr(app, name, wrapped)
        async with app.run_test(size=(160, 48)) as pilot:
            await pilot.pause(0.4)
            counts.clear()
            costs.clear()
            start = time.perf_counter()
            for sid in ["chrono", "type", "flatten", "para"]:
                app._use_strategy(sid, rebuild=False)
                await pilot.pause(0.05)
            switch = time.perf_counter() - start
            switches = dict(counts)
            switch_costs = dict(costs)
            counts.clear()
            costs.clear()
            start = time.perf_counter()
            for tab in ["tab-strategies", "tab-compare", "tab-graph", "tab-3d"] * 3:
                app.action_tab(tab)
                await pilot.pause(0.05)
            tabs = time.perf_counter() - start
            table = app.main.query_one("#strategies", DataTable)
            app.action_tab("tab-strategies")
            await pilot.pause(0.1)
            table.focus()
            idx = next(i for i, s in enumerate(ws.strategies) if s.id == "flatten")
            table.move_cursor(row=idx)
            await pilot.pause(0.2)
            cursor_before = table.cursor_row
            app.refresh_all()
            await pilot.pause(0.2)
            print(
                json.dumps(
                    dict(
                        files=len(ws.tree.files),
                        switch_4_s=round(switch, 4),
                        switch_calls=switches,
                        switch_costs={k: round(v, 4) for k, v in switch_costs.items()},
                        tabs_12_s=round(tabs, 4),
                        tab_calls=dict(counts),
                        cursor_wanted=idx,
                        cursor_before=cursor_before,
                        cursor_after=table.cursor_row,
                        active=ws.strategy_id_of(ws.get()),
                    )
                ),
                flush=True,
            )


for n in map(int, sys.argv[1:]):
    asyncio.run(run(n))
