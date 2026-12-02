# Dirlume 1.3 project brief — "Tidy"

Filled on 2026-11-13 from David's review of the 1.2.2 deep scan of the `03 Resources` copy (3922 files) and his decision
"keep the original casing, just clean the text; dates are allowed as suffixes; automate as much as possible today; keep the
back-and-forth minimal". Follow this brief for the whole 1.3 cycle. The hard rules of `PROJECT_BRIEF_1.2.md` and
`PROJECT_BRIEF_1.2.2.md` still apply.

## Why

The 1.2.2 deep scan was technically sound (memory flat, 2108 requests, 144 runner recycles) but its *proposal* was unusable:

1. it forced a PARA restructure onto a folder that already is a Resources area;
2. it renamed all 3922 files, including well-named ones;
3. it put dates at the START of names, which breaks alphabetical sorting.

A single-pass AI rename/re-file of a large, diverse set is the wrong design. 1.3 makes a deterministic, structure-preserving
**Tidy** the default; AI is an optional helper for the few items rules cannot fix.

## Goal and done-definition

1. `dirlume tidy DIR` (and TUI: Organize ▸ Tidy, the first item on the home screen) **preserves the existing structure**:
   targets are DIR's existing folders. No PARA folders are created unless explicitly requested (`deep-scan --para`).
2. Only **bad names** are renamed, found by deterministic rules (camera/scanner/default names, copy markers and ` (1)`
   suffixes, leading dates, excess whitespace / repeated separators, odd characters, extremely long names, doubled
   extensions, website junk tags). Good names are untouched. Running tidy twice proposes nothing the second time.
3. Naming policy (firm): keep the ORIGINAL casing; only clean the text. A date is never at the start; it may be a suffix.
   Shapes: Title, Title-Version, Title-Date, Title-Version-Date; the separator style the name already uses (space, dash or
   underscore) is preserved. Leading dates move to the end (`2024-03-01 Tax Notes.pdf` → `Tax Notes 2024-03-01.pdf`).
   Applies to folders too, and to Dirlume's own generated names (deep-scan names, naming presets, journals).
4. Deterministic jobs without AI: exact duplicates (SHA-256) proposed into a `_Duplicates` review folder (moved, never
   deleted), empty folders listed, junk (`.DS_Store`, `Thumbs.db`, `~$` temp files…) listed.
5. Optional helpers: a local model may suggest a title for flagged names rules cannot fix (`IMG_1234`); without a model
   they are only reported. Stray-file suggestions (a file that belongs in an existing sibling folder) are off by default,
   conservative, with a reason and a confidence.
6. Scope: one folder, `--only SUBFOLDER` and `--depth N`; minutes without a model.
7. Everything feeds the existing review queue → plan hash → journaled apply with undo → hand-off. Nothing moves before
   approval; nothing is ever deleted; local models only; all 1.2.2 memory safeguards stay.
8. The TUI is the primary interface: every 1.3 feature is usable without typing CLI options. CLI is the scripting
   equivalent.
9. Swap protection (protects Apple Silicon SSD from wear) is ON by default for EVERY model-backed function (tidy titles,
   deep scan incl. embeddings and vision, LLM analysis / stems / folder names, strategy ranking, embedding clusters,
   sb-para, TUI-triggered runs): used swap only, warn + recycle at +512 MB, stop at +1024 MB (exit 4, nothing partial
   written, cached progress resumable). TUI: Tools ▸ Settings toggle + editable warn/stop MB (persisted), visible OFF warning
   in the HUD/log, live used-swap delta during model runs. CLI: `dirlume swap-protection on|off|status`.
10. qualify: the sb-para section passes on a Mac that has a real `sb-para` on PATH; PDF/pypdf/fontTools warning floods go
   to a log file instead of the terminal.

Out of scope: applying anything to the live Documents folder or vault; partitioning; vision-pass changes; git commit/push;
publishing.

## Environment

Build/test on this Linux box (CPython 3.13). David: macOS, zsh, Homebrew Python 3.15, pipx; AlphaPro (24 GB) with Ollama
0.40.16; Work SSD at `/Volumes/Work`. Never use `~/Desktop`. Commands for David are zsh.

## Hard rules

No feature removal or framework swap; rename/move, never delete; nothing moves without a reviewed, hashed plan; local
models only (cloud refused); no real names or contents in reports (synthetic fixtures only); no git commit/push/clone.

## Testing contract

The bot runs: full pytest suite, ruff, mypy, the qualify script under bash and dash (with a fake "real" sb-para on PATH),
the PTY end-to-end script, Textual pilot tests of the TUI tidy flow, and a clean venv install from the zip. David runs ONE
qualify on AlphaPro and one TUI tidy of the `03 Resources` copy. Anything not verifiable here (macOS specifics, live Ollama)
is reported as such.

## Decisions taken without asking (documented, reversible)

- Underscore-separated names (`My_Report.pdf`) are a valid style and are not renamed; only repeated/mixed separators are.
- A copy marker is removed only when the cleaned name is free in that folder; otherwise the item is reported, not renamed.
- Duplicates: the copy with the shortest path (then oldest, then name) is kept; the others go to `_Duplicates/<original
  relative folder>/`. Junk and empty folders are listed only.
- Leading dates are normalised to ISO (`20240301` → `2024-03-01`) when moved to the suffix.
- Folder renames are applied after the file changes inside them, one journaled rename at a time (undo reverses them).
- `deep-scan` re-files into PARA only with `--para`; without it, it says to use `tidy` (exit 2). Deep-scan names keep a
  good original name and never get a date prefix.
- One review plan per folder (`.dirlume/review/plan.json`); a tidy replaces an earlier deep-scan plan for that folder.
- Swap protection is one process-wide setting (`swap.*`) with a single choke point before every model HTTP request; a stop
  is a `BaseException` (`SwapStop`) so no generic `except Exception` can swallow it; TUI workers report it in red.
- sb-para (an external program) is watched as a process: past the stop limit it is terminated and reported as exit 4.
- Stray-file suggestions are names-only TF-IDF (no model), default off, threshold 0.25 with a 0.15 margin to the runner-up.
- Tidy applies in place only (a copy would not keep the structure); the hand-off manifest skips folder renames.
- The naming presets keep their ids for old settings (`date-name-version` now renders `{name}_{version}_{date}`).

## Deliverables

`/workspace/dirlume-1.3.0.zip` (top folder `dirlume/`), SHA-256, size, file count; README Tidy + naming section;
QA_REPORT.md; qualify script `tools/qualify_1_3.sh` (1.2 script kept as a wrapper); install + qualify + TUI tidy commands
for AlphaPro; go/no-go.
