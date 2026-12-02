# Dirlume

Dirlume organises a messy folder. It scans the folder and reads file contents (PDF, Office, text, EXIF). It then ranks the
organisation strategies that suit the folder, lets you compare several **proposals** side by side in 3D, 2D, as a tree or as a
dry run, renames files with a **naming convention** you choose, and applies the result with a **journal**, so every change can be undone.
It works with **local models only** (Ollama, LM Studio, any OpenAI-compatible server on this machine or your LAN), and it also works
with **rules only** (no model). Since 1.2.0, cloud models (Grok and others) are switched off and stay off: file contents never leave the LAN.

![Menubar open, HUD and activity panel](docs/dirlume-ui.png)


## What’s new in 2.0.0-a4: HUDdy Soft Contrast (App Design Template 1.1)

- HUDdy is softer: background `#080e19`, surface `#0d192c`, panel `#112138`, text `#c2cfdc` (were `#03060b`,
  `#0a1322`, `#0f1c30`, `#d6e4f2`). No hue changes; accent, status and branch colours are exactly as before.
- Selected items on a solid accent fill (focused tab, table row, list item) use the theme's background as their text
  colour: `#080e19` on `#5ee1ff` in HUDdy, `#0d1117` on `#4493f8` in GitHub Dark. Every dark theme whose background
  reaches 4.5:1 on its primary does the same; light themes keep Textual's automatic contrast.
- Visual only: scanning, rules, duplicates, plans, apply and undo are unchanged (same plan hash as 2.0.0-a3).

## What’s new in 2.0.0-a3: the HUDdy look (App Design Template 1.0)

A visual-only release: nothing about indexing, rules-first, Czkawka duplicates, review, plan hash, apply or undo changed.

- **HUDdy is the default theme** (id `huddy`; the God's Eye HUD palette from App Design Template 1.0). `gods-eye-hud`
  is accepted as an alias (`dirlume themes --set gods-eye-hud`, `--theme`, the web view) and is saved as `huddy`.
- **One-time switch:** a settings file from 2.0.0-a2 or earlier opens on HUDdy once, with one quiet note in the
  activity log. Pick any theme again in the **Themes** menu (or `t` / `T`); from then on your choice is kept.
- **GitHub Dark is unified** on the template values (primary `#4493f8`, muted `#8b949e`, panel `#21262d`).
- **Status bar follows the theme:** the `THEME` label and every chip switch colour the moment the theme changes.
- **Template grammar:** `◆`/`◇` radio and active markers, `■`/`□` checkboxes, focus shown by the `$primary`
  border only (no bold), see-through dialog backdrops (unchanged since 1.7.3).
- **256/16 colours:** HUDdy and GitHub Dark use explicit fallback maps, so background, panels and the status bar stay
  distinct in 256- and 16-colour terminals. Truecolor is still forced only when the environment says so (Ghostty, also
  over ssh: `TERM=xterm-ghostty` reaches the remote side); `NO_COLOR` still wins.

## What’s new in 2.0.0-a2: rules and exact duplicates (rules-first step 2)

```zsh
dirlume demo-tree /tmp/rules-corpus --rules-corpus   # the published 200-file synthetic corpus
dirlume rules-first /tmp/rules-corpus                # counts only; pending items in .dirlume/review/plan.json
```

`dirlume rules-first` simulates an editable organize-tool 3.4.0 rule pack (type buckets; nothing moves) and asks the
external `czkawka_cli` 12.0.2 for exact duplicates (surplus copies are proposed for the Trash). It needs `czkawka_cli`
on PATH: `brew install czkawka` (Dirlume calls only `czkawka_cli`) or the upstream `mac_czkawka_cli_arm64` binary saved
as `~/.local/bin/czkawka_cli`.

## What’s new in 2.0.0-a1: a content-hash index (rules-first step 1)

```zsh
dirlume index /path/to/folder          # counts only; the index lives in ~/.cache/dirlume/indexes/
dirlume index /path/to/folder          # again: unchanged files are reused, not reread
```

`dirlume index` records every file's name, size, kind, dates and SHA-256 in a SQLite file outside the folder. It reads
file bytes only to hash them, never writes into the folder, never follows symlinks, never opens `.obsidian` or iCloud
placeholders, and refuses ~/Desktop. Later 2.0 steps (rules, leftovers, one hashed plan) build on this index.

## What’s new in 1.7.3 / 1.7.2: SSH detection from the environment, remote model servers

- Dirlume never queries the terminal (1.7.3). Full colour and Kitty graphics come from the environment only:
  `TERM=xterm-ghostty` / `xterm-kitty`, `TERM_PROGRAM=ghostty` or `KITTY_WINDOW_ID` mean full colour and real 3D;
  `COLORTERM=truecolor` / `24bit` or a `TERM` containing `direct` / `truecolor` mean full colour.
  `DIRLUME_GRAPHICS=kitty|sixel|braille` overrides. Over SSH without these signals the Status pane says so and how to
  get the full look (see *Full fidelity over SSH*). The 3D tab shows Braille (or a short message), never `?`.
- `dirlume settings --set llm.ollama_url=http://HOST.local:11434` (and `llm.lmstudio_url`): model servers on another
  machine on your LAN. Ollama stays first.
- The model ranking uses `OLLAMA_HOST` like the model picker.

### Full fidelity over SSH

Dirlume does not probe the terminal; it reads `TERM`, `TERM_PROGRAM`, `KITTY_WINDOW_ID` and `COLORTERM`. SSH forwards
`TERM` but not `COLORTERM`, so either:

- set `TERM` correctly on the server: Ghostty's ssh integration (`shell-integration-features = ssh-env,ssh-terminfo`)
  keeps `TERM=xterm-ghostty` and installs its terminfo, which gives full colour and real 3D; kitty's `kitten ssh`
  does the same for `xterm-kitty`; or
- forward `COLORTERM`: add `SetEnv COLORTERM=truecolor` to the host's entry in your client `~/.ssh/config`, and
  `AcceptEnv COLORTERM` to the server's `/etc/ssh/sshd_config` (then reload sshd). That gives full colour; 3D stays
  Braille unless `TERM` names Ghostty / kitty (or `DIRLUME_GRAPHICS=kitty`).

Simplest of all: install Dirlume locally and point it at a remote Ollama / LM Studio server (`llm.ollama_url`), or at a
directory that is already mounted.

## What’s new in 1.7.1 / 1.7.0: 1.6.6 look, outline buttons, Ollama first

- The look is 1.6.6's again; only the buttons changed: thin rounded outlines on the theme background, green accept,
  red destructive, grey neutral / dismiss, blue focus border (1.6.7–1.6.9 fixes kept).
- Models: Ollama first; LM Studio only when Ollama is unreachable (or selected in settings); then rules. A missing
  LM Studio never warns while Ollama works.
- 1.7.1: the Tidy dialog title is 1.6.6's again.

## What’s new in 1.6.8: safe dry runs, Actions tab, bordered buttons

- A dry run never changes anything, and Apply always asks *Apply now?* with Cancel focused (in 1.6.7 the Enter after a
  dry run applied at once).
- **Actions** tab (key `0` from any tab, 3D included — the 3D camera reset is Home; shown after a scan): 1 Scan/Tidy · 2 Review · 3 Finalise + hash · 4 Dry run · 5 Apply ·
  6 Undo/History, with the state of each, why a step is disabled and what to do next.
- *Reviewed plan hash*: Accept / Edit / Adjust / Copy command / Close.
- The Status pane shows a spinner, the step and elapsed time for finalise, dry run, undo and review save too.
- Buttons have a thin rounded border in their role colour; focus is an accent border + bold underline; never a white face.
- Encrypted PDFs: INFO "encrypted, content skipped" (`pypdf[crypto]` is installed with Dirlume); Dirlume's own
  `_Duplicates` / `_Sensitive_Data` / `.dirlume` are never scanned.
- Greyed-out menu items say why.

## What’s new in 1.6.7: no leading dates, findable problems, button roles

- No proposal starts with a date any more, in any shape (`2024-03-15`, `20240315`, `2024_03_15`, `2024.03.15`,
  `15-03-2024`, `03-15-2024`, `15.03.2024`, `2024-03`, with or without a time, `IMG_20240315`): the date moves to the end
  (*Title 2024-03-15*). With *Move a leading date to the end* off, such a file is listed report-only instead.
- If finalising stops at a row that breaks a rule, the dialog names it (row, change, rule) and **Show the problem item**
  opens the review on it: `!` marks problem rows, `f` cycles to the `problems` filter, `d` moves the date to the end,
  `e` edits (with live checking), `x` rejects.
- Buttons are coloured by role — green for go-ahead, default for neutral, muted for Close/Cancel, red for destructive —
  with a visible hover and a keyboard focus you can see without colour.

## What’s new in 1.6.6: clean frames

- Collapsed settings sections are closed boxes (`╭─ ▸ Title ─╮` over `╰──╯`); no box is left open.
- The review window is one rounded frame, flush with the screen sides, sized to its list: no doubled border, no empty
  block between the list and the details. Long lists fill the screen and scroll; the buttons stay visible.
- Activity log lines stay on one row and end with `…` when they are too long.
- A clean `dirlume demo-tree` start shows `log: 0 warnings` (the demo screenshot file is now a real PNG).

## What’s new in 1.6.5: apply from the menu, review buttons

- **Review window:** the key-hint line is now a one-row button bar — *Accept all (A)*, *Accept (a)*, *Reject (x)*,
  *Undo (u)*, **Undo all** (every decision back to pending after a confirm; **U** restores them until you close the
  review), *Finalise + hash (h)*, *Close (esc)*. The keys still work.
- **File ▸ Apply changes…** and **Tools ▸ Apply changes…**: counts of the accepted changes by type (renames, moves,
  _Duplicates, _Sensitive_Data, Trash, permanent delete), the plan hash, a **dry run** (re-checks every file, changes
  nothing), then **Apply** on your confirm. Permanent delete still needs the typed confirmation; History ▸ Undo reverts
  the apply (except permanently deleted copies). With nothing accepted the item is disabled and says why. The status bar
  shows `ACCEPTED n · File ▸ Apply changes…` while accepted changes wait.
- **View ▸ Review proposals…** and **View ▸ Review duplicates…** reopen the review at any time.
- **Default model qwen3.5:9b** everywhere. Once, on start, a saved model name that your local Ollama does not have
  (per `/api/tags`) is switched to qwen3.5:9b and logged at INFO; nothing is pulled; if Ollama is not reachable nothing
  changes and it tries again on a later start.
- **Identical = same SHA-256 content** (size prefilter + full SHA-256; names never count), shown in the review header
  (identical filter) and in Tools ▸ Find duplicates, which now uses SHA-256 too.
- **Settings sections are rounded boxes** with the title in the border (`╭─ ▾ Names ──╮`); collapsed = one row.

## What’s new in 1.6.4: dense dialogs

Buttons, inputs, value boxes and Selects are one row each; every dialog ends with one action row (Cancel / Close at the
right); dialogs are as tall as their content (Tidy and Scan settings are about half their 1.6.3 height); checkboxes read
`[x]` / `[ ]` without relying on colour. Colours and themes are unchanged; risky options (deletes, classifier
proposals) are off by default.

## What’s new in 1.6.3: a calmer, denser layout

A layout-only pass: colours and themes are unchanged. Every size and spacing now comes from one module of named tokens
(`dirlume/layout.py`, documented in `docs/LAYOUT.md`): compact buttons with 1-cell padding and gaps that wrap like a
toolbar, settings dialogs as tight label + value rows with collapsible sections and a right-aligned footer, a 1-cell
margin around every dialog, titled panes with a small badge, and drop-down menus that always fit the terminal width.

## What’s new in 1.6.0: sensitive files (PII, private keys, credentials)

Tidy (and the opt-in PARA deep scan) now looks for files that hold private keys, credentials or personal data and
**proposes** moving them into `_Sensitive_Data/<Category>/<old folder>/` at the scope root (same style as `_Duplicates`).
Categories: **Keys, Credentials, Identity, Financial, Medical, Other**. Nothing moves until you approve the plan hash; the
apply is journaled and undoable, and `_Sensitive_Data` is set to mode 700 (the old mode is journaled; undo restores it).

- **Deterministic detectors first (no model):** PEM / OpenSSH / PGP / PuTTY private keys; `.p12 .pfx .kdbx .keychain
  .jks .ppk` files and `id_rsa` / `id_ed25519`-style names (never `.pub`; a Keynote `.key` is not a key); `.env`,
  `.netrc`, `.pgpass`, `credentials.json`, AWS / Google / GitHub / Slack / OpenAI / Stripe-style tokens and
  `password=` / `api_key:` lines (placeholders such as `${VAR}` or `changeme` are ignored); US SSNs with validity rules
  (no 000/666/9xx area, 00 group or 0000 serial; date-like numbers rejected without an SSN keyword); card numbers with
  Luhn + issuer prefix + length; ABA routing numbers (checksum) next to an account number; W-2 / 1099 / 1040, passport
  and driver-licence documents (keyword **and** context); a patient + date of birth + diagnosis/MRN medical record.
- **Bounded and offline:** only the first 256 KiB of a file is read, once. iCloud/dataless placeholders are never opened;
  binary files (PDF, images, Office) are judged by name and extension only.
- **Optional local classifier** (`--sensitive-ai`, default model `phi4-mini`, Ollama on this Mac): extracted text of up to
  300 documents the rules missed goes to the local model under the swap guard; only its answer (category + confidence) is
  cached, and the model is unloaded afterwards. Cloud stays off.
  **1.6.1:** classifier-only hits in category *Other* are **report-only** by default (counted, never proposed); opt in
  with `--sensitive-ai-other` or the Tidy dialog checkbox. Classifier-only hits below `--sensitive-ai-min` (default 0.8)
  are report-only too. Rule-based hits are proposed as before.
  **1.6.2:** only **strong** rule hits are proposed (a real private-key block, a validated high-entropy token, SSN / card /
  routing numbers passing their checks next to a label, validated credential-file content, and in documents/notes
  `key = value` secrets and tax/ID/medical documents). Name- or extension-only matches, `key = value` in config or source
  code, anything in project folders or test/example trees are **report-only**; vendor folders, lockfiles and minified
  files are not scanned. Every hit has a reason code; the review shows counts per category and per reason and a Reason
  column; `--json` adds `sensitive_reasons` and `sensitive_report_only_by_reason`.
- **Precedence and safety:** a sensitive match wins over renames, titles, stray suggestions, PARA placement and identical
  files. Every copy of a sensitive file goes under `_Sensitive_Data` too and is **never deleted** (Trash and permanent
  modes skip them; apply refuses a forged plan). Files inside project folders are only counted (report-only).
  `_Sensitive_Data` is skipped by later scans, so a second run proposes 0.
- **Privacy:** matched text is never stored or shown — not in the review, the plan, logs, caches, journals or
  embeddings. Sensitive files never reach a title, embedding or deep-scan model. Summaries show counts per category.
- **TUI:** Tidy dialog section *Sensitive files → _Sensitive_Data*, checkboxes *Sensitive files (PII, keys, credentials)*
  (on, remembered) and *Also ask the local classifier*; review filter `f` → **sensitive files**, rows `S:<Category>`, accept/reject as usual.
- **CLI:** `tidy --no-sensitive` (config `tidy.sensitive`), `--sensitive-ai`, `--sensitive-model`, `--sensitive-min`,
  `--sensitive-ai-other`, `--sensitive-ai-min` (1.6.1);
  `deep-scan --no-sensitive`; `--json` adds `sensitive`, `sensitive_by_category`, `sensitive_report_only`,
  `sensitive_duplicates`, `sensitive_ai`, and (1.6.1) `sensitive_split` (proposed vs report-only per category),
  `sensitive_ai_report_only`, `sensitive_ai_report_only_by_category`.
- **Tools:** `tools/qualify_1_6.sh` adds section J; `tools/overnight_b.sh` adds steps 23 (apply + undo) and 24 (classifier,
  review only) and signals `tmux wait-for -S dirlume-overnight` when it ends.

## What’s new in 1.5.0: identical files (by content)

Dirlume now finds **all identical files by content**, whatever their names, and leaves **one instance** of each in the
folder (the copies folder `_Duplicates` does not count). Detection runs in three stages: size, a head/tail prefilter
(first + last 64 KiB), then a full streaming SHA-256 in 1 MB chunks. No model is involved, memory stays flat, and swap
protection is unaffected. It covers the whole chosen scope, independent of partitions; the partition's `dupes` part covers
every group, and the groups are indexed in `.dirlume/identical/index.json`.

**What happens to the extra copies** is chosen per run, in the Tidy dialog (`z`) or on the CLI:

| Mode | TUI (Tidy dialog) | CLI | Undo |
|---|---|---|---|
| **Consolidate** (default) | nothing to tick | `dirlume tidy DIR` (`--identical consolidate`) | byte-for-byte |
| **Delete to the Trash** | tick *Delete to the Trash (restorable)* | `--delete-identical` (= `--identical trash`) | restores from the Trash while the copies are still there |
| **PERMANENT delete** | tick *PERMANENTLY delete (no undo)* | `--delete-identical=permanent` (= `--identical permanent`) | **impossible** |

- **Consolidate** moves every extra copy into `_Duplicates/<its old folder>/` at the scope root, the same as 1.4.
- **The delete modes** are never the default and never remembered: they start unticked on every run. Each shows a red
  warning in the dialog, in the summary and before apply, and the plan hash covers the mode.
  - Right before every delete, Dirlume hashes the copy **and** its keeper again. If either differs or the keeper is
    missing, that copy is skipped.
  - Every delete is journaled (path, size, SHA-256, and for the Trash its location) and listed in a manifest
    `.dirlume/identical/deleted-<time>.csv` / `.json`.
  - **Trash** uses the macOS Trash: NSFileManager (through PyObjC, else ctypes), else a move into the
    volume's Trash folder. Outside macOS it uses `.dirlume/trash/`.
  - **Permanent** asks you to type exactly `PERMANENTLY DELETE N FILES`, with N the real count: in the TUI after approving
    the hash, on the CLI with `dirlume apply-plan DIR --hash H --confirm 'PERMANENTLY DELETE N FILES'`. Undo reports that
    it is impossible for those copies; the keepers still hold the same bytes.
- **The keeper** (the copy that stays) is chosen deterministically, and the review shows the reason:
  1. a copy outside the copies folder;
  2. a copy inside a project folder (it can never move, so it is the one that stays);
  3. the cleanest name (no `(1)`, `copy`, `-2`);
  4. the shallowest path;
  5. the oldest;
  6. the path, alphabetically.

  Press **`k`** on a row to make another copy the keeper (`dirlume review DIR --keeper ID`).
- **Never touched:**
  - files inside **project folders** (`.git`, `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `*.xcodeproj` …).
    They are never moved or deleted; a group whose copies all sit in project folders is report-only;
  - dataless/iCloud placeholders (never read) and symlinks;
  - every name of a hard-linked file (two names, one file on disk: nothing to reclaim);
  - zero-byte files, which are listed in the Tidy report instead.

  All of these are counted. `_Duplicates` and `.dirlume` are excluded from later scans, renames, stray suggestions and the
  idempotency check, so a second run proposes 0.
- **Where it shows:**
  - Review: `f` cycles *all → names → identical files → stray*.
  - HUD: an `IDENT` segment with groups · extra copies · bytes reclaimable · mode.
  - The tidy summary line, and `dirlume tidy DIR --json` (`identical_groups`, `identical_extras`, `identical_bytes`,
    `identical_mode`, `trash`, `permanent`, `hardlinks`, `symlinks`, `placeholders`, `zero_byte`).

## What’s new in 1.4.0: naming style, stray files, partitioning, PARA opt-in, quiet PDFs

1.4 finishes the plan that started with 1.3's Tidy. Everything below is usable from the TUI (`dirlume tui FOLDER`); the CLI
is the scripting equivalent. Nothing moves before you approve a reviewed plan hash; every change is journaled and undoable;
local models only. (1.5 adds opt-in, per-run delete modes for identical copies; see above.)

| Part | TUI | CLI |
|---|---|---|
| **Tidy** (structure kept, bad names only, identical files, empty folders, junk; no AI) | Organize ▸ Tidy this folder (`z`) | `dirlume tidy DIR` |
| **Naming review** (renames of flagged names only) | review queue, `f` filter → *renames (naming review)* | `dirlume review DIR --list` |
| **Stray files** (outliers → an EXISTING sibling folder, reason + confidence, off by default) | Tidy dialog: *Suggest stray files* + method *by local AI embeddings* | `dirlume tidy DIR --stray --stray-method embed --embed-model nomic-embed-text` |
| **Partitioning** (large folders in small, resumable parts) | Organize ▸ Partition (`W`) | `dirlume partition DIR` then `dirlume tidy DIR --part next` |
| **PARA mode** (opt-in, never the default) | Organize ▸ Deep scan → PARA (`P`), tick *Yes, propose a PARA restructure* | `dirlume deep-scan DIR --para` |
| **Swap protection** (on by default) | Tools ▸ Settings: Swap protection / swap limits | `dirlume swap-protection on\|off\|status` |

### Naming style (1.4)

- Original casing kept; only the text is cleaned. A date is **never** at the start; it may only be a suffix.
- The four shapes: `Title`, `Title-Version`, `Title-Date`, `Title-Version-Date`. New in 1.4: a version written *after* the date
  is put before it — `Field Report 2024-03-01 v2.pdf` → `Field Report v2 2024-03-01.pdf`,
  `budget_2023-11_rev3.xlsx` → `budget_rev3_2023-11.xlsx` (each name keeps its own separator: space, dash or underscore).
- Only names flagged by a rule get a suggestion; a good name is never touched (`Field Guide v2 2024-03-01.pdf`, `iPhone Setup
  Notes.txt`, `HAM-radio-log-2024-05.txt`, `My_Report.txt`, `1984 Novel.epub`). A second tidy run proposes nothing.
- Optional **local-model titles** (Tidy dialog: *Titles for IMG_1234-style names*, e.g. `phi4-mini`) now cover **folders** too
  (`Untitled folder` is titled from the names inside it). Titles follow the same policy (no leading date; a date found in the
  old name is kept as a suffix) and are cached by content hash.
- In the review queue, **`f`** cycles *all → renames (naming review) → identical files → stray*; `A` accepts only the rows shown.

### Stray-file suggestions with a local embedding model (1.4)

Off by default. When on, Tidy suggests moving a file into an **existing** sibling folder (never a new one):

- *by names* (no model): TF-IDF on file and folder names, threshold 0.25.
- *by local AI embeddings* (e.g. `nomic-embed-text` in Ollama): each file is embedded from its name and the start of its text;
  each sibling folder from its name, the names in it and the average of its files (the file being judged is left out). A
  suggestion is made only when the folder is at least **0.6** similar *and* clearly closer than the file's current folder.
  Each one carries a reason (`content is closest to 'Radio' (similarity 0.82; current folder 0.31; next best 'Kitchen' 0.12)`)
  and its confidence. Vectors are cached by content hash. A bad name that is also a stray becomes one item (rename + move).
- Every embedding request passes the swap guard; a cloud endpoint is refused.

### Partitioning large folders (1.4)

A 3,900-file review is too big. Organize ▸ **Partition** (`W`) splits the folder into parts of at most *N* files (default 500):

- **both** (default): one part per subfolder, any folder over *N* files split further (its loose files in alphabetical slices);
  **subfolder**: one part per top-level subfolder; **count**: at most *N* files, small sibling folders packed together.
- The first part, **dupes**, looks for identical files (by content) across the **whole** folder (so a copy in one part and its original in
  another are found). The last part, **final**, renames only the bad names of folders that were split (until then their paths
  must stay valid, so it runs after every other part).
- The parts table shows each part's status: *pending · scanned · applied · no change · skipped*. **Enter** tidies the highlighted
  part (the usual Tidy dialog, scope fixed), **n** resumes with the next unfinished part, **s** skips, **r** resets, **b**
  rebuilds (finished parts keep their status). Each part goes through review → plan hash → apply → undo as usual; applying marks
  it *applied*, and undoing that apply sets it back to *pending*. Progress lives in `DIR/.dirlume/partitions.json`, so you can
  stop (Esc, a swap stop, a closed laptop) and continue later.

### Other 1.4 changes

- **PARA is opt-in in the TUI too:** the deep-scan dialog is titled *PARA mode (opt-in)* and refuses to start until you tick
  *Yes, propose a PARA restructure of this folder*. The CLI still needs `--para`.
- **Quiet PDF warnings, verified:** pypdf / fontTools / Pillow log records **and** Python warnings go to
  `$XDG_CACHE_HOME/dirlume/extract-warnings.log` (rotated at 5 MB). The summary only says `extraction warnings: N (… written to
  …log, not shown here)`.
- **Duplicates keeper:** a clean name now wins over `… (1)` / `… copy` even when the clean name ends in a number
  (`Dipole 1.txt` stays, `Dipole 1 (1).txt` goes to `_Duplicates`).
- `tools/qualify_1_4.sh` (the 1.2 and 1.3 names are wrappers) adds sections N (naming style), P (partitioning, resume, undo),
  E (stray suggestions with a mock local embedding model, swap stop) and Q (quiet PDF warnings).
- Final test sheet for AlphaPro: [`docs/FINAL_TESTING.md`](docs/FINAL_TESTING.md).

### Why swap protection matters (SSD wear)

The SSD in an Apple Silicon Mac is soldered to the logic board; when it wears out, the Mac needs a board replacement. A local
model that does not fit in RAM makes macOS swap gigabytes per minute, and every swapped gigabyte is written to that SSD. Dirlume
therefore guards **every** model-backed path (tidy titles, stray embeddings, deep scan, LLM analysis, stems, folder names,
ranking, embedding clusters, sb-para) with one guard that reads **used** swap: +512 MB → warn and recycle the model runner,
+1024 MB → stop (exit 4; nothing partial written; a re-run continues from the cache). It is on by default; turning it off
shows a red warning in the HUD.

## What’s new in 1.3.0: Tidy (keeps your structure)

1.2.2’s deep scan forced PARA onto a folder that already had a structure, and it renamed every file with the date first.
1.3 makes **Tidy** the default. It keeps your folders as they are, renames **only bad names**, and moves nothing until you
approve the plan hash. The PARA restructure is still there, but only when you ask for it (`deep-scan --para`, or
Organize ▸ Deep scan → PARA).

### Tidy in the TUI (main interface)

```zsh
dirlume tui "/path/to/folder"
```

1. **Organize ▸ Tidy this folder** (key `z`). This is the first item in the menu and on the home screen. The dialog holds every
   option: scope (the whole folder or one top-level subfolder), depth (0 = all levels), which fixes to make (file names, folder
   names, identical files and what happens to their extra copies, moving a leading date to the end, stray files, model titles), the separator for names Dirlume
   builds, the stray threshold and the local chat model. Your choices are saved. **Enter** starts the scan with the saved options.
2. The **review queue** opens (`V` reopens it). There is one row per change, showing *Change · Before · After*, and the line
   below shows the reason. Keys: `a`/Enter accept, `x` reject, `e` edit (the folder must already exist; the name keeps its
   casing), `A` accept all (rule fixes, plus suggestions at or above the threshold), `h` plan hash.
3. **Organize ▸ Tidy report** lists what is *only reported*: junk files, empty folders, bad names that rules cannot fix (for
   example `IMG_1234.JPG` with titles off) and clean names that are already taken.
4. **Organize ▸ Plan hash** → **Dry-run apply of reviewed plan** → **Apply reviewed plan…** (asks you to approve the hash).
   Tidy applies in place and journals every step. **Organize/History ▸ Undo** (`u`) reverts it byte-for-byte.
5. **Hand-off manifest** and **sb-para** work on a tidy plan just as they do on a deep-scan plan. Folder renames are not
   hand-off entries; their files are.

CLI equivalent (for scripting):

```zsh
dirlume tidy DIR [--only SUBFOLDER] [--depth N] [--list] [--json]       # scan only: writes DIR/.dirlume/review/plan.json
             [--no-files] [--no-folders] [--no-duplicates] [--keep-leading-dates] [--separator auto|space|dash|underscore]
             [--identical consolidate|trash|permanent | --delete-identical[=trash|permanent]]   # 1.5, per run
             [--stray [--stray-threshold 0.25]] [--titles --chat-model phi4-mini]   # optional local-model titles
dirlume review DIR --list | --accept-all | --accept t0003 | --edit t0004 --name "Harbour Map v2.txt"
dirlume plan-hash DIR && dirlume apply-plan DIR --hash H --dry-run && dirlume apply-plan DIR --hash H -y
dirlume apply-plan DIR --hash H --confirm 'PERMANENTLY DELETE N FILES'   # only for a permanent-delete plan
dirlume undo DIR
```

### What Tidy changes, and what it never does

- **Bad names only.** These rules are deterministic, need no model and run in minutes:
  - camera, scanner and default names (`IMG_1234`, `DSC…`, `scan0001`, `Untitled`, `Document1`)
  - copy markers (`Copy of …`, `… - Copy`, `… (1)`), which are removed only when the clean name is free
  - leading dates
  - doubled spaces or separators, leading or trailing spaces
  - odd characters (control characters, `/ \ : * ? " < > |`, web tags such as `(z-lib.org)`)
  - very long names (shortened at a word boundary; a date suffix is kept)
  - doubled extensions

  Good names are left alone, including hidden files, `__init__.py`, sort pins such as `_Inbox` or `!Important`, titles that
  start with a year such as `1984 Novel.epub`, and names that are only a date such as `2024-03-01.md`.
- **Structure kept.** Targets are your existing folders. Tidy never creates PARA folders and never moves a file into another
  folder, with two opt-in exceptions:
  - **Identical files** (by content, 1.5) go to `_Duplicates/<their old folder>/` by default; see *What's new in 1.5.0*
    for the keeper rule and the opt-in delete modes.
  - **Stray-file suggestions** are off by default. When on, Tidy suggests moving a loose file into an existing sibling folder.
    1.3: names-only TF-IDF, confidence at least 0.25 and clearly ahead of the current folder. 1.4 adds a local embedding
    model (see above).
- **Nothing is deleted** unless you choose a delete mode for identical copies in that run. Junk (`.DS_Store`, `Thumbs.db`,
  `~$…` lock files, partial downloads), empty folders and zero-byte files are only listed. Apply is journaled, and a second run proposes nothing.
- **Optional local-model titles.** With `--titles` and a local chat model, names that rules cannot fix (`scan0001.pdf`) get a
  suggested title from the file’s text. Titles are cached by content hash and marked *model* with their confidence. Without
  a model, those names are only reported. Cloud endpoints are refused.

### Naming policy (files and folders)

- **Keep the original casing; only clean the text.** `MiXeD Case NOTES` stays `MiXeD Case NOTES`.
- **A date is never at the start; it may only be a suffix.** Allowed shapes are `Title`, `Title-Version`, `Title-Date` and
  `Title-Version-Date`. A leading date is moved to the end in ISO form:
  - `2024-03-01 Tax Notes.pdf` → `Tax Notes 2024-03-01.pdf`
  - `20240301_tax-notes.pdf` → `tax-notes-2024-03-01.pdf`
  - the folder `2023-05-02 Trip Photos` → `Trip Photos 2023-05-02`
- **Keep each name’s separator style** (spaces, dashes or underscores). The separator setting applies only to names that
  Dirlume builds, such as model titles.
- The same policy covers names that Dirlume itself generates: the deep-scan names, the naming presets (`iso-kebab` is now
  `{name}-{version}-{date}`), user-rule templates (a typed `{date}_{name}` becomes `{name}_{date}`), and the journal and
  duplicate-folder names.

### Swap protection (protects Apple Silicon SSD from wear) — on by default

An Apple Silicon Mac’s SSD is soldered to the board and cannot be replaced. When a local model does not fit in memory, macOS
swaps gigabytes per minute to that SSD, which wears it out. **Every** model-backed function runs inside one swap guard:

- tidy titles
- deep scan (chat, embeddings, vision captions)
- LLM analysis
- LLM name stems
- LLM folder names
- strategy ranking
- embedding clusters
- sb-para, which is run as a watched process
- any of the above started from the TUI

How the guard works:

- It reads **used** swap only (`sysctl vm.swapusage`).
- At **+512 MB** of growth since the run started, it warns and recycles the model runner (Ollama `keep_alive: 0`).
- At **+1024 MB** it stops the run (**exit 4**). Nothing partial is written, and answers so far are cached, so running it
  again continues from there.
- It is a no-op where used swap cannot be read (for example on Linux).

To change it:

- TUI: **Tools ▸ Settings: Swap protection (protects Apple Silicon SSD from wear)** toggles it, and **Tools ▸ Settings: swap
  limits…** edits the warn/stop MB. Both are saved in settings (`swap.enabled`, `swap.warn_mb`, `swap.stop_mb`). When it is off,
  the HUD shows `SWAP OFF ⚠ SSD wear` in red and the log warns. During a model run, the HUD and the activity panel show the live
  used-swap delta (`+40/1024 MB`).
- CLI: `dirlume swap-protection on|off|status [--warn-mb 512] [--stop-mb 1024]`. Per run, `--swap-warn-mb` / `--swap-stop-mb`
  on `tidy` and `deep-scan --para` still work.

### Other 1.3 changes

- `deep-scan` needs `--para`. Without it, it exits with code 2 and points you to `dirlume tidy`.
- Warning floods from pypdf and fontTools go to `$XDG_CACHE_HOME/dirlume/extract-warnings.log` instead of the terminal.
- `tools/qualify_1_3.sh` replaces `qualify_1_2.sh`, which is kept as a wrapper. It adds a Tidy section (T) and a swap-protection
  section (S). It finds the install’s Python even when pipx puts it under a path with spaces, which caused the 1.2.2 sb-para and
  mock FAILs. It runs the fake sb-para through a `/bin/sh` wrapper with `$WORK/bin` first on `PATH`, so a real `sb-para` can
  never answer the fake checks.

## What’s new in 1.2.2

Memory-efficiency release: the deep-scan chat pass now keeps memory flat, so a 24 GB Mac can finish a scan of thousands
of files without swap thrashing. Nothing else changed in behaviour; cached extraction and proposals from 1.2.1 are reused.

- **Small context by default.** Every proposal request asks Ollama for `num_ctx` **2048** (was 8192); `deep-scan --context N`
  changes it (1536–131072). Ollama starts the runner with `-c N`, so its KV cache shrinks 4×. Settings saved by 1.2.0/1.2.1
  with the old 8192 default are moved to 2048 once; a value you choose later is kept.
- **Fresh, fitted requests.** Each request is a stateless chat (system prompt + one batch, no history) packed so the prompt
  plus the reserved JSON reply fit the context — so the runner never has to shift or drop tokens. Each file keeps its full
  text (up to 1500 characters); long texts simply go fewer per request (at 2048 typically 1, short files up to `--batch`, 4).
  A file whose text alone would not fit is trimmed just enough (never below 200 characters); a large vault folder list is
  trimmed to a quarter of the context.
- **Embedding / vision model unloaded before the chat pass** (Ollama `keep_alive: 0`, what `ollama stop` sends), so the two
  runners are never resident together; the chat model is unloaded when the scan ends.
- **Runner recycling.** The chat runner is unloaded and reloaded every 25 requests (`--recycle-every N`, 0 = never) and
  whenever local runner RSS grew 1.5 GB since its last load (`deep.runner_growth_mb`). This frees llama-server's host-RAM
  *prompt cache*, which is what grew in the field: llama.cpp keeps up to 8 GiB of earlier prompts' KV state by default,
  Ollama 0.40 passes no `--cache-ram` flag, and a deep scan sends a different prompt every time. A reload costs a few seconds.
- **Swap guard (macOS).** Reads **used** swap from `sysctl vm.swapusage` (never the reserved total: 1024M total with 76M
  used is fine). Growth of used swap since the chat pass started of +512 MB (`--swap-warn-mb`) warns and recycles the
  runner; +1024 MB (`--swap-stop-mb`) stops the chat pass with **exit 4** and `STOPPED (swap guard)`. Model answers so far
  are cached, so re-running the same command continues. 0 disables either level. On Linux it is a no-op.
- The summary's `passes:` line shows `context 2048, N requests, N runner recycles`. `--strict-model` still exits 3.

### Memory on 16-24 GB Macs

The defaults above are sized for a 24 GB Mac with a 3–9B model. To bound llama-server's prompt cache for every program that
uses Ollama (not only Dirlume), start Ollama with `LLAMA_ARG_CACHE_RAM=0` (or a size in MiB, e.g. `1024`) in its
environment; llama-server reads it when no `--cache-ram` flag is given (Ollama issue #18264). In zsh, for the Homebrew service:

```zsh
launchctl setenv LLAMA_ARG_CACHE_RAM 0 && brew services restart ollama   # undo: launchctl unsetenv LLAMA_ARG_CACHE_RAM
```

or for a manual server: `LLAMA_ARG_CACHE_RAM=0 ollama serve`. Dirlume works without it (it recycles the runner instead).
Text-only models are lighter than multimodal ones for the chat pass (a vision projector loads even for text).

## What’s new in 1.2.1

- **Local models really propose now.** 1.2.0 could report `model 0 … rules N`: thinking models (qwen3.x, gemma with
  thinking) spent each request reasoning, so no JSON arrived before the token limit or the timeout and rules quietly took
  over. Proposals now use Ollama's native chat with thinking **off** and **JSON output**, strip any `<think>` block,
  send smaller batches (4) that split automatically after a timeout, and fall back to OpenAI-compatible servers. If a
  chosen model still produces nothing, the scan shows a **WARNING** (and `--strict-model` exits 3).
- **Model picker** (Organize ▸ Choose deep-scan models, or *Pick models…* in the deep-scan dialog; `dirlume models --chat …`):
  chat, embedding and vision models in plain words. Vision can be *the same as the chat model* when it sees images.
  Models too big for this computer's memory are hidden and refused. Waits are **1, 3, 5 or 10 minutes**.
- **Project folders stay whole.** Folders with git, `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, Xcode
  projects and similar are one unit: classified as a whole, moved or renamed in one piece, never scattered across PARA.
  Coding projects stay projects; research folders stay together; unclear ones go to the Inbox whole. The review lists them first.
- **Any folder, any machine.** You type every path: the folder to organise, a read-only PARA vault (its own folder names
  are used, e.g. `10 Projects` or `01 Projects`; else a generic skeleton), your files/attachments folder, a staging folder
  and the optional sb-para program (Organize ▸ Folders, CLI flags or settings). Defaults are empty and generic.
  `~/Desktop` and iCloud placeholders are refused.
- **Approved hand-off, no automatic writes.** After review, Dirlume shows a **hashed manifest** of exactly what would be
  exported (destination, PARA folder, SHA-256). Only after you approve it does it stage verified copies (mode 700) with a
  `PLACEMENT.md` list for **manual placement**: Markdown into your vault's Inbox (or its chosen PARA folder), everything
  else — and anything over 25 MB, and every project folder — into your files folder under the same PARA name. Nothing is
  ever written to a vault. Front matter is optional and says `source: manual`.
- **sb-para (optional)** uses its real commands only: `propose`, `list`, `apply N`, `pull`, `cleanup`. `apply`, `pull` and
  `cleanup` need the manifest approval. The remote defaults to the local staging path; a remote with `:` (SSH) is refused
  unless you allow it.

## What’s new in 1.2.0

- **Local-only AI (enforced).** Grok and every other cloud provider are no longer offered, probed, listed or called, and
  `XAI_API_KEY` is never read. Model, embedding and vision requests go only to localhost or LAN addresses you configure
  (Ollama default `http://127.0.0.1:11434`). A remote address is refused with the exact local address to type instead.
- **Deep scan → PARA** (opt-in since 1.3: `P`, `dirlume deep-scan --para DIR`): a multi-pass, local pipeline that proposes a PARA folder, a
  subfolder and a name (date as a suffix; a good original name is kept) for every file, each with a confidence and a short reason. Passes: metadata + your
  rules · text extraction + optional OCR (tesseract) · optional photo captions (Ollama vision model) · embeddings + clusters ·
  the local model's proposal. Results are cached by SHA-256 of the file bytes (plus model/prompt version) in the folder's
  `.dirlume/`. PARA targets come from a read-only listing of an existing vault, or a built-in skeleton with `00 Inbox`.
  Anything below the confidence threshold (default 0.7) goes to `00 Inbox`. iCloud placeholders / dataless files are
  listed as skipped and never opened.
- **Per-file review queue** (`V`): accept (`a`/Enter), edit PARA/subfolder/name (`e`), reject (`x`), undo a decision (`u`),
  accept everything confident (`A`), save your decisions as user rules (`L`), finalise and show the **plan hash** (`h`).
  Works at 80×24.
- **Hashed apply.** `dirlume apply-plan DIR --hash H` applies exactly the reviewed plan with that SHA-256. A different hash,
  a plan edited after review, or a source file whose bytes changed since the scan is refused. The usual journal, staging,
  copy or in-place mode, undo, crash recovery, numeric clash suffixes and never-overwrite / never-delete all apply.
- **Hand-off staging** (replaced in 1.2.1 by the approved manual export and the real-CLI sb-para adapter).
- **Qualify script**: `zsh tools/qualify_1_3.sh` checks a release on a synthetic demo tree only (see below).
- 1.1.x behaviour is kept: Powerlevel10k default theme, GitHub Dark available, no transparency option, stable Strategies highlight.

Screenshots in `docs/` are **earlier-release layout illustrations**, not current 2.0.0-a4 screenshots.

## Install (macOS, Linux)

```bash
cd dirlume          # the folder that contains pyproject.toml
pipx install --force .
dirlume /path/to/a/folder
```

(From a source zip: unzip `dirlume-2.0.0-a4-slate.zip`, then the same commands inside the `dirlume/` folder.)
Optional OCR on macOS: `brew install tesseract poppler` (Dirlume finds `tesseract`; `pip install pytesseract` into the same
environment is also used when present).

Requires Python 3.12–3.15. The 3D view uses Kitty graphics in Kitty, WezTerm and Ghostty, Sixel where the terminal supports it,
and Braille everywhere else (including inside tmux). It picks the mode automatically; set `DIRLUME_GRAPHICS=kitty|sixel|braille` to override.

## First run: choose a model

Before the first scan, Dirlume reads your memory (Apple-silicon unified memory included) and probes Ollama
(`OLLAMA_HOST` is honoured), LM Studio and any OpenAI-compatible servers you add — **local or LAN addresses only**;
anything else is shown as "refused (not local)" and never contacted.
For each model it estimates the RAM needed (weights + KV cache + overhead) and labels it **fits / tight / too big**.
★ marks the recommendation: the largest chat model that fits comfortably. Press **n** to continue with **rules only**.
Your choice is remembered; change it later with **Models ▸ Choose model** (`M`) or `dirlume models --use ID`.

![Model picker](docs/dirlume-models.png)

A local server that needs a key can read it from an environment variable (`--api-key-env NAME`); keys are never written to disk.
`XAI_API_KEY` is ignored.

## After the scan: ranked strategies

Dirlume profiles the folder (dates, projects, kinds, depth, text share) and scores 13 strategies:
PARA, PARA with dates inside, PARA hybrids, life categories, Johnny.Decimal, chronological, by type, by project, ACCESS,
keep + rename, **flatten** (every file in the folder root; emptied subdirectories are removed on apply), content clusters,
and date events. With a model selected, the model also rates each strategy and the two scores are averaged. Each strategy
shows its reasons and the naming convention it uses. Pick one in the Strategies tab (highlighting or pressing Enter switches
the 3D / 2D / Details / Compare / dry-run views to that proposal), or build all proposals (`p`).
A later rescan rebuilds the proposal you last chose, including one you picked with `n`/`N` or the Compare table.

1.6.2: the popup also offers **Tidy instead (z)** — keep your folders as they are and fix bad names, identical files and
sensitive files (the same folder; review-first). Before ranking with a model Dirlume checks the model is installed
(Ollama `/api/tags`) and falls back to the app chat model, then `qwen3.5:9b`, then `phi4-mini`, then rules only — it
never pulls a model. The popup title and the log name the model actually used.

## The interface

The interface is a euporie-style **menubar** (F10 or alt+letter: **F**ile, **E**dit, **V**iew, Or**g**anize, **N**aming,
**T**ools, Histor**y**, **M**odels, Theme**s**, **H**elp) above a tree, nine tabs (3D · 2D graph · Details · Compare · Dry run ·
Strategies · Insights · Search · Log), an **activity panel** (current operation, progress, rate, ETA, model call status, tokens,
log tail; `A` toggles it) and a two-line **HUD**: SERVER · MODEL · RAM · DIR · METHOD · NAMING · THEME / APPLY · PROPOSAL ·
PENDING · LLM · OP. There is no footer; `?` lists every key.

![3D view of a proposal (Kitty graphics)](docs/dirlume-3d.png)

Main keys: `P` deep scan · `V` review queue · `H` plan hash · `o` open · `s` scan · `p` proposals · `k` strategies · `n`/`N` next/previous proposal · `v` current ↔ proposal ·
`r`/`m`/`b` rename/move/re-bucket the selection · `h` hybrid builder · `c` naming conventions · `a` apply (dry run first) ·
`u`/`U` undo · `M` models · `l` LLM analysis · `L` LLM name stems · `D` duplicates · `/` search · `#` tag · `R` rules ·
`i` insights · `E` export · `w` web view · `t`/`T` themes · `Esc`/`ctrl+g` cancel the running operation · `1`–`9` tabs · `q` quit.

## Deep scan, review and hashed apply (1.2)

```zsh
dirlume models [--chat MODEL] [--embed MODEL] [--vision MODEL|none] [--timeout 1|3|5|10]   # pick (too-big models refused)
dirlume deep-scan --para DIR [--vault /path/to/vault] [--chat-model M] [--embed-model M] [--vision-model M] [--timeout 5] [--strict-model]
                 [--context 2048] [--batch 4] [--recycle-every 25] [--swap-warn-mb 512] [--swap-stop-mb 1024]   # 1.2.2 memory
dirlume review DIR --list                    # or the TUI: Organize ▸ Review queue (V)
dirlume review DIR --accept f3 --reject f7 --edit f9 --para "02 Areas" --subfolder Home --name home-notes-2026-01-02.txt
dirlume review DIR --accept-all --min-confidence 0.7 --learn-rules
dirlume plan-hash DIR [--export plan.sha256]   # finalises: destinations + numeric clash suffixes, then SHA-256
dirlume apply-plan DIR --hash <sha256> --dry-run
dirlume apply-plan DIR --hash <sha256> --mode copy --dest OUT      # or --mode in-place; undo with `dirlume undo DIR`
dirlume handoff DIR --hash <sha256> [--vault V] [--files-dir F] [--staging S] [--list]   # manifest only, writes nothing
dirlume handoff DIR --hash <sha256> ... --approve <manifest-hash>                       # verified copies for manual placement
dirlume sb-para DIR list|propose                                                        # optional, read-only
dirlume sb-para DIR apply N|pull|cleanup --hash <sha256> --approve <manifest-hash> [--vault V --files-dir F]
```

- Nothing moves during a deep scan or review. The plan lives in `DIR/.dirlume/review/plan.json` (mode 600); the cache in
  `DIR/.dirlume/deep-cache.sqlite` (mode 600). Reports and the deep-scan summary contain counts only.
- Destinations: a known PARA folder, an existing subfolder, or **one** new subfolder under a known folder. Names: at most
  120 characters, letters/digits/space and `- _ . , ( ) & + ' @ #`, no path separators, original extension kept. The
  original name stays in the plan (and in the optional export front matter).
- Project folders (git, package.json, pyproject.toml, Cargo.toml, go.mod, Xcode, LaTeX + bib, or a `.dirlume-unit` file
  you add) are single plan items: `▣ 01 Projects/toy-app/ (code project, 42 files)`. A change inside one after the scan
  refuses apply. If the chosen folder is itself a code project, nothing inside it is reorganised.
- Confidence: below the threshold, the PARA choice falls back to `00 Inbox`; a low-confidence subfolder is dropped; a
  low-confidence name is replaced by the rules' name (date as a suffix; since 1.3 a good original name is kept).
- Learned rules (`L`, `--learn-rules`) match exact original names: accepted → move to that PARA folder, rejected → leave in place.
  The next deep scan applies them first (confidence 1.0). Edit or delete them in Tools ▸ Rules.
- Progress, ETA and **Esc to cancel** show in the HUD and activity panel, as for every other operation.

### Qualify script (Phase 0)

```zsh
cd dirlume && zsh tools/qualify_1_6.sh   # options: DIRLUME_QUALIFY_WORK=/path/to/work  DIRLUME_QUALIFY_CHAT=<model>
                                          #          DIRLUME_QUALIFY_TIMEOUT=5  SB_PARA=/path/to/sb-para  DIRLUME_QUALIFY_PIPX=1
                                          #          DIRLUME_QUALIFY_SOAK=60  DIRLUME_QUALIFY_CONTEXT=2048   (1.2.2)
```

It installs this release (private venv, or `pipx install --force .` with `DIRLUME_QUALIFY_PIPX=1`), builds a small synthetic
demo tree in a temporary work folder (never `~/Desktop`, never Documents), checks that cloud endpoints are refused, runs the
deep scan against a built-in mock *thinking* model (must yield model proposals; a zero-proposal model must be flagged), project
folders kept whole, PARA names from a synthetic vault, and, if reachable, a timed run against local Ollama with `--strict-model`
(zero proposals = FAIL; nothing is pulled), OCR if tesseract is installed, review + plan hash + tamper refusal, dry-run apply
plus apply/undo, the hashed hand-off manifest and approved export (no vault writes), and the sb-para adapter against a built-in
fake of its real CLI (a real sb-para only runs `list`). 1.2.2 adds the memory checks: every mock chat request carries
`num_ctx` 2048, is a fresh two-message chat and fits the context; embed and vision are unloaded before the first chat request;
`--context` / `--recycle-every` are honoured; the swap reading uses *used* swap; and, with a local chat model, a **memory soak**
(60 synthetic files, `DIRLUME_QUALIFY_SOAK`) samples runner RSS and used swap every 5 s and warns if either grows.
1.3 added sections T (tidy) and S (swap protection); 1.4 added N (naming style), P (partitioning), E (AI stray suggestions) and Q (quiet PDF warnings); 1.5 added I (identical files: consolidate, Trash, permanent delete on synthetic trees only); 1.6 adds J (sensitive files on synthetic fixtures, with false-positive checks). The script is `tools/qualify_1_6.sh` (the 1.2–1.5 names are wrappers). It ends with `QUALIFY Dirlume 1.6.0: PASS | PASS WITH WARNINGS | FAIL (…)`.
Missing optional tools are reported as SKIP, never as passes. Your real settings are not touched.

## Algorithms

| `--algorithm` | How files are classified |
|---|---|
| `rules` | keywords, paths, dates, kinds (no model) |
| `llm` | the model decides every file (rules fill in on any error) |
| `hybrid` (default) | rules, overridden by the model where it is confident |
| `tfidf` | content clusters: TF-IDF + spherical k-means++ (scikit-learn if installed) |
| `agglomerative` | content clusters: TF-IDF + Ward agglomerative clustering (≤1500 files, else k-means) |
| `embed` | clusters of embeddings from the server's `/v1/embeddings` (or Ollama `/api/embed`) |
| `date` | events: a new group whenever consecutive dates are more than 3 days apart |

## Naming conventions

Choose from 11 presets, or write a template with `{date} {name} {version} {project} {client} {jd} {seq}` …. There are
10 version formats (`v01 v001 v1 V01 v1.0 v1.0.0 1.0 r01 rev1 ver1`), 8 case styles, 5 date formats, and target-OS validity
checks (portable, macOS, Windows, Linux). The live preview shows the result before you apply. A model can propose meaningful
name stems from the contents. See [docs/NAMING.md](docs/NAMING.md).

## Tools

- **Rules** (Hazel/organize style): conditions → move / rename / tag / ignore. `dirlume rules --example`.
- **Duplicates and similar names**: staged hashing. Copies are moved to `.dirlume/duplicates/`, so the step is undoable; nothing is deleted.
- **Search**: `invoice ext:pdf size>1MB after:2024-01-01 -draft tag:todo dup:yes`.
- **Tags**, **ignore patterns** (`.dirlumeignore`, gitignore syntax), **insights and statistics**, **report export** (md / csv / json).
- **Watch mode**: suggests a place for new files and never moves anything.

See [docs/RESEARCH.md](docs/RESEARCH.md) for the tools these features were modelled on.

## Safety

- Nothing outside the chosen folder is touched. Targets are checked against the root, and symlinks are never followed or moved.
- Every apply shows a dry run first and offers **copy** mode (the source is never modified) or **in place**.
- Name collisions are resolved before the apply. Nothing is ever overwritten.
- Each move is written to a journal and fsync'd before it happens. Any error, cancel (`Esc`) or concurrent modification rolls the apply back.
  After a crash or power loss, `dirlume recover DIR` (or History ▸ Recover) restores the folder. Copy mode checks free space first
  and cleans up if the disk fills.

## Web view

`w` in the TUI (or `dirlume serve DIR`) serves an interactive WebGL graph on 127.0.0.1. It has the same HUD, the same themes,
and two-way sync with the TUI.

![Web view](docs/dirlume-web.png)

## Themes

22 themes: **Powerlevel10k (default)**, Tokyo Night, Solarized Dark/Light, Gruvbox, Dracula, Monokai, Tomorrow Night,
Material Dark, GitHub Dark/Light, Pride, Lux Marble, Koi, Starship, Catppuccin Mocha/Latte, Nord, One Dark, Rosé Pine,
Everforest and Kanagawa. An already-saved theme in `settings.json` is kept. Background colours now consistently follow
the selected palette; the 1.1.0 transparency experiment has been removed. See [docs/THEMES.md](docs/THEMES.md).

![All themes](docs/themes-collage.png)

## Settings

Everything you choose is saved to `$XDG_CONFIG_HOME/dirlume/settings.json` (`~/.config/dirlume/settings.json`): theme,
last-used strategy, model and servers, naming, algorithm, rules, scan options and ignore
patterns, panel layout, apply mode, recent folders and the web port, plus (1.2) `deep.*` (endpoint, chat / vision / embedding
model, OCR, threshold, vault, batch, timeout, api; 1.2.2: num_ctx, recycle_every, runner_growth_mb, swap_warn_mb,
swap_stop_mb), (1.2.1) `handoff.*` (vault, files_dir, staging, front_matter, large_mb)
and `sbpara.*` (path, staging, remote, allow_ssh, per-command args, env, timeout). Paths are empty by default. `ai.local_only` is always `true`.
The extraction cache is stored in `$XDG_CACHE_HOME/dirlume`. Use `dirlume settings` to show the file, `--set key=value` to change
a value, and `--reset` to start over.

## Headless CLI

```bash
dirlume scan DIR                         dirlume propose DIR --show 1 --naming date-name-version
dirlume propose DIR --method @tfidf      dirlume apply DIR --proposal 2 --mode copy --dest OUT
dirlume undo DIR [--list]                dirlume recover DIR
dirlume models [--use ID|--rules-only]   dirlume naming "Report FINAL v2.docx" --version-format v001
dirlume dupes DIR [--merge]              dirlume search DIR "ext:pdf invoice"
dirlume stats DIR                        dirlume report DIR --format csv --out r.csv
dirlume watch DIR                        dirlume rules --load rules.json
dirlume serve DIR                        dirlume render DIR --which 1 --out map.png
dirlume themes [--set ID]                dirlume settings [--get K|--set K=V|--reset]
dirlume tidy DIR [--list]                dirlume swap-protection [on|off|status]
dirlume deep-scan --para DIR             dirlume review DIR [--accept-all]
dirlume plan-hash DIR                    dirlume apply-plan DIR --hash H [--dry-run]
dirlume handoff DIR --hash H [--approve M] dirlume sb-para DIR list|propose|apply N|pull|cleanup
dirlume partition DIR [--by both|subfolder|count] [--max-files 500] [--skip ID|--reset ID|--rebuild] [--json]
dirlume tidy DIR --part next|ID          dirlume tidy DIR --stray --stray-method embed --embed-model nomic-embed-text
```

Headless commands use rules unless you pass `--llm …` (ollama, lmstudio, openai — local or LAN only) or `--saved-model`.

## Development

```bash
pip install -e ".[dev]"
ruff check . && mypy dirlume && pytest            # warnings are errors
pytest tests/test_browser.py                      # Playwright (python -m playwright install chromium)
DIRLUME_PTY_BIN=$(command -v dirlume) pytest tests/test_pty.py   # real terminal, needs tmux
python tools/bench.py 1000 10000 20000
python tools/ui_bench.py 1000 10000             # synthetic UI interaction benchmark
zsh tools/qualify_1_6.sh                          # release qualify on a synthetic demo tree
```

See [QA_REPORT.md](QA_REPORT.md) for what was tested and how.

## License

MIT. See [LICENSE](LICENSE). Copyright (c) 2026 David P. Rush.
