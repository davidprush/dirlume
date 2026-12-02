# Dirlume 1.5.0 — project brief (identical files)

**Goal:** find ALL identical files by content, whatever their names, and leave exactly one instance of each in the
reorganised structure (the copies folder does not count). The user picks per run what happens to the extra copies:

- **Consolidate (default):** move every extra copy into `_Duplicates/` at the scope root, mirroring its old folder
  (as in 1.4). Journaled and undoable byte-for-byte.
- **Delete to Trash (opt-in, per run):** send every extra copy to the macOS Trash (recoverable, undo restores it).
- **Permanent delete (separate opt-in, per run):** unlink every extra copy. A red warning says undo is impossible, and
  apply needs the typed confirmation `PERMANENTLY DELETE N FILES` (N = the real count). Exercised only on synthetic trees.

*(Changed by David on Nov 13, 7:09 PM ET: keep `_Duplicates`, no `Identical Files` folder and no migration; two
separate delete modes.)*

## Design

1. **Detection.** Files are grouped by size, then a cheap head/tail prefilter (first + last 64 KiB), then a full
   streaming SHA-256 (1 MB chunks, no models, low memory). It covers the whole chosen scope and does not depend on
   partitions. A global index is kept in `.dirlume/identical/index.json`, and the partition's `dupes` part covers every
   group. Names are never compared.
   - **Skipped and counted:** dataless/iCloud placeholders (`SF_DATALESS` 0x40000000, `.icloud` stubs; they are never
     read), symlinks, extra hard links to one inode, and the `.dirlume`/`.git` internals.
   - **Zero-byte files** are not copies. They are listed in the Tidy report under junk/empty.
2. **Project folders** (`.git`, `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `*.xcodeproj` …). Files
   inside them are never moved or deleted, but they can be the keeper. A group whose copies are all inside project
   folders is report-only.
3. **Keeper rule** (deterministic, shown in the review detail line):
   1. a copy outside the copies folder;
   2. a copy inside a project folder (it can never move, so it must be the instance that stays);
   3. the cleanest name;
   4. the shallowest path;
   5. the oldest mtime;
   6. the path, alphabetically.

   `k` on a row changes the keeper.
4. **Copies folder:** `_Duplicates` at the scope root, mirroring the old subfolders (unchanged from 1.4).
5. **Delete modes** are off by default and have to be chosen on each run: TUI options that start unticked, or
   `--identical trash|permanent` / `--delete-identical[=trash|permanent]` on the CLI. The rest of this item describes
   delete to Trash. Permanent delete adds the following:
   - a typed confirmation `PERMANENTLY DELETE N FILES` (CLI `--confirm '…'`);
   - the same re-verify before each unlink;
   - a journal and manifest with path, size and SHA-256;
   - undo reports that it is impossible for these entries.

   No delete is ever allowed inside a project folder.
   - A red warning shows in the dialog, the summary and the apply confirmation. The plan hash covers the mode.
   - Right before each delete, the copy AND the keeper are hashed again. The copy is skipped if either differs or the
     keeper is missing.
   - **Where copies go:** the Trash (NSFileManager via PyObjC or ctypes; JXA dropped after it crashed on BotMachine, else a move into the volume's Trash; outside
     macOS, `.dirlume/trash/`).
   - **Records:** every delete is journaled (path, size, SHA-256, Trash location), plus a CSV/JSON manifest.
   - **Undo** restores files from the Trash while they are still there and reports any that were emptied.
6. The copies folder and `.dirlume` are excluded from later scans, renames, stray suggestions and the idempotency
   check, so a second run proposes 0.
7. **TUI first.**
   - Tidy dialog: an "Identical files" choice.
   - Review: the `f` filter gains `identical`.
   - HUD and summary: groups, extra copies, bytes reclaimable and the keeper reason.
   - CLI: `tidy --identical consolidate|delete`, and `--json` counts.

## Hard rules (unchanged)

- Local models only.
- Swap protection is unaffected (hashing uses no models).
- No PII in logs or reports (counts only).
- Dates are never at the start of a name, and casing is kept.
- Nothing changes before the plan hash is approved.
- The agent never commits, pushes or clones.

## Testing contract

- **Unit tests:**
  - detection: renamed, nested, triplicates, cross-partition, mocked dataless stubs, zero-byte, hard links, symlinks,
    project folders, same size with different content;
  - the keeper rule;
  - consolidate + undo byte-for-byte;
  - Trash (fallback dir) with re-verify;
  - journal and manifest; undo from the Trash;
  - permanent delete: typed-confirmation mismatch refused, re-verify skip, journal/manifest, undo-impossible message,
    project-folder refusal;
  - second run = 0;
  - the plan hash covers the mode.
- **Textual pilot tests:** dialog, warning, filter, `k`. Plus the PTY e2e.
- **Qualify:** `tools/qualify_1_5.sh`, section I on synthetic trees, under bash and dash; the old names stay as
  wrappers.
- **Full checks:** full suite, ruff, mypy.
- **BotMachine:** qualify (zsh) + pytest on synthetic files only, recording used swap.

## Deliverables

- `dirlume-1.5.0.zip` (top folder `dirlume/`), with version 1.5.0 everywhere.
- CHANGELOG, README, NAMING, QA_REPORT and FINAL_TESTING updated.
