# Dirlume 1.7.5: every change against 1.7.3

1.7.5 = the 1.7.3 source plus three changes (Method + Review, 3D pane in Braille, File-menu reasons on one row),
their tests, the snapshot suite, and the version bump. Nothing from 1.7.4 is carried over.

Files changed: 25 · hunks: 41 · unified diff (diff -ruN, 3 lines of context): 986 lines


## CHANGELOG.md
- `@@ -1,5 +1,21 @@` 1.7.5 entry describing the three changes

## dirlume/__init__.py
- `@@ -1,3 +1,3 @@` version 1.7.5

## dirlume/layout.py
- `@@ -163,6 +163,7 @@` change 3: File-menu footer rows never wrap (nowrap, ellipsis only as a last-resort guard)

## dirlume/menubar.py
- `@@ -7,6 +7,7 @@` change 3: import re (strip the item's '(…)' note)
- `@@ -124,6 +125,27 @@` change 3: OneRowWhy renders each File-menu reason on one row for the footer's actual width
- `@@ -205,7 +227,11 @@` change 3: the File menu uses OneRowWhy; every other menu's footer is the 1.7.3 Static, unchanged

## dirlume/review.py
- `@@ -135,6 +135,7 @@` change 1: ReviewPlan.method (the chosen method's id)
- `@@ -414,7 +415,8 @@` change 1: plan.json carries 'method' (only when set: Tidy plans serialise as in 1.7.3)
- `@@ -425,7 +427,8 @@` change 1: read 'method' back from plan.json
- `@@ -837,6 +840,27 @@` change 1: from_proposal builds the review plan of a method's proposal

## dirlume/tui.py
- `@@ -1004,6 +1004,7 @@` change 1: _method_chosen_at (when a method was last picked)
- `@@ -1863,6 +1864,7 @@` change 1: picking a Strategies / Compare row counts as choosing that method
- `@@ -2209,6 +2211,7 @@` change 1: Organize > 'Add proposal: <method>' counts as choosing that method
- `@@ -2232,6 +2235,7 @@` change 1: Organize > use-strategy counts as choosing that method
- `@@ -2756,7 +2760,23 @@` change 1: _review_prop + Review (V) builds/saves the chosen method's plan instead of the old Tidy plan
- `@@ -2854,7 +2874,7 @@` change 1: step 2 Review is enabled when a method was chosen (the root cause: it was gated on a Tidy plan only)

## dirlume/tui_review.py
- `@@ -426,7 +426,8 @@` change 1: Review header names the method ('<method>: N changes'), not 'tidy:'

## dirlume/view3d.py
- `@@ -53,6 +53,8 @@` change 2: pixel graphics handed in are replaced by Braille: no Kitty/Sixel image, no U+10EEEE

## docs/CHANGES_1.7.5.md
- `@@ -0,0 +1,117 @@` this list

## pyproject.toml
- `@@ -4,7 +4,7 @@` version 1.7.5
- `@@ -38,7 +38,8 @@` dev dependency pytest-textual-snapshot
- `@@ -56,7 +57,7 @@` tests: ignore syrupy's datetime.utcnow DeprecationWarning (snapshot plugin report)

## requirements-dev.txt
- `@@ -5,3 +5,4 @@` dev dependency pytest-textual-snapshot

## tests/test_snapshots.py
- `@@ -0,0 +1,103 @@` step 0: snapshot tests of every tab, menu and dialog at 80x24, 140x40, 200x50 (baseline = 1.7.3)

## tests/test_tui.py
- `@@ -250,7 +250,8 @@` change 2: the old pixel-mode test now asserts Braille (renamed)
- `@@ -260,14 +261,10 @@` change 2: no #v3d-image, Braille before and after 'g'

## tests/test_v122.py
- `@@ -422,7 +422,7 @@` qualify title assert 1.7.5

## tests/test_v14.py
- `@@ -77,8 +77,8 @@` version asserts 1.7.5

## tests/test_v163.py
- `@@ -52,7 +52,7 @@` version assert 1.7.5

## tests/test_v164.py
- `@@ -26,7 +26,7 @@` version assert 1.7.5

## tests/test_v165.py
- `@@ -26,7 +26,7 @@` version assert 1.7.5

## tests/test_v169.py
- `@@ -23,7 +23,7 @@` version assert 1.7.5

## tests/test_v170.py
- `@@ -17,7 +17,7 @@` version assert 1.7.5

## tests/test_v172.py
- `@@ -20,7 +20,7 @@` version assert 1.7.5

## tests/test_v173.py
- `@@ -21,8 +21,8 @@` version asserts 1.7.5

## tests/test_v175.py
- `@@ -0,0 +1,272 @@` tests for changes 1-3 (mouse path Organize > Add proposal > 2 Review; Braille/no U+10EEEE/no return arrows; File footer one row)

## tools/overnight_b.sh
- `@@ -69,7 +69,7 @@` version check 1.7.5

## tools/qualify_1_6.sh
- `@@ -1,5 +1,5 @@` script title 1.7.5
- `@@ -71,7 +71,7 @@` version check 1.7.5
- `@@ -92,7 +92,7 @@` version check message 1.7.5
- `@@ -959,9 +959,9 @@` QUALIFY summary lines say 1.7.5

## Snapshot suite notes
- Baseline: generated from the unmodified 1.7.3 code (frozen copy: /workspace/dirlume-r175-baseline-snapshots).
- Normalised so the screens are deterministic (all are run-to-run noise, identical treatment on 1.7.3 and 1.7.5):
  log clock, scan timings, Operation.elapsed ("elapsed 0s" / "done in 0s"), memory, settings path, version,
  no animations (tab underline), a steady Input cursor (no blink phase), and a settled FitBody height (its first
  fit can race the dialog body's mount: dialog-tidy-80x24 was 21 or 22 rows on unmodified 1.7.3).
- No snapshot is marked xfail or excluded.

## Known, not changed (identical on unmodified 1.7.3)
- tests/test_v13.py::test_tui_tidy_flow_review_apply_undo is flaky here: it also fails on the pristine 1.7.3 tree
  (review table 0 rows instead of 5, one of the two sizes per run). Left as in 1.7.3: not part of the three changes.
- frame_scan over the snapshot screens reports 1 'open box' in dialog-tidy-80x24: a collapsible clipped by the
  dialog's scroll region, byte-identical to the 1.7.3 baseline.


Not listed (data, no code): tests/__snapshots__/test_snapshots/*.svg, 174 snapshot baselines generated from the
unmodified 1.7.3 code; the three File-menu ones are re-recorded for 1.7.5 (footer rows only, see the snapshot diff summary).

