# Dirlume 1.2.0 project brief

Filled from the 2026-11-11 Brainstorm Projects handoff (David approved the plan and asked that work not needing him be finished while he is away). Follow this brief every turn of the 1.2 cycle.

## Goal and done-definition

Deeper **local-only** AI scans that propose a PARA folder and a clean name for each file, with a per-file review queue. After David later approves a hashed plan, apply can run with working undo, and chosen files can be handed to Second Brain via `sb-para`. This release implements the scan, review, safe apply, and a dry-run hand-off. The real iCloud Documents job waits until David is back.

Checkable outcomes:

1. Multi-pass deep scan (metadata + user rules; text extraction, optional OCR, optional photo captions; embed/cluster; local model proposes PARA bucket, subfolder, and new name, each with confidence and a short reason). Results cached by SHA-256.
2. PARA destinations come from a read-only list of an existing vault's PARA folders; destinations may only be a known PARA folder or a new subfolder under one. Confidence below the threshold (default 0.7) goes to `00 Inbox`. Names are validated (length, allowed characters, no path separators). Date-prefixed descriptive names are the default; the old name is kept in metadata.
3. Per-file review queue: accept, edit, or reject. Apply runs only the exact reviewed plan (hashed). Accepted or rejected decisions can become user rules. Files are renamed or moved, never deleted; name clashes get a numeric suffix, never overwrite; every change is journaled; undo works.
4. `sb-para` integration supports a dry-run (and a later real hand-off): copies only, hash-verified, Markdown into `00 Inbox`, other files into `Files/`, original name in MANIFEST and front matter, `map_para` uses each file's explicit PARA field. Staging mode 700.
5. Cloud / Grok models are off by default and stay off. `XAI_API_KEY` is not used. File contents, medical or personal text, and identifying filenames never leave the LAN and never appear in chat, teammate messages, or logs that leave the machine. Reports use counts, categories, and anonymised samples only.
6. One qualify script (`tools/qualify_1_2.sh`) plus zip + SHA-256. The bot has run the full test suite. David runs only that qualify script when he is back (Phase 0 on AirHub uses a demo tree, never Documents).

Out of scope for 1.2.0:

- Scanning or modifying David's real Documents or Second Brain vault.
- Moving sensitive files out of iCloud.
- Changing the default theme (Powerlevel10K stays; GitHub Dark remains available).
- Pushing to GitHub or rewriting git history.
- Any work on BotMachine involving the Documents tree (Jackson can use BotMachine). Staging and scans for the later Documents job stay on AirHub, working folder on the Work SSD (e.g. `/Volumes/Work/Temp`), never `~/Desktop`.

## Environment

- Development and automated tests: this Linux box, Python 3.12+ (3.13 is the available interpreter unless others are present).
- David's machine for later qualify / Phase 0: AirHub, macOS (MacBook Air M5, 24 GB), zsh + oh-my-zsh + Ghostty, Homebrew preferred, Python via Homebrew. Ollama already running (LaunchAgent, models on `/Volumes/Models/Ollama`, listen `*:11434`). Models include `qwen3.5:9b`, `gemma4:12b` (medium, default), `qwen3.6:27b`, `nomic-embed-text`. A vision model may be needed for captions; do not pull large models from this release's tests. Pick after timing only when a local Ollama is actually available (this box may have none).
- Install: from the folder that contains `pyproject.toml`, `pipx install --force .` (Homebrew-friendly). Qualify script must work in zsh and must never use `~/Desktop`.
- Shell for David-facing commands: zsh-compatible.

## Hard rules

- Local models only. Grok and every other cloud model stay off. Do not read or send `XAI_API_KEY`. Unset it in this environment. Content never leaves the LAN.
- Never put file contents, medical or personal text, or identifying filenames in chat, teammate messages, QA reports, logs, test names that echo real files, or screenshots. Tests use synthetic fixtures only.
- Nothing moves, and nothing is written back to a real Documents folder, until David approves a proposed structure in the app. This release's apply/undo tests use fixtures only.
- Files are renamed or moved, never deleted. Journal every change; undo must work. Name clashes get a numeric suffix, never overwrite.
- Work only on fully downloaded local files, never iCloud placeholders (detect and skip/report placeholders).
- Do not start a real Documents scan.
- Do not copy or stage Documents (or any of David's real files) onto BotMachine.
- Jackson has no access to Second Brain or these documents; do not grant or document any such path.
- No feature removal or framework swap without approval. Transparency was already removed in 1.1.1; do not re-add it. Do not swap the default theme.
- No publishing, push, or git history rewrite unless David asks.

## Testing contract

The bot runs all tests itself: unit, TUI, fixtures, clean-install / isolated venv, lint, types, and an installed-app PTY smoke if the existing harness is available. The user runs **one** qualify script per release and pastes its output. Manual checklists are optional, never gates. Report honestly what passed and what could not be verified (macOS, real Ollama/vision/OCR, real sb-para, AirHub Phase 0 if this environment cannot reach AirHub).

## Usability contract

No loops or dead ends. Errors keep input and show exactly what to type. The review queue and menus must work in a small terminal (test ~80x24 as well as a larger size). Deep-scan progress and cancellation remain visible in the existing HUD / activity panel.

## Working style

One iteration per release, batch all fixes, ask only real decisions as one question, no new release until the user reports or asks. David is away; finish everything that does not need him; stop only for true blockers.

## Deliverables

- `docs/PROJECT_BRIEF_1.2.md` (this file) followed every turn.
- Implementation of Phases 1–2 plus a dry-run sb-para path and a Phase 0 qualify script (demo tree only).
- Full test run, QA_REPORT and README updates (no real file names or contents).
- `/workspace/dirlume-1.2.0.zip` (source snapshot, no `.git`, caches, venvs, or secrets) and its SHA-256.
- zsh-compatible install commands and a short change summary with a go / no-go verdict for Phase 0 on AirHub vs. what remains until David is back.

## Implementation notes (1.2.0, recorded during implementation — the plan above is unchanged)

- Modules: `localonly.py` (endpoint/provider checks), `para.py` (PARA targets, destination + name validation),
  `deepscan.py` (passes a–e, SHA-256 cache, injectable backends), `review.py` (plan, decisions, hash, rule learning,
  hashed apply), `sbpara.py` (staging, MANIFEST, invocation), `tui_review.py` (deep-scan dialog, review queue, editor).
- Local-only is enforced, not just defaulted: `ai.local_only` is forced to `true` on every settings load/save; a saved
  Grok choice loads as rules-only; `XAI_API_KEY` is never read; non-local servers (incl. `OLLAMA_HOST`) are listed as
  "refused (not local)" without contact. LAN = loopback, private/link-local IPs, `*.local`/`*.lan`/`*.home.arpa`/
  `*.internal`, or single-label host names (e.g. `airhub`); host names are not resolved during the check.
- Confidence rules (threshold default 0.7, per field): PARA below → `00 Inbox` (no subfolder); subfolder below → dropped;
  name below → the rules' date-prefixed name. An unknown PARA folder from the model → `00 Inbox`.
- Destinations: a known bucket, an existing subfolder, or one new folder level (max two levels under a bucket).
- Cache: `<folder>/.dirlume/deep-cache.sqlite` (mode 600), keys `sha256:stage:model:version`; the proposal key also
  includes the PARA-target fingerprint. The plan: `<folder>/.dirlume/review/plan.json` (mode 600, dir 700).
- Hash: SHA-256 of the canonical JSON of accepted items (source, source SHA-256, size, final destination incl. clash
  suffix, old name, PARA fields) + root + threshold + target fingerprint. Any decision change clears the hash.
- Placeholders: `.Name.icloud` stubs, `SF_DATALESS` (macOS `st_flags`), and non-empty files with 0 allocated blocks are
  skipped and reported; the regular scan no longer extracts them either.
- sb-para: the real CLI was not available on this box, so the command line is configurable (`sbpara.args`, default
  `--manifest {manifest}`, plus `sbpara.dry_run_flag` `--dry-run`) and `SB_PARA_STAGING` is set to the batch folder.
  **Needs David's confirmation** of the real sb-para arguments before `--run` is used.
- Phase 0 on AirHub: pending — this Linux box cannot reach AirHub. `tools/qualify_1_2.sh` was exercised here under
  `/bin/sh` (dash) and bash with zsh-compatible POSIX syntax (`emulate sh` under zsh); zsh itself could not be installed
  on this box (package mirror unavailable), so the first real zsh run is David's.

## Implementation notes (1.2.1, approved plan — the brief above is unchanged)

- Universal app: no personal paths or machine-specific numbers in code, defaults, help or the qualify script. Every path
  (organise root, read-only vault, files folder, staging, sb-para program/remote) is typed by the user; defaults are empty
  (staging falls back to the app cache). `paths.check_path` refuses ~/Desktop, iCloud placeholders, iCloud Drive for
  writable roles, and staging inside the scanned folder, the vault or the files folder.
- Model fallback root cause and fix: see docs/RESEARCH.md (1.2.1). Default batch 4, default wait 5 minutes; waits are
  1/3/5/10 minutes everywhere (settings snap other values to the nearest; ties go to the longer wait).
- RAM safety: a model whose estimate exceeds the free-memory budget and 90 % of the model memory budget is "too big":
  hidden in the picker and refused by `deep-scan`/`models --chat` (unlisted models pass: size unknown).
- Project units (`projects.py`): outermost marker folder wins; kinds code / research / mixed; mixed always Inbox; the unit
  digest (relative path, type, size, mtime of every entry) guards apply; units move with one rename in the same journal
  as files (`apply.move_paths`), copy mode/export copy the folder. A root that is itself a code project is not reorganised;
  a root with a lone marker but mostly documents is organised with a warning.
- Hand-off: `handoff.manifest` → manifest hash → explicit approval (≥12 hex characters on the CLI; first 8 typed in the TUI,
  which then passes the full hash) → `handoff.export`. No vault writes, no `brain import-*`, no manifest needed for manual drop.
- sb-para adapter: real subcommands only. Assumptions still to confirm with the real tool: how it reads its remote/staging
  (Dirlume sets `SB_PARA_REMOTE` and `SB_PARA_STAGING`, configurable in `sbpara.env`; extra flags per subcommand in
  `sbpara.args`) and whether `propose` writes anything outside staging.
