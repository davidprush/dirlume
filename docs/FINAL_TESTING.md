# Dirlume 1.7.0 — final test sheet (AlphaPro)

## 1.7.0 checks (yes/no answers; Temp copy only)

- J1. Panels, tabs, pop-ups and colours look exactly like 1.6.6? (yes/no)
- J2. Every button is a thin rounded outline on the normal background (no filled block, nothing white)? (yes/no)
- J3. Accept / Start / Apply outlines are green, Reject / Undo all red, Cancel / Close and others grey? (yes/no)
- J4. Hovering brightens the border and label; pressing lifts it with a faint tint; Tab focus shows a blue border and
  bold label? (yes/no)
- J5. With Ollama running and LM Studio not installed: no LM Studio warning or error anywhere (Log tab, status)? (yes/no)
- J6. Finalise + hash on a plan with a problem: one red "Could not finalise" line and the dialog, no extra
  "finalise + hash failed" error line? (yes/no)
- J7. The 1.6.7–1.6.9 checks below (I, H, G) still pass (button colours there now read as outline colours)? (yes/no)


## 1.6.9 checks (yes/no answers; Temp copy only)

Install with `dirlume-1.6.9-install.txt` (it opens `dirlume tui /Volumes/Work/Temp/Documents`). The 1.6.8 checks H1-H7
below still apply.

- **I1 — key 0:** click into the 3D view, then press `0`: does the Actions tab come back? Does **Home** reset the camera?
- **I2 — Actions at 80x24:** in an 80x24 terminal, are all six steps (1 Scan … 6 Undo) visible in the Actions tab?
- **I3 — Tidy at 80x24:** press `z` in an 80x24 terminal: is `▾ Names` the first section shown, with Start / Cancel
  visible and the later sections folded (Enter opens one)?
- **I4 — .obsidian:** with Include hidden on, is nothing under a `.obsidian` folder listed or proposed?
- **I5 — edit dialog:** Review filtered to problems, press `e` at 140x40: is there a gap between the dialog and the
  Accept all button?
- **I6 — tab labels:** at 140 columns do all ten View tabs (Actions … Log) show in full; at 80 do all ten show (short
  names)?

## 1.6.8 checks (yes/no answers; Temp copy only)

Install with `dirlume-1.6.8-install.txt` (it opens `dirlume tui /Volumes/Work/Temp/Documents`). The 1.6.7 checks G1-G6
below still apply.

- **H1 — dry run writes nothing:** Tools ▸ Apply changes… → Enter (dry run), then Enter again: is the dialog closed with
  *nothing* new on disk (no `_Duplicates`, no `_Sensitive_Data`, no renames)?
- **H2 — apply confirms:** reopen, dry run, then Shift+Tab to *Apply* + Enter: does *Apply N accepted changes now?* appear
  with Cancel focused, and does Cancel leave the folder unchanged?
- **H3 — Actions tab:** after the scan, is the *Actions* tab shown with steps 1-6, the next step highlighted (▶) and
  every disabled step saying why? Does `0` bring it back and `1` still show 3D?
- **H4 — plan hash dialog:** in Review press `h`: is the hash on its own row, the command one row, and do Accept /
  Edit / Adjust / Copy command / Close do what they say?
- **H5 — progress:** during finalise / dry run / undo, does the Status pane show a spinner, the step and elapsed time?
- **H6 — buttons:** are buttons thin rounded boxes in role colours, with no white face when focused or hovered (try a
  light theme too), and focus shown as a coloured border + underlined label?
- **H7 — encrypted PDF:** does a password-protected PDF show only an INFO line "encrypted, content skipped" (no warning)?

## 1.6.7 checks (yes/no answers; Temp copy only)

Install with `dirlume-1.6.7-install.txt`. The 1.6.6 checks F1-F4 and 1.6.5 checks R1-R7 below still apply.

- **G1 — the old failure:** on the Temp copy, press `V` (the plan saved by 1.6.6 opens), then `h`. If a row still breaks
  a rule, does the dialog say *row R of T · change · rule broken* and offer **Show the problem item**? (A fresh tidy
  scan should not produce any such row.)
- **G2 — find it:** Enter on *Show the problem item*: does the review open showing *problem rows*, the cursor on the
  first `!` row and the reason under the list? Does `f` cycle through *problems* too?
- **G3 — fix it:** `d` on that row: does the name now end with the date and the `!` disappear? Then `h`: does it finalise?
- **G4 — edit check:** `e` on any row, type a name starting with a date: an immediate ⚠ line and an enabled
  *Move date to end* button that fixes the name?
- **G5 — buttons:** are Start/Apply/Accept/Save green, Review…/Dry run/Undo plain, Close/Cancel muted, Undo all/Reject
  red? Does the mouse over a button change its colour, and does Tab show a reversed, underlined button?
- **G6 — fresh tidy:** z, Enter on the Temp copy: does *Finalise + hash* succeed with no problem rows?

## 1.6.6 checks (yes/no answers; Temp copy only)

- **F1 — closed boxes:** in Tidy (z), are the collapsed *Name style* and *Stray suggestions* sections closed two-row
  boxes (`╭─ ▸ … ─╮` over `╰──╯`)?
- **F2 — one review frame:** press `V`. Is there exactly one rounded border, touching the screen sides, with no second
  line just inside it and no step halfway down? Do the details start right under the last row?
- **F3 — narrow review:** make the window about 80 columns wide: still one frame (buttons may wrap to two rows)?
- **F4 — log lines:** do long lines in the activity panel end with `…` on one row (nothing at column 0)?

## 1.6.5 checks (yes/no answers; Temp copy only)

Install with the one-block paste `dirlume-1.6.7-install.txt` (it opens `dirlume tui /Volumes/Work/Temp/Documents`).

- **R1 — model:** does the status bar show `MODEL qwen3.5:9b` (or your chosen model) and no `fallback: deepseek-r1:8b`
  warning in the log? If the old model was saved and is not installed, is there one INFO line `Model migration: …`?
- **R2 — sections:** in Tidy (z) and Scan settings (S), is each section a thin rounded box with `▾ Title` in its top
  border, collapsed sections one row (`╭─ ▸ … ╮`), no blank rows inside?
- **R3 — review buttons:** press `V`. Is there one button row *Accept all (A) · Accept (a) · Reject (x) · Undo (u) ·
  Undo all · Finalise + hash (h)* with *Close (esc)* at the right? Do the keys still work?
- **R4 — Undo all:** accept two rows, click *Undo all*: a confirm dialog? *Undo all* → all pending; **U** → back?
- **R5 — duplicates:** View ▸ Review duplicates…: only identical rows, header says *identical = same SHA-256 content*?
- **R6 — apply menu:** with nothing accepted, does File ▸ Apply changes… read *(nothing accepted yet: review first)*
  and stay disabled? After accepting, does the status bar show `ACCEPTED n · File ▸ Apply changes…`?
- **R7 — apply dialog:** File ▸ Apply changes…: counts by type and the plan hash; *Apply* greyed until *Dry run* says
  *Dry run OK … nothing changed*? Do not apply on the Temp copy unless you want to; if you do, does History ▸ Undo
  revert it?

## 1.6.4 visual checks (dense layout; yes/no answers)

Install with the one-block paste `dirlume-1.6.5-install.txt` (it opens `dirlume tui /Volumes/Work/Temp/Documents`).
Ghostty, GitHub Dark theme. Nothing here moves a file; press Esc to leave every dialog.

- **D1 — colours:** do the colours look exactly as in 1.6.3 (only the button shape changed)? (must be yes)
- **D2 — Tidy (z):** about 18 rows tall; every button and field one row; checkboxes show `[x]` / `[ ]` in two columns;
  *Start tidy scan* at the left and *Cancel* at the right **on the same row**; no blank row above that row?
- **D3 — Tidy defaults:** are *Delete to the Trash*, *PERMANENTLY delete*, *Also ask the local classifier* and
  *Propose 'Other' hits* all `[ ]`? (must be yes on a fresh install; the two delete boxes every time)
- **D4 — Scan settings (`S`):** about 15 rows; *Save and rescan* left, *Cancel* right on one row; *Include hidden* `[ ]`?
- **D5 — strategies popup (`k`):** the table ends after the last strategy (no empty rows); *Close* at the right of the
  button row? Make the window short (about 24 rows): is the button row still visible?
- **D6 — buttons:** Tab through a dialog's buttons: is the focused one clearly marked (bold reverse) and does a plain
  button stand out from the dialog background?

## 1.6.3 visual checks (layout only; yes/no answers)

Install with the one-block paste `dirlume-1.6.3-install.txt` (it opens `dirlume tui /Volumes/Work/Temp/Documents`).
Ghostty, GitHub Dark theme. Nothing here moves a file; press Esc to leave every dialog.

- **V1 — colours:** do the theme colours look exactly as in 1.6.2 (background, panes, HUD, menus)? (must be yes)
- **V2 — main screen:** two bordered panes titled *Folder* and *View*, a 1-cell gap between them, a small badge at the
  bottom-right of each (file count; *proposal k/N* or *current*)?
- **V3 — menus at several widths:** make the window about 80, 120 and 200 columns wide.
  Open every menu (F10, then → through all). Does every drop-down end with its right border on screen, with no wrapped
  row and no glyph at the right edge? Are all menu titles visible at 80 columns?
- **V4 — Tidy dialog (z):** 1-cell margin to the window edge; sections `▾ Names`, `▾ Identical files`, `▾ Sensitive files`,
  `▸ Name style`, `▸ Stray suggestions` (Enter/space/click opens or closes one); checkboxes one per row; *Start tidy scan*
  above the swap-protection line; *Cancel* at the bottom right?
- **V5 — Scan settings (File ▸ Scan settings, `S`):** label and value on one line, number boxes at the right with
  *empty = unlimited* / *0 = auto*, three checkboxes on three consecutive rows, *Save and rescan*, a status line,
  *Cancel* bottom right? Press Esc (do not save).
- **V6 — Tools ▸ Swap protection…:** the help text wraps fully (no cut-off sentence); warn/stop boxes at the right with
  their unit. Esc.
- **V7 — strategies popup (`k`) and review (after a tidy scan, `f` to sensitive):** compact buttons with one-cell gaps,
  never cut off (a row that does not fit wraps to the next line, like a toolbar); the review is a titled pane with a
  *pending* badge.

## 1.6.2 checks


Install and rescan with the one-block paste `dirlume-1.6.2-rescan.txt` (Temp copy, review only, nothing moves). Then:

- **R1 — rescan counts:** paste the summary the block copied (proposed / report-only per category, per-reason counts,
  classifier asked / cached). Expected: Credentials proposed far below 752; most of the old hits now report-only with
  reasons such as `keyword_kv`, `filename_only`, `example_or_test`; classifier `cached` close to the 1.6.1 count.
- **R2 — Tidy in the strategies popup:** `dirlume tui /Volumes/Work/Temp/Documents`, wait for the scan. The popup
  "Suggested organisation strategies" shows a **Tidy instead (z)** button and a help line. Press `z`: the Tidy dialog opens
  for the same folder. Popup title: does it show `rules + <model>` with an installed model? (yes/no; which model).
- **R3 — sensitive review:** in the review (`f` until **sensitive files**): a magenta counts line (per category
  proposed/report-only, then reasons), and a **Reason** column per row (codes only). Any file contents shown? (must be no)
- **R4 — menus:** open every top menu (F10, ← →) in Ghostty with GitHub Dark. Any green arrow glyph at the right edge of
  the drop-downs? (must be no)

The 1.6.0 steps below still apply (their file names say 1.6.0; use the 1.6.2 zip).


Setup: AlphaPro (zsh, Ghostty), reached from AirClient over SSH inside tmux. Allow about 60–90 minutes.
Work through the steps in order. Each step ends with **Report back**: send those answers to Grok Bot.
**Never put file or folder names in a report.** Use counts, yes/no, times and the categories used here.

**Safety rules for every step**

- Work ONLY in the copy: `/Volumes/Work/Temp/Documents`.
- Never point Dirlume at the original Documents, the live vault `/Volumes/Work/SecondBrain`, or `~/Desktop`.
- Every change is a rename or move, journaled and undoable, and nothing moves before you approve a plan hash.
- Dirlume deletes only when you tick a delete mode for identical copies in that run. In this sheet only step 15 does
  that, with **Delete to the Trash** (restorable) on this copy. **Never tick PERMANENTLY delete here**: qualify (step 3)
  tests it on synthetic files only.
- PARA mode stays off in this sheet (step 18 only checks that it is opt-in).
- Sensitive files (1.6, steps 23–24): report **counts per category only** — never a file name, a folder name or any text
  that was matched. Dirlume itself never shows matched text.

Shell variable used below (type it once in each AlphaPro shell):

```zsh
R="/Volumes/Work/Temp/Documents/03 Resources"
```

---

## A. Install and qualify

### 1. Copy the zip from AirClient to AlphaPro

On **AirClient**, in the folder that holds the zip:

```zsh
shasum -a 256 dirlume-1.6.0.zip
scp dirlume-1.6.0.zip alphapro:~/Downloads/
```

On **AlphaPro**:

```zsh
cd ~/Downloads && shasum -a 256 dirlume-1.6.0.zip
```

Both hashes must equal the SHA-256 that Grok Bot sent in chat.
**Report back:** do the AirClient and AlphaPro hashes match the one from chat? (yes/no)

### 2. Unpack and install with pipx

```zsh
cd ~/Downloads
[ -d dirlume ] && mv dirlume dirlume-1.5.0-old      # keep the previous unpacked tree aside
unzip -q dirlume-1.6.0.zip && cd dirlume
pipx install --force .
dirlume --version
```

**Report back:** the exact `--version` line (expected `dirlume 1.6.0`), and whether pipx printed any error (yes/no).

### 3. Qualify run (saved to a file)

Make sure Ollama is running (`ollama list` shows phi4-mini and nomic-embed-text). Then:

```zsh
cd ~/Downloads/dirlume
DIRLUME_QUALIFY_DL=$(command -v dirlume) DIRLUME_QUALIFY_CHAT=phi4-mini DIRLUME_QUALIFY_EMBED=nomic-embed-text \
  zsh tools/qualify_1_6.sh 2>&1 | tee ~/Downloads/dirlume-1.6.0-qualify.txt
ollama stop phi4-mini; ollama stop nomic-embed-text
sysctl vm.swapusage
```

- The run takes about 5–10 minutes: the test suite, a synthetic demo tree, sections N/P/E/Q, J (sensitive files, new in 1.6: synthetic keys, tokens, card/SSN/routing numbers and false-positive checks) and I (identical files: consolidate, Trash and permanent delete, plus one round trip through the real macOS Trash, all on synthetic files), and the real phi4-mini soak. It uses only synthetic files in a temporary folder.
- Alternative if `tee` was forgotten: with the output still in the tmux scrollback, run
  `tmux capture-pane -p -S -5000 > ~/Downloads/dirlume-1.6.0-qualify.txt`.
- To get the file to AirClient, run on AirClient: `scp alphapro:~/Downloads/dirlume-1.6.0-qualify.txt .`

**Report back:**

- The final line (`QUALIFY Dirlume 1.6.0: PASS (… passed, … skipped, … warnings, … failed)`).
- Any line starting with `FAIL` or `WARN`: paste it. These lines contain only synthetic names.
- `used = …` from `sysctl vm.swapusage`, before and after.
- If it failed: attach the txt file.

### 4. Swap watch window

Open a second tmux window (`Ctrl-b c`) and leave this running for the rest of the session:

```zsh
while true; do date +%T; sysctl -n vm.swapusage; sleep 10; done
```

**Report back:** used swap at the start of section B (MB).

---

## B. TUI tests on the copy

### 5. Start the TUI

```zsh
dirlume tui "$R"
```

If the strategies screen opens, press Esc.
**Report back:**

- Does the title or menu bar show 1.6.0? (yes/no)
- What does the status HUD say about swap? (expected `SWAP on`, +512/+1024)
- Did any PDF/pypdf/fontTools warning text appear on screen, now or at any later step? (expected: never)

### 6. Tidy scan of the whole folder (no models)

Press `z` (Organize ▸ Tidy this folder…).

- Defaults: scope = whole folder, depth 0; Rename files, Rename folders, **Identical files (by content) → _Duplicates** and date suffix ticked; Stray, Titles, **Delete to the Trash** and **PERMANENTLY delete** **unticked**.
- Press **Start tidy scan**.

**Report back:**

- The summary line in the log: files scanned, good names, renames, folder renames, identical files (groups · extra copies · MB reclaimable), unfixable, junk.
- How long it took (seconds).

### 7. Naming review (do not accept yet)

The review queue opens (or press `V`). Press `f` until the title shows **names**. Scroll with `j`/`k`; the detail line shows the flags and the before → after name.

**Report back (counts and types only):**

1. Number of rename rows.
2. How many renamed a name that was already fine (expected 0).
3. How many After names begin with a date (expected 0).
4. How many changed the casing of a word, e.g. lower-casing an acronym (expected 0).
5. How many changed the separator style, e.g. spaces became dashes (expected 0).
6. How many show "version after the date" and look right.
7. Renames you would reject, described by flag type (e.g. "copy marker removed but the number was part of the title" ×2).

Then press Esc. The decisions are saved; nothing has changed on disk.

### 8. Identical files review (consolidate)

Press `V`, then `f` until the title shows **identical files**. Each row is an extra copy that would move to
`_Duplicates/<its old folder>/`, and the detail line shows its keeper and the keeper reason. Do not accept anything yet.

**Report back (counts only):**

- Number of rows (extra copies) and groups, and the HUD `IDENT` segment (groups · extra · MB · mode; mode should be `consolidate`).
- The keeper reasons, by count: *cleanest name*, *shallowest path*, *oldest*, *first by path*, *inside a project folder*.
- In how many groups is the KEPT file the one with the cleaner name (no `(1)`, `copy`, `-2`)? (expected: all, unless a project-folder copy wins)
- Wrong keeper choices: how many, and their pattern (no names).
- Do any rows lie inside a project folder (a folder with `.git`, `package.json`, `pyproject.toml` …)? (expected: none)
- On one row press `k`: does the detail line now say the keeper was chosen by you? (yes/no). Leave it: this plan is not applied, and step 12 scans again.
- From the Tidy report (step 9): the counts of report-only groups (every copy in project folders), hard links, symlinks, iCloud placeholders and zero-byte files.

Press Esc.

### 9. Tidy report

Organize ▸ **Tidy report: junk · empty folders · unfixable names**.
**Report back:** the counts for junk files, empty folders, zero-byte files, unfixable names and "name taken". Does anything in the list look like it should not be there? (by category)

### 10. Snapshot before any apply

In the second tmux window (`Ctrl-b n`), stop the swap loop with Ctrl-C, run the following, then restart the loop:

```zsh
cd "$R" && find . -path ./.dirlume -prune -o -type f -print0 | xargs -0 stat -f '%z %N' | LC_ALL=C sort | shasum -a 256 > ~/Downloads/dl15-before.txt
cat ~/Downloads/dl15-before.txt
```

**Report back:** done (yes/no). The hash itself is not needed.

### 11. Partition the folder

In the TUI press `W` (Organize ▸ Partition…).

- Choose **by subfolder and file count**, max files **500**, then Build.
- The table lists the parts: `dupes` first, folder or slice parts in the middle, `final` last.

**Report back:** number of parts, the largest part's file count, and whether all show `pending` (yes/no).

### 12. Part 1: the dupes part (identical files) — review, hash, dry run, apply

1.6: the dupes part also carries the sensitive-file rows (`S:<Category>`), because a sensitive match takes precedence over
identical-file handling and every copy of a sensitive file goes to `_Sensitive_Data` with it.

1. In the partition table press `n` (next). The Tidy dialog opens for **Part dupes**. Press Start.
2. Review queue: `A` (accept all confident), then `h` (finalise + hash), then Esc.
3. Organize ▸ **Dry-run apply of reviewed plan**.
   **Report back:** the number of moves, and whether the dialog says nothing changes (yes/no).
4. Organize ▸ **Apply reviewed plan… (hash-checked)** and approve.
   **Report back:**
   - The "Part dupes applied" log line, and the "… of … parts finished" text.
   - Run `find "$R/_Duplicates" -type f | wc -l` in window 2 and report the count. It should equal the number of identical-file moves.
   - Do the groups found here equal the groups from step 8 (the dupes part covers the whole folder)? (yes/no)

### 13. Part 2: a normal part, resume and idempotency

1. `W`, then `n`. This opens the next pending part (a folder or slice part). Start → review.
   **Report back:** number of proposals, and how many you rejected (by flag type).
2. Accept the ones you agree with (`a`/Enter per row, or `A`), reject the rest (`x`). Then `h` → Esc → Apply reviewed plan → approve.
   **Report back:** the applied log line and the progress text.
3. **Resume:** press `q` to quit Dirlume, start `dirlume tui "$R"` again, press `W`.
   **Report back:** does the table still show those 2 parts as applied, with the cursor on the next pending part? (yes/no)
4. **Idempotency:** in the table, move to the part from step 13.1 and press Enter → Start.
   **Report back:** proposals found (expected 0, "nothing to tidy").
5. Press Esc to close the table.

### 14. Undo both parts and compare

1. Press `u` (Undo latest change) twice, confirming each time.
   **Report back:** the two "Reverted …" messages (counts only).
2. Press `W`.
   **Report back:** are both parts back to `pending`? (yes/no) Press Esc.
3. In window 2 (stop the loop):

   ```zsh
   cd "$R" && find . -path ./.dirlume -prune -o -type f -print0 | xargs -0 stat -f '%z %N' | LC_ALL=C sort | shasum -a 256 > ~/Downloads/dl15-after.txt
   diff ~/Downloads/dl15-before.txt ~/Downloads/dl15-after.txt && echo IDENTICAL
   ```

   **Report back:** IDENTICAL? (yes/no). Is `_Duplicates` empty or gone? (yes/no)

### 15. Identical copies: delete to the Trash, then undo (this copy only)

This step deletes for real, but only into the Trash, and only in `/Volumes/Work/Temp/Documents`. Do not empty the Trash until the step is finished.

1. Press `z`. Scope = whole folder. Untick **Rename files** and **Rename folders**, keep **Identical files** ticked, and tick **Delete to the Trash (restorable)**.
   **Report back:** does a red warning appear under the options? (yes/no)
2. Optional check: also tick **PERMANENTLY delete (no undo)**. The Trash box should untick, and the warning should say **UNDO IS IMPOSSIBLE**. Report yes/no. **Untick it again** and re-tick **Delete to the Trash**.
3. Start. Review: `f` until **identical files**. Rows show `id→Trash`. Press `A`, then `h`, then Esc.
4. Organize ▸ **Dry-run apply of reviewed plan**.
   **Report back:** the number of `[TRASH]` rows, and whether the warning names the Trash (yes/no).
5. Organize ▸ **Apply reviewed plan… (hash-checked)**. The prompt repeats the red warning; approve it.
   **Report back:** the log line `Identical copies: trashed N · … · skipped after re-verify M` (counts).
6. In window 2 (stop the loop), check the manifest and that the copies really are in the Trash:

   ```zsh
   ls "$R/.dirlume/identical/" | grep -c '^deleted-'
   python3 -c 'import json,glob,os,sys; f=sorted(glob.glob(sys.argv[1]+"/.dirlume/identical/deleted-*.json"))[-1]; r=json.load(open(f))["rows"]; t=[x for x in r if x["result"]=="trashed"]; print("trashed", len(t), "in Trash now", sum(os.path.exists(x["location"]) for x in t))' "$R"
   ```

   If the second line prints `Operation not permitted`, open the Trash in Finder instead and only report whether the copies are there.
   **Report back:** manifest files (expected 2: csv + json), and the `trashed … in Trash now …` counts (expected equal).
7. In the TUI press `u` (Undo latest change) and confirm.
   **Report back:** the message `Restored N identical copies from the Trash.` (N), and whether any "already emptied" line appeared (expected: no).
8. Compare with the snapshot:

   ```zsh
   cd "$R" && find . -path ./.dirlume -prune -o -type f -print0 | xargs -0 stat -f '%z %N' | LC_ALL=C sort | shasum -a 256 > ~/Downloads/dl15-after-trash.txt
   diff ~/Downloads/dl15-before.txt ~/Downloads/dl15-after-trash.txt && echo IDENTICAL
   ```

   **Report back:** IDENTICAL? (yes/no). Then restart the swap loop.

Permanent delete is **not** run on this copy. Qualify section I (step 3) covers it on synthetic files: the typed confirmation `PERMANENTLY DELETE N FILES`, re-verify, journal + manifest, and undo reporting it is impossible.

### 16. Optional: AI stray suggestions (nomic-embed-text)

Note the used swap in window 2 first.

1. Press `z`. Set the scope to the subfolder with the most subfolders of its own (e.g. the Books or Research folder).
2. Tick **Suggest stray files**, method **AI embeddings**, model `nomic-embed-text`, minimum score 0.6. Untick Titles. Start.
3. While it runs, watch the HUD swap delta.

Moves only go into EXISTING sibling folders. Each one shows a reason and a similarity score.

**Report back:**

- Run time.
- The highest swap delta shown in the HUD, and used swap in window 2 before and after.
- Number of stray suggestions; the lowest and highest score.
- How many look right / wrong. Describe wrong ones by type (e.g. "invoice suggested into a manuals folder").
- Did any suggestion target a folder that did not already exist? (expected: no)

Then press `V` → `f` until **stray** → Esc **without applying**.
Run `ollama stop nomic-embed-text` and note used swap again.

### 17. Optional: titles for camera/scanner names (phi4-mini)

1. Press `z`. Pick a subfolder whose tidy report listed unfixable camera/scanner/default names.
2. Tick **Titles**, chat model `phi4-mini`. Untick Stray. Start.

**Report back:**

- Run time and the highest HUD swap delta.
- Number of titles proposed; how many acceptable.
- How many start with a date (expected 0).
- How many changed casing or the separator style (expected 0).

Close the review without applying (Esc).
Run `ollama stop phi4-mini` and report used swap before and after.

### 18. PARA mode is opt-in only

Press `P` (deep scan). The dialog title says **PARA mode (opt-in)**. Press Start **without** ticking the PARA box.
**Report back:** was it refused, with a message saying PARA is opt-in? (yes/no). Then Esc. Do not run PARA here.

### 19. Swap protection toggle and limits

1. Tools ▸ **Settings: Swap protection** (turn it off).
   **Report back:** does the HUD turn red / say `SWAP OFF`, and does a warning appear? (yes/no)
2. Tools ▸ **Settings: swap limits…** → warn `900`, stop `300` → Save.
   **Report back:** was it refused with "stop limit must be at least the warn limit"? (yes/no)
3. Set warn `512`, stop `1024` → Save. Then Tools ▸ Settings: Swap protection (back on).
   **Report back:** what the HUD shows now.
4. Quit (`q`), then run `dirlume swap-protection status`.
   **Report back:** that line.

### 20. Quiet PDF warnings

```zsh
ls -l ~/.cache/dirlume/extract-warnings.log 2>/dev/null; wc -l < ~/.cache/dirlume/extract-warnings.log 2>/dev/null
```

**Report back:** the line count (any number is fine; the warnings belong in this log, never on screen), and whether the tidy summary showed an "extraction warnings: N … not shown here" line (yes/no).

### 21. Headless CLI cross-check (optional, 2 minutes)

```zsh
dirlume tidy "$R" --json | tee ~/Downloads/dl15-cli.txt | head -20
dirlume partition "$R" --json | head -15
```

**Report back:**

- Do the counts match step 6? (yes/no)
- Does `partition` show the same number of parts as step 11, all pending? (yes/no)

### 23. Sensitive files review (TUI) — new in 1.6

Dirlume looks for private keys, credentials and PII (SSN, card and bank numbers, ID and tax documents) and proposes moving
them into `_Sensitive_Data/<Category>/<old folder>/` (Keys, Credentials, Identity, Financial, Medical, Other). Files in
project folders are only counted. A sensitive file or a copy of one is never deleted.

1. Press `z`. Scope = whole folder. Untick **Rename files**, **Rename folders** and **Identical files**. Keep
   **Sensitive files (PII, keys, credentials)** (section *Sensitive files → _Sensitive_Data*) ticked; leave the classifier box unticked. Start.
2. Review: `f` until the title shows **sensitive files**. Rows show `S:<Category>`. The detail line names the rule and the
   confidence only, never the matched text. Check a few rows: is the category right? Accept the right ones (`a`), reject
   the wrong ones (`x`). Then `h`, then Esc.
3. Organize ▸ **Dry-run apply of reviewed plan**, then **Apply reviewed plan… (hash-checked)** and approve.
4. In window 2 (stop the loop): `stat -f '%Lp' "$R/_Sensitive_Data"` (expected `700`) and
   `find "$R/_Sensitive_Data" -type f | wc -l`.
5. Press `z` again with the same options and Start: the review should show 0 sensitive rows (`_Sensitive_Data` is
   skipped). Esc.
6. Press `u` (Undo latest change) and confirm. Compare with the snapshot (step 10 command); expected IDENTICAL.

**Report back (counts only):** rows per category · wrong category (count, by category) · false positives (count, by type of
document, no names) · files moved and the folder mode · re-run rows · IDENTICAL after undo · the summary line
`sensitive files: …` (counts only) · and the report-only count for project folders.

### 24. Optional: sensitive classifier (phi4-mini)

1. Press `z`. Same options as step 23, and tick **Also ask the local classifier (phi4-mini)**. Start. Watch the
   HUD swap delta.
2. Review: `f` until **sensitive files**. Rows found by the classifier say `rule local-classifier` in the detail line.
   Do not apply. Esc. Then in window 2: `ollama stop phi4-mini`.

**Report back:** time · HUD max delta · classifier rows per category · how many look right / wrong (by category) · swap before/after.

### 22. Wrap-up

```zsh
ollama ps        # expected: no models loaded
sysctl vm.swapusage
```

**Report back:** used swap at the end, and anything that felt slow, confusing or wrong in the TUI (describe screens and keys, no names).

The copy keeps a `.dirlume/` folder with plans, journals and partitions.json. Leave it there; it is what makes undo and resume work.

---

## Report-back template (copy, fill in, send)

```
1  hashes match: 
2  version line: 
3  qualify final line:            FAIL/WARN lines: 
   swap before/after qualify:
4  swap at start:
5  1.6.0 shown: | HUD swap: | PDF warnings on screen:
6  summary counts: | seconds:
7  renames: | good touched: | date-first: | casing: | separator: | v-after-date ok: | would reject (types):
8  identical rows/groups: | HUD IDENT: | keeper reasons (counts): | clean keeper in all: | wrong keepers (pattern): | rows in projects: | k works:
   report-only/hardlinks/symlinks/placeholders/zero-byte:
9  junk/empty/zero-byte/unfixable/taken: | odd entries (category):
10 snapshot done:
11 parts: | largest: | all pending:
12 dry-run moves: | applied line: | _Duplicates count: | groups = step 8:
13 proposals/rejected: | applied line: | resume ok: | re-run proposals:
14 reverted msgs: | back to pending: | IDENTICAL: | _Duplicates empty:
15 red warning: | (opt) permanent warning: | [TRASH] rows: | trashed/skipped: | manifests: | in Trash now: | restored N: | emptied line: | IDENTICAL:
16 (opt) time: | HUD max delta: | swap before/after/stop: | strays: | score range: | right/wrong: | new folder targets:
17 (opt) time: | HUD max delta: | titles/acceptable: | date-first: | casing/sep: | swap before/after stop:
18 PARA refused without tick:
19 SWAP OFF red: | bad limits refused: | HUD after: | status line:
20 log lines: | summary warn line:
21 counts match: | parts match:
22 swap end: | notes:
23 rows per category: | wrong category: | false positives (type): | moved / mode: | re-run rows: | IDENTICAL: | report-only:
24 (opt) time: | HUD max delta: | classifier rows per category: | right/wrong: | swap before/after:
```

---

## C. Production steps (David does these himself, after a PASS)

Grok Bot never commits, pushes or tags.

1. **Copy the release into your git working tree.** In your dirlume repository (last commit `62d1e5b`), replace the tracked files with the contents of the unzipped `dirlume/` folder. Keep the repository's own `.git/`.

   ```zsh
   rsync -a --delete --exclude .git ~/Downloads/dirlume/ /path/to/your/dirlume-repo/
   ```

2. **Check what changed:**

   ```zsh
   cd /path/to/your/dirlume-repo
   git status --short | head -50
   git diff --stat | tail -3
   ```

   `.gitignore` already excludes `.dirlume/`, caches, `*.egg-info` and `.progress.md`.
3. **Commit and push:**

   ```zsh
   git add -A
   git commit -m "Dirlume 1.6.0: sensitive-file detection (PII, keys, credentials -> _Sensitive_Data)"
   git push
   ```

4. **Tag 1.6.0:**

   ```zsh
   git tag -a v1.6.0 -m "Dirlume 1.6.0"
   git push origin v1.6.0
   ```

5. **Optional GitHub release**, with the zip and the QA report:

   ```zsh
   gh release create v1.6.0 ~/Downloads/dirlume-1.6.0.zip --title "Dirlume 1.6.0" --notes-file QA_REPORT.md
   ```

6. **Optional archive:** ask Grok Bot to "archive Dirlume 1.6.0 to GrokProjects on BotMachine". It files the release as a Git repo in the GrokProjects archive.
7. **Later, on real folders:**
   - Use partitions (one part per session) and keep a fresh Time Machine backup.
   - Review every part before approving the hash.
   - The live vault `/Volumes/Work/SecondBrain` is only ever touched through `dirlume sb-para`, and only if you choose to.
