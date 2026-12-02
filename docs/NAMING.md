# Naming conventions

Every proposal renames files with a **naming convention**. By default each method uses its natural convention
("follow each method"). Choosing a convention in **Naming ▸ Naming conventions…** (key `c`), in the Naming menu,
or with `--naming` on the CLI applies it to every proposal. The dialog shows a live preview of the result.

**1.3 policy:** a date is never at the start of a name; it may only be a suffix (`Title`, `Title-Version`, `Title-Date`,
`Title-Version-Date`). A template that starts with `{date}`, `{year}` or `{month}` is rewritten with the date last
(`{date}_{name}` → `{name}_{date}`). Tidy (`dirlume tidy`, Organize ▸ Tidy) keeps the original casing and separator style
and only cleans bad names; see the README.

**1.4 additions (Tidy naming style):**

- Only names a rule flags are renamed; a good name is never touched and a second run proposes nothing.
- Version before date: `Title Date Version` → `Title Version Date` (`Field Report 2024-03-01 v2.pdf` → `Field Report v2 2024-03-01.pdf`,
  `budget_2023-11_rev3.xlsx` → `budget_rev3_2023-11.xlsx`). Recognised versions: `v2`, `v1.2`, `ver3`, `version 2`, `rev3`, `r2`.
  Only a full date (year + month, optionally day) directly followed by a version at the very end is reordered.
- Each name keeps its own separator style (space, dash or underscore) and casing (`iPhone`, `HAM`, `MiXeD` stay as they are).
- Local-model titles (optional) for camera/scanner/default names now also cover folders (`Untitled folder`, `New Folder`),
  titled from the names they contain. Titles never start with a date; a date found in the old name becomes the suffix.
- The flags in the review detail line name the rule: camera/default name, copy marker, leading date, extra whitespace,
  repeated separators, odd characters, very long name, doubled extension, website tag, version after the date.

## Presets

| Preset | Example | Use for |
|---|---|---|
| `iso-kebab` | `quarterly-report-v02-2025-03-14.pdf` | default; name first, ISO date suffix, portable |
| `name-version-date` | `quarterly-report_v02_2025-03-14.pdf` | keeping versions of one document together |
| `date-name-version` | `quarterly_report_v02_20250314.pdf` | records (ISO basic date as a suffix; id kept for old settings) |
| `snake` | `quarterly_report_v02.pdf` | code and data |
| `camel` | `quarterlyReportV02.pdf` | |
| `title` | `Quarterly Report v02.pdf` | readable names on macOS and Windows |
| `johnny` | `31.04-quarterly-report.pdf` | Johnny.Decimal IDs |
| `client-project` | `acme_website_kickoff-notes_v01.pdf` | agency and freelance work |
| `sequence` | `quarterly-report-001.pdf` | ordered series (`{seq}` counts per folder) |
| `bridge` | `acme_001_20250314.jpg` | photo and asset batches (`{project}_{seq}_{date}`) |
| `keep` | original name, sanitised only | |

## Template tokens

`{date} {year} {month} {name} {orig} {version} {project} {client} {topic} {kind} {para} {jd} {seq}`

If a token is empty, the separator in front of it is dropped too: `{name}_{date}` turns into `report.pdf`, never `report_.pdf`.
Words already present in the date, project or client are not repeated inside `{name}`.

## Versions

Dirlume detects `v2`, `ver 3`, `rev1`, `version 2.1` and `r04`. The noise words `final`, `copy`, `(1)` and `latest` are removed.
Output formats: `v01 v001 v1 V01 v1.0 v1.0.0 1.0 r01 rev1 ver1`.

## Case and dates

Case styles: `kebab snake camel pascal title train lower keep`.
Date formats: `YYYY-MM-DD YYYYMMDD YYYY_MM_DD YYYY-MM YYYY`. The date comes from the content, EXIF data, or the name, and from the
modification time only when nothing better exists.

## Target OS

`portable` (default) satisfies the rules of every OS at once. `windows` refuses `<>:"/\|?*`, reserved device names (CON, NUL, COM1 …)
and trailing dots or spaces. `macos` refuses `:`. Every OS gets a 255-byte limit per name component.

## Name stems from the model

With a model selected, **Models ▸ LLM name stems** (key `L`) asks the model for 2–6 words that describe each file's contents.
`{name}` then uses those words (for example, `Scan 0001.pdf` becomes `2026-01-02-acme-lease-renewal.pdf`).

## CLI

```
dirlume naming --list
dirlume naming "Report FINAL v2 (1).docx" --naming name-version-date --version-format v1.0
dirlume propose ~/Desktop --naming date-name-version --version-format v001 --target-os windows
dirlume propose ~/Desktop --template "{client}_{name}_{version}" --case snake
dirlume naming --naming snake --save        # make it the default
```

## Flatten

The flatten method leaves every file in the folder root (no subdirectories). Its natural convention is `keep` — the
original file name, sanitised only. Name collisions are resolved deterministically in sorted original-path order:
`notes.txt`, `notes-2.txt`, `notes-3.txt`, …. Choosing any other preset or template in the Naming dialog applies that
convention to every flattened file before the same collision rule runs. Emptied subdirectories are removed when you
apply in place; the journal records each `rmdir` so undo and crash recovery put them back.

## Deep-scan names (1.2)

The deep scan (`P`, `dirlume deep-scan`) proposes a new name per file with its own confidence and reason:

- **Default**: a date-prefixed descriptive name from the existing rules naming (`propose_rule_name`): the file's own
  date, else the content/metadata date, else the modification date, then descriptive words, then the original extension,
  e.g. `2025-03-04-invoice-acme-widgets.txt`. Generic camera / scan names are rebuilt from the content.
- **Model names**: the local model returns 2–8 words; Dirlume slugifies them, prefixes the date when missing and keeps
  the original extension. A model name below the confidence threshold or failing validation is replaced by the default.
- **Validation** (`para.name_issues`): at most 120 characters (255 bytes), no `/ \ :`, no control characters, no leading
  `.`/space/`-`, no trailing space/`.`, no reserved device names (`con`, `nul`, …), only letters, digits, space and
  `- _ . , ( ) & + ' @ #`, and the original extension. Edits in the review queue are validated the same way; an invalid
  edit keeps your input and explains what to change.
- **Old names are kept**: in the review plan (`old_name`), and for the Second Brain hand-off in the YAML front matter of
  Markdown files (`original_name`) and in `MANIFEST.json`.
- **Clashes**: when two accepted files (or an existing file) would share a destination, the plan adds `-2`, `-3`, … before
  hashing, so the hash covers the exact final names. Nothing is ever overwritten.

## 1.2.1 additions

- **Project folders** keep their folder name by default (no date prefix): renaming a code repository breaks paths and
  tooling. A non-code unit takes a model-proposed name only at or above the confidence threshold. Names follow the same
  folder rules (no separators, at most 60 characters per folder level).
- **Export front matter** is opt-in. When enabled it is complete (`title`, `created`, `para`, `subfolder`,
  `original_name`, `sha256`, `source: "manual"`, `tags: []`), merged into existing front matter, and never claims
  `source: dirlume`, because the user places the file.

## Identical files (1.5)

Identical files are found by content (SHA-256), never by name. The name only decides which copy stays: the copy with the
**cleanest** name is preferred, meaning no copy marker such as `(1)`, `[2]`, `copy`, `Kopie` or `copie`, no other bad-name
flag from the rules above, and no trailing clash/Finder number such as `-2` or ` 2`. This comes after two stronger
preferences: a copy outside `_Duplicates`, and a copy inside a project folder (which never moves). The ties after the name
are the shallowest path, the oldest modification time, and the path in alphabetical order.

Extra copies that are consolidated keep their own names inside `_Duplicates/<old folder>/`, and only a clash adds `-2`. A
date is never put in front, and the casing is kept. A bad name on the keeper is still proposed as a normal rename in the
same plan.
