# Changelog


## 2.0.0-a4 + HUDdy Slate (opt-in theme; same version number, release `dirlume-2.0.0-a4-slate`)

- New opt-in theme **HUDdy Slate** (id `slate`), from Ops Brief S24 §2: panel `#090e18`, surface `#10192b`, raised `#16233c`, text `#d9e4f1`, muted `#7d93ad`, accent `#78c8dc`, dark text (`#090e18`) on the accent, status colours as HUDdy, no pure white. 256-colour focus index 116 (as huddy-theme 0.2.0).
- Hidden until active, as in SSHush 1.1.3: the 23 default themes, the Themes menu, the `T` picker, the `t` cycle, the web theme list and `dirlume themes` are exactly as in 2.0.0-a4. Turn it on with `dirlume themes --set slate` (or `"theme": "slate"` in `settings.json`, or `dirlume tui --theme slate`); `dirlume themes --all` lists it. While it is in use it also shows in the Themes menu, the `T` picker and `dirlume themes`; pick any other theme to leave it. New: `themes.OPT_IN`, `ALL_BY_ID`, `visible()`.
- HUDdy stays the default; every default palette, the version string, the plan hash and every default-theme screen are identical to 2.0.0-a4. A saved theme is never overwritten.

## 2.0.0-a4 — HUDdy Soft Contrast (App Design Template 1.1, visual only)

- HUDdy tokens: background `#080e19`, surface `#0d192c`, panel `#112138`, foreground `#c2cfdc`; hues within ±2°,
  accent/status/branch colours byte-identical. Button colours re-derived from the palette (all labels ≥ 4.5:1).
- Selection rule (template §2.5): `block-cursor-foreground` = background and `block-cursor-background` = primary for
  dark themes that pass 4.5:1; menus keep their 35% accent tint with automatic light text.
- `themes.contrast` and `themes.INK_HIGH` (`#d6e4f2`, the strongest HUDdy text; no `#ffffff` in HUDdy).
- Snapshots regenerated on purpose (colour-only changes). File safety unchanged: same plan hash as 2.0.0-a3.

## 2.0.0-a3 — App Design Template 1.0 / HUDdy adoption (visual only)

- New default theme **HUDdy** (`huddy`, template §2.1 / V13 tokens: background `#03060b`, surface `#0a1322`, panel
  `#0f1c30`, foreground `#d6e4f2`, muted `#7d93ad`, primary/accent `#5ee1ff`, secondary `#93a8bf`, success `#3dffa8`,
  warning `#ffb547`, error `#ff5470`); 23 themes in total, all older ones kept.
- `gods-eye-hud` alias resolved by `themes.get/canonical/load_theme/save_theme`, `action_set_theme`, the Themes menu,
  the `t` cycle, the CLI `--theme` / `themes --set` and the web view; the canonical `huddy` is what gets saved.
- One-time migration flag `theme_migrated_200a3` (settings.json): older files land on HUDdy once with one INFO note;
  later choices are strictly preserved; fresh installs default to HUDdy.
- GitHub Dark unified: primary `#4493f8`, muted `#8b949e`, panel `#21262d` (accent titles stay `#39c5cf`).
- Status bar: `watch_theme` now re-renders the HUD (THEME label + all chips), the activity panel and the menu bar at
  once; acceptance test `tests/test_v200a3.py::test_acceptance_status_bar_theme_label_and_chips_follow_the_active_theme`.
- Glyphs `◆◇■□` (menu radio/check marks, theme picker, checkboxes); border-only focus (`BTN_FOCUS_STYLE = "none"`,
  no bold menu highlight, Section focus = `$primary` border); disabled button labels in HUDdy/GitHub Dark >= 4.5:1.
- 256/16-colour fallback maps for HUDdy and GitHub Dark (template §6.4), applied only when the console is 256 or 16
  colours (`App.-cfb` / `App.-c16`); `force_truecolor()` still runs before the App.
- Snapshot baselines regenerated on purpose (theme tokens, glyphs, focus style); the `/tmp` vs `/private/tmp` Recent
  path is normalised in the snapshot fixture so all 174 compare on macOS and Linux.
- No engine changes: rules-first, organize simulate, czkawka_cli keeper/trash, plan schema, apply/undo untouched.

## 2.0.0-a2 — 2026-11-24

Rules-first rebuild, step 2 of 4 (Rules and duplicates). 2.0.0-a1 plus one new command; the TUI, its look and the three
1.7.5 fixes are unchanged.

- **`dirlume rules-first ROOT`:** brings the step-1 index up to date (incremental; `--no-reindex` uses it as it is and
  refuses a missing, unfinished or stale index), simulates the editable rule pack with **organize-tool 3.4.0**
  (`Config.execute(simulate=True)` through the Python API; `organize run` is never called) and finds exact duplicates
  with the external **czkawka_cli 12.0.2** (`dup -s hash`). Every proposal is a pending item in
  `ROOT/.dirlume/review/plan.json` (mode 600, method `rules-first`, 1.7.5 tidy-mode plan); nothing moves and nothing
  else is written under ROOT. Counts only on screen (`--verbose` lists leftovers for local debugging).
- **Default rule pack** (`dirlume/rulepacks/default.yaml`, override with settings `rulesfirst.pack` or `--pack`): type
  buckets `Documents`, `Spreadsheets`, `Presentations`, `Images`, `Audio`, `Video`, `Archives`, `Code` at the folder
  root; unmatched extensions stay put and are listed as leftovers. Only the filters `extension`, `name`,
  `lastmodified`, `created`, `size` and the actions `move`, `echo` pass the guard (`filecontent`, `exif`, `duplicate`
  and `python` are refused before organize runs). Optional `YYYY/YYYY-MM` date nest under the bucket (birth time, else
  modified time): off by default (`rulesfirst.date_nest`, `--date-nest`).
- **Exact duplicates:** Czkawka finds the groups, each member is cross-checked against the index SHA-256, the keeper is
  chosen by 1.7.5's `identical.choose_keeper` (same Review wording), and surplus copies get `action=trash` (to the
  Trash, restorable; never a permanent delete, no `_Duplicates/` folder). A group with a sensitive-named member is
  report-only. Name/extension sensitive hints propose `_Sensitive_Data/<Category>`; saved user rules keep the
  `user-rule` source.
- `PlanItem.rule` (optional): the organize rule name, or `czkawka:<hash>` for a surplus copy. Not part of the hashed
  canonical form, so `PLAN_VERSION` stays 1 and 1.7.5 loaders still load the plan.
- `dirlume demo-tree PATH --rules-corpus` writes the published 200-file synthetic corpus (docs/RULES_CORPUS.md):
  169 of 200 files (84.5%) get a proposal with the default pack.

## 2.0.0-a1 — 2026-11-21

Rules-first rebuild, step 1 of 4 (Index). 1.7.5 plus one new command; the TUI, its look and the three 1.7.5 fixes are
unchanged.

- **`dirlume index ROOT`:** one walk into a small SQLite index (`~/.cache/dirlume/indexes/<sha256 of the folder
  path>.sqlite`; `--index PATH` or `$DIRLUME_INDEX` to override, never inside ROOT) of names, sizes, kinds (from the
  extension), dates (`lstat` mtime, macOS birth time) and SHA-256 content hashes (1 MiB streamed chunks). The scanner's
  skip lists, `.dirlumeignore`, `.obsidian` (never descended into), Dirlume's own folders, symlinks (recorded, never
  followed), iCloud placeholders (never read) and the ~/Desktop refusal all apply. No excerpts, no extraction, no model
  calls; nothing is written into ROOT. The summary prints counts only (`--verbose` adds relative paths for local
  debugging).
- **Incremental:** unchanged files (same dev, inode, size, mtime) reuse their hash without being read again; a renamed
  file is a new path and is hashed again. An unfinished scan is resumed by the same rule and says so.
- `scan.max_files` (default 200000) is a hard cap with a clear error; `scan.workers` sets the hashing threads.
- Schema (`PRAGMA user_version` 1, `meta` + `files` tables) is the contract Steps 2–4 build on.

## 1.7.5 — 2026-11-17

1.7.3 plus three changes; nothing else changes (1.7.4 is not carried over).

- **The chosen method is what Review reviews:** after Organize ▸ "Add proposal: <method>" (or a Strategies row, or a
  Compare row), step 2 Review (V) builds the review plan from that method's proposal (every file it moves or renames,
  pending; folders created on apply; journaled and undoable like Tidy) and saves it as plan.json with the method's
  id. Before, Review stayed disabled ("No tidy plan yet") or opened the last Tidy plan. With no method picked since
  the last Tidy, Review still opens the Tidy plan.
- **3D pane in Braille cells only (as in 1.6.4):** Kitty / Sixel images are off, so no image placeholder (U+10EEEE +
  combining marks) is ever written: no '?' column, no stray return arrows over the plan-hash dialog.
- **File menu:** each disabled-item reason stays on one row at every width (screenshot 011's lone "menu)" row and the
  Apply-changes "accept" / "changes in Review first (V)" split are gone): a line that would wrap drops the item's
  "(…)" note, then shortens the item name with "…"; the reason itself is always shown whole.
- Dev: snapshot tests of every screen, menu and dialog at 80x24, 140x40 and 200x50 (pytest-textual-snapshot).

## 1.7.3 — 2026-11-16

1.7.1's look is kept exactly (buttons: label + 4, 3 rows). Final build; replaces 1.7.2's terminal probing.

- **No terminal queries at all:** the Kitty graphics query, DA1, the cell-size report and textual-image's own probe
  are gone (textual-image is told the answer up front, so importing it writes nothing). The input reply filter and its
  hold windows are removed: input handling is 1.7.1's (Textual's own), so Escape and typing behave as in 1.7.1.
- **Detection from the environment only:** full colour + real 3D (Kitty graphics) when `TERM` is `xterm-ghostty` /
  `xterm-kitty`, `TERM_PROGRAM` is `ghostty` or `KITTY_WINDOW_ID` is set; full colour when `COLORTERM` is
  `truecolor` / `24bit` or `TERM` contains `direct` / `truecolor` (Textual is then forced to truecolor).
  `DIRLUME_GRAPHICS` still overrides. The cell size comes from the tty's window size (no query) or 10x20.
  Over SSH without these signals the Status pane shows the SSH warning / note with the local-install advice (fits
  80x24); locally without signals Dirlume behaves as 1.7.1 in a terminal without graphics (Braille 3D). Never `?`
  in the 3D view.
- README *Full fidelity over SSH*: no probing; set `TERM` (Ghostty ssh integration / terminfo, `kitten ssh`) or forward
  `COLORTERM` (`SetEnv COLORTERM=truecolor`, server `AcceptEnv COLORTERM`).
- Kept from 1.7.2: `OLLAMA_HOST`, remote Ollama / LM Studio URLs (Ollama first), the no-model-server row naming the
  addresses tried, order-independent tests.

## 1.7.2 — 2026-11-16

1.7.1's look is kept exactly (buttons included); changes:

- **Final round (Testing FAIL 1–3):** a terminal reply split right after `ESC` or `ESC _` (or `ESC [`) is no longer
  typed: while replies are still expected (3 s after start-up, 10 s after a probe that got no DA answer, and during a
  burst) a lone `ESC` / `ESC _` / `ESC [` is held until the sequence completes (up to 1 s idle), and a reply tail that
  arrives within 1.5 s of a released `ESC` prefix (`_Gi=31;OK ESC \`, `[?62;22c`, `[6;20;10t`, DCS tails) is dropped
  with it. With no reply expected, Escape still reaches the app after 0.1 s. The no-model-server row in the Status pane
  names the addresses tried, Ollama first (`rules only: no Ollama 127.0.0.1:11434 or LM Studio :1234`, whole at 80x24);
  the model error itself names both full addresses. Tests: process-wide state is reset per test (order-independent).
- **Escape during a reply window (micro-round):** ESC followed by any byte that cannot start a reply (not `_ [ P ]`)
  is sent at once as Escape plus that key, never Alt+key; a lone ESC in a window is Escape after 0.4 s (0.1 s outside
  one) and is handed to Textual as the Escape key directly (no second escape delay). After `ESC _` / `ESC [` / `ESC P`
  the longer hold and the tail drop are unchanged.

- **Remote (SSH) sessions — detect, don't assume:** with `SSH_CONNECTION` / `SSH_TTY` set, Dirlume checks what the
  terminal can do. Full colour is confirmed by `COLORTERM=truecolor`/`24bit`; Kitty graphics are confirmed by an active
  query (Kitty graphics query, cell-size query, then primary device attributes, DA1: its reply marks the end of
  probing; the wait is capped at 1.5 s; a DA reply without the Kitty OK = not confirmed; echo off, input flushed). `TERM=xterm-kitty`, `KITTY_WINDOW_ID` and known terminals are only
  hints. A confirmed Kitty reply implies 24-bit colour; whenever full colour is confirmed Dirlume sets
  `COLORTERM=truecolor` in-process before the app starts, so Textual renders true colour. Confirmed graphics → real 3D
  over SSH, exactly as locally, and no warning. A persistent Status-pane message appears only when something can't be
  confirmed: the full colour warning (limited palette, 3D may not render) when full colour isn't confirmed, a shorter
  3D note when colour is confirmed but graphics aren't. The advice: install Dirlume locally and point it at a remote
  Ollama or LM Studio server, or at a pre-mounted directory (no mounting code). Compact wording at 80 columns so the
  whole message fits. The 3D tab never shows `?`: real graphics → Braille → a short message when output isn't UTF-8.
  `DIRLUME_GRAPHICS` still overrides. Local sessions are unchanged. New `dirlume/remote.py`.
- **Remote model servers:** settings `llm.ollama_url` and `llm.lmstudio_url` (e.g. `dirlume settings --set
  llm.ollama_url=http://HOST.local:11434`; LAN only, local-only rules unchanged). Ollama stays first; LM Studio is only
  the fallback when Ollama is unreachable, or used when selected. Both are probed by the model picker and `dirlume models`.
- **Late terminal replies are protocol, never input:** a new input filter (`dirlume/inputfilter.py`, Textual's own
  parser with a pre-filter, installed for the whole session) removes Kitty graphics replies (`ESC _ G … ESC \`), DA1 /
  DA2 (`ESC [ ? … c`, `ESC [ > … c`), DECRQSS / XTGETTCAP (`ESC P … ESC \`) and window / cell-size reports
  (`ESC [ 6 ; h ; w t` and friends), also when split across reads. Before, a reply arriving after the probe gave up
  acted as keys (`6` switched the tab, `t` changed and saved the theme, the rest was typed into Search).
- **Model ranking honours `OLLAMA_HOST`** (as the model picker always did): it said "no local model server" while that
  server was up. "No local model server" now only appears when neither Ollama nor LM Studio answers; when Ollama
  answers but a call fails, the real error is reported.
- Design tokens: the menu-bar fallback colours and the 2D-graph palette moved into `dirlume/themes.py` (output unchanged).

## 1.7.1 — 2026-11-15

- Tidy dialog title restored to 1.6.6's exact wording ("Tidy — keeps your folders; renames only bad names; nothing
  moves until you approve the plan"); still fits at 80x24 (frame_scan clean).
- Tests: removed an unused import (ruff F401). No other changes.

## 1.7.0 — 2026-11-15

Fresh start from **1.6.6's look** (the 1.6.7–1.6.9 filled role-coloured buttons are gone). The functional fixes of
1.6.7–1.6.9 are kept (see their entries below: dry-run safety, leading-date root fix and problems filter, error dialog
row/type/rule, plan-hash buttons, Status progress, Actions tab, key `0` / Home, 80x24 fit, short View tab labels,
`.obsidian` never scanned, `pypdf[crypto]`, own output folders excluded).

- **Buttons (the only visual change):** a thin rounded border round one compact label row — the same style and colour
  family as the pop-up and subsection borders — on the theme's own background (no filled block, never white). Role cue
  through border and label colour: green accept, red destructive, grey neutral / dismiss. Default border is the muted
  role hue (like `$primary 40%`), hover the full hue with a brighter label, pressed a lifted hue with a faint dark tint,
  release returns to default; focus is the theme's blue `$primary` border (the pop-up border colour) and a bold label.
  Panels, tabs, fills and theme colours are exactly 1.6.6's.
- **Model provider order:** Ollama first (GET /api/tags); LM Studio only when Ollama is unreachable, or when it is
  selected in settings; then rules only. Each step is logged at INFO. A missing LM Studio is never probed — so never
  warned about — while Ollama works.
- **Finalise problem:** no duplicate `finalise + hash failed` ERROR line next to the problem dialog; the step ends as
  `stopped` at INFO ("problem shown in the dialog").

## 1.6.9 — 2026-11-15

One fix round from the 1.6.8 regression (synthetic data).

- **Key `0` always returns to Actions**, also from the 3D view: the 3D camera reset moved from `0` (which hid the app
  key) to **Home** (help, mouse hint and docstring updated). PTY presses `0` from every tab (Search excepted: its input
  takes the digit).
- **Actions tab at 80x24:** when the pane has fewer than 21 rows the steps use one-row, frameless role-coloured buttons,
  so all six steps fit; the next step is scrolled into view.
- **Tidy dialog at 80x24:** the options are a scroll body capped to the screen (Start / Cancel always visible) that opens
  at the top (`▾ Names` visible); on a short screen the sections after Names start folded (Enter / click opens one), and
  the title is one line ("Tidy — keeps your folders, fixes bad names; you approve every change").
- **`.obsidian` is never scanned** (in `DEFAULT_SKIP_DIRS` and a hard `NEVER_SCAN`, even with Include hidden, a custom
  skip list or `include_own`).
- **Edit dialog over Review** is top-aligned, so it never sits flush against the Review button rows (the doubled `╯╰`
  at 140x40).
- **View tab labels fit:** tab padding 0 + one-cell gap, so all ten full labels show at 140 columns; a narrower pane
  switches to a short set (Act 3D 2D Info Cmp Dry Strat Stats Find Log), never clipped.
- Capture tool: `19-prompt-rename` now selects a proposal file first (it was skipped).

## 1.6.8 — 2026-11-15

- **A dry run never writes — and can no longer be followed by an accidental apply.** Root cause of "a dry run created
  `_Duplicates`": no dry-run code writes (review.dry_run / dry_run_counts / verify only read and hash; `apply-plan
  --dry-run` returns before apply). In 1.6.7 *Apply changes…* enabled **Apply and moved the focus to it** when the dry
  run finished, so the next Enter/Space (the key that had just started the dry run) applied at once, with no
  confirmation — creating `_Duplicates`, `_Sensitive_Data` and the renames. The proposal Apply dialog and Organize ▸
  Apply reviewed plan had the same pattern. Now focus goes to Cancel after a dry run, every TUI apply ends with an
  explicit *Apply now* confirmation (Cancel focused; permanent delete keeps its typed confirmation), and tests snapshot
  the tree before/after a dry run via the TUI and the CLI.
- **PDF extraction:** `pypdf[crypto]` (cryptography) is a dependency and is checked by qualify; an encrypted PDF logs
  INFO `encrypted, content skipped` (no warning); Dirlume's own output folders (`.dirlume`, `_Duplicates`,
  `_Sensitive_Data`) are never scanned unless `ScanConfig.include_own`.
- **Reviewed plan hash dialog:** real buttons Accept (→ Apply changes), Edit / Adjust (→ Review), Copy command (full
  runnable command to the clipboard), Close; role colours; sized to content; the hash on its own row; a shortened
  command (`~`, `…/tail`, hash 12 chars + `…`) that fits one row.
- **Progress in the Status pane** for finalise + hash (now a worker), dry run, undo and review save (scan, strategies,
  model calls and apply already had it): a spinner, RUNNING, the step, its phase and elapsed time, shown before the step
  completes.
- **Buttons:** a thin rounded border (╭╮╰╯) round one label row — the most compact bordered form (3 rows, label + 4
  wide). Role hues for default / hover / pressed (released = default); faces are tints of the role hue and **never
  white or near-white** in any theme or state (test over all 22 themes). Focus = theme-accent border + bold underlined
  label (no reverse video). All in `layout.py` (`$btn-*`). Dialogs keep one free cell to a pane border beneath
  (`DIALOG_MARGIN_X`).
- **Actions tab** (first View tab, key `0`; 1–9 keep their tabs): the landing tab after a folder's first scan
  (`view.actions_after_scan`). Steps 1 Scan/Tidy, 2 Review (pending / accepted / rejected / problems), 3 Finalise +
  hash, 4 Dry run, 5 Apply, 6 Undo/History — each enabled by state, the reason shown when disabled, the next step
  primary with ▶, done steps ✓, a "Next: step …" line with the keys. Menus keep every item.
- **Self-review:** every disabled menu item says why (a dim `✗ item: reason` footer in the drop-down);
  `tools/self_review.py` runs every enabled menu item in two states (0 problems); Organize ▸ Undo is disabled when
  nothing was applied; "nothing to undo" is a message, not a failed operation; turning swap protection off is a warning,
  not an error. `tools/frame_scan.py` tells a box drawn over another (dialog over a bordered button, menu over a pane)
  from a doubled frame; clean at 80, 140 and 200 columns.

## 1.6.7 — 2026-11-15

Colours: the ONLY change is the button-theming exception (button roles and their hover / focus states, `$btn-*` theme
variables); every other colour declaration and theme variable is still identical to 1.6.2 (snapshot test updated to
exempt only the button role/state declarations). Layout tokens only.

- **Finalise no longer fails on a leading-date name** ("Item t0027: name no date at the start"). Root cause: (1) an
  identical copy moved to `_Duplicates` kept its original name, and the names pass never saw those files, so a copy
  whose name started with a date was proposed unchanged and only finalise caught it; (2) with *Move a leading date to
  the end* off, a rename made for another reason kept the leading date; (3) DD-MM-YYYY, MM-DD-YYYY and DD.MM.YYYY were
  not recognised as dates; (4) `YYYY-MM-DD at HH.MM.SS` became `at HH.MM.SS Title YYYY-MM-DD`; (5) the `IMG_YYYYMMDD`
  prefix strip dropped the date; (6) deep-scan (PARA) names were never checked for a leading date. Now one
  `leading_date()` recogniser covers every shape and a guard in the tidy proposer (renames, model titles, identical
  and stray moves) and in the deep scan moves the date to the end (Title-Date) — or, with the option off, the file is not
  proposed and is listed report-only with the reason. Ambiguous DD-MM / MM-DD dates move as written (never guessed).
  Sensitive files keep their own name (never renamed, as before).
- **The failing item is named plainly.** Finalise + hash and Apply changes… show *row R of T · change type · rule
  broken* with **Show the problem item**, which opens the review filtered to the new `problems` filter (also reached by
  cycling `f`, and View ▸ Review problems…), cursor on the first, the reason in the details. A red `!` in the status
  column marks rows that break a rule (live). Quick fixes: `e` edit (live validation, ⚠ message and a *Move date to
  end* button), `d` / *Date to end (d)* (new), `x` reject. Error text never quotes file contents.
- **Buttons coloured by role** (GitHub Primer colours on GitHub Dark, derived per theme elsewhere): primary/affirmative
  green, neutral default, dismiss muted, destructive red; hover changes the fill; keyboard focus is reversed + bold +
  underlined (visible without colour). Roles are assigned automatically from the label (`layout.Button`); see
  docs/LAYOUT.md.
- Captures are in colour again (an inherited `NO_COLOR` made 1.6.5/1.6.6 captures grey) and PNGs use DejaVu Sans Mono so
  `▸ ▾` render. New captures: the finalise-problem dialog, Review filtered to problems, fixed, finalised, and buttons
  default / hover / focus per role. `tools/leading_date_tree.py` builds the synthetic leading-date tree (and a stale
  1.6.6-style plan).

## 1.6.6 — 2026-11-15

No colour or theme variable changed (the 1.6.2 colour snapshot test passes). Layout tokens only.

- **Collapsed sections are closed boxes.** 1.6.5 drew a collapsed section as a top border only (open-ended). It is now
  a two-row rounded box, `╭─ ▸ Title ─╮` over `╰──╯`; Tidy 21 → 23 rows (two collapsed sections).
- **Review window: one frame.** Root cause (since 1.6.4): the full-screen `.dialog.full` kept the 1-cell outer margin, so
  the main screen's pane borders showed through in the outer column on both sides (`╭╭`, `││`, and `╰│`/`─│` where the
  panes end above the activity panel). Full panes are now flush with the screen sides between the menu bar and the
  status bar (`margin: $menubar-h 0 $hud-h 0`). The review is sized to its content (`.fit` + `FitBody` on the list):
  the details follow the last row directly, long lists fill the height and scroll, buttons stay on screen.
- **Activity log:** each entry is one row; long lines end with `…` (`text-wrap: nowrap; text-overflow: ellipsis`), no
  wrap to column 0 (the old 150-character cut was wider than the panel).
- **0 warnings on a clean demo start.** The one warning was a content-extraction failure: `demo-tree` wrote plain text
  into its sample `.png`, so the image reader failed on every scan. The demo file is now a real PNG (zlib, no Pillow
  needed); real unreadable files still warn.
- **Frame scan:** `tools/frame_scan.py DIR` flags doubled frames and open boxes in text captures; `tests/test_v166.py`
  runs it over every captured screen. New captures: the review at 80×24 and 140×45.

## 1.6.5 — 2026-11-15

No colour or theme variable changed (the 1.6.2 colour snapshot test still passes; the new section borders reuse the panes'
existing `$primary 40%` / `$primary` border colours).

- **Review window:** the bottom key-hint line is replaced by one `ButtonRow`: Accept all (A) · Accept (a/enter) ·
  Reject (x) · Undo (u) · **Undo all** · Finalise + hash (h) · Close (esc), Close right-aligned; keys still bound; a short
  filter hint stays. **Undo all** resets every decision in the review to pending after a confirm dialog; **U** restores
  the previous decisions until the review closes (decisions are not file changes, so they are not in History).
- **Apply changes…** in the File and Tools menus: counts of the accepted changes by action type (renames, moves into
  existing folders, project folders, identical copies → _Duplicates, sensitive files → _Sensitive_Data, Trash, PERMANENT
  delete), the plan hash (finalised on open), a dry run with its counts (same checks as apply, nothing written), then
  apply on explicit confirm. Permanent delete still needs the typed confirmation; undo is available afterwards and
  named in the dialog. Disabled with its reason in the menu label when nothing is accepted; the dialog explains it too.
  The status bar shows `ACCEPTED n · File ▸ Apply changes…` while accepted changes wait.
- **View ▸ Review proposals…** and **View ▸ Review duplicates…** (filter = identical) reopen the review at any time.
- **Default model qwen3.5:9b** everywhere (settings defaults for the chat and deep-scan model, the model picker's
  recommendation when it is installed and fits, the fallback chain). One-time migration on start: saved model names
  (`llm.model`, `deep.chat_model`, `tidy.chat_model`) that the local Ollama does not list in `/api/tags` become
  qwen3.5:9b, logged at INFO, flag `migrations.default_model_1_6_5`; never pulls; no migration (and no flag) while
  Ollama is unreachable. The sensitive-file classifier keeps its own default (phi4-mini).
- **Identical files are content-only**, confirmed and tested: size prefilter, head/tail prefilter, full SHA-256; names
  never count. Tools ▸ Find duplicates now uses full SHA-256 too (was BLAKE2b). "identical = same SHA-256 content" is
  shown in the review header (identical filter) and the Duplicates dialog.
- **Sections are rounded boxes:** `Section` draws a thin rounded border with `▾ Title` in the top border like the
  Folder/View panes; collapsed it is one row (`╭─ ▸ Title ──╮`). Enter/space/click still toggle. No blank rows inside.

## 1.6.4 — 2026-11-15

Dense-layout follow-up to 1.6.3. **No colour, theme variable or GitHub Dark value changed** (the 1.6.2 colour snapshot
test still passes; the only new colour declaration reuses the existing `background: $panel` pair).

- **One-row buttons:** `BTN_H` 3 → 1. No half-block top/bottom rows; label + 1 cell each side, 1-cell gap. A plain button
  gets the existing `$panel` face so it stands out on the dialog; primary, hover, pressed and focus (bold reverse) keep
  Textual's theme colours. Every action row is exactly one row.
- **One-row fields:** `INPUT_H` 3 → 1 for inputs, value boxes and Selects (no top/bottom border rows; the theme's left/right
  edge marks stay). Label in the fixed left column, field on the same row. A Select's list still drops down.
- **One footer row per dialog:** Cancel / Close sit right-aligned on the same row as the primary actions (left); the status
  line, if any, sits just above. No separate Cancel block (Scan settings, Swap protection, Tidy).
- **Dialogs size to their content** (header + rows + help + action row), capped by the screen with the 1-cell margin:
  tables, trees and scroll bodies no longer stretch (`FitBody`; the strategies popup had about 17 empty rows).
  No blank row between the last field and the action row (`SECTION_GAP` 0); the `▾` section headers stay.
- **Checkboxes read without colour:** `[x]` ticked, `[ ]` not ticked (Textual drew `▐X▌` for both, state by colour only).
  Tidy's checkboxes sit in a 2-column grid inside their sections; shorter Tidy labels and swap line (one row each).
- **Risky defaults verified off** (tests): permanent delete, Trash delete (both per run, never remembered), classifier,
  classifier 'Other' proposals, titles, stray suggestions, include hidden files, PARA deep-scan restructure. No default
  was on.
- Row counts at 140×45: Tidy 31 → 18, Scan settings 29 → 15, Swap protection 22 → 12, strategies 43 → 21 (full table in
  `QA_REPORT.md`).
- Dev fix: a new token named `BORDER` would have shadowed the theme's `$border` colour; renamed `BORDER_W` and a test now
  fails on any token that shadows a theme variable.

## 1.6.3 — 2026-11-15

Layout-only pass on the Textual TUI. **No colour, theme variable or GitHub Dark value changed** (a test compares every
colour declaration and every resolved theme variable with 1.6.2).

- **One layout module.** `dirlume/layout.py` holds every size and spacing as named tokens (`GAP`, `PAD_X`, `BTN_H`,
  `SIDEBAR_W`, `MARGIN`, `ROW`, `INPUT_H`, `LABEL_W`, `VALUE_W`, …), emitted as TCSS variables (`$gap` …) plus the shared
  layout rules. Per-screen stylesheets now hold colours only; `tests/test_v163.py` fails on a literal size anywhere else.
  Documented as a prototype for other Textual apps in `docs/LAYOUT.md`.
- **Buttons:** compact (label + 1 cell each side), 1-cell gap, the same height on every row; button rows wrap like a
  toolbar (`ButtonRow`). Settings dialogs end with action row → status line → right-aligned footer (Cancel).
- **Settings forms** (Scan settings, Swap protection, Tidy): label and value on one line, number boxes at the right with
  their unit, checkboxes one per row (1 row each, no box around them), collapsible section headers `▾ Name ────`.
  Tidy's "Name style" and "Stray suggestions" sections start collapsed and open by themselves when a message names one
  of their fields.
- **Dialogs:** every dialog keeps a 1-cell margin to the screen edge at every size, dense padding (no blank rows inside
  the border), round 1-cell borders (was thick; same colour), 1-cell scrollbar; long help text wraps instead of being cut.
- **Main screen:** the folder pane and the tab pane are titled bordered panes (*Folder*, *View*) with a small bottom-right
  badge (file count; proposal k/N or *current*) and a 1-cell gap; tabs get 1-cell padding and a 1-cell gap. The review
  and partition screens are titled panes too (badge: pending count).
- **Menus:** drop-downs are never wider than the terminal and are shifted left so their right border is always on screen
  (at 80–120 columns the right-hand menus used to run past the edge, which could leave a stray glyph at the right edge);
  no separator at the top/bottom of a menu or twice in a row; the menu bar shortens the brand before a title is cut.
  Checked headless at 80, 100, 120, 160 and 200 columns (`tools/tui_capture.py --menu-widths`).
- **Captures:** `tools/tui_capture.py OUT` saves SVG, PNG and plain-text captures of the main screens from a synthetic
  demo tree (Textual pilot, no terminal needed).
- Compromises (colours untouched): tabs keep the underline style (pill borders and a filled active tab would need new
  colours), buttons keep the theme's own edge style instead of a thin outline. Dirlume has no sub-tab row.

## 1.6.2 — 2026-11-14

- **Tighter sensitive rules (fewer false alarms).** Every hit now has a **reason code** (`pem_private_key`,
  `openssh_private_key`, `aws_access_key`, `github_token`, `luhn_card`, `ssn_valid`, `routing_account`, `keyword_kv`,
  `filename_only`, `in_project`, `example_or_test`, `pem_header_only`, …) and a **strength**. Only **strong** hits are
  proposed for `_Sensitive_Data`; **weak** hits are report-only (counted, never moved, never sent to a model, their
  identical copies are left alone and never deleted).
  - Strong: a real PEM / OpenSSH / PGP / PuTTY private-key block (header, a base64 body, the matching END line);
    token formats whose random part passes an entropy check (no `EXAMPLE`/placeholder values); KeePass / Keychain /
    Java keystore / PKCS#12 files by magic bytes; SSN / card / routing numbers passing their validity checks **next to a
    label** (well-known test card numbers ignored); validated `.netrc` / `.pgpass` / `.htpasswd` / OAuth client secret
    content; in documents and plain-text notes also `key = value` secrets, tax / passport / licence documents and medical
    records.
  - Weak: name or extension only (`credentials.json`, `id_rsa`, `passport scan.pdf`, `.env` …); `key = value` in config
    files and source code; a key header without a body; SSN or card numbers without a label; anything in a detected
    project folder (`in_project`) or in a tests / fixtures / examples tree of code or config (`example_or_test`).
  - A keyword alone (`password`, `secret`, `token`) is never a hit. `key = value` needs a non-placeholder value of
    plausible entropy (identifiers, `${VAR}`, `os.environ[...]`, `changeme`, `<your …>` are ignored).
  - Never scanned: `node_modules`, `.venv`/`venv`, `site-packages`, `.git`, `vendor`, `Pods`, … lockfiles
    (`package-lock.json`, `poetry.lock`, …) and minified bundles (`*.min.js`, `*.map`).
- **Counts per reason:** `--json` adds `sensitive_reasons`, `sensitive_proposed_by_reason`,
  `sensitive_report_only_by_reason`, `sensitive_weak`, `sensitive_weak_by_category`, `sensitive_report_only_total`;
  `sensitive_split` report-only now includes weak hits. The TUI review shows a line of counts per category
  (proposed/report-only) and per reason, and a **Reason** column per row (the reason code only, never file contents).
- **Classifier cache:** answers stay keyed by file SHA-256 + model + `AI_VERSION`, never the Dirlume version, so a rescan
  reuses them. Cache entries an older *rule* wrote are re-checked with the 1.6.2 rules instead of trusted. 1.6.1 gating
  is unchanged (classifier *Other* report-only unless opted in; confidence ≥ 0.8).
- **Tidy in the strategies popup:** "Suggested organisation strategies" now has **Tidy instead (z)** (button and key) that
  opens the Tidy dialog for the same folder, with a help line; the Help screen mentions it too.
- **Installed-model check + fallback (never pulls):** before any local LLM call that names a model (strategy ranking,
  deep-scan chat, tidy titles, sensitive classifier) Dirlume lists the server's models (Ollama `GET /api/tags`, LM Studio
  `GET /v1/models`) and falls back requested → app chat model (`deep.chat_model`) → `qwen3.5:9b` → `phi4-mini` → rules
  only. The log and the popup title show the model actually used ("Strategies ranked with qwen3.5:9b"); a missing
  `deepseek-r1:8b` no longer ends in "model ranking failed … (404)".
- **Menu drop-downs:** rows are built to an exact cell width (no trailing pad past the box, no wrapping, long labels cut
  with "…"), and the return-arrow glyph `⏎` is no longer drawn anywhere (Enter shows as `enter`, including Textual key
  displays) — fixes the green arrow glyphs at the right edge of the drop-downs (Ghostty, GitHub Dark).
- **Scripts:** no `grep -q` after a producer in `tools/*.sh` (`grep … >/dev/null`, safe under `set -o pipefail`).
- `tests/test_v162.py` (false-positive corpus, real-format synthetic keys, reason counts, cache reuse, model fallback with
  a mocked `/api/tags`, popup Tidy, drop-down rows, no `grep -q`).

## 1.6.1 — 2026-11-14

- **Classifier 'Other' is report-only by default:** hits that only the local classifier found in category Other are
  counted and shown in the review summary as report-only; they are never proposed for moving. Opt in with
  `--sensitive-ai-other` or the tidy dialog checkbox "Sensitive: propose classifier 'Other' hits" (off by default;
  config `tidy.sensitive_ai_other`).
- **Classifier confidence threshold:** classifier-only hits (any category) below `--sensitive-ai-min` (default 0.8;
  config `tidy.sensitive_ai_min`) are report-only. Deterministic hits (rules, including rules over extracted text) are
  proposed into `_Sensitive_Data` exactly as in 1.6.0.
- **Counts:** the tidy summary / `--json` adds `sensitive_split` (per category: proposed vs report-only),
  `sensitive_ai_report_only` and `sensitive_ai_report_only_by_category`; the summary line shows classifier report-only
  counts. Counts only, never names or matched text.
- overnight_b.sh step 24 prints proposed vs report-only per category.

## 1.6.0 — 2026-11-14

- **Sensitive files:** private keys, credentials and PII are proposed into `_Sensitive_Data/<Category>/<old folder>/`
  (Keys, Credentials, Identity, Financial, Medical, Other). Deterministic detectors (PEM/OpenSSH/PGP keys, key-store
  extensions, SSH key names, dotenv/netrc/credential files, token patterns, secret assignments, SSN with validity rules,
  Luhn + IIN cards, ABA routing + account, tax/passport/licence documents with context, medical records) read a bounded
  256 KiB window; placeholders are never opened, binaries are judged by name.
- **Optional local classifier** (`--sensitive-ai`, phi4-mini via Ollama, swap-guarded, answer-only cache, unloaded after).
- **Precedence:** over renames, titles, stray suggestions, PARA placement and identical files. Copies of a sensitive file
  also go under `_Sensitive_Data` and are never deleted. Project folders: report-only counts.
- **Safety:** plan hash covers the category; journaled apply; `_Sensitive_Data` chmod 700 (journaled, undo restores);
  excluded from later scans, partitions and the identical index (second run proposes 0).
- **Privacy:** matched text is never stored or shown; sensitive files never reach a model except the local classifier.
- **TUI:** Tidy dialog toggles (sensitive on by default and remembered; classifier), review filter `sensitive`, `S:<Category>`
  rows. **CLI:** `--no-sensitive` (config `tidy.sensitive`), `--sensitive-ai`, `--sensitive-model`, `--sensitive-min`,
  `deep-scan --no-sensitive`, new `--json` counts.
- **Tools:** `tools/qualify_1_6.sh` section J (1.2–1.5 names are wrappers); `overnight_b.sh` steps 23/24, 1.6.0 log names
  and a `tmux wait-for -S dirlume-overnight` completion signal; PTY e2e sensitive steps (the theme step tolerates a HUD-truncated name); `tests/test_v16.py`.

## 1.5.0 — 2026-11-13

- **Identical files by content.** Detection runs on size, a head/tail prefilter, then a full streaming SHA-256 over the whole
  scope, never on names. A global index lives in `.dirlume/identical/`, and the partition `dupes` part covers every group.
- **Skipped and counted:** placeholders (SF_DATALESS, `.icloud`), symlinks and hard-linked names. Zero-byte files are listed
  instead.
- **Three per-run modes:**
  - **consolidate** into `_Duplicates/<old folder>/`: the default, undoable byte-for-byte;
  - **delete to the Trash**: restorable, and undo restores from the Trash;
  - **PERMANENT delete**: needs a separate opt-in, a red warning, and the typed confirmation `PERMANENTLY DELETE N FILES`.
    There is no undo.

  The plan hash covers the mode. Before each delete, the copy and its keeper are hashed again. Every delete is journaled,
  and a manifest is written in CSV and JSON.
- **macOS Trash:** uses NSFileManager, through PyObjC or ctypes. JavaScript for Automation was dropped: on BotMachine it
  moved the file and then crashed before reporting the new location. A copy that left its folder is never journaled as
  skipped.
- **Keeper rule:** outside the copies folder › inside a project folder › cleanest name › shallowest › oldest › path. The
  reason shows in the review, and `k` (or `review --keeper ID`) picks another copy. Files inside project folders are never
  moved or deleted.
- **TUI:** delete options in the Tidy dialog (unticked every run, red warnings), an `identical` review filter, the `IDENT`
  HUD segment, and a typed confirmation before a permanent apply.
- **CLI:** `tidy --identical consolidate|trash|permanent`, `--delete-identical[=trash|permanent]`, `apply-plan --confirm`,
  `review --keeper`, and new `--json` counts.
- **Partition fix:** re-running an applied part (the idempotency check, 0 proposals) no longer turns it into "nothing to
  change", so undoing that apply puts the part back to pending (FINAL_TESTING steps 13.4 → 14.2).
- **`tools/overnight_b.sh`:** an unattended zsh run of the FINAL_TESTING CLI steps on the Temp copy. The log holds counts
  only, a swap guard stops the run, and every applied change is undone.
- **Tooling:** `tools/qualify_1_5.sh` adds section I (the 1.2–1.4 script names are wrappers); new `tests/test_v15.py`; PTY
  e2e identical-files steps.

## 1.4.0 — 2026-11-13

Naming style (Title-Version-Date), AI stray suggestions with a local embedding model, partitioning, PARA opt-in, quiet
PDF warnings, swap protection on every model path. See QA_REPORT.md.
