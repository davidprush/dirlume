# Dirlume 1.7.3 — QA report (final: no terminal queries, environment-only detection)

Date: 2026-11-16, America/New_York (EST). Synthetic data only; no model loaded; no git commit/push.

## 1.7.3
- Removed: `dirlume/inputfilter.py` (reply filter, hold windows) and its wiring; `termgfx.probe_kitty` /
  `tty_exchange`; textual-image's probe is pre-empted (`termgfx._preset`). Tests that covered them were removed.
- tests/test_v173.py: env-signal matrix (16 cases), detection matrix over SSH / local / tmux / overrides (14 cases,
  incl. the preset textual-image answer), `force_truecolor`, Rich truecolor, and the app run on a real pseudo-terminal
  (SSH + Ghostty, SSH plain, local plain, local kitty, forced sixel) asserting no query in its output: kitty APC /
  `a=q`, DA1/DA2/DA3, DECRQSS, XTGETTCAP, CSI 11/13/14/15/16/18/19/21 t, XTVERSION, DSR 6n, OSC colour queries.
  Control: importing textual-image without the preset on the same pty writes `ESC _G…a=q` + `ESC [c` (caught).
- Look lock: layout.py, docs/LAYOUT.md, themes.py, buttons untouched.
- ruff, mypy clean; pytest 973 passed / 2 skipped in normal and in reverse file order; frame_scan 0 problems at
  80x24, 140x40, 200x50, 140x45 (64 captures each).

---

# Dirlume 1.7.2 — QA report (SSH capability detection, late-reply filter, remote model servers)

Date: 2026-11-16, America/New_York (EST). Synthetic data only. No real Documents, no vault write, no cloud model, no git
commit/push/tag. No model was loaded.

## 1.7.2 micro-round (Testing regression on 1302f43c: Escape + key inside a reply window became Alt+key)
- `inputfilter.py`: a held lone ESC followed by a byte other than `_ [ P ]` is sent at once as the Escape key, then the
  byte; a lone ESC in a window resolves after 0.4 s (`HOLD_ESC`), 0.1 s outside; it goes to Textual as an Escape key
  event (no second escape delay). After an introducer the long hold / tail drop is unchanged.
- tests/test_v172.py: Escape then key at 0.3 / 0.6 / 1.0 / 1.4 s in the start-up and post-probe windows (Escape, then
  the key, never Alt); lone-Escape latency (<= 0.42 s in windows, <= 0.3 s outside); ESC then `_` keeps the hold;
  double Escape. All earlier leak tests green.
- BotMachine, Testing's harness (live.zsh / latency.py / kittyterm.py, 140x40, SSH env): F1, Escape, `2` at
  0.3–1.4 s in both windows and after them: Help closed, 2D graph tab, 9/9. Escape -> Help gone (incl. tmux polling):
  idle 252–386 ms, after window 245–420 ms, start-up window 593–654 ms, probe window 500–773 ms (1.7.1 on the same
  harness earlier: 193–372 ms). Split-leak scenarios (split after 1 byte 120/300 ms, after 2 bytes 200/300 ms, 2-byte
  chunks 120/300 ms, mid-session DA1): no reply bytes, no Help, theme and tab unchanged, 7/7.
- pytest 1035 passed / 2 skipped in normal and reverse file order; ruff, mypy clean; frame_scan 0 at 4 sizes.

## 1.7.2 (final approved round, Testing FAIL 1–3 on 042eaa91)
- FAIL 1 (split late replies): `dirlume/inputfilter.py` holds a lone `ESC` / `ESC _` / `ESC [` while replies are
  expected (3 s session window; 10 s after a probe without DA answer, `termgfx.probe_kitty` -> `expect_replies`; reply
  bursts) until the sequence completes or 1 s idle, and drops a reply tail arriving within 1.5 s after a released
  prefix. No reply expected: Escape after 0.1 s. tests/test_v172.py: split after 1 / 2 bytes, gaps 120 / 200 / 300 ms,
  kitty OK, DA1 and the full burst, probe pending and mid-session; 2-byte chunks; Escape <= 0.3 s; Escape + keys not
  taken for a tail. Testing's tmux harness on BotMachine (kittyterm.py, 9 scenarios: split1/split2/split2-200,
  split1-mid DA1 at 10 s, 2-byte chunks 120/200/300 ms): no reply bytes on screen, tab and theme unchanged, no Help.
- FAIL 2: Status-pane row `rules only: no Ollama 127.0.0.1:11434 or LM Studio :1234` (whole at 80x24, test); the
  model error names both full addresses (Ollama first).
- FAIL 3: conftest resets process-wide state per test (COLORTERM / DIRLUME_GRAPHICS / SSH / OLLAMA_HOST env, swap-guard
  runs and history, graphics / model caches, reply window); the menu test waits on state and closes its menu.
- Nothing visual changed: layout.py, docs/LAYOUT.md, themes.py, buttons untouched; frame_scan 0 problems at
  80x24 / 140x40 / 200x50 / 140x45 (64 captures each).

## 1.7.2 (Testing round on d590d24f)
- Buttons are 1.7.1's again: `dirlume/layout.py`, `docs/LAYOUT.md` and `tests/test_v163.py` equal 1.7.1 (version
  strings only). Width = label + 4, height 3, focus bold as in 1.7.1; the 80x24 compact Actions buttons as in 1.7.1.
- Late probe replies: `dirlume/inputfilter.py` removes terminal replies from the input for the whole session (split
  replies included). Probe: ends at the DA1 reply, capped at 1.5 s. Tests inject the reply 0.2 / 0.8 / 3 s late, whole
  and in 4-byte chunks, with Search or the main view focused: no tab / theme / settings change, Search empty; a control
  key sent the same way arrives. Testing's tmux harness (kittyterm.py) on BotMachine: 300 ms, 1.5 s, 3 s, 4.5 s, main
  view and Search: theme and settings unchanged, tab unchanged, Search empty; control keys work afterwards.
- Model ranking honours `OLLAMA_HOST`; "no local model server" only when neither Ollama nor LM Studio answers.
- Timing tests relaxed for macOS (generous limits; the pty probe test passes 3/3 on BotMachine).
- Capture diff vs 1.7.1 (64 screens × 4 sizes): only the version label and synthetic-data / timing noise. Simulated
  capable SSH: same, no SSH warning. frame_scan 0 problems at all sizes.

---

# Dirlume 1.7.1 — QA report (final: 1.6.6 look, outline buttons, Ollama first)

Date: 2026-11-15, America/New_York (EST). Synthetic data only. No real Documents, no vault write, no cloud model, no git
commit/push/tag.

## 1.7.1
- Tidy dialog title restored to 1.6.6's exact string. At 80x24 it wraps to two lines, so the Tidy scroll body now ends
  on a whole box (no half-cut section); frame_scan clean.
- Unused test import removed (ruff F401).
- ruff: all checks passed. pytest: 902 passed, 2 skipped (check-script tests run against an installed 1.7.1).
- frame_scan: 0 problems at 80x24, 140x40 and 200x50 (39 main captures each).

## 1.7.0 (summary)
- Fresh start from 1.6.6's look; only buttons changed (thin rounded outlines, role colour in border + label, blue focus).
- 1.6.7–1.6.9 functional fixes kept; Ollama → LM Studio (only if Ollama unreachable, or selected) → rules, INFO logs;
  no duplicate "finalise + hash failed" ERROR line. PTY 142/142; qualify PASS 117/5/0; frame_scan 0 at all 3 sizes.

---

# Dirlume 1.6.9 — QA report (fix round from the 1.6.8 regression)

Date: 2026-11-15, America/New_York (EST). Synthetic data only. No real Documents, no vault write, no cloud model, no git
commit/push/tag.

## Items

| # | finding (1.6.8 regression) | fix | proof |
|---|---|---|---|
| 1 | `0` did nothing from 3D (3D reset owned it) | 3D reset → Home; help/hint/docs | test_v169; PTY `0` from tabs 1-7, 9 |
| 2 | Actions clipped steps 3-6 at 80x24 | compact one-row buttons under 21 rows; next step scrolled into view | test_v169 (80x24, 140x45) |
| 3 | Tidy clipped `▾ Names` at 80x24 | capped scroll body, opens at top, later sections fold on short screens, 1-line title | test_v169 + frame_scan |
| 4 | `.obsidian` scanned | DEFAULT_SKIP_DIRS + hard NEVER_SCAN | test_v169 (4 configs) |
| 5 | edit dialog flush on Accept all (`╯╰`, 140x40) | EditItemDialog top-aligned | test_v169 (4 sizes) + capture 30b |
| 6 | View tabs cut ('Sea', no Log / stop at Compare) | padding 0 + 1-cell gap; short labels when narrow | test_v169 (80/140/200) |
| + | 19-prompt-rename capture skipped | capture selects a proposal file | captures |

## Results

| check | result |
|---|---|
| pytest (full) | 899 passed, 2 skipped |
| PTY e2e | 142/142 |
| ruff / mypy | clean / clean (51 files) |
| frame_scan | 0 problems at 80x24, 140x45, 200x50, 140x40 (50 screens each) |
| qualify | PASS (117 passed, 5 skipped, 0 warnings, 0 failed) |

Not changed: a PlanProblem during finalise is still logged as an ERROR line ("FAILED finalise + hash") besides the
problem dialog (seen in the 140x40 capture; cosmetic, left for a later round).
