"""Approved hand-off (1.2.1): a hashed manifest of exactly what would be exported, explicit approval,
then a portable export of verified copies for MANUAL placement. Nothing is ever written to a vault.

Manual Second Brain placement (no special API, no `brain import-inbox` / `brain import-files`):
  * Markdown  -> the vault's Inbox, or the PARA folder already chosen in the review   (area "vault")
  * any other file, any file over 25 MB, and every project folder
              -> the user's files/attachments folder under the matching PARA name   (area "files")
No manifest or front matter is needed for a manual drop. Optional front matter (opt-in) is complete
but says `source: manual` — never `source: dirlume` — because the user places the file.

Export layout (staging root and every folder mode 700, files 600; project folders keep owner-exec bits):
  <staging>/dirlume-export-<time>-<hash12>/vault/<PARA path>/<name>
                                          /files/<PARA path>/<name>
                                          /PLACEMENT.md            copy-from -> copy-to list (local only)
                                          /dirlume-manifest.json   the approved manifest
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from .apply import copy_tree_private
from .names import split_ext
from .paths import check_path
from .review import PlanItem, ReviewPlan, sha256_file, verify

MD_EXT = {"md", "markdown"}
LARGE_MB = 25.0
MANIFEST_VERSION = 1


@dataclass
class HandoffConfig:
    vault: str = ""          # the user's PARA vault: read-only (folder names + where Markdown would go)
    files_dir: str = ""      # the user's files/attachments folder (outside a git vault)
    staging: str = ""        # where the export batch is written; "" = <cache>/export (mode 700)
    front_matter: bool = False
    large_mb: float = LARGE_MB

    @classmethod
    def from_dict(cls, d: dict | None) -> HandoffConfig:
        d = d or {}
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known and v is not None})

    def to_dict(self) -> dict:
        return asdict(self)

    def staging_root(self) -> Path:
        if self.staging.strip():
            return Path(self.staging).expanduser()
        from .settings import cache_dir
        return cache_dir() / "export"


class ApprovalError(PermissionError):
    pass


def _route(it: PlanItem, large: int) -> tuple[str, str]:
    if it.is_unit:
        return "files", "project folder -> files folder (kept whole)"
    if it.size > large:
        return "files", f"over {large // 1_000_000} MB -> files folder (keep big files out of a git vault)"
    if it.ext.lower() in MD_EXT:
        inbox = it.source == "inbox" or (not it.subfolder and it.para.lower().endswith("inbox"))
        return "vault", "Markdown -> vault (" + ("Inbox" if inbox else "chosen PARA folder") + ")"
    return "files", "not Markdown -> files folder under its PARA name"


def manifest(plan: ReviewPlan, plan_hash: str, cfg: HandoffConfig | None = None) -> dict:
    """The exact hand-off: per accepted item its area, PARA path, destination and SHA-256, plus the manifest hash."""
    cfg = cfg or HandoffConfig()
    items = verify(plan, plan_hash)
    large = int(float(cfg.large_mb) * 1_000_000)
    base = {"vault": cfg.vault.strip() or "<vault>", "files": cfg.files_dir.strip() or "<files folder>"}
    entries: list[dict] = []
    for it in items:
        if it.kind == "dir":   # 1.3 tidy: a folder rename is not a hand-off entry (its files are)
            continue
        area, why = _route(it, large)
        entries.append({"id": it.id, "kind": it.kind, "area": area, "rel": it.dest, "para": it.para, "subfolder": it.subfolder,
                        "name": it.dest.rsplit("/", 1)[-1], "sha256": it.sha256, "size": it.size, "files": it.files,
                        "destination": f"{base[area].rstrip('/')}/{it.dest}", "reason": why})
    entries.sort(key=lambda e: (e["area"], e["rel"].lower()))
    body = {"version": MANIFEST_VERSION, "plan_hash": plan.hash, "vault": cfg.vault.strip(), "files_dir": cfg.files_dir.strip(),
            "front_matter": bool(cfg.front_matter), "large_mb": float(cfg.large_mb), "entries": entries}
    h = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    return {"hash": h, **body}


def counts(m: dict) -> dict:
    e = m.get("entries") or []
    return {"items": len(e), "to_vault": sum(1 for x in e if x["area"] == "vault"),
            "to_files": sum(1 for x in e if x["area"] == "files"), "project_folders": sum(1 for x in e if x["kind"] == "unit"),
            "large": sum(1 for x in e if x["kind"] != "unit" and x["size"] > m.get("large_mb", LARGE_MB) * 1_000_000),
            "by_para": dict(Counter(x["para"] for x in e))}


def summary_lines(m: dict) -> list[str]:
    """Counts only (safe for logs and reports)."""
    c = counts(m)
    return [f"hand-off manifest: {c['items']} items · {c['to_vault']} Markdown -> vault · {c['to_files']} -> files folder "
            f"(project folders {c['project_folders']}, over {m.get('large_mb', LARGE_MB):g} MB {c['large']})",
            "by PARA: " + (", ".join(f"{k} {v}" for k, v in sorted(c["by_para"].items())) or "-"),
            f"manifest hash {m['hash']}"]


def detail_lines(m: dict, limit: int | None = None) -> list[str]:
    """Per-item destinations for the user's own screen (contains names: never put in reports)."""
    rows = [f"{'[project] ' if e['kind'] == 'unit' else ''}{e['destination']}{'/' if e['kind'] == 'unit' else ''}"
            f"   ({e['para']}, sha256 {e['sha256'][:12]})" for e in m["entries"]]
    if limit and len(rows) > limit:
        rows = [*rows[:limit], f"… and {len(rows) - limit} more"]
    return rows


def check_approval(m: dict, approve: str) -> None:
    a = (approve or "").strip().lower()
    if len(a) < 12 or not m["hash"].startswith(a):
        raise ApprovalError("Not approved: pass the manifest hash shown with the manifest (at least its first 12 characters), "
                            f"e.g. --approve {m['hash'][:12]}. Nothing was written.")


def front_matter(it: PlanItem, entry: dict) -> str:
    stem, _ = split_ext(entry["name"])
    fields = [("title", stem.replace("-", " ").strip()), ("created", time.strftime("%Y-%m-%d")), ("para", it.para),
              ("subfolder", it.subfolder), ("original_name", it.old_name), ("sha256", it.sha256), ("source", "manual")]
    out = "".join(f"{k}: {json.dumps(str(v), ensure_ascii=False)}\n" for k, v in fields)
    return out + "tags: []\n"


def with_front_matter(data: bytes, block: str) -> tuple[bytes, bytes]:
    """(new bytes, inserted bytes). Existing front matter keeps its keys; ours are added at its top."""
    b = block.encode("utf-8")
    if data.startswith((b"---\n", b"---\r\n")):
        nl = data.index(b"\n") + 1
        return data[:nl] + b + data[nl:], b
    ins = b"---\n" + b + b"---\n"
    return ins + data, ins


def _private_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(p, 0o700)
    return p


def _write_new(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


@dataclass
class ExportResult:
    batch: str
    manifest_hash: str
    counts: dict
    verified: int

    def lines(self) -> list[str]:
        c = self.counts
        return [f"export ready for manual placement: {c['items']} items ({c['to_vault']} vault, {c['to_files']} files folder), "
                f"hash-verified {self.verified}", f"manifest hash {self.manifest_hash}",
                "batch folder (mode 700): " + self.batch, "see PLACEMENT.md in the batch for where each copy goes"]


def export(plan: ReviewPlan, plan_hash: str, approve: str, cfg: HandoffConfig | None = None) -> ExportResult:
    """Approved, verified copies in a new mode-700 batch. Never writes to the vault, the files folder or the scanned folder."""
    cfg = cfg or HandoffConfig()
    m = manifest(plan, plan_hash, cfg)
    check_approval(m, approve)
    if not m["entries"]:
        raise ValueError("The reviewed plan accepts nothing; nothing to export.")
    staging = check_path(cfg.staging_root(), "staging", avoid=[plan.root, cfg.vault, cfg.files_dir])
    assert staging is not None
    root = Path(plan.root).resolve()
    batch = _private_dir(_private_dir(staging) / f"dirlume-export-{time.strftime('%Y%m%d-%H%M%S')}-{m['hash'][:12]}")
    byid = plan.by_id()
    verified = 0
    placement = ["# Placement list (Dirlume export)", "",
                 "Copy each item by hand. Markdown goes into the vault; everything else into your files folder.",
                 "No import command is needed. Nothing here has been written to your vault.", ""]
    for e in m["entries"]:
        it = byid[e["id"]]
        dst = batch / e["area"] / e["rel"]
        _private_dir(dst.parent)
        if os.path.lexists(dst):
            raise ValueError(f"Export target exists already for item {it.id}; nothing more was copied.")
        src = root / it.src
        if it.is_unit:
            copied = copy_tree_private(src, dst, file_mode=0o600)
            for fp, _size in copied:
                rel = fp.relative_to(dst)
                if sha256_file(fp) != sha256_file(src / rel):
                    raise ValueError(f"Copy verification failed inside project folder {it.id}; the batch is incomplete.")
            verified += 1
        else:
            data = src.read_bytes()
            if hashlib.sha256(data).hexdigest() != it.sha256:
                raise ValueError(f"Item {it.id} changed since review; nothing more was copied. Rescan and review again.")
            inserted = b""
            if cfg.front_matter and e["area"] == "vault":
                data, inserted = with_front_matter(data, front_matter(it, e))
            _write_new(dst, data)
            back = dst.read_bytes()
            if hashlib.sha256(back.replace(inserted, b"", 1) if inserted else back).hexdigest() != it.sha256:
                raise ValueError(f"Copy verification failed for item {it.id}; the batch is incomplete.")
            verified += 1
        placement.append(f"- {e['area']}/{e['rel']}{'/' if it.is_unit else ''}  ->  {e['destination']}")
    _write_new(batch / "PLACEMENT.md", ("\n".join(placement) + "\n").encode("utf-8"))
    _write_new(batch / "dirlume-manifest.json", json.dumps(m, indent=1, ensure_ascii=False).encode("utf-8"))
    return ExportResult(str(batch), m["hash"], counts(m), verified)
