"""Ranked organisation strategies after the first scan: rule-based scores from the facts,
optionally re-ranked and explained by the chosen model."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass

from .rules import GENERIC_DIRS, Facts
from .scan import Tree

CANDIDATES = {
    # id: (spec text or algorithm, label, naming preset)
    "para": ("para", "PARA (Projects/Areas/Resources/Archives)", "iso-kebab"),
    "para>chrono": ("para>chrono", "PARA with year/month inside", "iso-kebab"),
    "para,Projects=project,Archives=chrono": ("para,Projects=project,Archives=chrono", "PARA hybrid (projects by client, archives by date)", "iso-kebab"),
    "hierarchy": ("hierarchy", "Life categories (Work, Personal, Finance…)", "iso-kebab"),
    "johnny": ("johnny", "Johnny.Decimal numbered areas", "johnny"),
    "chrono": ("chrono", "Chronological year/month", "date-name-version"),
    "type": ("type", "By file type (media by year)", "iso-kebab"),
    "project": ("project", "By project / client", "client-project"),
    "access": ("access", "ACCESS (Atlas, Calendar, Cards…)", "iso-kebab"),
    "keep": ("keep", "Keep structure, standardise names", "iso-kebab"),
    "@tfidf": ("@tfidf", "Content clusters (TF-IDF)", "iso-kebab"),
    "@date": ("@date", "Events by date gaps (photo-library style)", "date-name-version"),
    "flatten": ("flatten", "Flatten (all files in the root, no subfolders)", "keep"),
}


@dataclass
class Strategy:
    id: str
    label: str
    spec: str
    naming: str
    score: float
    rule_score: float
    llm_score: float | None
    reasons: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def profile(tree: Tree, facts: dict[str, Facts]) -> dict:
    n = max(1, len(tree.files))
    kinds = Counter(fa.kind for fa in facts.values())
    para = Counter(fa.para for fa in facts.values())
    real_dates = sum(1 for f in tree.files if f.id in facts and facts[f.id].date and facts[f.id].date != f.mtime)
    tops = Counter(f.rel.split("/")[0] for f in tree.files if "/" in f.rel)
    kindish = {"music", "pictures", "photos", "videos", "movies", "projects", "work", "personal", "software", "media",
               "images", "deep", "library", "applications", "public", "sites"}
    good_tops = [t for t, c in tops.items() if c >= 3 and t.lower().replace(" ", "-") not in GENERIC_DIRS | kindish]
    generic_files = sum(1 for f in tree.files if "/" not in f.rel or any(p.lower().replace(" ", "-") in GENERIC_DIRS for p in f.rel.split("/")[:-1]))
    confident = sum(1 for fa in facts.values() if fa.confidence >= 0.6)
    media = sum(kinds[k] for k in ("Images", "Video", "Audio"))
    text = sum(1 for f in tree.files if len(f.excerpt) > 60)
    topics = len({fa.topic for fa in facts.values()})
    return {"files": len(tree.files), "folders": len(tree.dirs), "kinds": dict(kinds.most_common()), "para": dict(para),
            "real_date_share": round(real_dates / n, 2), "media_share": round(media / n, 2), "text_share": round(text / n, 2),
            "confident_share": round(confident / n, 2), "generic_share": round(generic_files / n, 2),
            "good_top_folders": good_tops[:20], "topics": topics,
            "depth": max((f.rel.count("/") for f in tree.files), default=0),
            "sample_names": [f.rel for f in tree.files[:: max(1, n // 25)]][:25]}


def rule_scores(p: dict) -> dict[str, tuple[float, list[str]]]:
    s: dict[str, tuple[float, list[str]]] = {}
    files, conf, gen = p["files"], p["confident_share"], p["generic_share"]
    s["para"] = (40 + 40 * conf + (10 if len(p["para"]) >= 3 else 0),
                 [f"{int(conf * 100)}% of files have a clear purpose", "good for work+life mixes"])
    s["para>chrono"] = (s["para"][0] - 8 + 25 * p["real_date_share"], ["adds year/month inside each PARA bucket",
                                                                      f"{int(p['real_date_share'] * 100)}% carry real dates"])
    s["para,Projects=project,Archives=chrono"] = (s["para"][0] - 4 + 8 * min(1, len(p["good_top_folders"]) / 4),
                                                   ["projects stay together by client", "archives sort by date"])
    s["hierarchy"] = (45 + 25 * conf, ["simple, familiar top folders"])
    s["johnny"] = (30 + (25 if 80 <= files <= 5000 else 5) + (15 if 6 <= p["topics"] <= 80 else 0),
                   ["stable numeric addresses", f"{p['topics']} topics fit the 10×10 scheme" if p["topics"] <= 80 else "many topics: categories overflow"])
    s["chrono"] = (25 + 60 * p["real_date_share"], [f"{int(p['real_date_share'] * 100)}% have dates in name/content/EXIF"])
    s["type"] = (30 + 55 * p["media_share"], [f"{int(p['media_share'] * 100)}% media files"])
    s["project"] = (25 + 9 * min(5, len(p["good_top_folders"])), [f"{len(p['good_top_folders'])} meaningful top folders: " + ", ".join(p["good_top_folders"][:4])])
    s["access"] = (35 + 20 * p["text_share"], ["note-taking friendly (LYT)"])
    s["keep"] = (20 + 60 * (1 - gen), [f"{int((1 - gen) * 100)}% already sit in meaningful folders"])
    s["@tfidf"] = (30 + 30 * p["text_share"] + 20 * gen, ["groups by what files say, not where they are",
                                                         f"{int(p['text_share'] * 100)}% have readable text"])
    s["@date"] = (20 + 40 * p["media_share"] + 20 * p["real_date_share"], ["groups shoots/trips/events by time gaps"])
    s["flatten"] = (12 + 18 * min(1.0, p["depth"] / 5) + 22 * p["generic_share"],
                    ["moves every file to the folder root and removes emptied subdirectories on apply",
                     f"current depth {p['depth']}"])
    return {k: (round(min(99.0, v), 1), r) for k, (v, r) in s.items()}


RANK_SYSTEM = """You are Dirlume, an expert in personal information management (PARA, Johnny.Decimal, ACCESS,
chronological, by-type, by-project, content clustering). Given a profile of a folder and rule-based scores,
rate each strategy 0-100 for this folder and give one or two concrete reasons that refer to the profile.
Return only JSON: {"strategies":[{"id":"","score":0,"reason":""}]} using exactly the ids given."""


def rank(tree: Tree, facts: dict[str, Facts], cfg=None, tracker=None, op=None) -> tuple[list[Strategy], list[str]]:
    p = profile(tree, facts)
    rs = rule_scores(p)
    llm: dict[str, tuple[float, str]] = {}
    errors: list[str] = []
    used = ""
    rank.last_model = ""           # type: ignore[attr-defined]
    if cfg is not None and getattr(cfg, "active", False) and tree.files:
        from .llm import Client
        try:
            client = Client(cfg, tracker, op)
            used = client.model()          # 1.6.2: installed-model check + fallback before the request
            if client.model_note and used != cfg.model_name():
                errors.append(f"note: {client.model_note}")
            data = client.ask(RANK_SYSTEM, {"profile": p, "strategies": [
                {"id": k, "label": CANDIDATES[k][1], "rule_score": rs[k][0]} for k in CANDIDATES]}, [])
            for row in data.get("strategies") or []:
                if isinstance(row, dict) and row.get("id") in CANDIDATES:
                    try:
                        llm[row["id"]] = (max(0.0, min(100.0, float(row.get("score", 0)))), str(row.get("reason") or "")[:200])
                    except (TypeError, ValueError):
                        continue
        except Exception as exc:
            if type(exc).__name__ == "Cancelled":
                raise
            if str(exc).startswith("no local model server ("):     # 1.7.2: one Status-pane row, whole at 80x24
                from . import modelpick
                errors.append(modelpick.tried_text())
            else:
                errors.append(f"model ranking failed, rules only: {exc}")
    out = []
    for k, (spec, label, naming) in CANDIDATES.items():
        r, reasons = rs[k]
        ls = llm.get(k)
        score = round(0.5 * r + 0.5 * ls[0], 1) if ls else r
        out.append(Strategy(k, label, spec, naming, score, r, ls[0] if ls else None,
                            ([f"model: {ls[1]}"] if ls and ls[1] else []) + reasons))
    out.sort(key=lambda s: -s.score)
    if llm:
        rank.last_model = used     # type: ignore[attr-defined]
    return out, errors


def as_json(strats: list[Strategy]) -> str:
    return json.dumps([s.to_dict() for s in strats], indent=2)
