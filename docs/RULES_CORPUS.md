# Rules corpus (2.0.0-a2)

The published synthetic corpus for the rules-first step. Generate it with
`dirlume demo-tree PATH --rules-corpus` (`dirlume.testtree.make_rules_corpus`). It is deterministic: the same names,
bytes and modification times every time. Every name and byte is made up; nothing comes from a real folder.

| Part | Files | With the default pack |
| --- | ---: | --- |
| Documents (pdf, docx, txt, md, rtf, epub) | 50 | `Documents/` |
| Spreadsheets (xlsx, csv) | 20 | `Spreadsheets/` |
| Presentations (pptx, key) | 10 | `Presentations/` |
| Images (jpg, png, heic) | 30 | `Images/` |
| Audio (mp3, m4a) | 10 | `Audio/` |
| Video (mp4, mov) | 8 | `Video/` |
| Archives (zip, dmg) | 10 | `Archives/` |
| Code (py, js, sh) | 16 | `Code/` |
| Sensitive-name stand-ins (an ssh-key-like name, a kdbx, a passport-scan name, a tax-form name) | 4 | `_Sensitive_Data/<Category>` |
| Unmatched types (dat, bin, no extension, tmp, xyz) | 32 | stay put (leftovers), except 1 duplicate keeper |
| Planted exact copies (8 groups: 6 with one copy, 2 with two) | 10 | `action=trash` (the keeper stays) |
| **Total** | **200** | **169 with a proposal (84.5%), 31 leftovers** |

The files sit in eight messy folders (`Downloads`, `Inbox`, `misc`, `old stuff`, `scans/batch-a`, `work/notes`,
`phone-export`, `shared/from-team`). The 169 are: 147 type moves, 7 duplicate keepers moved to their bucket
(source `dupes`), 4 sensitive moves, 10 surplus copies to the Trash, and 1 duplicate keeper of an unmatched type that
stays where it is. The test `tests/test_v200a2.py::test_corpus_rate_and_no_silent_drops` locks these numbers.
