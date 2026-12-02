# Dirlume 1.6.0 — project brief (sensitive files)

**Requested by David (relayed by Brainstorm, Nov 14):** detect files that contain PII, private keys or credential
material and PROPOSE moving them into `_Sensitive_Data/` at the scope root, same level and style as `_Duplicates`.

## Design (as built)

1. **Detectors** (`dirlume/sensitive.py`, no model): keys (PEM/OpenSSH/PGP/PuTTY blocks; `.p12 .pfx .kdbx .keychain .jks
   .ppk .p8`; `id_*` names except `.pub`; `.key/.pem/.crt` only by content, so Keynote files are not keys), credentials
   (`.env*` except example/sample/template, `.netrc`, `.pgpass`, `.git-credentials`, `credentials.json`, cloud JSON,
   AWS/Google/GitHub/Slack/OpenAI/Stripe token shapes, `password=`/`api_key:` lines with placeholder rejection), PII (SSN
   with validity + date rejection, Luhn + IIN + length cards, ABA checksum near an account number, W-2/1099/1040, passport,
   driver licence — keyword plus context; medical record markers). One bounded read (256 KiB); placeholders never opened;
   binaries by name/extension. Each hit = category + rule id + confidence (minimum 0.6).
2. **Optional classifier** (`--sensitive-ai`, phi4-mini): documents the rules missed (max 300 per run); extracted text is
   first run through the same rules, then sent to the LOCAL model only; answer cached (never the text); swap guard;
   unloaded afterwards.
3. **Contract:** proposals only, plan hash, journal, full undo. Precedence over PARA, naming, titles, stray and identical
   files; all copies of a sensitive file go to `_Sensitive_Data`, never deleted (verify refuses a forged delete). Project
   folders: report-only. `_Sensitive_Data` skipped by later scans/partitions/identical index; chmod 700 journaled.
4. **Privacy:** no matched text anywhere (review, plan, logs, caches, journals, embeddings). Counts per category only.
5. **TUI/CLI:** dialog toggles, review filter, `--no-sensitive` + `tidy.sensitive`.
6. **Tests:** `tests/test_v16.py` (synthetic, generated at test time), qualify section J, PTY e2e steps.
7. **Overnight:** steps 23 (apply + mode check + re-run 0 + undo + snapshot) and 24 (classifier, review only).

## Deviations

- Deep (PARA) scan: sensitive files go to `_Sensitive_Data/<Category>/` (no mirroring of the old folder, because a PARA
  plan does not keep the old structure); the bucket is added only after every model pass.
- Partition `final` part has sensitive detection off (it only renames folders); every other part runs it.
- Name-only tax-form hits need a tax word or a year in the name (keeps "Room 1040" out).
