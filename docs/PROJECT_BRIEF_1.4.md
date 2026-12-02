# Dirlume 1.4.0 — project brief (final release)

**Goal:** finish the Tidy-first workflow so David can clean large real folders safely, in small reviewable parts,
with the TUI as the primary interface. The CLI is secondary. 1.4.0 is the last feature release.

## Scope

1. **Tidy — verify and polish.** Keep structure, rename only bad names, and add filters in the review queue.
   Duplicates go to `_Duplicates` and keep the cleanest name.
2. **Naming style.**
   - Keep the original casing and each name's separator style.
   - A date is never at the start; it may only be a suffix: Title · Title-Version · Title-Date · Title-Version-Date.
   - Only flagged names are renamed. The same rules apply to folders, optional local-model titles and Dirlume's own generated names.
3. **Stray files.**
   - Optional local embedding pass, off by default.
   - Moves only into EXISTING sibling folders, each with a reason and a score, only above a threshold, and always through the review queue.
4. **Partitioning.**
   - Big folders split into parts by subfolder and/or file count, chosen in the TUI.
   - Order: the duplicates part first, the final part last. Resumable from `.dirlume/partitions.json`; undo puts a part back to pending.
5. **PARA mode** is opt-in, never the default: an explicit tick in the TUI dialog, and `--para` on the CLI.
6. **Quiet PDF/pypdf/fontTools warnings:** they go to a log file only, with a count in the summary.
7. **Swap protection.**
   - ON by default for every model path. Warn and recycle at +512 MB of used swap; stop at +1024 MB (exit 4, nothing partial written, resumable).
   - A TUI toggle and editable limits; red when off; a live delta during model runs.

## Hard rules

- Local models only; cloud endpoints are refused.
- Never delete: rename or move only, journaled, with undo. Nothing moves before an approved plan hash.
- Keep the 1.2.2 memory safeguards: context 2048, runner recycling, unload after use.
- The agent never commits, pushes or clones.

## Testing contract

- Box:
  - pytest (warnings are errors), ruff, mypy.
  - `tools/qualify_1_4.sh` under bash and dash (zsh on the Macs).
  - The PTY e2e in tmux, and Textual pilot tests for every flow.
  - Idempotency, a 10k-file tree, partition resume and swap-guard simulations.
- BotMachine (macOS, real `sysctl vm.swapusage`, synthetic files only in a scratch folder that is removed afterwards): qualify under zsh plus the test suite.
- AlphaPro (David): `docs/FINAL_TESTING.md` on the COPY `/Volumes/Work/Temp/Documents` only.

## Deliverables

- `dirlume-1.4.0.zip` (top folder `dirlume/`), with version 1.4.0 everywhere.
- README, NAMING.md, QA_REPORT.md and FINAL_TESTING.md updated.
