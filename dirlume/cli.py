"""Command line: `dirlume` (TUI) plus headless subcommands.

tui scan propose apply undo recover serve dump render methods themes models naming
dupes report stats search watch rules settings demo-tree
1.2: deep-scan review plan-hash apply-plan sb-para (local-only AI, hashed review plan, Second Brain hand-off)
1.3: tidy (structure kept, bad names only — the recommended path) · swap-protection (settings for every model run)
1.4: partition (large folders in small, resumable parts) · tidy --part · AI stray suggestions (--stray-method embed)
2.0.0-a1: index (content-hash SQLite index of a folder; counts only, no extraction, no models)
2.0.0-a2: rules-first (organize simulate + czkawka_cli exact duplicates -> pending plan items; nothing moves)
2.0.0-a3: App Design Template 1.0 look (HUDdy default, unified GitHub Dark); no behaviour changes
2.0.0-a4: HUDdy Soft Contrast (template 1.1): softer HUDdy tokens, dark text on solid accent selections"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__, models, naming, sysinfo, themes
from . import apply as applymod
from . import review as reviewmod
from .llm import LOCAL_PROVIDERS, LLMConfig
from .memguard import SWAP_STOP_EXIT, SwapStop
from .methods import METHODS
from .paths import check_path
from .proposal import Spec
from .scan import DEFAULT_SKIP_DIRS, ScanConfig, format_bytes
from .settings import Settings
from .userrules import EXAMPLE_RULES, Rule
from .workspace import ALGORITHMS, Workspace

SUBCOMMANDS = {"tui", "scan", "propose", "apply", "undo", "recover", "serve", "dump", "methods", "themes", "render",
               "models", "naming", "dupes", "report", "stats", "search", "watch", "rules", "settings", "demo-tree",
               "deep-scan", "review", "plan-hash", "apply-plan", "sb-para", "handoff", "tidy", "swap-protection", "partition",
               "index", "rules-first"}


def _settings() -> Settings:
    st = Settings()
    from . import memguard
    memguard.configure_from_settings(st)   # 1.3: swap protection (settings swap.*) for every model request
    return st


def _scan_config(a, st: Settings | None = None) -> ScanConfig:
    cfg = ScanConfig()
    if st is not None:
        cfg.ignore = list(st.get("scan.ignore", []) or [])
        cfg.workers = int(st.get("scan.workers", 0) or 0)
        cfg.cache = bool(st.get("scan.cache", True))
    if getattr(a, "max_files", None):
        cfg.max_files = a.max_files
    if getattr(a, "include_hidden", False):
        cfg.include_hidden = True
    if getattr(a, "skip", None):
        cfg.skip_dirs += a.skip
    if getattr(a, "no_default_skips", False):
        cfg.skip_dirs = list(a.skip or [])
    if getattr(a, "no_content", False):
        cfg.extract_content = False
    if getattr(a, "ignore", None):
        cfg.ignore += a.ignore
    if getattr(a, "workers", None) is not None:
        cfg.workers = a.workers
    if getattr(a, "no_cache", False):
        cfg.cache = False
    return cfg


def _llm(a, st: Settings | None = None) -> LLMConfig:
    prov = getattr(a, "llm", None)
    if prov is None and st is not None and getattr(a, "saved_model", False):
        cfg = LLMConfig.from_dict(st.get("llm"))
    else:
        cfg = LLMConfig(provider=prov or "rules", endpoint=getattr(a, "endpoint", "") or "",
                        model=getattr(a, "model", "") or "", api_key_env=getattr(a, "api_key_env", "") or "")
    if cfg.active:
        cfg.base_url()  # local-only: refuse a remote endpoint before anything is scanned or sent
    return cfg


def _naming(a, st: Settings) -> tuple[naming.NamingConvention, bool]:
    saved = dict(st.get("naming") or {})
    auto = bool(saved.pop("auto", True))
    conv = naming.NamingConvention.from_dict(saved)
    if getattr(a, "naming", None):
        old = conv
        conv = naming.preset(a.naming)
        conv.version_format, conv.target_os = old.version_format, old.target_os
        auto = False
    if getattr(a, "template", None):
        conv.template, conv.preset, auto = a.template, "custom", False
    if getattr(a, "version_format", None):
        conv.version_format = a.version_format
    if getattr(a, "target_os", None):
        conv.target_os = a.target_os
    if getattr(a, "case", None):
        conv.case = a.case
        if conv.preset in naming.PRESETS and naming.preset(conv.preset).case != a.case:
            conv.preset, auto = "custom", False
    conv.validate()
    return conv, auto


def configure(ws: Workspace, a, st: Settings) -> Workspace:
    """Apply saved settings, then command-line flags, to a workspace."""
    ws.naming, ws.naming_auto = _naming(a, st)
    algo = getattr(a, "algorithm", None) or st.get("algorithm", "hybrid")
    ws.algorithm = algo if algo in ALGORITHMS else "hybrid"
    ws.cluster_k = getattr(a, "clusters", None) or int(st.get("cluster.k", 0) or 0)
    ws.embed_model = getattr(a, "embed_model", None) or st.get("cluster.embed_model", "")
    rules = st.get("rules", []) or []
    if getattr(a, "rules", None):
        rules = json.loads(Path(a.rules).expanduser().read_text(encoding="utf-8"))
        if not isinstance(rules, list):
            raise ValueError("--rules must be a JSON list of rules")
    ws.user_rules = [Rule.from_dict(r) for r in rules]
    if not ws.theme:
        ws.theme = themes.get(getattr(a, "theme", None) or st.get("theme")).id
    return ws


def _workspace(a) -> Workspace:
    st = _settings()
    if getattr(a, "session", None) and Path(a.session).exists():
        ws = Workspace.load(a.session)
        if not getattr(a, "root", None) or Path(a.root).resolve() == Path(ws.root):
            return configure(ws, a, st) if any(getattr(a, k, None) for k in ("naming", "template", "algorithm", "rules")) else ws
    ws = Workspace(a.root, _scan_config(a, st), _llm(a, st))
    configure(ws, a, st)
    ws.scan()
    if ws.llm.active:
        for e in ws.analyse_llm():
            print(f"warning: {e}", file=sys.stderr)
        ws.set_algorithm(ws.algorithm)
    return ws


def _resolve(ws: Workspace, ref: str | None) -> str | None:
    """A proposal id, or a 1-based index into the list (ids always start with a letter)."""
    if not ref or ref == "current" or any(p.id == ref for p in ws.proposals):
        return ref
    if ref.isdigit() and 1 <= int(ref) <= len(ws.proposals):
        return ws.proposals[int(ref) - 1].id
    raise KeyError(f"no proposal {ref!r}; use an id or 1..{len(ws.proposals)}")


def _specs(a) -> list[Spec] | None:
    return [Spec.parse(s) for s in a.method if not s.startswith("@")] if getattr(a, "method", None) else None


def _propose(ws: Workspace, a) -> None:
    specs = _specs(a)
    if specs == []:  # only clustering algorithms were requested
        ws.proposals = []
    else:
        ws.propose(specs)
    for s in getattr(a, "method", None) or []:
        if s.startswith("@"):
            ws.add_proposal(s)


def _save(ws: Workspace, a) -> None:
    if getattr(a, "session", None):
        ws.save(a.session)
        print(f"Session saved: {a.session}")


def cmd_scan(a) -> int:
    ws = _workspace(a)
    print(ws.tree.note)
    sc = ws.tree.stats
    print(f"walk {sc.get('walk_s')}s · extract {sc.get('extract_s')}s · {sc.get('extracted', 0)} extracted, "
          f"{sc.get('cached', 0)} from cache, {sc.get('reused', 0)} unchanged")
    if a.json:
        print(json.dumps(ws.tree.to_dict(), indent=1, ensure_ascii=False))
    _save(ws, a)
    return 0


def cmd_index(a) -> int:
    """2.0.0-a1: walk ROOT into its SQLite content-hash index; print counts only (names only with --verbose)."""
    st = _settings()
    cfg = _scan_config(a, st)
    cap = a.max_files or int(st.get("scan.max_files", 200000) or 200000)
    ws = Workspace(a.root, cfg)
    verbose = (lambda line: print("  " + line)) if a.verbose else None
    summ = ws.index(index=a.index, max_files=cap, verbose=verbose)
    for line in summ.lines():
        print(line)
    if a.json:
        print(json.dumps({k: v for k, v in vars(summ).items()}, default=dict, indent=1))
    return 0


def cmd_rules_first(a) -> int:
    """2.0.0-a2: rules + exact duplicates -> pending items in ROOT/.dirlume/review/plan.json (counts only on screen)."""
    from . import czkawka, rulesfirst
    st = _settings()
    cfg = _scan_config(a, st)
    opts = rulesfirst.settings_options(st)
    try:
        res = rulesfirst.propose(a.root, index=a.index, reindex=not a.no_reindex, pack=a.pack or opts["pack"],
                                 date_nest=opts["date_nest"] if a.date_nest is None else a.date_nest,
                                 user_rules=opts["user_rules"], czkawka_bin=a.czkawka, config=cfg,
                                 max_files=a.max_files or int(st.get("scan.max_files", 200000) or 200000), write=not a.dry_run)
    except (czkawka.CzkawkaMissing, czkawka.CzkawkaError, rulesfirst.OrganizeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    for line in res.index_lines + res.lines():
        print(line)
    if a.verbose:
        for rel in res.plan.report.get("leftovers", []):
            print(f"  leftover: {rel}")
    if a.json:
        print(json.dumps(res.counts, indent=1))
    return 0


def cmd_propose(a) -> int:
    ws = _workspace(a)
    if not ws.proposals or getattr(a, "method", None) or getattr(a, "naming", None) or getattr(a, "algorithm", None):
        _propose(ws, a)
    for i, p in enumerate(ws.proposals, 1):
        st = p.stats(ws.tree)
        print(f"{i:2}. [{p.id}] {p.label:55} folders={st['folders']:<4} depth={st['max_depth']} moved={st['moved']} "
              f"renamed={st['renamed']} naming={p.naming.get('preset', '-')}")
    if a.show is not None:
        if not 1 <= a.show <= len(ws.proposals):
            raise IndexError(f"--show takes 1..{len(ws.proposals)}")
        p = ws.proposals[a.show - 1]
        print(applymod.preview(applymod.plan(ws.tree, p), a.limit))
    _save(ws, a)
    return 0


def cmd_apply(a) -> int:
    ws = _workspace(a)
    if not ws.proposals:
        _propose(ws, a)
    pid = _resolve(ws, a.proposal) or ws.selected
    prop = ws.get(pid)
    print(applymod.preview(applymod.plan(ws.tree, prop), a.limit))
    if a.dry_run:
        print("Dry run only. Nothing changed.")
        return 0
    if not a.yes:
        try:
            ans = input(f"Apply '{prop.label}' {a.mode}? [y/N] ").strip().lower()
        except EOFError:
            ans = ""
        if ans != "y":
            print("Cancelled.")
            return 1
    path = ws.apply(prop.id, a.mode, a.dest)
    print(f"Applied. Journal: {path}")
    _save(ws, a)
    return 0


def cmd_undo(a) -> int:
    root = Path(a.root).resolve()
    if a.list:
        for j in applymod.list_journals(root):
            print(f"{j.name:44} {applymod.describe_journal(j)}")
        return 0
    print(applymod.undo(root, a.journal))
    from .partition import refresh_after_undo
    refresh_after_undo(root)
    return 0


def cmd_recover(a) -> int:
    root = Path(a.root).resolve()
    inc = applymod.incomplete_journals(root)
    if not inc:
        print("Nothing to recover: every apply finished or was rolled back.")
        return 0
    for j in inc:
        print(f"interrupted: {j.name} · {applymod.describe_journal(j)}")
    if a.dry_run:
        return 0
    for line in applymod.recover(root):
        print(line)
    return 0


def _theme(a, ws: Workspace) -> None:
    if getattr(a, "theme", None):
        ws.theme = themes.canonical(a.theme)
    elif ws.theme not in themes.ALL_BY_ID:
        ws.theme = themes.load_theme()


def cmd_serve(a) -> int:
    from .web import WebServer
    ws = _workspace(a)
    _theme(a, ws)
    if not ws.proposals:
        _propose(ws, a)
    srv = WebServer(ws, a.host, a.port).start()
    port = srv.httpd.server_address[1]
    print(f"Serving {srv.url}  (Ctrl+C to stop; remote: ssh -L {port}:127.0.0.1:{port} host)", flush=True)
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print("warning: the web view has no authentication; prefer 127.0.0.1 with an SSH tunnel.", file=sys.stderr)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()
        _save(ws, a)
    return 0


def cmd_dump(a) -> int:
    ws = _workspace(a)
    if not ws.proposals:
        _propose(ws, a)
    which = _resolve(ws, a.which)
    if a.format == "graph":
        print(json.dumps(ws.graph(which or "current", not a.no_files), indent=1, ensure_ascii=False))
    elif a.format == "facts":
        print(json.dumps({k: v.to_dict() for k, v in ws.facts.items()}, indent=1, ensure_ascii=False))
    elif a.format == "session":
        print(json.dumps(ws.to_dict(), indent=1, ensure_ascii=False))
    else:
        paths = [f.rel for f in ws.tree.files] if not which or which == "current" else sorted(ws.get(which).targets.values())
        print("\n".join(paths))
    return 0


def cmd_methods(a) -> int:
    for m in METHODS.values():
        print(f"{m.id:10} {m.name:20} {m.summary}")
    print("\nHybrid syntax: TOP[>INNER][,BUCKET=METHOD...]  e.g. para>johnny  or  para,Archives=chrono,Projects=project")
    print("Flatten: --method flatten  (every file in the folder root; emptied subdirectories removed on apply)")
    print("Clustering: @tfidf  @agglomerative  @embed  @date   (e.g. --method @tfidf)")
    print("\nAlgorithms (--algorithm):")
    for k, v in ALGORITHMS.items():
        print(f"  {k:14} {v}")
    return 0


def cmd_themes(a) -> int:
    current = themes.load_theme()
    for p in themes.visible(current, a.all):
        mark = "●" if p.id == current else " "
        print(f"{mark} {p.id:18} {p.name:18} {'dark ' if p.dark else 'light'}  bg {p.background}  accent {p.accent}"
              + ("   ← active" if p.id == current else "") + ("   (opt-in)" if p.id in themes.OPT_IN_IDS else ""))
    print(f"\nActive theme: {themes.get(current).name}. Change: dirlume themes --set ID, Themes menu in the TUI, or the web view.")
    if a.set:
        themes.save_theme(a.set)
        print(f"Theme set to {themes.get(a.set).name}.")
    return 0


def cmd_models(a) -> int:
    st = _settings()
    extra = models.configured_servers(st.get("llm", {}))      # 1.7.2: + remote llm.ollama_url / llm.lmstudio_url
    for i, url in enumerate(a.server or []):
        extra[f"openai-{i + 1}"] = url
    mem = sysinfo.memory()
    res = models.probe_all(extra, mem, a.context)  # local-only: Grok / cloud servers are never probed
    if a.json:
        print(json.dumps({"memory": mem.__dict__, "servers": res.servers, "models": [m.to_dict() for m in res.models]}, indent=1))
        return 0
    uni = f", unified memory (GPU budget {mem.gpu_budget / models.GiB:.1f} GiB)" if mem.unified else ""
    print(f"Memory: {mem.total_gb:.1f} GiB total, {mem.available_gb:.1f} GiB available{uni} [{mem.source}] · context {a.context} tokens")
    for k, v in res.servers.items():
        print(f"  {k:10} {v}")
    if res.models:
        print()
        print(models.fit_table(res.models))
    else:
        print("\nNo model server found. Start Ollama (ollama serve) or LM Studio's server, or pass --server URL.")
    hidden = models.hidden_summary(res.models)
    if hidden:
        print("\n" + hidden + " They are never offered for deep scans.")
    if a.chat or a.embed or a.vision or a.timeout:
        deep = st.data.setdefault("deep", {})
        for role, val in (("chat", a.chat), ("embed", a.embed), ("vision", a.vision)):
            if val is None:
                continue
            if val in ("", "none", "-"):
                deep[f"{role}_model"] = ""
                continue
            m = models.check_choice(res, val, role)   # refuses too-big models and non-vision models for vision
            deep[f"{role}_model"] = m.id if m else val
            if m:
                deep["endpoint"] = m.endpoint.removesuffix("/v1")
        if a.timeout:
            deep["timeout"] = float(a.timeout * 60)
        st.save()
        print(f"\nSaved for deep scans: chat {deep.get('chat_model') or '-'} · embed {deep.get('embed_model') or '-'} · "
              f"vision {deep.get('vision_model') or '-'} · timeout {models.timeout_label(deep.get('timeout'))}")
    saved = st.get("llm.model")
    if a.use:
        m = next((m for m in res.models if m.id == a.use), None)
        if m is None:
            raise KeyError(f"model {a.use!r} not found on any server")
        st.data["llm"].update({"provider": m.server if m.server in ("ollama", "lmstudio") else "openai",
                               "endpoint": m.endpoint, "model": m.id, "rules_only": False,
                               "api_key_env": "", "extra_servers": extra})
        st.data["model_chosen"] = True
        st.save()
        print(f"\nSaved: {m.id} on {m.server} ({m.fit}). The TUI and --saved-model use it.")
    elif a.rules_only:
        st.data["llm"].update({"provider": "", "model": "", "rules_only": True})
        st.data["model_chosen"] = True
        st.save()
        print("\nSaved: rules only.")
    elif saved:
        print(f"\nCurrent choice: {saved}")
    return 0


def cmd_naming(a) -> int:
    st = _settings()
    conv, auto = _naming(a, st)
    if a.list:
        for k, (label, desc, _) in naming.PRESETS.items():
            print(f"{k:18} {label:24} {desc}")
        print("\nVersion formats: " + ", ".join(naming.VERSION_FORMATS))
        print("Cases: " + ", ".join(naming.CASES) + " · date formats: " + ", ".join(naming.DATE_FORMATS))
        print("Tokens: " + " ".join("{" + t + "}" for t in naming.TOKENS))
        return 0
    samples = [naming.NameContext(n, Path(n).suffix.lstrip(".").lower(), date=naming.find_date(n) or "") for n in a.names] if a.names else naming.EXAMPLES
    print(f"Convention: {conv.label()}  (target OS: {conv.target_os}){' · follows each method' if auto else ''}")
    for old, new, probs in naming.preview(conv, samples):
        print(f"  {old:44} → {new}" + (f"   ⚠ {', '.join(probs)}" if probs else ""))
    if a.save:
        st.data["naming"] = {**conv.to_dict(), "auto": auto}
        st.save()
        print("Saved as the default convention.")
    return 0


def cmd_render(a) -> int:
    """Headless 3D render of the current structure or a proposal: PNG file, or Braille text on stdout."""
    from .graph3d import Camera, Scene, render_braille, render_image
    ws = _workspace(a)
    _theme(a, ws)
    which = a.which or "current"
    if which != "current":
        if not ws.proposals:
            _propose(ws, a)
        which = _resolve(ws, which)
    kids, counts, label, title = ws.children(which)
    scene = Scene.build(kids, counts, label, title, set(), a.max_nodes)
    cam = Camera()
    cam.rotate(a.yaw * 3.14159265 / 180, a.pitch * 3.14159265 / 180)
    cam.zoom_by(a.zoom)
    pal = themes.get(ws.theme)
    if a.out:
        import importlib.util
        if importlib.util.find_spec("PIL") is None:
            print("error: PNG output needs Pillow (pip install Pillow); omit --out for Braille text", file=sys.stderr)
            return 2
        render_image(scene, cam, a.width, a.height, pal, None, title=title).save(a.out)
        print(f"Wrote {a.out} ({len(scene.nodes)} nodes, {sum(n.hidden for n in scene.nodes)} files folded)")
    else:
        from rich.console import Console
        Console(force_terminal=not a.plain, no_color=a.plain).print(
            render_braille(scene, cam, a.cols, a.rows, pal, None))
    return 0


def cmd_demo(a) -> int:
    from .testtree import make_rules_corpus, make_tree
    print(make_rules_corpus(a.path) if getattr(a, "rules_corpus", False) else make_tree(a.path, a.files))
    return 0


def cmd_tui(a) -> int:
    import os

    from .tui import run
    st = _settings()
    if a.root and not Path(a.root).expanduser().is_dir():
        raise FileNotFoundError(f"{a.root} is not a folder")
    if a.session and Path(a.session).exists():
        ws = Workspace.load(a.session)
    else:
        if a.llm is None:
            a.saved_model = True     # the TUI uses the model picked in the model picker
        ws = Workspace(str(Path(a.root).expanduser()) if a.root else None, _scan_config(a, st), _llm(a, st))
        configure(ws, a, st)
    if a.theme:
        ws.theme = themes.canonical(a.theme)
    if a.graphics:
        os.environ["DIRLUME_GRAPHICS"] = a.graphics
    skip = bool(a.no_model_picker or a.llm)
    if a.port is None:
        a.port = int(st.get("web.port", 8765) or 8765)
    run(ws, a.session, a.port, st, skip_model_picker=skip)
    return 0


def cmd_dupes(a) -> int:
    ws = _workspace(a)
    groups = ws.find_dupes()
    wasted = sum(g.wasted for g in groups)
    print(f"{len(groups)} duplicate groups, {sum(len(g.ids) - 1 for g in groups)} redundant copies, {format_bytes(wasted)} reclaimable")
    by_id = {f.id: f for f in ws.tree.files}
    for g in groups[: a.limit]:
        print(f"  {format_bytes(g.size):>9} keep {by_id[g.keep].rel}")
        for i in g.ids:
            if i != g.keep:
                print(f"            dup  {by_id[i].rel}")
    if ws.similar and a.similar:
        print("\nSimilar names (possible versions):")
        for grp in ws.similar[: a.limit]:
            print("  " + "  ~  ".join(grp))
    if a.merge and groups:
        if not a.yes:
            try:
                ans = input("Move the redundant copies to .dirlume/duplicates (undoable)? [y/N] ").strip().lower()
            except EOFError:
                ans = ""
            if ans != "y":
                print("Cancelled.")
                return 1
        print(f"Moved. Journal: {ws.merge_dupes(groups)}  (undo: dirlume undo {ws.root})")
    return 0


def cmd_report(a) -> int:
    ws = _workspace(a)
    if not ws.proposals:
        _propose(ws, a)
    if a.dupes:
        ws.find_dupes()
    text = ws.report(_resolve(ws, a.proposal), a.format)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"Wrote {a.out}")
    else:
        print(text)
    return 0


def cmd_stats(a) -> int:
    from .insights import stats_text
    ws = _workspace(a)
    if a.dupes:
        ws.find_dupes()
    s = ws.stats()
    print(json.dumps(s, indent=1, default=str) if a.json else stats_text(s))
    return 0


def cmd_search(a) -> int:
    ws = _workspace(a)
    if "dup:" in a.query:
        ws.find_dupes()
    hits = ws.search(a.query, a.limit)
    for f in hits:
        fa = ws.facts.get(f.id)
        print(f"{f.rel}\t{format_bytes(f.size)}\t{fa.kind if fa else ''}\t{' '.join(fa.tags) if fa and fa.tags else ''}")
    print(f"{len(hits)} match(es)", file=sys.stderr)
    return 0


def cmd_watch(a) -> int:
    """Re-scan every N seconds; print new and changed files and where the selected proposal would put them.
    Never moves anything."""
    ws = _workspace(a)
    if not ws.proposals:
        _propose(ws, a)
    seen = {f.rel: f.mtime_ns for f in ws.tree.files}
    print(f"Watching {ws.root} every {a.interval}s (suggest only; Ctrl+C to stop)", flush=True)
    rounds = 0
    try:
        while a.rounds == 0 or rounds < a.rounds:
            time.sleep(a.interval)
            rounds += 1
            ws.scan()
            ws.propose(_specs(a))
            prop = ws.get()
            now = {f.rel: f for f in ws.tree.files}
            for rel, f in now.items():
                if seen.get(rel) != f.mtime_ns:
                    tag = "new" if rel not in seen else "changed"
                    print(f"{tag:8} {rel}  →  {prop.targets.get(f.id, rel)}", flush=True)
            for rel in set(seen) - set(now):
                print(f"removed  {rel}", flush=True)
            seen = {r: f.mtime_ns for r, f in now.items()}
    except KeyboardInterrupt:
        pass
    return 0


def cmd_rules(a) -> int:
    st = _settings()
    if a.example:
        print(json.dumps(EXAMPLE_RULES, indent=2))
        return 0
    if a.load:
        data = json.loads(Path(a.load).expanduser().read_text(encoding="utf-8"))
        rules = [Rule.from_dict(r) for r in data]
        st.data["rules"] = [r.to_dict() for r in rules]
        st.save()
        print(f"Saved {len(rules)} rule(s).")
        return 0
    if a.clear:
        st.data["rules"] = []
        st.save()
        print("Rules cleared.")
        return 0
    rules = st.get("rules", []) or []
    print(json.dumps(rules, indent=2) if rules else "No rules. See: dirlume rules --example")
    return 0


def cmd_settings(a) -> int:
    st = _settings()
    if a.reset:
        st.reset()
        print("Settings reset to defaults.")
    elif a.set:
        key, _, val = a.set.partition("=")
        try:
            parsed = json.loads(val)
        except json.JSONDecodeError:
            parsed = val
        st.set(key.strip(), parsed)
        print(f"{key.strip()} = {json.dumps(parsed)}")
    elif a.get:
        print(json.dumps(st.get(a.get), indent=1))
    else:
        print(f"# {st.path}")
        print(json.dumps(st.data, indent=1))
    return 0



def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dirlume", description="Dirlume — organise a folder (TUI + headless CLI).")
    p.add_argument("--version", action="version", version=f"dirlume {__version__}")
    sub = p.add_subparsers(dest="cmd")

    def common(sp, root_required=True):
        sp.add_argument("root", nargs=None if root_required else "?", help="folder to organise")
        sp.add_argument("--session", help="session JSON file to save/load")
        sp.add_argument("--max-files", type=int, help="limit files scanned (default unlimited)")
        sp.add_argument("--skip", action="append", help=f"extra dir glob to skip (defaults: {', '.join(DEFAULT_SKIP_DIRS[:6])}…)")
        sp.add_argument("--no-default-skips", action="store_true", help="do not skip .git, node_modules, …")
        sp.add_argument("--include-hidden", action="store_true")
        sp.add_argument("--no-content", action="store_true", help="do not read file contents")
        sp.add_argument("--ignore", action="append", help="gitignore-style pattern to ignore (repeatable; also .dirlumeignore)")
        sp.add_argument("--workers", type=int, help="extraction threads (0 = auto)")
        sp.add_argument("--no-cache", action="store_true", help="do not use the extraction cache")
        sp.add_argument("--llm", choices=["rules", *LOCAL_PROVIDERS], help="local model provider (default: rules only; cloud models are disabled)")
        sp.add_argument("--saved-model", action="store_true", help="use the model chosen in the model picker / `dirlume models --use`")
        sp.add_argument("--endpoint", help="OpenAI-compatible base URL on localhost or the LAN (…/v1)")
        sp.add_argument("--model")
        sp.add_argument("--api-key-env", help="name of env var with an API key (never stored)")
        sp.add_argument("--method", action="append", help="method/hybrid spec or @cluster (repeatable), e.g. para>johnny, @tfidf")
        sp.add_argument("--algorithm", choices=list(ALGORITHMS), help="how files are classified")
        sp.add_argument("--clusters", type=int, help="k for clustering algorithms (0 = auto)")
        sp.add_argument("--embed-model", help="embedding model for --algorithm embed")
        naming_flags(sp)
        sp.add_argument("--rules", help="JSON file of user rules (overrides saved rules)")

    def naming_flags(sp):
        sp.add_argument("--naming", choices=list(naming.PRESETS), help="naming convention preset")
        sp.add_argument("--template", help="custom file-name template, e.g. '{name}_{version}_{date}' (a date may only be a suffix)")
        sp.add_argument("--version-format", choices=list(naming.VERSION_FORMATS))
        sp.add_argument("--case", choices=list(naming.CASES))
        sp.add_argument("--target-os", choices=list(naming.TARGET_OS))

    s = sub.add_parser("tui", help="interactive terminal UI (default)")
    common(s, root_required=False)
    s.add_argument("--port", type=int, help="port for the web view (w)")
    s.add_argument("--theme", choices=[*themes.NAMES, *themes.ALIASES, *themes.OPT_IN_IDS], help="colour theme (default: last used, else huddy)")
    s.add_argument("--graphics", choices=["auto", "kitty", "sixel", "braille"],
                   help="3D renderer: auto-detect (default), Kitty graphics, Sixel, or Braille text")
    s.add_argument("--no-model-picker", action="store_true", help="skip the model picker on first run")
    s.set_defaults(func=cmd_tui)
    s = sub.add_parser("scan", help="scan and print a summary")
    common(s)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_scan)
    s = sub.add_parser("index", help="2.0: hash every file of a folder into a SQLite index (names, sizes, kinds, dates, "
                                     "SHA-256; counts only, nothing written into the folder)")
    s.add_argument("root", help="folder to index")
    s.add_argument("--index", help="index file (default: ~/.cache/dirlume/indexes/<sha256 of the folder path>.sqlite; "
                                   "also $DIRLUME_INDEX); never inside the folder")
    s.add_argument("--max-files", type=int, help="hard cap on files (default settings scan.max_files, 200000)")
    s.add_argument("--workers", type=int, help="hashing threads (0 = auto)")
    s.add_argument("--skip", action="append", help="extra dir glob to skip")
    s.add_argument("--include-hidden", action="store_true", help="also index hidden files (.obsidian is never indexed)")
    s.add_argument("--ignore", action="append", help="gitignore-style pattern to ignore (repeatable; also .dirlumeignore)")
    s.add_argument("--verbose", action="store_true", help="also print each relative path (local debugging only)")
    s.add_argument("--json", action="store_true", help="also print the counts as JSON")
    s.set_defaults(func=cmd_index)
    s = sub.add_parser("rules-first", help="2.0: propose type-bucket moves, sensitive moves and exact-duplicate Trash items "
                                           "(organize simulate + czkawka_cli) into the review plan; nothing moves")
    s.add_argument("root", help="folder to organise (read-only; only .dirlume/review/plan.json is written)")
    s.add_argument("--index", help="index file (default: the folder's index from `dirlume index`; also $DIRLUME_INDEX)")
    s.add_argument("--no-reindex", action="store_true", help="use the index as it is; refuse if it is missing, unfinished or stale")
    s.add_argument("--pack", help="rule pack YAML (default: settings rulesfirst.pack, else the shipped default pack)")
    nest = s.add_mutually_exclusive_group()
    nest.add_argument("--date-nest", dest="date_nest", action="store_true", default=None,
                      help="nest type buckets by YYYY/YYYY-MM (birth time, else modified time); off by default")
    nest.add_argument("--no-date-nest", dest="date_nest", action="store_false", help="no date nest (the default)")
    s.add_argument("--czkawka", help="path to czkawka_cli (default: $DIRLUME_CZKAWKA, else PATH)")
    s.add_argument("--max-files", type=int, help="hard cap on files (default settings scan.max_files, 200000)")
    s.add_argument("--include-hidden", action="store_true", help="also index hidden files (.obsidian is never indexed)")
    s.add_argument("--dry-run", action="store_true", help="print the counts only; do not write the plan")
    s.add_argument("--verbose", action="store_true", help="also list the leftover relative paths (local debugging only)")
    s.add_argument("--json", action="store_true", help="also print the counts as JSON")
    s.set_defaults(func=cmd_rules_first)
    s = sub.add_parser("propose", help="generate proposals and compare")
    common(s)
    s.add_argument("--show", type=int, help="print the dry run of proposal N")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(func=cmd_propose)
    s = sub.add_parser("apply", help="dry run, then apply a proposal")
    common(s)
    s.add_argument("--proposal", help="proposal id or 1-based index (default: selected / first)")
    s.add_argument("--mode", choices=["in-place", "copy"], required=True)
    s.add_argument("--dest", help="destination for --mode copy")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", "-y", action="store_true")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(func=cmd_apply)
    s = sub.add_parser("undo", help="revert the latest (or a given) applied change")
    s.add_argument("root")
    s.add_argument("--journal")
    s.add_argument("--list", action="store_true")
    s.set_defaults(func=cmd_undo)
    s = sub.add_parser("recover", help="roll back an apply that was interrupted (crash, power loss)")
    s.add_argument("root")
    s.add_argument("--dry-run", action="store_true", help="only list interrupted journals")
    s.set_defaults(func=cmd_recover)
    s = sub.add_parser("serve", help="serve the interactive web graph")
    common(s)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--theme", choices=[*themes.NAMES, *themes.ALIASES, *themes.OPT_IN_IDS])
    s.set_defaults(func=cmd_serve)
    s = sub.add_parser("dump", help="print paths, graph JSON, facts or session")
    common(s)
    s.add_argument("--which", help="'current' or a proposal id/index")
    s.add_argument("--format", choices=["paths", "graph", "facts", "session"], default="paths")
    s.add_argument("--no-files", action="store_true")
    s.set_defaults(func=cmd_dump)
    s = sub.add_parser("render", help="render the 3D map headless (PNG with --out, else Braille text)")
    common(s)
    s.add_argument("--which", help="'current' (default) or a proposal id/index")
    s.add_argument("--out", help="PNG file to write")
    s.add_argument("--width", type=int, default=1400)
    s.add_argument("--height", type=int, default=900)
    s.add_argument("--cols", type=int, default=120)
    s.add_argument("--rows", type=int, default=40)
    s.add_argument("--yaw", type=float, default=0.0, help="degrees")
    s.add_argument("--pitch", type=float, default=0.0, help="degrees")
    s.add_argument("--zoom", type=float, default=1.0)
    s.add_argument("--max-nodes", type=int, default=1500, help="level-of-detail budget")
    s.add_argument("--theme", choices=[*themes.NAMES, *themes.ALIASES, *themes.OPT_IN_IDS])
    s.add_argument("--plain", action="store_true", help="no colour in Braille output")
    s.set_defaults(func=cmd_render)
    s = sub.add_parser("dupes", help="find exact duplicates (and similar names); optionally move copies aside")
    common(s)
    s.add_argument("--similar", action="store_true", help="also list similar file names")
    s.add_argument("--merge", action="store_true", help="move redundant copies to .dirlume/duplicates (undoable)")
    s.add_argument("--yes", "-y", action="store_true")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(func=cmd_dupes)
    s = sub.add_parser("report", help="export a report of a proposal (markdown, csv, json)")
    common(s)
    s.add_argument("--proposal")
    s.add_argument("--format", choices=["md", "csv", "json"], default="md")
    s.add_argument("--out")
    s.add_argument("--dupes", action="store_true", help="include duplicate analysis")
    s.set_defaults(func=cmd_report)
    s = sub.add_parser("stats", help="folder statistics")
    common(s)
    s.add_argument("--json", action="store_true")
    s.add_argument("--dupes", action="store_true")
    s.set_defaults(func=cmd_stats)
    s = sub.add_parser("search", help="search files: words plus ext: kind: tag: size>10MB after: before: path: dup: -neg")
    common(s)
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=200)
    s.set_defaults(func=cmd_search)
    s = sub.add_parser("watch", help="watch a folder and suggest where new files belong (never moves)")
    common(s)
    s.add_argument("--interval", type=float, default=10.0)
    s.add_argument("--rounds", type=int, default=0, help="stop after N rounds (0 = forever)")
    s.set_defaults(func=cmd_watch)
    s = sub.add_parser("models", help="list local models with RAM-fit labels; pick chat/embed/vision models for deep scans")
    s.add_argument("--server", action="append", help="extra OpenAI-compatible base URL (…/v1)")
    s.add_argument("--context", type=int, default=models.DEFAULT_CTX)
    s.add_argument("--use", help="save this model id as the default")
    s.add_argument("--rules-only", action="store_true", help="save rules-only mode")
    s.add_argument("--chat", help="deep scans: chat model that proposes (refused when too big for memory; 'none' clears)")
    s.add_argument("--embed", help="deep scans: embedding model ('none' clears)")
    s.add_argument("--vision", help="deep scans: vision model; may be the chat model when it sees images ('none' clears)")
    s.add_argument("--timeout", type=int, choices=[1, 3, 5, 10], help="deep scans: minutes per model request")
    s.add_argument("--no-grok", action="store_true", help=argparse.SUPPRESS)  # 1.1 flag; cloud models are always off in 1.2
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_models)
    s = sub.add_parser("naming", help="list naming conventions or preview one on sample names")
    naming_flags(s)
    s.add_argument("names", nargs="*", help="sample file names (default: built-in examples)")
    s.add_argument("--list", action="store_true")
    s.add_argument("--save", action="store_true", help="save as the default convention")
    s.set_defaults(func=cmd_naming)
    s = sub.add_parser("rules", help="show, load or clear user rules")
    s.add_argument("--example", action="store_true")
    s.add_argument("--load", help="JSON file of rules to save")
    s.add_argument("--clear", action="store_true")
    s.set_defaults(func=cmd_rules)
    s = sub.add_parser("settings", help="show or change persisted settings")
    s.add_argument("--get")
    s.add_argument("--set", help="KEY=VALUE (VALUE parsed as JSON when possible)")
    s.add_argument("--reset", action="store_true")
    s.set_defaults(func=cmd_settings)
    s = sub.add_parser("themes", help="list the colour themes (● marks the active one)")
    s.add_argument("--set", choices=[*themes.NAMES, *themes.ALIASES, *themes.OPT_IN_IDS], help="make this the active theme")
    s.add_argument("--all", action="store_true", help="also list the opt-in theme HUDdy Slate (hidden until active)")
    s.set_defaults(func=cmd_themes)
    s = sub.add_parser("methods", help="list organisation methods and algorithms")
    s.set_defaults(func=cmd_methods)
    # 1.2 ------------------------------------------------------------------
    s = sub.add_parser("tidy", help="1.3 (recommended): keep the folder structure; propose renames for BAD names only, "
                       "identical files (by content) to _Duplicates, list empty folders and junk (never moves anything; review + hash + apply)")
    s.add_argument("root")
    s.add_argument("--only", action="append", metavar="SUBFOLDER", help="tidy only this subfolder (repeatable), e.g. --only Books")
    s.add_argument("--depth", type=int, help="levels to look into: 1 = only the folder's own entries (default 0 = all)")
    s.add_argument("--no-files", action="store_true", help="do not rename files")
    s.add_argument("--no-folders", action="store_true", help="do not rename folders")
    s.add_argument("--no-duplicates", action="store_true", help="do not look for identical files")
    s.add_argument("--no-sensitive", action="store_true",
                   help="1.6: do not look for sensitive files (PII, private keys, credentials; on by default, config tidy.sensitive)")
    s.add_argument("--sensitive-ai", action="store_true",
                   help="1.6: also ask a LOCAL chat model (default phi4-mini) about documents the rules miss (swap-guarded)")
    s.add_argument("--sensitive-model", metavar="MODEL", help="1.6: local chat model for --sensitive-ai (default phi4-mini)")
    s.add_argument("--sensitive-min", type=float, metavar="0-1", help="1.6: minimum detector confidence for a proposal (default 0.6)")
    s.add_argument("--sensitive-ai-other", action="store_true",
                   help="1.6.1: also PROPOSE classifier-only 'Other' hits (default: report-only, counted but never moved)")
    s.add_argument("--sensitive-ai-min", type=float, metavar="0-1",
                   help="1.6.1: classifier-only hits below this confidence are report-only (default 0.8; the classifier tops out at 0.85)")
    s.add_argument("--identical", choices=["consolidate", "trash", "permanent"],
                   help="1.5: what happens to extra identical copies: consolidate into _Duplicates (default, undoable), trash "
                        "(delete to the Trash, restorable) or permanent (PERMANENT delete, no undo). Delete modes are per run only")
    s.add_argument("--delete-identical", nargs="?", const="trash", choices=["trash", "permanent"], metavar="trash|permanent",
                   help="1.5: delete extra identical copies this run: --delete-identical (= trash) or --delete-identical=permanent")
    s.add_argument("--keep-leading-dates", action="store_true", help="list names that start with a date instead of moving the date to the end")
    s.add_argument("--separator", choices=["auto", "space", "dash", "underscore"],
                   help="separator for names Dirlume builds (model titles); auto keeps the name's own style (default)")
    s.add_argument("--stray", action="store_true", help="also suggest moving files into an existing sibling folder (off by default)")
    s.add_argument("--stray-threshold", type=float, metavar="0-1", help="minimum score for a names-only stray suggestion (default 0.25)")
    s.add_argument("--stray-method", choices=["names", "embed"],
                   help="stray suggestions from names only (default, no model) or a LOCAL embedding model (embed)")
    s.add_argument("--embed-model", help="local embedding model for --stray-method embed (default nomic-embed-text)")
    s.add_argument("--stray-embed-threshold", type=float, metavar="0-1",
                   help="minimum similarity for an embedding stray suggestion (default 0.6)")
    s.add_argument("--part", metavar="ID|next", help="1.4: tidy one part of the folder's partition (see `dirlume partition`)")
    s.add_argument("--titles", action="store_true", help="ask a LOCAL chat model for titles of camera/default names (IMG_1234)")
    s.add_argument("--chat-model", help="local chat model for --titles (default: settings deep.chat_model)")
    s.add_argument("--endpoint", help="local/LAN Ollama URL (default http://127.0.0.1:11434)")
    s.add_argument("--timeout", type=int, choices=[1, 3, 5, 10], help="minutes per model request (default 5)")
    s.add_argument("--context", type=int, metavar="TOKENS", help="chat context per request (default 2048)")
    s.add_argument("--recycle-every", type=int, metavar="N", help="unload the model runner every N requests (default 25)")
    s.add_argument("--swap-warn-mb", type=float, metavar="MB", help="used-swap growth that recycles the runner (default: settings, 512; 0 = off)")
    s.add_argument("--swap-stop-mb", type=float, metavar="MB", help="used-swap growth that stops the run, exit 4 (default: settings, 1024; 0 = off)")
    s.add_argument("--list", action="store_true", help="list every proposal and every listed item (local terminal only)")
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--json", action="store_true", help="print the counts-only summary as JSON")
    s.set_defaults(func=cmd_tidy)
    s = sub.add_parser("partition", help="1.4: split a large folder into small, resumable parts; tidy them one by one "
                       "(dirlume tidy FOLDER --part next)")
    s.add_argument("root")
    s.add_argument("--by", choices=["subfolder", "count", "both"], help="one part per subfolder, at most N files per part, "
                   "or both (default: per subfolder, big ones split)")
    s.add_argument("--max-files", type=int, metavar="N", help="files per part for count/both (default 500)")
    s.add_argument("--rebuild", action="store_true", help="build the parts again (parts with the same scope keep their status)")
    s.add_argument("--skip", metavar="ID", help="mark a part as skipped")
    s.add_argument("--reset", metavar="ID", help="set a part back to pending")
    s.add_argument("--json", action="store_true", help="counts-only JSON (no folder names)")
    s.set_defaults(func=cmd_partition)
    s = sub.add_parser("swap-protection", help="1.3: show or change swap protection for every local-model run (on by default)")
    s.add_argument("state", nargs="?", choices=["on", "off", "status"], default="status")
    s.add_argument("--warn-mb", type=float, help="used-swap growth that recycles the model runner (default 512)")
    s.add_argument("--stop-mb", type=float, help="used-swap growth that stops the run with exit 4 (default 1024)")
    s.set_defaults(func=cmd_swap_protection)
    s = sub.add_parser("deep-scan", help="opt-in PARA re-file (needs --para): bucket, subfolder and name per file (never moves anything). "
                       "For a folder that already has a structure use `dirlume tidy`")
    s.add_argument("root")
    s.add_argument("--para", action="store_true", help="really propose a PARA restructure (1.3: required; tidy keeps your structure instead)")
    s.add_argument("--no-sensitive", action="store_true", help="1.6: do not take sensitive files (PII, keys, credentials) out into _Sensitive_Data")
    s.add_argument("--vault", help="existing PARA vault to read folder names from (read-only)")
    s.add_argument("--threshold", type=float, help="confidence below this goes to 00 Inbox (default 0.7)")
    s.add_argument("--endpoint", help="local/LAN Ollama URL (default http://127.0.0.1:11434)")
    s.add_argument("--chat-model", help="local chat model that proposes (e.g. gemma4:12b)")
    s.add_argument("--vision-model", help="local vision model for photo captions")
    s.add_argument("--embed-model", help="local embedding model (e.g. nomic-embed-text)")
    s.add_argument("--batch", type=int, help="files per model request (default 4; halved automatically on a timeout)")
    s.add_argument("--timeout", type=int, choices=[1, 3, 5, 10], help="minutes to wait per model request (default 5)")
    s.add_argument("--api", choices=["auto", "ollama", "openai"], help="server API (default auto: Ollama native, then OpenAI-compatible)")
    s.add_argument("--context", type=int, metavar="TOKENS",
                   help="chat context window per request (Ollama num_ctx; default 2048, was 8192 before 1.2.2)")
    s.add_argument("--recycle-every", type=int, metavar="N",
                   help="unload and reload the chat runner every N requests to free its caches (default 25; 0 = never)")
    s.add_argument("--swap-warn-mb", type=float, metavar="MB",
                   help="macOS: used-swap growth that warns and recycles the runner (default 512; 0 = off)")
    s.add_argument("--swap-stop-mb", type=float, metavar="MB",
                   help="macOS: used-swap growth that stops the chat pass with exit 4 (default 1024; 0 = off)")
    s.add_argument("--strict-model", action="store_true", help="exit 3 when a chat model is set but produced no proposals")
    s.add_argument("--rules-only", action="store_true", help="call no model at all (rules propose)")
    s.add_argument("--no-ocr", action="store_true")
    s.add_argument("--no-rules", action="store_true", help="ignore saved user rules")
    s.add_argument("--max-files", type=int)
    s.add_argument("--include-hidden", action="store_true")
    s.add_argument("--ignore", action="append")
    s.add_argument("--list", action="store_true", help="list every proposal (local terminal only)")
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--json", action="store_true", help="print the counts-only summary as JSON")
    s.set_defaults(func=cmd_deep_scan)
    s = sub.add_parser("review", help="review the deep-scan plan: accept, edit or reject per file")
    s.add_argument("root")
    s.add_argument("--list", action="store_true")
    s.add_argument("--limit", type=int, default=200)
    s.add_argument("--accept", action="append", metavar="ID")
    s.add_argument("--reject", action="append", metavar="ID")
    s.add_argument("--reset", action="append", metavar="ID", help="back to pending")
    s.add_argument("--accept-all", action="store_true", help="accept every pending item")
    s.add_argument("--min-confidence", type=float, help="with --accept-all: only items at or above this")
    s.add_argument("--skip-inbox", action="store_true", help="with --accept-all: leave 00 Inbox items pending")
    s.add_argument("--edit", metavar="ID")
    s.add_argument("--para")
    s.add_argument("--subfolder")
    s.add_argument("--name")
    s.add_argument("--learn-rules", action="store_true", help="save accepted/rejected decisions as user rules")
    s.add_argument("--keeper", action="append", metavar="ID", help="1.5: make the next copy of this identical row's group the keeper")
    s.add_argument("--finalize", action="store_true", help="fix destinations and print the plan hash")
    s.set_defaults(func=cmd_review)
    s = sub.add_parser("plan-hash", help="show (and optionally export) the SHA-256 of the reviewed plan")
    s.add_argument("root")
    s.add_argument("--export", help="write '<hash>  <plan path>' to this file")
    s.set_defaults(func=cmd_plan_hash)
    s = sub.add_parser("apply-plan", help="apply exactly the reviewed plan with this hash (journaled, undoable)")
    s.add_argument("root")
    s.add_argument("--hash", required=True)
    s.add_argument("--mode", choices=["in-place", "copy"], default="in-place")
    s.add_argument("--dest", help="new folder for --mode copy")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", "-y", action="store_true")
    s.add_argument("--confirm", metavar="TEXT", help="1.5 permanent delete: exactly 'PERMANENTLY DELETE N FILES' (N = the real count)")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(func=cmd_apply_plan)
    s = sub.add_parser("handoff", help="show the hashed hand-off manifest; with --approve, export verified copies for manual placement")
    s.add_argument("root")
    s.add_argument("--hash", required=True, help="the reviewed plan hash")
    s.add_argument("--approve", help="the manifest hash (>= 12 characters) — exports copies; without it nothing is written")
    s.add_argument("--vault", help="your PARA vault (read-only; where Markdown would go)")
    s.add_argument("--files-dir", help="your files/attachments folder (where other files would go)")
    s.add_argument("--staging", help="where the export batch is written (default: settings handoff.staging or the cache)")
    s.add_argument("--front-matter", action="store_true", help="add complete front matter (source: manual) to exported Markdown")
    s.add_argument("--list", action="store_true", help="list each destination (local terminal only)")
    s.add_argument("--limit", type=int, default=200)
    s.set_defaults(func=cmd_handoff)
    s = sub.add_parser("sb-para", help="optional: run sb-para propose | list | apply N | pull | cleanup (writes need --approve)")
    s.add_argument("root")
    s.add_argument("command", choices=["propose", "list", "apply", "pull", "cleanup"])
    s.add_argument("n", nargs="?", type=int, help="proposal number for apply")
    s.add_argument("--hash", help="reviewed plan hash (needed with --approve)")
    s.add_argument("--approve", help="hand-off manifest hash: required for apply, pull and cleanup")
    s.add_argument("--vault", help="as given to `dirlume handoff` (part of the approved manifest)")
    s.add_argument("--files-dir", help="as given to `dirlume handoff` (part of the approved manifest)")
    s.add_argument("--sb-para", help="path to the sb-para executable")
    s.add_argument("--staging", help="local staging folder (mode 700)")
    s.add_argument("--remote", help="sb-para remote; a ':' means SSH and is refused unless sbpara.allow_ssh is true")
    s.add_argument("--timeout", type=int, choices=[1, 3, 5, 10], help="minutes (default 5)")
    s.set_defaults(func=cmd_sb_para)
    s = sub.add_parser("demo-tree", help="generate a messy demo folder")
    s.add_argument("path")
    s.add_argument("--files", type=int, default=300)
    s.add_argument("--rules-corpus", action="store_true", help="2.0: write the published 200-file rules corpus instead "
                                                                "(docs/RULES_CORPUS.md; --files is ignored)")
    s.set_defaults(func=cmd_demo)
    return p


# ---------------------------------------------------------------- 1.2: deep scan, review, hashed apply, sb-para
def _deep_config(a, st: Settings):
    from .deepscan import DeepConfig
    d = dict(st.get("deep") or {})
    for flag, key in (("vault", "vault"), ("endpoint", "endpoint"), ("chat_model", "chat_model"), ("vision_model", "vision_model"),
                      ("embed_model", "embed_model"), ("threshold", "threshold"), ("batch", "batch"), ("api", "api"),
                      ("context", "num_ctx"), ("recycle_every", "recycle_every"), ("swap_warn_mb", "swap_warn_mb"),
                      ("swap_stop_mb", "swap_stop_mb")):
        v = getattr(a, flag, None)
        if v is not None:
            d[key] = v
    from . import memguard
    for flag, key in (("swap_warn_mb", "swap_warn_mb"), ("swap_stop_mb", "swap_stop_mb")):   # 1.3: settings swap.* unless given
        if getattr(a, flag, None) is None:
            d[key] = memguard.effective_limits()[0 if flag == "swap_warn_mb" else 1]
    if getattr(a, "timeout", None):
        d["timeout"] = float(a.timeout * 60)
    else:
        d["timeout"] = float(models.snap_timeout(d.get("timeout")))
    if d.get("vault"):
        d["vault"] = str(check_path(d["vault"], "vault", must_exist=True))
    if getattr(a, "no_ocr", False):
        d["ocr"] = "off"
    if getattr(a, "no_rules", False):
        d["use_rules"] = False
    if getattr(a, "no_sensitive", False):
        d["sensitive"] = False
    if getattr(a, "rules_only", False):
        d["chat_model"] = d["vision_model"] = d["embed_model"] = ""
    cfg = DeepConfig.from_dict(d)
    cfg.validate()
    return cfg


def _print_items(plan: reviewmod.ReviewPlan, limit: int) -> None:
    if plan.is_tidy:
        print(f"{'id':6} {'status':9} {'change':9} before -> after")
        for it in plan.items[:limit]:
            after = f"{it.folder}/{it.name}" if it.folder else it.name
            if it.deletes:
                after = "(Trash)" if it.action == "trash" else "(PERMANENT DELETE)"
            print(f"{it.id:6} {it.status:9} {it.change:9} {it.src}{'/' if it.kind == 'dir' else ''} -> {after}"
                  + (f"   [{it.why_para}]" if it.change == "stray" else "")
                  + (f"   [keeper {it.keeper}: {it.why_name.rpartition('keeper: ')[2]}]" if it.change == "identical" else ""))
        if len(plan.items) > limit:
            print(f"... and {len(plan.items) - limit} more (--limit N)")
        return
    print(f"{'id':6} {'status':9} {'conf':>4}  {'source':9} destination  (was)")
    for it in plan.items[:limit]:
        print(f"{it.id:6} {it.status:9} {it.confidence:4.2f}  {it.source:9} {it.target}  ({it.old_name})")
    if len(plan.items) > limit:
        print(f"... and {len(plan.items) - limit} more (--limit N)")


def _check_models(cfg) -> None:
    """Refuse models too big for this computer (when the server lists them); unknown models pass."""
    if not (cfg.chat_model or cfg.vision_model or cfg.embed_model):
        return
    probe = models.probe_endpoint(cfg.root_url, sysinfo.memory(), context=int(cfg.num_ctx))
    models.check_choice(probe, cfg.chat_model, "chat")
    models.check_choice(probe, cfg.vision_model, "vision")
    models.check_choice(probe, cfg.embed_model, "embed")


def cmd_deep_scan(a) -> int:
    if not a.para:
        root = Path(a.root).expanduser()
        print("deep-scan re-files a folder into PARA (Projects / Areas / Resources / Archives). Since 1.3 that needs --para,\n"
              "because a folder that already has a structure should keep it. Recommended instead (keeps your folders, renames only\n"
              f"bad names):\n  dirlume tidy {_q(str(root))}\nOr, to really propose a PARA restructure:\n  dirlume deep-scan {_q(str(root))} --para",
              file=sys.stderr)
        return 2
    st = _settings()
    cfg = _deep_config(a, st)
    check_path(a.root, "root", must_exist=True)
    _check_models(cfg)
    ws = Workspace(a.root, _scan_config(a, st))
    configure(ws, a, st)
    print(f"Deep scan (local only) · PARA targets: {'vault (read-only)' if cfg.vault else 'built-in skeleton'} · threshold {cfg.threshold:g}"
          f" · chat {cfg.chat_model or '-'} · vision {cfg.vision_model or '-'} · embed {cfg.embed_model or '-'}"
          f" · timeout {models.timeout_label(cfg.timeout)}" + (f" · context {int(cfg.num_ctx)}" if cfg.chat_model else ""))
    _swap_banner()
    if cfg.chat_model:
        print(f"Memory (1.2.2): batch ≤ {int(cfg.batch)} (packed to fit) · runner recycle "
              + (f"every {int(cfg.recycle_every)} requests" if cfg.recycle_every else "off")
              + f" · {_swap_label(cfg)} · embed/vision unloaded before the chat pass")
    try:
        plan = ws.deep_scan(cfg)
    except SwapStop as exc:
        print(f"STOPPED (swap guard): {exc}", file=sys.stderr)
        print("Nothing was moved. Let swap settle (zsh: sysctl vm.swapusage), then re-run the same command; to stop the "
              "runner now: ollama stop " + cfg.chat_model + ". See README 'Memory on 16-24 GB Macs'.", file=sys.stderr)
        return SWAP_STOP_EXIT
    for line in reviewmod.summary_lines(plan):
        print(line)
    print(f"Plan saved: {reviewmod.plan_path(ws.root)}")
    if a.list:
        _print_items(plan, a.limit)
    if a.json:
        print(json.dumps(plan.summary(), indent=1, ensure_ascii=False))
    print(f"Next: dirlume review {_q(ws.root)} (or the TUI: Organize ▸ Review deep-scan queue)")
    if a.strict_model and cfg.chat_model and int(plan.stats.get("model_ok", 0)) + int(plan.stats.get("model_cached", 0)) == 0:
        print("STRICT: the chat model produced no proposals.", file=sys.stderr)
        return 3
    return 0


def _swap_banner() -> None:
    from . import memguard
    p = memguard.PROTECTION
    if not p.enabled:
        print("WARNING: swap protection is OFF — heavy swapping wears the Mac's SSD. Turn it on: dirlume swap-protection on", file=sys.stderr)


def cmd_swap_protection(a) -> int:
    from . import memguard
    st = _settings()
    sw = dict(st.get("swap") or {})
    if a.state in ("on", "off"):
        sw["enabled"] = a.state == "on"
    if a.warn_mb is not None:
        sw["warn_mb"] = float(a.warn_mb)
    if a.stop_mb is not None:
        sw["stop_mb"] = float(a.stop_mb)
    memguard.validate_limits(float(sw.get("warn_mb", 512)), float(sw.get("stop_mb", 1024)))
    if a.state != "status" or a.warn_mb is not None or a.stop_mb is not None:
        st.set("swap", sw)
    p = memguard.configure_from_settings(st)
    print(f"Swap protection: {'ON' if p.enabled else 'OFF'} · warn (recycle the model runner) at +{p.warn_mb:g} MB used swap · "
          f"stop at +{p.stop_mb:g} MB (exit 4, nothing partial written) · applies to every local-model run")
    if not p.enabled:
        print("WARNING: swap protection is OFF — heavy swapping wears the Mac's SSD. Turn it on: dirlume swap-protection on")
    return 0


def _tidy_config(a, st: Settings):
    from .tidy import TidyConfig
    d = dict(st.get("tidy") or {})
    d["identical"] = "consolidate"      # 1.5: a delete mode is never remembered; it is chosen for each run
    deep = st.get("deep") or {}
    d.setdefault("chat_model", deep.get("chat_model", ""))
    d.setdefault("endpoint", deep.get("endpoint") or "http://127.0.0.1:11434")
    d["timeout"] = float(models.snap_timeout(deep.get("timeout")))
    d["num_ctx"] = int(deep.get("num_ctx") or 2048)
    d["recycle_every"] = int(deep.get("recycle_every", 25))
    for flag, key in (("only", "only"), ("depth", "depth"), ("separator", "separator"), ("stray_threshold", "stray_threshold"),
                      ("stray_method", "stray_method"), ("embed_model", "embed_model"), ("stray_embed_threshold", "stray_embed_threshold"),
                      ("chat_model", "chat_model"), ("endpoint", "endpoint"), ("context", "num_ctx"), ("recycle_every", "recycle_every"),
                      ("swap_warn_mb", "swap_warn_mb"), ("swap_stop_mb", "swap_stop_mb"), ("sensitive_model", "sensitive_model"),
                      ("sensitive_min", "sensitive_min"), ("sensitive_ai_min", "sensitive_ai_min")):
        v = getattr(a, flag, None)
        if v is not None:
            d[key] = v
    for flag, key, val in (("no_files", "rename_files", False), ("no_folders", "rename_folders", False),
                           ("no_duplicates", "duplicates", False), ("no_sensitive", "sensitive", False),
                           ("sensitive_ai", "sensitive_ai", True), ("sensitive_ai_other", "sensitive_ai_other", True),
                           ("keep_leading_dates", "move_dates", False),
                           ("stray", "stray", True), ("titles", "titles", True)):
        if getattr(a, flag, False):
            d[key] = val
    if getattr(a, "timeout", None):
        d["timeout"] = float(a.timeout * 60)
    if getattr(a, "identical", None):
        d["identical"] = a.identical
    if getattr(a, "delete_identical", None):
        if getattr(a, "identical", None) and a.identical != a.delete_identical:
            raise ValueError("--identical and --delete-identical disagree; use one of them.")
        d["identical"] = a.delete_identical
    cfg = TidyConfig.from_dict(d)
    if cfg.titles and not cfg.chat_model:
        raise ValueError("--titles needs a local chat model: --chat-model phi4-mini (or set one in the TUI: Organize ▸ Choose deep-scan models).")
    if cfg.swap_warn_mb is not None or cfg.swap_stop_mb is not None:
        from . import memguard
        w, s_ = memguard.effective_limits(cfg.swap_warn_mb, cfg.swap_stop_mb)
        memguard.validate_limits(w, s_)
    cfg.validate()
    return cfg


def cmd_partition(a) -> int:
    from . import partition as partmod
    root = check_path(a.root, "root", must_exist=True)
    assert root is not None
    st = _settings()
    saved = st.get("partition") or {}
    p = partmod.Partition.load(root)
    if p is None or a.rebuild or a.by or a.max_files:
        by = a.by or (p.by if p else saved.get("by", "both"))
        mx = a.max_files or (p.max_files if p else int(saved.get("max_files", partmod.DEFAULT_MAX)))
        p = partmod.rebuild(root, by, mx)
        p.save()
        st.set("partition", {"by": by, "max_files": mx})
    if a.skip:
        p.mark(a.skip, "skipped")
        p.save()
    if a.reset:
        p.mark(a.reset, "pending", hash="", journal="", proposals=0)
        p.save()
    if a.json:
        print(json.dumps({"by": p.by, "max_files": p.max_files, "progress": p.progress(),
                          "parts": [{k: v for k, v in r.items() if k != "label"} for r in partmod.rows(p)]}, indent=1))
        return 0
    print(f"Partition of {root.name} · by {p.by} · at most {p.max_files} files per part · {len(p.parts)} parts")
    for r in partmod.rows(p):
        print(f"  {r['id']:>6}  {r['status']:<8} {r['files']:>6} files  {r['proposals']:>4} proposals  {r['label']}")
    print(p.progress_line())
    nxt = p.next_part()
    q = _q(str(root))
    if nxt is not None:
        print(f"Next: dirlume tidy {q} --part next   (part {nxt.id}; TUI: Organize ▸ Partition: work in parts)")
    else:
        print("Every part is finished.")
    return 0


def cmd_tidy(a) -> int:
    st = _settings()
    cfg = _tidy_config(a, st)
    root = check_path(a.root, "root", must_exist=True)
    assert root is not None
    if getattr(a, "part", None):
        from . import partition as partmod
        p = partmod.Partition.load(root)
        if p is None:
            raise ValueError(f"No partition yet. Build one first: dirlume partition {_q(str(root))}")
        if a.part == "next":
            nxt = p.next_part()
            if nxt is None:
                print("Every part is finished (dirlume partition FOLDER shows them).")
                return 0
            pid = nxt.id
        else:
            pid = a.part
        cfg = p.tidy_config(pid, cfg)
        cfg.validate()
        print(f"Part {pid}: {p.part(pid).label} · {p.progress_line()}", file=sys.stderr if a.json else sys.stdout)
    from . import memguard
    scope = (" · only " + ", ".join(cfg.only)) if cfg.only else ""
    print(f"Tidy (structure kept; bad names only) · {root.name}{scope} · depth {cfg.depth or 'all'} · identical files "
          f"{cfg.identical if cfg.duplicates else 'off'} · sensitive {('on + local classifier' if cfg.sensitive_ai else 'on') if cfg.sensitive else 'off'} · stray "
          + ((f"on ({cfg.embed_model}, local embeddings)" if cfg.stray_method == "embed" else "on (names)") if cfg.stray else "off")
          + " · titles " + (f"{cfg.chat_model} (local) · context {int(cfg.num_ctx)}" if cfg.titles else "off (no model)")
          + (f" · {memguard.PROTECTION.label()}" if cfg.titles or (cfg.stray and cfg.stray_method == "embed") else ""),
          file=sys.stderr if a.json else sys.stdout)
    _swap_banner()
    ws = Workspace(str(root), _scan_config(a, st))
    plan = ws.tidy(cfg)
    if a.json:   # machine-readable: only the counts-only JSON on stdout
        print(json.dumps(reviewmod.tidy_summary(plan), indent=1, ensure_ascii=False))
        return 0
    for line in reviewmod.summary_lines(plan):
        print(line)
    print(f"Plan saved: {reviewmod.plan_path(ws.root)}")
    if a.list:
        _print_items(plan, a.limit)
        r = plan.report
        for title, rows in (("Unfixable names (listed only)", [f"{u['src']}  ({', '.join(u['issues'])})" for u in r.get("unfixable", [])]),
                            ("Name already taken (listed only)", [f"{u['src']}  -> wanted {u['wanted']}" for u in r.get("name_taken", [])]),
                            ("Empty folders (listed only)", list(r.get("empty", []))), ("Junk files (listed only)", list(r.get("junk", [])))):
            if rows:
                print(f"\n{title}: {len(rows)}")
                for row in rows[: a.limit]:
                    print("  " + row)
                if len(rows) > a.limit:
                    print(f"  ... and {len(rows) - a.limit} more")
    q = _q(ws.root)
    print(f"Next (TUI, recommended): dirlume tui {q}  then Organize ▸ Review queue (V)\n"
          f"     (CLI): dirlume review {q} --list · dirlume review {q} --accept-all · dirlume plan-hash {q} · "
          f"dirlume apply-plan {q} --hash HASH --dry-run")
    return 0


def _swap_label(cfg) -> str:
    if not (cfg.swap_warn_mb or cfg.swap_stop_mb):
        return "swap guard off"
    if sys.platform != "darwin":
        return "swap guard idle (macOS only)"
    return "swap guard: used swap +" + " / +".join(
        x for x in (f"{cfg.swap_warn_mb:g} MB warn" if cfg.swap_warn_mb else "", f"{cfg.swap_stop_mb:g} MB stop" if cfg.swap_stop_mb else "") if x)


def _q(path: str) -> str:
    import shlex
    return shlex.quote(str(path))


def cmd_review(a) -> int:
    root = str(Path(a.root).expanduser().resolve())
    plan = reviewmod.ReviewPlan.load(root)
    changed = False
    if a.accept_all:
        n = plan.accept_all(a.min_confidence, include_inbox=not a.skip_inbox)
        print(f"Accepted {n} pending items.")
        changed = True
    for iid in a.accept or []:
        plan.accept(iid)
        changed = True
    for iid in a.reject or []:
        plan.reject(iid)
        changed = True
    for iid in a.reset or []:
        plan.reset(iid)
        changed = True
    for iid in getattr(a, "keeper", None) or []:
        print(f"Keeper of {iid}'s group is now: {plan.next_keeper(iid)}")
        changed = True
    if a.edit:
        if a.para is None and a.subfolder is None and a.name is None:
            raise ValueError("--edit needs at least one of --para, --subfolder, --name")
        it = plan.edit(a.edit, a.para, a.subfolder, a.name)
        print(f"Edited {it.id}: {it.target}")
        changed = True
    if a.learn_rules:
        st = _settings()
        rules = reviewmod.learned_rules(plan, st.get("rules", []) or [])
        for r in rules:
            Rule.from_dict(r)
        st.set("rules", rules)
        print(f"Saved decisions as user rules: {sum(1 for r in rules if str(r.get('name', '')).startswith(reviewmod.LEARNED_PREFIX))} learned rules.")
    if a.finalize:
        h = plan.finalize()
        changed = True
        print(f"Plan finalised. Hash: {h}")
    if changed:
        plan.save()
    for line in reviewmod.summary_lines(plan):
        print(line)
    if a.list or not changed:
        _print_items(plan, a.limit)
    return 0


def cmd_plan_hash(a) -> int:
    root = str(Path(a.root).expanduser().resolve())
    plan = reviewmod.ReviewPlan.load(root)
    if not plan.hash:
        if not plan.counts()["accepted"]:
            raise ValueError(f"Nothing accepted yet. Review first: dirlume review {_q(root)} --accept-all")
        plan.finalize()
        plan.save()
    elif plan.compute_hash() != plan.hash:
        raise applymod.SafetyError("The plan file changed after it was finalised. Review it again (dirlume review ROOT --finalize).")
    print(plan.hash)
    if a.export:
        out = Path(a.export).expanduser()
        out.write_text(f"{plan.hash}  {reviewmod.plan_path(root)}\n", encoding="utf-8")
        print(f"Exported to {out}", file=sys.stderr)
    return 0


def cmd_apply_plan(a) -> int:
    root = str(Path(a.root).expanduser().resolve())
    plan = reviewmod.ReviewPlan.load(root)
    if plan.is_tidy and a.mode != "in-place":
        raise ValueError("A tidy plan renames inside the folder itself (journaled; dirlume undo reverts it): use --mode in-place.")
    print(reviewmod.dry_run(plan, a.hash, a.limit))
    warn = reviewmod.delete_warning(plan)
    if warn:
        print(("\033[1;31m" if sys.stdout.isatty() else "") + warn + ("\033[0m" if sys.stdout.isatty() else ""))
    if a.dry_run:
        print("Dry run only. Nothing changed.")
        return 0
    need = reviewmod.permanent_count(plan)
    if need:
        want = reviewmod.permanent_confirm_text(plan)
        if (a.confirm or "").strip() != want:
            if a.confirm or a.yes or not sys.stdin.isatty():
                raise reviewmod.PlanMismatch(f"Permanent delete refused: the confirmation must be exactly --confirm '{want}'. Nothing changed.")
            try:
                typed = input(f"UNDO IS IMPOSSIBLE. Type exactly '{want}' to continue: ").strip()
            except EOFError:
                typed = ""
            if typed != want:
                print("Confirmation did not match. Nothing changed.")
                return 1
            a.confirm = typed
        a.yes = True
    if not a.yes:
        try:
            ans = input(f"Apply the reviewed plan {a.hash[:12]} ({a.mode})? [y/N] ").strip().lower()
        except EOFError:
            ans = ""
        if ans != "y":
            print("Cancelled.")
            return 1
    path = reviewmod.apply_reviewed(plan, a.hash, a.mode, a.dest, confirm=a.confirm)
    stats = applymod.journal_result(path)
    if stats:
        print(f"Identical copies: trashed {stats.get('trashed', 0)} · permanently deleted {stats.get('deleted', 0)} · "
              f"skipped after re-verify {stats.get('skipped', 0)} (manifest in .dirlume/identical/)")
    print(f"Applied. Journal: {path}  · undo: dirlume undo {_q(root)}")
    return 0


def _handoff_config(a, st: Settings):
    from .handoff import HandoffConfig
    cfg = HandoffConfig.from_dict(st.get("handoff"))
    if not cfg.vault and st.get("deep.vault"):
        cfg.vault = str(st.get("deep.vault"))
    for flag, key in (("vault", "vault"), ("files_dir", "files_dir"), ("staging", "staging")):
        v = getattr(a, flag, None)
        if v:
            setattr(cfg, key, v)
    if getattr(a, "front_matter", False):
        cfg.front_matter = True
    if cfg.vault:
        cfg.vault = str(check_path(cfg.vault, "vault", must_exist=True))
    if cfg.files_dir:
        cfg.files_dir = str(check_path(cfg.files_dir, "files"))
    return cfg


def cmd_handoff(a) -> int:
    from . import handoff
    st = _settings()
    cfg = _handoff_config(a, st)
    root = str(Path(a.root).expanduser().resolve())
    plan = reviewmod.ReviewPlan.load(root)
    m = handoff.manifest(plan, a.hash, cfg)
    for line in handoff.summary_lines(m):
        print(line)
    if a.list:
        for line in handoff.detail_lines(m, a.limit):
            print("  " + line)
    if not a.approve:
        print("Nothing was written. To export verified copies for manual placement, approve this exact manifest:")
        print(f"  dirlume handoff {_q(root)} --hash {plan.hash} --approve {m['hash'][:16]}")
        return 0
    res = handoff.export(plan, a.hash, a.approve, cfg)
    for line in res.lines():
        print(line)
    print("Nothing was written to a vault. Place the copies by hand (Markdown into the vault, other files into your files folder).")
    return 0


def cmd_sb_para(a) -> int:
    from . import handoff
    from .sbpara import WRITES, SbParaConfig, run
    st = _settings()
    cfg = SbParaConfig.from_dict(st.get("sbpara"))
    for flag, key in (("sb_para", "path"), ("staging", "staging"), ("remote", "remote")):
        v = getattr(a, flag, None)
        if v:
            setattr(cfg, key, v)
    if a.timeout:
        cfg.timeout = a.timeout * 60
    root = str(Path(a.root).expanduser().resolve())
    approved = False
    if a.command in WRITES:
        if not (a.approve and a.hash):
            print(f"sb-para {a.command} changes files: it needs --hash PLAN_HASH --approve MANIFEST_HASH "
                  f"(see: dirlume handoff {_q(root)} --hash PLAN_HASH). Nothing was run.", file=sys.stderr)
            return 2
        plan = reviewmod.ReviewPlan.load(root)
        hcfg = _handoff_config(argparse.Namespace(vault=a.vault, files_dir=a.files_dir), st)
        handoff.check_approval(handoff.manifest(plan, a.hash, hcfg), a.approve)
        approved = True
    vault = st.get("handoff.vault") or st.get("deep.vault") or ""
    res = run(cfg, a.command, a.n, approved=approved, avoid=[root, vault])
    print(res.line())
    if res.output_tail:
        print(res.output_tail)
    return 0 if res.returncode == 0 else 3


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = build_parser()
    if not argv or argv[0] not in SUBCOMMANDS | {"-h", "--help", "--version"}:
        argv = ["tui", *argv]
    a = parser.parse_args(argv)
    try:
        return a.func(a)
    except KeyboardInterrupt:
        return 130
    except SwapStop as exc:
        print(f"STOPPED (swap protection): {exc}", file=sys.stderr)
        print("Nothing partial was written. Let swap settle (zsh: sysctl vm.swapusage), then run the same command again; "
              "cached answers are reused.", file=sys.stderr)
        return SWAP_STOP_EXIT
    except (OSError, KeyError, ValueError, IndexError, applymod.SafetyError, applymod.ChangedError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
