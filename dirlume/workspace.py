"""The shared in-memory model used by the TUI, the web view and the CLI, plus session files."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict
from pathlib import Path

from . import apply as applymod
from . import cluster, dupes, insights, memguard, review, strategy
from .llm import LLMConfig, enrich, suggest_folders, suggest_stems
from .naming import METHOD_PRESET, NamingConvention, preset
from .ops import Cancelled, Tracker
from .proposal import DEFAULT_SPECS, Proposal, Spec, build, file_name
from .rules import Facts, analyse, facts_from_dict
from .scan import ScanConfig, Tree, scan
from .userrules import Rule

SESSION_VERSION = 1


class StaleJob(Exception):
    """A newer scan or propose started; discard these results instead of writing them."""


ALGORITHMS = {
    "rules": "Rules (keywords, paths, dates)",
    "llm": "LLM (model decides every file)",
    "hybrid": "Hybrid rules + LLM (model where confident)",
    "tfidf": "Content clusters (TF-IDF + k-means)",
    "agglomerative": "Content clusters (TF-IDF + agglomerative)",
    "embed": "Embedding clusters (server /embeddings)",
    "date": "Date events (gap clustering)",
}
CLUSTER_ALGOS = {"tfidf", "agglomerative", "embed", "date"}


class Workspace:
    def __init__(self, root: str | Path | None = None, scan_config: ScanConfig | None = None,
                 llm: LLMConfig | None = None):
        self.root = str(Path(root).expanduser().resolve()) if root else ""
        self.scan_config = scan_config or ScanConfig()
        self.llm = llm or LLMConfig()
        self.tree: Tree | None = None
        self.facts: dict[str, Facts] = {}
        self.rule_facts: dict[str, Facts] = {}
        self.llm_facts: dict[str, Facts] = {}
        self.proposals: list[Proposal] = []
        self.selected: str | None = None
        self.messages: list[str] = []
        self.theme = ""  # "" = the user's last-used theme (settings.json), else the default
        self.version = 0
        self.data_version = 0
        self.lock = threading.RLock()
        self.naming: NamingConvention = NamingConvention()
        self.naming_auto = True          # follow the selected method's natural convention
        self.algorithm = "hybrid"
        self.cluster_k = 0
        self.embed_model = ""
        self.user_rules: list[Rule] = []
        self.ops = Tracker()
        self.strategies: list[strategy.Strategy] = []
        self.rank_model = ""              # 1.6.2: the local model that ranked the strategies ("" = rules)
        self.dup_groups: list[dupes.DupGroup] | None = None
        self.similar: list[list[str]] = []
        self.cache_path: Path | None = None
        self.last_strategy = ""          # strategy id the user last chose (survives rescans)
        self.job_gen = 0                 # incremented at the start of each scan/propose; stale writers bail out
        self.review: review.ReviewPlan | None = None   # 1.2 deep-scan plan under review

    # --- pipeline --------------------------------------------------------
    def touch(self, data: bool = True) -> None:
        self.version += 1
        if data:
            self.data_version += 1

    def begin_job(self) -> int:
        """Mark a new scan/propose generation so an older worker cannot commit over it."""
        with self.lock:
            self.job_gen += 1
            return self.job_gen

    def job_current(self, gen: int | None) -> bool:
        return gen is None or gen == self.job_gen

    def strategy_id_of(self, prop: Proposal) -> str:
        """The strategy / spec key a proposal corresponds to (origin, else inferred)."""
        if prop.origin:
            return prop.origin
        if (prop.algorithm in CLUSTER_ALGOS and prop.spec.method == "keep" and not prop.spec.inner
                and not prop.spec.overrides and prop.label == ALGORITHMS.get(prop.algorithm, "")):
            return f"@{prop.algorithm}"
        return prop.spec.key()

    def find_proposal(self, sid: str) -> Proposal | None:
        for p in self.proposals:
            if self.strategy_id_of(p) == sid:
                return p
        if sid and not sid.startswith("@"):
            try:
                want = Spec.parse(strategy.CANDIDATES[sid][0] if sid in strategy.CANDIDATES else sid)
            except (KeyError, ValueError):
                want = None
            if want is not None:
                for p in self.proposals:
                    if p.spec == want:
                        return p
        return None

    def select_strategy(self, sid: str) -> Proposal | None:
        """Point selected at the proposal for this strategy if one already exists."""
        p = self.find_proposal(sid)
        if p is None:
            return None
        with self.lock:
            changed = self.selected != p.id or self.last_strategy != sid
            self.selected = p.id
            self.last_strategy = sid
            if changed:
                self.touch(data=False)
        return p

    def select_proposal(self, pid: str) -> Proposal:
        """Select an existing proposal and remember its strategy so a later rescan stays aligned."""
        p = self.get(pid)
        with self.lock:
            changed = self.selected != p.id
            self.selected = p.id
            sid = self.strategy_id_of(p)
            if sid:
                self.last_strategy = sid
            if changed:
                self.job_gen += 1  # a direct user choice supersedes an older strategy worker
                self.touch(data=False)
        return p

    def scan(self, progress=None, incremental: bool = True, gen: int | None = None) -> Tree:
        if not self.root:
            raise ValueError("Choose a folder first.")
        op = self.ops.start("scan")
        try:
            tree = scan(self.root, self.scan_config, progress, tracker=self.ops, op=op,
                        previous=self.tree if incremental else None, cache_path=self.cache_path)
            self.ops.phase(op, "rules", len(tree.files))
            facts = analyse(tree)
            op.done = len(tree.files)
            old_tags = {f.rel: self.facts[f.id].tags for f in (self.tree.files if self.tree else []) if f.id in self.facts}
            for f in tree.files:
                if f.rel in old_tags:
                    facts[f.id].tags = list(old_tags[f.rel])
            self.ops.phase(op, "strategies")
            strats, _ = strategy.rank(tree, facts)
        except Cancelled:
            self.ops.finish(op, "cancelled")
            raise
        except memguard.SwapStop:
            self.ops.finish(op, "failed", "stopped by swap protection; nothing partial kept")
            raise
        except Exception as exc:
            self.ops.finish(op, "failed", str(exc))
            raise
        with self.lock:
            if not self.job_current(gen):
                raise StaleJob()
            self.tree = tree
            self.rule_facts = facts
            self.llm_facts = {}
            self.facts = {k: v for k, v in facts.items()}
            self.proposals = []
            self.selected = None
            self.strategies = strats
            self.dup_groups = None
            self.touch()
        self.ops.finish(op, "done", tree.note)
        return tree

    def index(self, index: str | None = None, max_files: int | None = None, progress=None, verbose=None):
        """2.0.0-a1: fill this root's content-hash index (indexdb). Read-only on the tree; no extraction, no models."""
        from . import indexdb
        if not self.root:
            raise ValueError("Choose a folder first.")
        return indexdb.build_index(self.root, self.scan_config, index=index, max_files=max_files, progress=progress,
                                   verbose=verbose)

    def analyse_llm(self, progress=None) -> list[str]:
        assert self.tree
        if not self.llm.active:
            return ["No model selected (rules-only mode)."]
        op = self.ops.start("LLM analysis", len(self.tree.files), "asking the model")
        try:
            base = {k: facts_from_dict(v.to_dict()) for k, v in self.rule_facts.items()}
            with self.model_run("LLM analysis"):
                facts, errors = enrich(self.llm, self.tree.files, base, progress, tracker=self.ops, op=op)
        except Cancelled:
            self.ops.finish(op, "cancelled")
            raise
        except memguard.SwapStop:
            self.ops.finish(op, "failed", "stopped by swap protection; nothing partial kept")
            raise
        with self.lock:
            self.llm_facts = facts
            self.facts = self.facts_for(self.algorithm)
            self.touch()
        self.ops.finish(op, "done", f"{len(errors)} batch errors" if errors else "")
        return errors

    def facts_for(self, algorithm: str) -> dict[str, Facts]:
        if algorithm == "rules" or not self.llm_facts:
            return dict(self.rule_facts)
        if algorithm == "llm":
            return dict(self.llm_facts)
        out = {}
        for k, rf in self.rule_facts.items():
            lf = self.llm_facts.get(k)
            out[k] = lf if lf is not None and lf.engine != "rules" and lf.confidence >= max(0.5, rf.confidence - 0.1) else rf
        return out

    def set_algorithm(self, algorithm: str) -> None:
        if algorithm not in ALGORITHMS:
            raise ValueError(f"algorithm must be one of {', '.join(ALGORITHMS)}")
        with self.lock:
            self.algorithm = algorithm
            if self.rule_facts:
                self.facts = self.facts_for(algorithm)
            self.touch()

    def rank_strategies(self) -> list[str]:
        assert self.tree
        op = self.ops.start("rank strategies")
        try:
            with self.model_run("rank strategies"):
                strats, errors = strategy.rank(self.tree, self.facts, self.llm if self.llm.active else None, self.ops, op)
        except Cancelled:
            self.ops.finish(op, "cancelled")
            raise
        except memguard.SwapStop:
            self.ops.finish(op, "failed", "stopped by swap protection; nothing partial kept")
            raise
        self.strategies = strats
        self.rank_model = getattr(strategy.rank, "last_model", "") or ""     # 1.6.2: the model that actually ranked
        self.touch()
        self.ops.finish(op, "done")
        return errors

    def naming_for(self, spec: Spec) -> NamingConvention:
        if not self.naming_auto:
            return self.naming
        pid = METHOD_PRESET.get(spec.method, "iso-kebab")
        conv = preset(pid)
        conv.version_format = self.naming.version_format
        conv.target_os = self.naming.target_os
        conv.max_length = self.naming.max_length
        conv.use_llm_stems = self.naming.use_llm_stems
        return conv

    def cluster_assign(self, algorithm: str) -> dict[str, list[str]]:
        assert self.tree
        op = self.ops.start(f"clustering ({algorithm})", len(self.tree.files))
        try:
            if algorithm in ("tfidf", "agglomerative"):
                a = cluster.tfidf_assign(self.tree.files, self.facts, self.cluster_k,
                                         "agglomerative" if algorithm == "agglomerative" else "kmeans", op)
            elif algorithm == "embed":
                if not self.llm.active or self.llm.provider == "rules":
                    raise RuntimeError("Embedding clusters need a model server (Models ▸ Choose model).")
                key = (self.llm.auth() or "").removeprefix("Bearer ")
                with self.model_run("embedding clusters"):
                    a = cluster.embed_assign(self.tree.files, self.facts, self.llm.base_url(), self.embed_model or self.llm.model_name(),
                                             self.cluster_k, key, op)
            else:
                a = cluster.date_assign(self.tree.files, self.facts)
        except Cancelled:
            self.ops.finish(op, "cancelled")
            raise
        except memguard.SwapStop:
            self.ops.finish(op, "failed", "stopped by swap protection; nothing partial kept")
            raise
        except Exception as exc:
            self.ops.finish(op, "failed", str(exc))
            raise
        self.ops.finish(op, "done", f"{len({tuple(v) for v in a.values()})} groups")
        return a

    def _build(self, spec: Spec, label: str | None = None, assign=None, algorithm: str | None = None,
               origin: str = "") -> Proposal:
        assert self.tree
        p = build(self.tree, self.facts, spec, label=label, naming=self.naming_for(spec), assign=assign,
                  algorithm=algorithm or self.algorithm, rules=self.user_rules or None)
        if origin:
            p.origin = origin
        elif assign is not None and (algorithm or self.algorithm) in CLUSTER_ALGOS:
            p.origin = f"@{algorithm or self.algorithm}"
        else:
            p.origin = spec.key()
        return p

    def proposal_for(self, sid: str, label: str | None = None) -> Proposal:
        """Build one proposal from a strategy id (`para`, `para>chrono`, `flatten`, `@tfidf`, …)."""
        if sid.startswith("@"):
            algo = sid[1:]
            if algo not in CLUSTER_ALGOS:
                raise ValueError(f"unknown algorithm {sid}")
            a = self.cluster_assign(algo)
            return self._build(Spec("keep"), label=label or ALGORITHMS[algo], assign=a, algorithm=algo, origin=sid)
        if sid in strategy.CANDIDATES:
            raw, lbl, _naming = strategy.CANDIDATES[sid]
            return self._build(Spec.parse(raw), label=label or lbl, origin=sid)
        return self._build(Spec.parse(sid), label=label, origin=sid)

    def propose(self, specs: list[Spec] | None = None, preferred: str | None = None,
                gen: int | None = None) -> list[Proposal]:
        """Build proposals. When *specs* is omitted the default set is used and *preferred*
        (or ``last_strategy``) is placed first and selected so a rescan keeps the chosen method."""
        assert self.tree
        if not self.job_current(gen):
            return list(self.proposals)
        if preferred is None and specs is None:
            preferred = self.last_strategy or None
        tree = self.tree
        props: list[Proposal] = []
        if self.algorithm in CLUSTER_ALGOS:
            a = self.cluster_assign(self.algorithm)
            props.append(self._build(Spec("keep"), label=ALGORITHMS[self.algorithm], assign=a,
                                     algorithm=self.algorithm, origin=f"@{self.algorithm}"))
        props += [self._build(s) for s in (specs if specs is not None else DEFAULT_SPECS)]
        if preferred:
            match = self._match_in(props, preferred)
            if match is None:
                extra = self.proposal_for(preferred)
                props.insert(0, extra)
                match = extra
            elif props[0] is not match:
                props.remove(match)
                props.insert(0, match)
        with self.lock:
            if not self.job_current(gen) or self.tree is not tree:
                return list(self.proposals)
            self.proposals = props
            if preferred:
                self.last_strategy = preferred
            elif self.proposals and not self.last_strategy:
                self.last_strategy = self.strategy_id_of(self.proposals[0])
            self.selected = self.proposals[0].id if self.proposals else None
            self.touch()
            return self.proposals

    def _match_in(self, props: list[Proposal], sid: str) -> Proposal | None:
        for p in props:
            if self.strategy_id_of(p) == sid:
                return p
        if sid and not sid.startswith("@"):
            try:
                want = Spec.parse(strategy.CANDIDATES[sid][0] if sid in strategy.CANDIDATES else sid)
            except (KeyError, ValueError):
                want = None
            if want is not None:
                for p in props:
                    if p.spec == want:
                        return p
        return None

    def add_proposal(self, spec: Spec | str, label: str | None = None) -> Proposal:
        assert self.tree
        if isinstance(spec, str):
            p = self.proposal_for(spec, label=label)
            self.last_strategy = spec
            return self._add(p)
        p = self._build(spec, label=label)
        self.last_strategy = p.origin or spec.key()
        return self._add(p)

    def _add(self, p: Proposal) -> Proposal:
        with self.lock:
            self.proposals.append(p)
            self.selected = p.id
            self.touch()
            return p

    def set_naming(self, conv: NamingConvention, auto: bool = False) -> int:
        """Re-render every file name in every proposal with a new convention, keeping folders
        (and manual folder edits). Returns the number of names changed."""
        conv.validate()
        with self.lock:
            self.naming, self.naming_auto = conv, auto
            changed = 0
            if not self.tree:
                return 0
            byid = self.tree.by_id()
            for prop in self.proposals:
                c = self.naming_for(prop.spec)
                prop.naming = c.to_dict()
                taken: dict[str, set[str]] = {}
                seq: dict[str, int] = {}
                for fid, t in sorted(prop.targets.items(), key=lambda kv: byid[kv[0]].rel.lower() if kv[0] in byid else kv[1]):
                    if fid not in byid:
                        continue
                    folder = t.rpartition("/")[0]
                    seq[folder] = seq.get(folder, c.seq_start - 1) + 1
                    import re as _re
                    jd = ""
                    for part in reversed(folder.split("/")):
                        m = _re.match(r"^(\d{2}) ", part)
                        if m:
                            jd = f"{m.group(1)}.{seq[folder]:02d}"
                            break
                    name = file_name(byid[fid], self.facts[fid], c, jd, seq[folder])
                    from .names import dedupe
                    used = taken.setdefault(folder.lower(), set())
                    name = dedupe(name, used)
                    used.add(name.lower())
                    new = f"{folder}/{name}" if folder else name
                    if new != t:
                        changed += 1
                    prop.targets[fid] = new
            self.touch()
            return changed

    def llm_name_stems(self) -> tuple[int, list[str]]:
        """Naming stage: the model reads contents to propose meaningful name stems."""
        assert self.tree
        op = self.ops.start("LLM name stems", len(self.tree.files), "reading contents")
        try:
            with self.model_run("LLM name stems"):
                n, errors = suggest_stems(self.llm, self.tree.files, self.facts, self.ops, op)
        except Cancelled:
            self.ops.finish(op, "cancelled")
            raise
        except memguard.SwapStop:
            self.ops.finish(op, "failed", "stopped by swap protection; nothing partial kept")
            raise
        for fid, fa in self.facts.items():  # keep stems in the source fact sets too
            for src in (self.rule_facts, self.llm_facts):
                if fid in src:
                    src[fid].stem = fa.stem
        self.ops.finish(op, "done", f"{n} stems")
        self.set_naming(self.naming, self.naming_auto)
        return n, errors

    # --- duplicates, search, tags, stats, report --------------------------
    def find_dupes(self) -> list[dupes.DupGroup]:
        assert self.tree
        op = self.ops.start("duplicates", 0, "hashing")
        try:
            groups = dupes.find_duplicates(self.tree, op)
            self.similar = dupes.similar_names(self.tree)
        except Cancelled:
            self.ops.finish(op, "cancelled")
            raise
        except memguard.SwapStop:
            self.ops.finish(op, "failed", "stopped by swap protection; nothing partial kept")
            raise
        self.dup_groups = groups
        self.ops.finish(op, "done", f"{len(groups)} groups")
        self.touch()
        return groups

    def merge_dupes(self, groups: list[dupes.DupGroup] | None = None) -> Path:
        assert self.tree
        groups = groups if groups is not None else (self.dup_groups or [])
        if not groups:
            raise ValueError("No duplicates to merge. Run Tools ▸ Find duplicates first.")
        op = self.ops.start("merge duplicates", sum(len(g.ids) - 1 for g in groups))
        try:
            path = dupes.merge(self.tree, groups, op)
        except BaseException as exc:
            self.ops.finish(op, "cancelled" if isinstance(exc, Cancelled) else "failed", str(exc))
            raise
        self.ops.finish(op, "done")
        self.messages.append(f"Moved duplicates to .dirlume/duplicates. Undo with History ▸ Undo. Journal: {path}")
        self.scan()
        return path

    def search(self, text: str, limit: int | None = None):
        assert self.tree
        dup_ids = {i for g in (self.dup_groups or []) for i in g.ids}
        return insights.search(self.tree, self.facts, text, dup_ids, limit)

    def tag(self, fids: list[str], tag: str, remove: bool = False) -> int:
        tag = tag.strip()
        if not tag:
            raise ValueError("Empty tag")
        n = 0
        for fid in fids:
            for src in (self.facts, self.rule_facts, self.llm_facts):
                fa = src.get(fid)
                if fa is None:
                    continue
                if remove and tag in fa.tags:
                    fa.tags.remove(tag)
                elif not remove and tag not in fa.tags:
                    fa.tags.append(tag)
            n += 1
        self.touch()
        return n

    def stats(self) -> dict:
        assert self.tree
        return insights.stats(self.tree, self.facts, self.dup_groups)

    def report(self, pid: str | None = None, fmt: str = "md") -> str:
        assert self.tree
        return insights.report(self.tree, self.get(pid), self.facts, fmt)

    def recover(self) -> list[str]:
        out = applymod.recover(self.root)
        if out and self.tree:
            self.scan()
        return out

    def model_run(self, name: str):
        """1.3: every model-backed operation runs inside the swap guard (memguard). The unload asks a local Ollama
        to drop the model (keep_alive 0); other servers are left alone. Protection off = limits 0 = never acts."""
        def unload(model: str) -> bool:
            try:
                return memguard.unload_url(self.llm.base_url(), model or self.llm.model_name())
            except Exception:
                return False
        return memguard.guarded(name, unload=unload)

    def llm_folder_names(self, prop: Proposal) -> int:
        """Ask the LLM for better names of topic folders (depth >= 2) in a proposal."""
        kids = prop.children()
        folders = {f: [c.rpartition("/")[2] if not c.startswith("#") else prop.targets[c[1:]].rpartition("/")[2]
                       for c in kids.get(f, [])] for f in prop.folders() if "/" in f}
        with self.model_run("LLM folder names"):
            names = suggest_folders(self.llm, folders)
        n = 0
        for path in sorted(names, key=lambda p: -p.count("/")):
            if names[path] != path.rpartition("/")[2]:
                try:
                    prop.rename_folder(path, names[path])
                    n += 1
                except (KeyError, ValueError):
                    pass
        self.touch()
        return n

    def get(self, pid: str | None = None) -> Proposal:
        pid = pid or self.selected
        for p in self.proposals:
            if p.id == pid or p.label == pid:
                return p
        raise KeyError(f"No proposal {pid!r}")

    def duplicate(self, pid: str) -> Proposal:
        src = self.get(pid)
        p = Proposal.from_dict(json.loads(json.dumps(src.to_dict())))
        import uuid
        p.id = "p" + uuid.uuid4().hex[:7]
        p.label = src.label + " (copy)"
        with self.lock:
            self.proposals.append(p)
            self.touch()
        return p

    def apply(self, pid: str | None, mode: str, dest: str | None = None, progress=None) -> Path:
        assert self.tree
        prop = self.get(pid)
        if mode not in ("in-place", "copy"):
            raise ValueError("mode must be 'in-place' or 'copy'")
        if mode == "copy" and not dest:
            raise ValueError("A destination folder is required for copy mode.")
        op = self.ops.start(f"apply ({mode})", len(prop.targets))

        def prog(i: int, n: int) -> None:
            op.total, op.done = n, i
            if progress:
                progress(i, n)
        try:
            path = (applymod.apply_in_place(self.tree, prop, prog, op) if mode == "in-place"
                    else applymod.apply_copy(self.tree, prop, dest, prog, op))
        except BaseException as exc:
            self.ops.finish(op, "cancelled" if isinstance(exc, Cancelled) else "failed",
                            "rolled back" + (f": {exc}" if not isinstance(exc, Cancelled) else ""))
            raise
        self.ops.finish(op, "done", str(path.name))
        if mode == "in-place":
            self.scan()  # model updates to reflect every rename
        self.messages.append(f"Applied {prop.label} ({mode}). Journal: {path}")
        return path

    # --- 1.2 deep scan / review / hashed apply --------------------------------
    def deep_scan(self, cfg=None, backends=None) -> review.ReviewPlan:
        """Run the local-only deep scan on the open folder; the plan is kept and saved under .dirlume/review."""
        from .deepscan import deep_scan
        if not self.root:
            raise ValueError("Open a folder first.")
        op = self.ops.start("deep scan")
        try:
            plan = deep_scan(self.root, cfg, self.user_rules, backends, self.ops, op, self.scan_config)
        except BaseException as exc:
            self.ops.finish(op, "cancelled" if isinstance(exc, Cancelled) else "failed", "" if isinstance(exc, Cancelled) else type(exc).__name__)
            raise
        self.ops.finish(op, "done", f"{len(plan.items)} proposals · {len(plan.skipped)} skipped")
        plan.save()
        with self.lock:
            self.review = plan
            self.touch(data=False)
        return plan

    def tidy(self, cfg=None, ask_title=None) -> review.ReviewPlan:
        """1.3: tidy the open folder (structure kept, bad names only); the plan is kept and saved under .dirlume/review."""
        from .tidy import tidy_scan
        if not self.root:
            raise ValueError("Open a folder first.")
        op = self.ops.start("tidy")
        try:
            plan = tidy_scan(self.root, cfg, self.ops, op, ask_title=ask_title)
        except BaseException as exc:
            self.ops.finish(op, "cancelled" if isinstance(exc, Cancelled) else "failed", "" if isinstance(exc, Cancelled) else type(exc).__name__)
            raise
        self.ops.finish(op, "done", f"{len(plan.items)} proposals")
        plan.save()
        if getattr(cfg, "part", ""):
            from .partition import on_scanned
            on_scanned(self.root, cfg.part, len(plan.items))
        with self.lock:
            self.review = plan
            self.touch(data=False)
        return plan

    def load_review(self) -> review.ReviewPlan | None:
        if self.root and review.plan_path(self.root).is_file():
            self.review = review.ReviewPlan.load(self.root)
        return self.review

    def apply_reviewed(self, expected_hash: str, mode: str = "in-place", dest: str | None = None, confirm: str | None = None) -> Path:
        if self.review is None and self.load_review() is None:
            raise FileNotFoundError("No reviewed plan. Run a deep scan and review it first.")
        assert self.review is not None
        op = self.ops.start(f"apply reviewed plan ({mode})")

        def prog(i: int, n: int) -> None:
            op.total, op.done = n, i
        try:
            path = review.apply_reviewed(self.review, expected_hash, mode, dest, prog, op, confirm=confirm)
        except BaseException as exc:
            self.ops.finish(op, "cancelled" if isinstance(exc, Cancelled) else "failed",
                            "rolled back" + (f": {exc}" if not isinstance(exc, Cancelled) else ""))
            raise
        self.ops.finish(op, "done", path.name)
        if mode == "in-place":
            self.scan()
        self.messages.append(f"Applied reviewed plan {expected_hash[:12]} ({mode}). Journal: {path}")
        return path

    def learn_rules(self, existing: list[dict] | None = None) -> list[dict]:
        """Accepted/rejected review decisions -> user rules (returned as dicts and loaded into the workspace)."""
        if self.review is None:
            raise ValueError("No review plan to learn from.")
        rules = review.learned_rules(self.review, existing if existing is not None else [r.to_dict() for r in self.user_rules])
        self.user_rules = [Rule.from_dict(r) for r in rules]
        return rules

    def undo(self, journal: str | None = None) -> str:
        summary = applymod.undo(self.root, journal)
        from .partition import refresh_after_undo
        refresh_after_undo(self.root)
        self.scan()
        return summary

    # --- tree shape for the terminal views (2D tree/graph and 3D) ----------
    def children(self, which: str = "current"):
        """(children, counts, label_fn, title) where children maps a folder path ("" = root) to child keys;
        file keys are "#<file id>"."""
        assert self.tree
        from .termgraph import counts_for
        if which != "current":
            prop = self.get(which)
            kids = prop.children()
            counts = counts_for(list(prop.targets.values()))

            def plabel(k: str) -> str:
                return prop.targets[k[1:]].rpartition("/")[2] if k.startswith("#") else k.rpartition("/")[2]
            return kids, counts, plabel, prop.label
        tree = self.tree
        ck: dict[str, list[str]] = {"": []}
        for d in tree.dirs:
            ck.setdefault(d, [])
            ck.setdefault(d.rpartition("/")[0], []).append(d)
        for f in tree.files:
            ck.setdefault(f.parent, []).append("#" + f.id)
        byid = tree.by_id()
        counts = counts_for([f.rel for f in tree.files])

        def clabel(k: str) -> str:
            return byid[k[1:]].name if k.startswith("#") else k.rpartition("/")[2]
        return ck, counts, clabel, "Current structure"

    # --- graph for the web/in-terminal view --------------------------------
    def graph(self, which: str = "current", include_files: bool = True) -> dict:
        """Nodes/edges for the web views. Every node carries a 'branch' (index of its
        top-level folder) so all views colour branches the same way."""
        assert self.tree
        nodes = [{"data": {"id": "/", "label": Path(self.root).name or "/", "type": "root", "path": "",
                           "count": len(self.tree.files), "branch": -1}}]
        edges = []
        if which == "current":
            folders = list(self.tree.dirs)
            files = [(f.id, f.rel) for f in self.tree.files]
        else:
            prop = self.get(which)
            folders = prop.folders()
            files = sorted(prop.targets.items(), key=lambda kv: kv[1])
        counts: dict[str, int] = {}
        for _, rel in files:
            parent = rel.rpartition("/")[0]
            while True:
                counts[parent] = counts.get(parent, 0) + 1
                if not parent:
                    break
                parent = parent.rpartition("/")[0]
        tops = [d for d in folders if "/" not in d]
        branch = {t: i for i, t in enumerate(tops)}

        def br(path: str) -> int:
            return branch.get(path.split("/")[0], -1) if "/" in path or path in branch else -1
        for d in folders:
            parent = d.rpartition("/")[0]
            nodes.append({"data": {"id": "d:" + d, "label": d.rpartition("/")[2], "type": "dir", "path": d,
                                   "count": counts.get(d, 0), "branch": br(d), "depth": d.count("/") + 1}})
            edges.append({"data": {"id": f"e:{d}", "source": "d:" + parent if parent else "/", "target": "d:" + d}})
        if include_files:
            byid = self.tree.by_id()
            for fid, rel in files:
                parent = rel.rpartition("/")[0]
                fa = self.facts.get(fid)
                nodes.append({"data": {"id": "f:" + fid, "label": rel.rpartition("/")[2], "type": "file", "path": rel,
                                       "fid": fid, "was": byid[fid].rel if fid in byid else "", "branch": br(rel),
                                       "parent": parent, "reason": fa.reason if fa else ""}})
                edges.append({"data": {"id": f"e:f:{fid}", "source": "d:" + parent if parent else "/", "target": "f:" + fid}})
        return {"nodes": nodes, "edges": edges}

    # --- sessions ---------------------------------------------------------
    def to_dict(self) -> dict:
        return {"dirlume_session": SESSION_VERSION, "root": self.root, "scan_config": asdict(self.scan_config),
                "llm": self.llm.to_dict(), "tree": self.tree.to_dict() if self.tree else None,
                "facts": {k: v.to_dict() for k, v in self.facts.items()},
                "rule_facts": {k: v.to_dict() for k, v in self.rule_facts.items()},
                "llm_facts": {k: v.to_dict() for k, v in self.llm_facts.items()},
                "proposals": [p.to_dict() for p in self.proposals], "selected": self.selected,
                "theme": self.theme, "naming": self.naming.to_dict(), "naming_auto": self.naming_auto,
                "algorithm": self.algorithm, "rules": [r.to_dict() for r in self.user_rules],
                "strategies": [x.to_dict() for x in self.strategies],
                "last_strategy": self.last_strategy}

    def save(self, path: str | Path) -> Path:
        path = Path(path).expanduser()
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: str | Path) -> Workspace:
        d = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        if d.get("dirlume_session") != SESSION_VERSION:
            raise ValueError("Not a Dirlume session file.")
        known = set(ScanConfig.__dataclass_fields__)
        ws = cls(d["root"] or None, ScanConfig(**{k: v for k, v in d.get("scan_config", {}).items() if k in known}),
                 LLMConfig.from_dict(d.get("llm", {})))
        ws.tree = Tree.from_dict(d["tree"]) if d.get("tree") else None
        ws.facts = {k: facts_from_dict(v) for k, v in d.get("facts", {}).items()}
        ws.rule_facts = {k: facts_from_dict(v) for k, v in d.get("rule_facts", {}).items()} or dict(ws.facts)
        ws.llm_facts = {k: facts_from_dict(v) for k, v in d.get("llm_facts", {}).items()}
        ws.naming = NamingConvention.from_dict(d.get("naming"))
        ws.naming_auto = bool(d.get("naming_auto", True))
        ws.algorithm = d.get("algorithm", "hybrid") if d.get("algorithm") in ALGORITHMS else "hybrid"
        ws.user_rules = [Rule.from_dict(r) for r in d.get("rules", [])]
        ws.strategies = [strategy.Strategy(**x) for x in d.get("strategies", [])]
        ws.proposals = [Proposal.from_dict(p) for p in d.get("proposals", [])]
        ws.selected = d.get("selected")
        ws.theme = d.get("theme") or ""
        ws.last_strategy = str(d.get("last_strategy") or "")
        return ws
