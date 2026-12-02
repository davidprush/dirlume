#!/usr/bin/env python3
"""1.6.8 self-review: open every menu on a synthetic tree (no folder, scanned, with a reviewed plan) and check that
every item either runs (its action exists and raises nothing) or is disabled WITH a reason shown in the menu footer.

  tools/self_review.py [OUT.txt]       -> one line per item and a summary; exit 1 on any problem
Synthetic data only; everything runs in a temporary HOME / XDG directory."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="dirlume-selfreview-"))
for k in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
    os.environ[k] = str(TMP / k.lower())
os.environ.setdefault("OLLAMA_URL", "http://127.0.0.1:9")
os.environ["DIRLUME_SWAP_PROBE"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tui_capture  # noqa: E402

SKIP = {"quit", "web", "watch", "open", "save", "export"}     # leave the app / open a browser / need a path typed


async def review(out: list[str]) -> int:
    from dirlume.tidy import TidyConfig, tidy_scan
    tree = tui_capture.make_tree(TMP / "tree")
    problems = 0
    for stage in ("scanned", "plan"):
        if stage == "plan":
            plan = tidy_scan(tree, TidyConfig())
            plan.accept_all()
            plan.save()
        app = tui_capture.new_app(tree, "github-dark")
        async with app.run_test(size=(140, 45)) as pilot:
            await tui_capture.wait_for(pilot, lambda a=app: a.ws.tree is not None and a.screen is a.main)
            await pilot.pause(0.5)
            for menu in app._menus():
                for it in menu.items():
                    if it.is_separator:
                        continue
                    name = f"[{stage}] {menu.title} ▸ {it.label}"
                    on = it.enabled is None or it.enabled()
                    act = it.action.split("(")[0]
                    if not on:
                        why = it.why or app.menu_disabled_reason(it)
                        ok = bool(why)
                        out.append(f"{'ok ' if ok else 'BAD'} disabled  {name} — {why or 'NO REASON'}")
                        problems += not ok
                        continue
                    if not act or act.startswith("__"):
                        out.append(f"ok  submenu   {name}")
                        continue
                    if not hasattr(app, f"action_{act}"):
                        out.append(f"BAD missing   {name} — no action_{act}")
                        problems += 1
                        continue
                    if act in SKIP:
                        out.append(f"ok  exists    {name} (not run: {act})")
                        continue
                    errs = app.ws.ops.errors
                    try:
                        await app.run_action(it.action)
                        await pilot.pause(0.3)
                    except Exception as exc:          # an action that raises is a problem
                        out.append(f"BAD raised    {name} — {exc!r}")
                        problems += 1
                        continue
                    for _ in range(4):
                        if app.screen is app.main:
                            break
                        await pilot.press("escape")
                        await pilot.pause(0.2)
                    bad = app.ws.ops.errors > errs
                    out.append(f"{'BAD' if bad else 'ok '} ran       {name}" + (" — logged an error" if bad else ""))
                    problems += bad
                    if app.screen is not app.main:
                        out.append(f"BAD stuck     {name} — a screen did not close")
                        problems += 1
                        while app.screen is not app.main:
                            app.pop_screen()
    return problems


def main(argv: list[str]) -> int:
    out: list[str] = []
    problems = asyncio.run(review(out))
    kinds = {k: sum(1 for x in out if x[4:14].strip() == k) for k in ("ran", "exists", "submenu", "disabled", "missing", "raised", "stuck")}
    summary = (f"self-review: {len(out)} menu items checked · ran {kinds['ran']} · exist (not run) {kinds['exists']} · "
               f"submenus {kinds['submenu']} · disabled with a reason {kinds['disabled']} · problems {problems}")
    text = "\n".join([*out, summary]) + "\n"
    if len(argv) > 1:
        Path(argv[1]).write_text(text, encoding="utf-8")
    print(summary)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
