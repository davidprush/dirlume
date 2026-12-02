# Research: what analogous tools do, and what Dirlume took from them

This survey shaped the 1.0.0 feature set. For each tool it lists what users rely on and the feature
Dirlume implements in response. Sources were read in November 2026.

| Tool | What it is | What users rely on | In Dirlume |
|---|---|---|---|
| **Hazel** (macOS, Noodlesoft) | Rule-based folder automation | Conditions (name, kind, date, contents) → actions (move, rename, tag); rules run on watched folders | `userrules.py`: conditions → actions (move / rename / tag / ignore), first match wins, *all* / *any* matching. **Tools ▸ Rules** and `dirlume rules` |
| **File Juggler** (Windows) | Hazel-style rules | Rename with content-derived tokens (invoice number, date in the PDF) | Rename templates use the naming tokens (`{date}`, `{name}`, `{version}`, `{project}` …), with dates read from content and EXIF |
| **organize** (tfeldmann, CLI) — <https://tfeldmann.github.io/organize/> | YAML rules: locations, filters, actions | `organize sim` dry run before every run; a template engine; `not` filters; a duplicate filter with a choosable original | Every change previews as a dry run first. Search supports `-negation`. Duplicates use a deterministic keeper (shortest and oldest path wins). Rules are JSON |
| **Czkawka** — <https://github.com/qarmin/czkawka> | Duplicate, similar-name and bad-name finder | Hashing staged size → partial hash → full hash; "bad names" checks (uppercase extensions, emoji, non-ASCII); dry runs; move to trash instead of deleting | `dupes.py` uses the same staged hashing (blake2b, first and last 64 KiB, then the full file). Similar names. Insights flag non-portable and long names. Duplicates are **moved** to `.dirlume/duplicates/`, journaled and undoable; nothing is ever deleted |
| **dupeGuru / fclones** | Duplicate finders | Reference folders whose files are never touched; pick which copy stays | The keeper rule prefers the shallowest, oldest path. **Tools ▸ Duplicates** shows the keeper before anything moves |
| **LlamaFS** — <https://github.com/iyaja/llama-fs> | LLM self-organising file system | Batch mode plus watch mode; local models through Ollama | Strategies ranked by rules and the model. Watch mode suggests where new files belong and never moves anything. Ollama, LM Studio and OpenAI-compatible servers are all supported |
| **Local-File-Organizer** (2026) — <https://github.com/curdriceaurora/Local-File-Organizer> | Local AI organiser with Ollama and Qwen 2.5 | `preview` before `organize`; `undo`; organisation rules; dedupe; minimum 8 GB RAM | A **model picker with RAM-fit labels** (users there hit out-of-memory on small machines). Preview, apply and undo journals. Rules and dedupe built in |
| **Everything / fsearch** | Instant file search | One query box: `ext:`, `size:`, `dm:` (date modified), path search | Search tab and `dirlume search`: `ext:` `kind:` `tag:` `size>` `after:` `before:` `path:` `name:` `topic:` `dup:` `-negate` |
| **TagSpaces** | Tagging without a database | Tags that sit alongside the files | `#` tags files; tags are stored in the session and settable by rules (`tag` action); searchable with `tag:` |
| **WinDirStat / ncdu / DaisyDisk** | Space analysers | Largest files, breakdown by type, empty folders | **Insights**: by kind, year and extension; largest files; zero-byte files; empty folders; depth; names over 80 characters |
| **euporie** — <https://github.com/joouha/euporie> | Terminal notebook | Desktop-style menubar (F10, alt+letter), status bar with fields, Kitty/Sixel graphics | Menubar with ten menus (unique alt+letter hotkeys) and a two-line HUD; no footer. 3D view in Kitty, Sixel or Braille |
| **Johnny.Decimal / PARA / ACCESS** | Organisation systems | Stable numeric IDs; organising by how actionable something is | Methods, hybrid specs, and JD IDs carried into file names (`{jd}`) |
| **ISO 8601 / naming guides** (Stanford, Harvard data-management guides) | File-naming conventions | ISO dates; zero-padded versions (v01); no spaces or special characters; short names | `naming.py`: presets, tokens, ten version formats, case styles, target-OS validity (Windows reserved names, trailing dots, 255-byte limit) |

## Features this research added (all implemented and tested)

1. **Rule engine.** Conditions (name, ext, path, size, age_days, content, kind, tag, date, topic, project) are combined with operators (is, in, contains, startswith, endswith, matches, glob, gt, lt …). Actions are move (a template), rename (a template), tag, or ignore. Rules are validated, and `..` and absolute targets are refused.
2. **Duplicates and similar names.** Duplicates are moved aside, journaled and undoable.
3. **Search query language** across the TUI, CLI and the web state.
4. **Tags**, set by hand or by rules.
5. **Ignore patterns** (gitignore style), from settings, `--ignore` and `.dirlumeignore`.
6. **Report export** as Markdown, CSV or JSON.
7. **Watch mode** (suggest only).
8. **Statistics** in Insights.
9. **Interrupted-apply recovery.** Organisers that move files need crash safety, so Dirlume writes a journal entry before every move, fsyncs it, and provides `dirlume recover`.
10. **Incremental and cached scans**, for big folders (organize, Czkawka).

## 1.1.0 additions

- **Flatten** is the “put everything in one folder” method that photo dumps, inbox folders and archive exports often
  need. Analogues: Finder/Explorer “move all files up one level”, `find … -exec mv`, and the flatten step in some
  batch-renamers. Dirlume keeps every file (deterministic `name`, `name-2`, … collision suffixes), optionally applies
  the chosen naming convention, previews the plan, and journals directory removal so undo and `recover` restore the
  emptied folders.
- The **transparent TUI chrome** experiment introduced in 1.1.0 was removed in 1.1.1 after inconsistent appearance was reported. Backgrounds consistently follow the selected palette again.

## 1.1.1 interaction review

Profiling preceded UI changes. The main avoidable work was repeated whole-app rebuilding (including hidden panes),
not model inference or disk scanning. Panes are now lazy, tree shapes and proposal statistics are shared/cached per data
revision, table rows are updated by stable strategy/proposal identity, and programmatic highlight messages are prevented
at their source. An explicit data revision invalidates these caches after scans, naming edits, apply/undo and model changes;
selection and theme changes do not invalidate data-only caches. See QA_REPORT.md for the controlled before/after UI benchmark.

## 1.2.0 deep scan, PARA review and hand-off

- **PARA** (Tiago Forte, *Building a Second Brain*): Projects (goal + deadline), Areas (ongoing responsibility),
  Resources (reference), Archives (inactive). Second-Brain vaults commonly add an `00 Inbox` for unsorted capture; Dirlume
  uses it as the low-confidence landing zone instead of guessing. Targets are read (never written) from the vault's
  top-level PARA folders and one level of their subfolders, so proposals fit the structure that already exists; a
  proposal may add at most one new folder level.
- **Multi-pass, cheapest first**: metadata and the user's rules (Hazel / organize style) run before any model; text
  extraction precedes OCR (tesseract, as used by Paperless-ngx and OCRmyPDF), OCR precedes vision captions; embeddings +
  clustering (as in semantic file-search tools) give the model a cluster hint. Every model result is cached by the
  SHA-256 of the file bytes plus model and prompt-version keys, so unchanged files are never re-sent and moving or
  touching a file does not invalidate its cache.
- **Human-in-the-loop with a content hash**: the reviewed plan is canonicalised (accepted items, sources with their
  SHA-256, final destinations, threshold, PARA-target fingerprint) and hashed. Applying requires that exact hash, in the
  spirit of Terraform's saved-plan apply: what was reviewed is what runs; drift (edited plan, changed file bytes) refuses.
- **Local-only**: content goes only to loopback/private/LAN addresses; host names are not resolved during the check, and
  cloud providers are refused before a request is built. iCloud placeholders (`.name.icloud` stubs, `SF_DATALESS`
  files, non-empty files with no allocated blocks) are never opened, because reading one triggers a download.
- **Hand-off by copy + manifest** (rather than moving into the vault): Markdown keeps its body byte-for-byte below
  added/merged front matter, other files are copied unchanged, and every copy is verified against the source SHA-256;
  `MANIFEST.json` gives the importer (`sb-para`) each file's explicit PARA field so nothing is re-guessed downstream.

## 1.2.1 — why local models produced `model 0` and the fix

Field report (two local models on a 24 GB Apple-silicon Mac): both runs ended with `model 0, cached 0, rules 8` after
~160–180 s. Cause, reproduced with fakes: thinking models print a long reasoning block first. Through
`/v1/chat/completions` (max_tokens 4096, one 8-file request, 180 s timeout) the reasoning either used the whole token
budget (no JSON at all) or ran into the timeout; every batch failed, and after two early failures rules proposed the rest
— silently. Fix: Ollama native `/api/chat` with `"think": false`, `"format": "json"`, temperature 0, bounded
`num_predict`; thinking blocks (`<think>`, `Thinking... ...done thinking.`, harmony analysis) stripped before parsing;
the last complete JSON object with a `files` list is used; batches of 4, halved on timeout down to 1; an older server
that rejects `think` is retried without it; non-Ollama servers fall back to OpenAI-compatible with `response_format`.
`model_ok` counts real answers; zero answers add a plan WARNING, and `--strict-model` (used by the qualify script for a real
model) exits 3.
