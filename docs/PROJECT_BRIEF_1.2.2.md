# Dirlume 1.2.2 project brief

Filled on 2026-11-12 from David's approval of the 1.2.2 memory plan ("Yes, go ahead and build Dirlume 1.2.2 with this
plan"). Follow this brief every turn of the 1.2.2 cycle. It extends `PROJECT_BRIEF_1.2.md`; those hard rules still apply.

## Goal and done-definition

Keep deep-scan chat-pass memory flat so a 24 GB Mac (AlphaPro) can finish a scan of ~4000 files without *used* swap
climbing or page-ins/outs thrashing. Field evidence (Ollama 0.40.16, `llama-server -c 8192 --context-shift --keep 4`):
qwen3.5:9b, llama3.1:8b and phi4-mini all grew the same way; phi4-mini went 16.9% → 43.7% RAM in ~20 min, used swap
0 → 328 MB, RAM oscillating 24 → 43 → 17%. Model weight size is not the cause.

Checkable outcomes:

1. Default Ollama chat context is 2048 (was 8192) and `deep-scan --context N` sets it. The header shows it.
2. Each chat request is a fresh, stateless context that fits inside the context window (no context-shift truncation),
   and runner state does not accumulate across batches (no steadily climbing llama-server %mem).
3. The embedding model (and a vision model) is unloaded before the chat pass, so both runners are not resident together.
4. Swap guard (macOS): watches *used* swap from `sysctl vm.swapusage` (never the reserved total). Warns, then stops with
   a distinct exit code; thresholds configurable and documented. On Linux and in tests it is a clean no-op.
5. Version 1.2.2 in pyproject, `--version`, docs and the qualify script.
6. Full existing suite passes; new tests cover the new behaviour; one zip + SHA-256.

Out of scope: silencing pypdf/fontTools warnings; partitioning large trees; vision-pass changes; applying plans to real
Documents or the live vault; git commit/push; publishing.

## Environment

- Build and test: this Linux box (CPython 3.13). Product supports Python 3.12–3.15.
- David: macOS, zsh, Homebrew, pipx, Python 3.15. AlphaPro (24 GB) runs Ollama 0.40.16 locally (`HOST=localhost`);
  Work SSD at `/Volumes/Work` over Thunderbolt. David-facing commands are zsh.
- Local models only (Ollama). Grok / cloud stay off.

## Hard rules

- No feature removal or framework swap. No secrets. Never put real file contents or identifying filenames in reports.
- Do not write to any Documents path. Rename/move, never delete. Do not git commit or push. No publishing.
- Keep `--strict-model` exit 3; a swap stop gets its own exit code and message.
- Keep the 1.2.1 thinking-model JSON fix, batching, cache keys (extraction cache must be reused).

## Testing contract

The bot runs the full unit/integration suite and the qualify script on this box and reports honestly what passed and
what could not be verified (a live Ollama on a 24 GB Mac cannot be verified here). David runs ONE qualify script on
AlphaPro and pastes the output.

## Usability contract

No loops or dead ends: every stop message says exactly what to type next (zsh). Errors keep input.

## Working style

One iteration per release, all fixes batched, only real decisions asked as one question.

## Deliverables

`/workspace/dirlume-1.2.2.zip` + SHA-256, short change summary, pipx install commands (same pattern as 1.2.1), the
AlphaPro retest command, go/no-go verdict. README, QA_REPORT.md, qualify script and tests updated.
