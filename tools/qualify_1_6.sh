#!/usr/bin/env zsh
# Dirlume 2.0.0-a4 qualify script — run once on any Mac (or Linux), paste the output.
#
# Uses ONLY synthetic trees it creates itself in a temporary work folder. It never reads
# ~/Documents, never uses ~/Desktop, never writes to a real vault, never calls a cloud model
# (XAI_API_KEY is removed from its environment), and never changes your real Dirlume settings
# (XDG_CONFIG_HOME / XDG_CACHE_HOME point into the work folder).
#
# Usage (zsh, from the folder that contains pyproject.toml):
#     zsh tools/qualify_1_6.sh          (also runs under bash and dash: sh tools/qualify_1_6.sh)
# Options (environment):
#     DIRLUME_QUALIFY_WORK=/path/to/work-folder   parent for the work folder (default: $TMPDIR or /tmp)
#     DIRLUME_QUALIFY_PIPX=1                      install with `pipx install --force .` instead of a private venv
#     OLLAMA_URL=http://127.0.0.1:11434           local Ollama to time (skipped if unreachable)
#     DIRLUME_QUALIFY_CHAT=<model>                chat model to time (default: the recommended model that fits in memory)
#     DIRLUME_QUALIFY_EMBED=<model>               embedding model (optional; only if already pulled)
#     DIRLUME_QUALIFY_VISION=<model>              vision model for captions (optional; never pulled here)
#     DIRLUME_QUALIFY_TIMEOUT=5                   minutes per model request: 1, 3, 5 or 10
#     DIRLUME_QUALIFY_SOAK=60                     1.2.2 memory soak: synthetic files sent to the real chat model while
#                                                 runner RSS and used swap are sampled (0 = skip; ~3-6 min for 60)
#     DIRLUME_QUALIFY_CONTEXT=2048                chat context for the real-model steps (default 2048)
#     SB_PARA=/path/to/sb-para                    real sb-para: only its read-only `list` is run (default: on PATH)
#     DIRLUME_QUALIFY_KEEP=1                      keep the work folder afterwards
#     DIRLUME_QUALIFY_DL=/path/to/dirlume         use an already installed dirlume (no install step; the test suite uses it)
#
# 1.6: section J checks sensitive files (PII, private keys, credentials) on synthetic fixtures generated at run time.
# 1.5: section I checks identical files by CONTENT (renamed / nested / triplicate copies, copies across partitions,
# placeholders, zero-byte, hard links, symlinks, project folders): consolidate into _Duplicates + undo byte-for-byte,
# delete to the Trash (a private folder here) + undo, PERMANENT delete (typed confirmation; synthetic files only), re-verify.
# 1.4: section N checks the naming style (Title-Version-Date), P partitioning (parts, resume, undo), E stray
# suggestions with a local embedding model (mock), Q that PDF/font warnings go to a log file only.
# 1.3: section T checks Tidy (structure kept, bad names only, dates only as a suffix, duplicates moved to
# _Duplicates, apply + undo byte-for-byte) and section S checks swap protection (on by default, stop = exit 4).
#
# Homebrew notes (macOS): brew install python@3.13 pipx       # Python + isolated installs
#                         brew install tesseract poppler      # optional OCR (scanned PDFs need poppler's pdftoppm)
#                         brew install ollama                 # optional local models; nothing is pulled by this script
#
# Verdict: FAIL if any check fails (including a real chat model that produced zero proposals);
#          PASS with warnings when only optional parts are missing or degraded.
# Written in POSIX sh style; under zsh it switches to `emulate sh` so behaviour matches /bin/sh.

if [ -n "${ZSH_VERSION:-}" ]; then emulate sh; setopt no_nomatch 2>/dev/null; fi
set -u
unset XAI_API_KEY
export DIRLUME_GRAPHICS=braille

PASS=0; FAIL=0; SKIP=0; WARN=0
pass() { PASS=$((PASS + 1)); printf '  PASS  %s\n' "$1"; }
warn() { WARN=$((WARN + 1)); printf '  WARN  %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf '  FAIL  %s\n' "$1"; }
skip() { SKIP=$((SKIP + 1)); printf '  SKIP  %s\n' "$1"; }
step() { printf '\n== %s\n' "$1"; }

HERE=$(cd "$(dirname "$0")/.." && pwd)
if [ ! -f "$HERE/pyproject.toml" ]; then echo "Run from the Dirlume source folder (pyproject.toml not found)."; exit 2; fi

# ---------------------------------------------------------------- work folder (never Desktop / Documents / iCloud)
PARENT=${DIRLUME_QUALIFY_WORK:-${TMPDIR:-/tmp}}
case "$PARENT" in
  "$HOME"/Desktop*|"$HOME"/Documents*|"$HOME"/Library/Mobile\ Documents*)
    echo "Refusing work folder under Desktop / Documents / iCloud: $PARENT"; exit 2 ;;
esac
mkdir -p "$PARENT" || exit 2
WORK=$(mktemp -d "${PARENT%/}/dirlume-qualify-XXXXXX") || exit 2
chmod 700 "$WORK"
export XDG_CONFIG_HOME="$WORK/xdg/config" XDG_CACHE_HOME="$WORK/xdg/cache"
cleanup() {
  if [ -n "${MOCK_PID:-}" ]; then kill "$MOCK_PID" 2>/dev/null; fi
  if [ "${DIRLUME_QUALIFY_KEEP:-0}" = "1" ]; then echo "Work folder kept: $WORK"; else rm -rf "$WORK"; fi
}
trap cleanup EXIT INT TERM

echo "Dirlume 2.0.0-a4 qualify · $(date '+%Y-%m-%d %H:%M %Z') · $(uname -sm) · work folder $WORK"

# ---------------------------------------------------------------- 1. install
step "1. install"
PY=$(command -v python3.13 || command -v python3 || true)
if [ -z "$PY" ]; then fail "python3 not found (brew install python@3.13)"; exit 1; fi
echo "  python: $("$PY" --version 2>&1)"
if [ -n "${DIRLUME_QUALIFY_DL:-}" ] && [ -x "${DIRLUME_QUALIFY_DL}" ]; then
  DL="$DIRLUME_QUALIFY_DL"; pass "using the installed dirlume at $DL (DIRLUME_QUALIFY_DL)"
elif [ "${DIRLUME_QUALIFY_PIPX:-0}" = "1" ] && command -v pipx >/dev/null 2>&1; then
  if (cd "$HERE" && pipx install --force . >"$WORK/install.log" 2>&1); then
    DL=$(command -v dirlume); pass "pipx install --force . ($DL)"
  else fail "pipx install failed (see $WORK/install.log)"; exit 1; fi
else
  # build from a copy so the source folder gets no build/ or *.egg-info
  "$PY" -c 'import shutil, sys; shutil.copytree(sys.argv[1], sys.argv[2], ignore=shutil.ignore_patterns(".git", "build", "dist", "*.egg-info", "__pycache__", ".venv", "venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules"))' "$HERE" "$WORK/src"
  if "$PY" -m venv "$WORK/venv" >"$WORK/install.log" 2>&1 && "$WORK/venv/bin/pip" install -q "$WORK/src" >>"$WORK/install.log" 2>&1; then
    DL="$WORK/venv/bin/dirlume"; pass "isolated venv install from source (pipx alternative: DIRLUME_QUALIFY_PIPX=1)"
  else tail -5 "$WORK/install.log"; fail "venv install failed"; exit 1; fi
fi
VER=$("$DL" --version 2>&1)
case "$VER" in *2.0.0-a4*) pass "--version: $VER" ;; *) fail "--version printed '$VER' (want 2.0.0-a4)" ;; esac
# The Python inside the install. pip writes a plain "#!/path/python" shebang, but when that path has a space or is
# very long (pipx on macOS: ~/Library/Application Support/pipx/...) it writes "#!/bin/sh" plus an exec line instead.
# 1.2.2 took /bin/sh for Python there, so the mock model and the fake sb-para never ran (the AlphaPro FAIL).
# pipx can also write "#!/path/python -E": keep only the interpreter path (1.4 BotMachine finding).
DPY=$(head -1 "$DL" | sed 's/^#![[:space:]]*//; s/[[:space:]].*$//')
case "$DPY" in
  */sh|*/bash|*/env*|"") DPY=$(sed -n 's/^[^"]*exec[^"]*"\([^"]*python[^"]*\)".*/\1/p' "$DL" | head -1) ;;
esac
if [ -z "$DPY" ] || ! "$DPY" -c 'import dirlume' >/dev/null 2>&1; then
  DPY="$PY"; PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}"; export PYTHONPATH   # helper snippets only; every check runs "$DL"
fi
echo "  helper python: $DPY"
# 1.6.8: AES-encrypted PDFs need pypdf's crypto extra (cryptography); without it extraction fails with DependencyError
if "$DPY" -c 'import cryptography, pypdf' >/dev/null 2>&1; then pass "PDF crypto: pypdf + cryptography importable (AES-encrypted PDFs)"
elif [ "$DPY" = "$PY" ]; then warn "PDF crypto: could not check (no Python inside the install found)"
else fail "PDF crypto: cryptography missing in the install (pip install 'pypdf[crypto]')"; fi

# ---------------------------------------------------------------- 2. synthetic demo tree
step "2. synthetic demo tree (fictional names and contents only)"
DEMO="$WORK/demo"
"$DPY" - "$DEMO" <<'PYEOF'
import os, sys
from pathlib import Path
root = Path(sys.argv[1])
files = {
    "Inbox/kickoff-notes.txt": "Project kickoff for the fictional Zephyr garden. Deadline 2026-12-01. Tasks: beds, paths.",
    "Inbox/plum-cake.md": "# Plum cake\nA fictional recipe: plums, flour, sugar.\n",
    "Inbox/garden-plan.md": "---\ntitle: plan\n---\nGarden plan for the fictional Zephyr project.\n",
    "Inbox/widget-invoice.txt": "Invoice number 42 from fictional Acme Widgets, 2025-03-04, total 10.00.",
    "Inbox/reading-list.txt": "Fictional reading list: three books about soil and compost.",
    "Old/meeting-2024.txt": "Minutes of a fictional 2024 club meeting. Archived.",
    "notes.txt": "Loose fictional notes about the weekend.",
}
for rel, text in files.items():
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
try:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (480, 120), "white")
    ImageDraw.Draw(im).text((10, 40), "FICTIONAL RECEIPT 2025-05-06 TOTAL 12.34", fill="black")
    (root / "Photos").mkdir(exist_ok=True)
    im.save(root / "Photos" / "IMG_0001.png")
except Exception:
    pass
with open(root / "Inbox" / "cloud-only.pdf", "wb") as fh:   # sparse: looks like an evicted iCloud file
    fh.truncate(64_000)
(root / "Inbox" / ".evicted-report.pdf.icloud").write_bytes(b"bplist00 synthetic stub")
code = root / "Dev" / "toy-app"                                 # a coding project: must stay ONE unit
(code / ".git").mkdir(parents=True); (code / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
(code / "pyproject.toml").write_text("[project]\nname = 'toy'\n"); (code / "src").mkdir()
for n in ("main.py", "util.py", "cli.py"):
    (code / "src" / n).write_text("print('fictional')\n")
mixed = root / "Misc" / "odd-bundle"                            # unclear unit: Inbox, whole
mixed.mkdir(parents=True); (mixed / "package.json").write_text("{}")
for n in ("one.pdf", "two.docx", "three.pdf"):
    (mixed / n).write_bytes(b"fictional bytes")
print(f"  {sum(1 for p in root.rglob('*') if p.is_file())} synthetic files (2 project folders)")
vault = Path(sys.argv[1]).parent / "vault"                      # a synthetic vault with its own PARA names
for n in ("10 Projects", "20 Areas", "30 Resources/Recipes", "40 Archives", ".obsidian"):
    (vault / n).mkdir(parents=True, exist_ok=True)
PYEOF
VAULT="$WORK/vault"
if [ -f "$DEMO/Photos/IMG_0001.png" ]; then HAVE_IMG=1; else HAVE_IMG=0; echo "  (no synthetic image: Pillow missing in the helper python $DPY)"; fi
snap() { "$DPY" - "${1:-$DEMO}" <<'PYEOF'
import hashlib, sys
from pathlib import Path
root = Path(sys.argv[1]); h = hashlib.sha256()
for p in sorted(root.rglob("*")):
    if p.is_file() and ".dirlume" not in p.relative_to(root).parts:
        h.update(p.relative_to(root).as_posix().encode()); h.update(hashlib.sha256(p.read_bytes()).digest())
print(h.hexdigest())
PYEOF
}
SNAP0=$(snap); VSNAP0=$(snap "$VAULT"); USNAP0=$(snap "$DEMO/Dev/toy-app")
[ -n "$SNAP0" ] && pass "demo tree built in the work folder" || fail "demo tree"

# ---------------------------------------------------------------- 3. local-only / Grok off
step "3. local-only AI"
if "$DL" deep-scan --para "$DEMO" --endpoint https://api.x.ai/v1 --chat-model grok-4 >"$WORK/cloud.log" 2>&1; then
  fail "a cloud endpoint was accepted"
else
  grep "local-only" "$WORK/cloud.log" >/dev/null && pass "cloud endpoint (x.ai) refused before any request" || fail "refusal message missing"
fi
if "$DL" models --json 2>/dev/null | "$DPY" -c 'import json,sys; d=json.load(sys.stdin); sys.exit(1 if "grok" in d["servers"] or any(m["remote"] for m in d["models"]) else 0)'; then
  pass "model list offers no cloud provider"
else fail "model list mentions a cloud provider"; fi

# ---------------------------------------------------------------- 4. deep scan against the built-in mock
step "4. deep scan (mock local model)"
cat >"$WORK/mock_ollama.py" <<'PYEOF'
# A mock THINKING model (like qwen3.x): unless the request says "think": false it wraps its answer in a
# long <think> block — the 1.2.0 failure mode. Touch <work>/mock.empty to make it answer with zero proposals.
import json, os, re, socketserver, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
EMPTY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock.empty")
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, obj, code=200):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):      # 1.6.2: Dirlume lists installed models before a call; the mock "has" its own models only
        names = ["mock-thinker", "mock-ctx", "mock-empty", "mock-titler", "mock-embed", "mock-embed-kw", "mock-vision"]
        self._send({"models": [{"name": n} for n in names]} if self.path == "/api/tags" else {"models": []})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock-calls.jsonl"), "a") as log:
            log.write(json.dumps({"path": self.path, "model": body.get("model"), "keep_alive": body.get("keep_alive"),
                                  "num_ctx": (body.get("options") or {}).get("num_ctx"), "n": len(body.get("messages") or []),
                                  "chars": sum(len(str(m.get("content") or "")) for m in body.get("messages") or []),
                                  "predict": (body.get("options") or {}).get("num_predict")}) + "\n")
        if self.path == "/api/generate" and body.get("keep_alive") == 0 and "prompt" not in body:
            return self._send({"model": body.get("model"), "done": True, "done_reason": "unload"})
        if self.path.endswith("/embeddings") and body.get("model") == "mock-embed-kw":   # 1.4: keyword "meaning" vectors
            kw = ("antenna", "dipole", "radio", "coax", "recipe", "cake", "flour", "oven")
            vec = lambda t: [t.lower().count(k) + 0.0 for k in kw] + [0.05]
            here = os.path.dirname(os.path.abspath(__file__))
            if os.path.exists(os.path.join(here, "swap.grow")):   # section E: used swap grows after the first request
                with open(os.path.join(here, "swap.sim"), "w") as fh:
                    fh.write("6000")
            return self._send({"data": [{"embedding": vec(t), "index": i} for i, t in enumerate(body["input"])]})
        if self.path.endswith("/embeddings"):
            return self._send({"data": [{"embedding": [len(t) % 5, 1.0, len(t) % 3], "index": i} for i, t in enumerate(body["input"])]})
        if self.path == "/api/generate":
            return self._send({"response": "synthetic picture of a receipt"})
        if self.path == "/api/show":
            return self._send({"model_info": {}, "capabilities": ["completion", "thinking"]})
        msgs = body.get("messages") or []
        if msgs and str(msgs[0].get("content", "")).startswith("You name files"):   # 1.3 tidy titles
            here = os.path.dirname(os.path.abspath(__file__))
            if os.path.exists(os.path.join(here, "swap.grow")):   # section S: simulate used swap growing during the run
                with open(os.path.join(here, "swap.sim"), "w") as fh:
                    fh.write("6000")
            return self._send({"message": {"role": "assistant", "content": json.dumps({"title": "Fictional Survey Notes", "confidence": 0.8})}, "done": True})
        user = body["messages"][-1]["content"]
        ids = re.findall(r'"id": "([fu]\d+)"', user)
        rows = [] if os.path.exists(EMPTY) else [
            {"id": i, "para": "10 Projects" if int(i[1:]) % 2 or i[0] == "u" else "30 Resources",
             "para_confidence": 0.9 if int(i[1:]) % 3 or i[0] == "u" else 0.4,
             "para_reason": "mock", "subfolder": "" if i[0] == "u" else "Mock Folder", "subfolder_confidence": 0.8, "subfolder_reason": "mock",
             "name": f"mock document {i}", "name_confidence": 0.85, "name_reason": "mock"} for i in ids]
        answer = json.dumps({"files": rows})
        if body.get("think") is not False:
            answer = "<think>" + "Let me consider each file carefully. " * 200 + "</think>\n" + answer
        if self.path == "/api/chat":
            return self._send({"message": {"role": "assistant", "content": answer}, "done": True})
        self._send({"choices": [{"message": {"content": answer}}]})
class Srv(ThreadingHTTPServer):
    def server_bind(self):   # skip http.server's reverse-DNS getfqdn(): it can block 5+ s on macOS
        socketserver.TCPServer.server_bind(self); self.server_name, self.server_port = "127.0.0.1", self.server_address[1]
s = Srv(("127.0.0.1", 0), H)
print(s.server_address[1], flush=True)
s.serve_forever()
PYEOF
"$DPY" "$WORK/mock_ollama.py" >"$WORK/mock.port" 2>/dev/null &
MOCK_PID=$!
i=0; while [ ! -s "$WORK/mock.port" ] && [ $i -lt 200 ]; do sleep 0.1; i=$((i + 1)); done
MOCK="http://127.0.0.1:$(cat "$WORK/mock.port")"
if "$DL" deep-scan --para "$DEMO" --vault "$VAULT" --endpoint "$MOCK" --chat-model mock-thinker --embed-model mock-embed --vision-model mock-vision --no-ocr --timeout 1 --strict-model >"$WORK/deep-mock.log" 2>&1; then
  sed -n '2,7p' "$WORK/deep-mock.log" | sed 's/^/  | /'
  grep "model [1-9]" "$WORK/deep-mock.log" >/dev/null && pass "thinking-style model produced proposals (model_ok > 0; think off + JSON format)" || fail "mock model was not used"
  grep "below threshold [1-9]" "$WORK/deep-mock.log" >/dev/null && pass "low confidence routed to the Inbox" || fail "inbox fallback not seen"
  grep "project folders 2" "$WORK/deep-mock.log" >/dev/null && pass "2 project folders detected and kept whole" || fail "project folders not detected"
  grep "10 Projects" "$WORK/deep-mock.log" >/dev/null && pass "PARA names taken from the user's vault (10/20/30/40)" || fail "vault PARA names not used"
  grep "dataless 1" "$WORK/deep-mock.log" >/dev/null && pass "dataless placeholder skipped, never read" \
    || skip "sparse-file placeholder not detected on this filesystem (real iCloud dataless files use SF_DATALESS)"
  grep "icloud-stub 1" "$WORK/deep-mock.log" >/dev/null && pass ".icloud stub reported and skipped" || fail ".icloud stub not reported"
  # 1.2.2 memory contract, checked on the mock's request log
  head -1 "$WORK/deep-mock.log" | grep "context 2048" >/dev/null && pass "header shows the chat context (default 2048)" || fail "context missing from the header"
  "$DPY" - "$WORK/mock-calls.jsonl" <<'PYEOF' && pass "every chat request: num_ctx 2048, a fresh 2-message chat, prompt + reply inside the context" || fail "chat requests break the 1.2.2 context contract"
import json, sys
rows = [json.loads(x) for x in open(sys.argv[1])]
chat = [r for r in rows if r["path"] == "/api/chat"]
assert chat, "no chat requests"
for r in chat:
    assert r["num_ctx"] == 2048 and r["n"] == 2, r
    assert int(r["chars"] / 3.0) + 1 + int(r["predict"]) <= 2048 + 16, r
PYEOF
  HAVE_IMG=$HAVE_IMG "$DPY" - "$WORK/mock-calls.jsonl" <<'PYEOF' && pass "embed + vision models unloaded before the first chat request; chat model unloaded at the end" || fail "models not unloaded in order"
import json, os, sys
rows = [json.loads(x) for x in open(sys.argv[1])]
first = next(i for i, r in enumerate(rows) if r["path"] == "/api/chat")
unl = [(i, r["model"]) for i, r in enumerate(rows) if r["path"] == "/api/generate" and r["keep_alive"] == 0]
assert any(m == "mock-embed" and i < first for i, m in unl), unl
assert os.environ.get("HAVE_IMG") == "0" or any(m == "mock-vision" and i < first for i, m in unl), unl
assert unl and unl[-1][1] == "mock-thinker" and unl[-1][0] > first, unl
PYEOF
  : >"$WORK/mock-calls.jsonl"
  "$DL" deep-scan --para "$DEMO" --vault "$VAULT" --endpoint "$MOCK" --chat-model mock-ctx --no-ocr --context 3072 --recycle-every 2 >"$WORK/deep-ctx.log" 2>&1
  "$DPY" - "$WORK/mock-calls.jsonl" <<'PYEOF' && pass "--context 3072 and --recycle-every 2 honoured (runner recycled between requests)" || fail "--context / --recycle-every ignored"
import json, sys
rows = [json.loads(x) for x in open(sys.argv[1])]
chat = [r for r in rows if r["path"] == "/api/chat"]
unl = [r for r in rows if r["path"] == "/api/generate" and r["keep_alive"] == 0 and r["model"] == "mock-ctx"]
assert chat and all(r["num_ctx"] == 3072 for r in chat), chat
assert len(unl) >= 1 + (len(chat) - 1) // 2, (len(chat), len(unl))
PYEOF
  T0=$(date +%s); "$DL" deep-scan --para "$DEMO" --vault "$VAULT" --endpoint "$MOCK" --chat-model mock-thinker --no-ocr >"$WORK/deep-mock2.log" 2>&1; T1=$(date +%s)
  grep "cached [1-9]" "$WORK/deep-mock2.log" >/dev/null && pass "second scan served from the SHA-256 cache ($((T1 - T0)) s)" || fail "cache not used"
  : >"$WORK/mock.empty"
  "$DL" deep-scan --para "$DEMO" --vault "$VAULT" --endpoint "$MOCK" --chat-model mock-empty --no-ocr --strict-model >"$WORK/deep-empty.log" 2>&1; RC=$?
  if [ "$RC" -eq 3 ] && grep "^WARNING:.*NO usable proposals" "$WORK/deep-empty.log" >/dev/null; then
    pass "a model with zero proposals is a visible WARNING and --strict-model fails (exit 3), not a quiet rules PASS"
  else fail "zero-proposal model was not flagged (exit $RC)"; fi
  rm -f "$WORK/mock.empty"
else
  tail -3 "$WORK/deep-mock.log"; fail "deep scan against the mock failed"
fi
# ---------------------------------------------------------------- T. 1.3 tidy (structure kept)
step "T. tidy: structure kept, bad names only, dates only as a suffix"
TIDY="$WORK/tidy"
"$DPY" - "$TIDY" <<'PYEOF'
import sys
from pathlib import Path
root = Path(sys.argv[1])
files = {
    "Projects Alpha/2024-03-01 Kickoff Notes.md": "fictional kickoff",
    "Projects Alpha/Harbour Map (1).txt": "fictional harbour map",
    "Projects Alpha/Good Name.txt": "a good name stays",
    "Projects Alpha/IMG_1234.JPG": "not really a jpeg",
    "Projects Alpha/Old/lantern-backup.txt": "same lantern bytes",
    "Reference/lantern.txt": "same lantern bytes",
    "Reference/Report  draft.md": "a fictional draft",
    "Reference/Thumbs.db": "junk",
    "2023-05-02 Trip Photos/beach.txt": "sand",
    "Reference/scan0001.txt": "A fictional survey of the harbour lanterns and the wombat garden, for the titles check.",
    "Reference/scan0002.txt": "Another fictional survey: compost bins, orchard paths and a quarterly ledger of seeds.",
}
for rel, text in files.items():
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
(root / "Empty Folder").mkdir()
PYEOF
TSNAP0=$(snap "$TIDY")
dirs_now() { (cd "$TIDY" && find . -mindepth 1 -type d ! -path './.dirlume*' | LC_ALL=C sort | tr '\n' '|'); }
TDIRS0=$(dirs_now)
if "$DL" tidy "$TIDY" --list >"$WORK/tidy.log" 2>&1; then
  sed -n '2,4p' "$WORK/tidy.log" | sed 's/^/  | /'
  grep "Kickoff Notes 2024-03-01.md" "$WORK/tidy.log" >/dev/null && pass "leading date moved to a suffix, casing kept" || fail "leading date not moved"
  grep "Projects Alpha/Harbour Map.txt" "$WORK/tidy.log" >/dev/null && pass "copy marker ' (1)' removed (the clean name was free)" || fail "copy marker"
  grep "Trip Photos 2023-05-02" "$WORK/tidy.log" >/dev/null && pass "folder names follow the same policy" || fail "folder rename"
  grep "_Duplicates/Projects Alpha/Old/lantern-backup.txt" "$WORK/tidy.log" >/dev/null && pass "identical copy (by content) goes to _Duplicates (default: moved, never deleted)" || fail "identical copy"
  if grep "Good Name.txt" "$WORK/tidy.log" >/dev/null || grep "Reference/lantern.txt ->" "$WORK/tidy.log" >/dev/null; then fail "a good name was proposed"; else pass "good names left alone"; fi
  grep "Empty Folder" "$WORK/tidy.log" >/dev/null && grep "Thumbs.db" "$WORK/tidy.log" >/dev/null && grep "IMG_1234.JPG" "$WORK/tidy.log" >/dev/null \
    && pass "empty folder, junk and camera name listed only" || fail "report lists"
  if grep -E -- "-> (00|01|02|03|04) " "$WORK/tidy.log" >/dev/null; then fail "PARA folders proposed"; else pass "no PARA folders (structure kept)"; fi
else sed 's/^/  | /' "$WORK/tidy.log"; fail "tidy failed"; fi
"$DL" review "$TIDY" --accept-all >/dev/null 2>&1
THASH=$("$DL" plan-hash "$TIDY" 2>/dev/null)
[ ${#THASH} -eq 64 ] && pass "tidy plan hash $THASH" || fail "tidy plan hash"
"$DL" apply-plan "$TIDY" --hash "$THASH" --dry-run >/dev/null 2>&1 && [ "$(snap "$TIDY")" = "$TSNAP0" ] \
  && pass "tidy dry run changed nothing" || fail "tidy dry run"
if "$DL" apply-plan "$TIDY" --hash "$THASH" -y >"$WORK/tidy-apply.log" 2>&1; then
  [ -f "$TIDY/Projects Alpha/Kickoff Notes 2024-03-01.md" ] && [ -f "$TIDY/_Duplicates/Projects Alpha/Old/lantern-backup.txt" ] \
    && [ -d "$TIDY/Trip Photos 2023-05-02" ] && pass "tidy applied in place (journaled)" || fail "tidy result on disk"
  N=$("$DPY" -c 'import sys,pathlib; print(sum(1 for p in pathlib.Path(sys.argv[1]).rglob("*") if p.is_file() and ".dirlume" not in p.parts))' "$TIDY")
  [ "$N" = "11" ] && pass "no file deleted ($N files)" || fail "file count changed ($N)"
  "$DL" tidy "$TIDY" --json >"$WORK/tidy2.json" 2>/dev/null
  "$DPY" -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["items"] == 0 else 1)' "$WORK/tidy2.json" \
    && pass "second tidy proposes nothing (idempotent)" || fail "second tidy still proposes changes"
  "$DL" undo "$TIDY" >/dev/null 2>&1 && [ "$(snap "$TIDY")" = "$TSNAP0" ] && [ "$(dirs_now)" = "$TDIRS0" ] \
    && pass "undo restored the tidy tree byte-for-byte" || fail "tidy undo"
else sed 's/^/  | /' "$WORK/tidy-apply.log"; fail "tidy apply"; fi
"$DL" deep-scan "$TIDY" --rules-only >/dev/null 2>&1; RC=$?
[ "$RC" -eq 2 ] && pass "deep scan (PARA) is opt-in: without --para it refuses (exit 2)" || fail "deep-scan without --para ran (exit $RC)"
if "$DL" tidy "$TIDY" --titles --chat-model x --endpoint https://api.x.ai/v1 >"$WORK/tidy-cloud.log" 2>&1; then fail "tidy accepted a cloud model"
else grep "local-only" "$WORK/tidy-cloud.log" >/dev/null && pass "tidy titles refuse a cloud endpoint" || fail "tidy cloud refusal message"; fi
rm -rf "$TIDY/.dirlume"
if "$DL" tidy "$TIDY" --titles --chat-model mock-titler --endpoint "$MOCK" --list >"$WORK/tidy-titles.log" 2>&1 \
   && grep "Fictional Survey Notes.txt" "$WORK/tidy-titles.log" >/dev/null; then
  pass "local model titles for scanner names (optional helper)"
else sed -n '1,6p' "$WORK/tidy-titles.log" | sed 's/^/  | /'; fail "tidy titles with the mock model"; fi

# ---------------------------------------------------------------- S. 1.3 swap protection
step "S. swap protection (protects Apple Silicon SSD from wear)"
"$DL" swap-protection status >"$WORK/swap.log" 2>&1
grep "Swap protection: ON" "$WORK/swap.log" >/dev/null && grep "+512 MB" "$WORK/swap.log" >/dev/null && grep "+1024 MB" "$WORK/swap.log" >/dev/null \
  && pass "on by default: recycle at +512 MB, stop at +1024 MB used swap" || fail "swap protection default"
rm -rf "$TIDY/.dirlume" "$XDG_CACHE_HOME/dirlume"
printf '100' >"$WORK/swap.sim"; : >"$WORK/swap.grow"
DIRLUME_SWAP_SIM="$WORK/swap.sim" "$DL" tidy "$TIDY" --titles --chat-model mock-titler --endpoint "$MOCK" >"$WORK/swap-stop.log" 2>&1; RC=$?
rm -f "$WORK/swap.grow"
if [ "$RC" -eq 4 ] && [ ! -e "$TIDY/.dirlume/review/plan.json" ] && grep -i "swap protection" "$WORK/swap-stop.log" >/dev/null; then
  pass "simulated swap growth stops a model run: exit 4, nothing partial written"
else sed -n '1,6p' "$WORK/swap-stop.log" | sed 's/^/  | /'; fail "swap stop (exit $RC)"; fi
if "$DL" tidy "$TIDY" --titles --chat-model mock-titler --endpoint "$MOCK" >/dev/null 2>&1 && [ -e "$TIDY/.dirlume/review/plan.json" ]; then
  pass "re-run after the stop completes (answers so far cached)"
else fail "re-run after a swap stop"; fi
# 1.6.2: a model the server does not have is never pulled: the run falls back (here: none installed -> rules only)
: >"$WORK/mock-calls.jsonl"
"$DL" tidy "$TIDY" --titles --chat-model missing-model:1b --endpoint "$MOCK" --list >"$WORK/tidy-missing.log" 2>&1
if grep "never pulled" "$WORK/tidy-missing.log" >/dev/null && ! grep '"/api/pull"' "$WORK/mock-calls.jsonl" >/dev/null \
   && ! grep '"missing-model:1b"' "$WORK/mock-calls.jsonl" >/dev/null; then
  pass "missing model: checked via /api/tags, never requested or pulled, rules only (with a visible note)"
else fail "missing model was requested or pulled"; fi
"$DL" swap-protection off >"$WORK/swap-off.log" 2>&1
grep "WARNING" "$WORK/swap-off.log" >/dev/null && pass "turning it off prints a visible warning" || fail "no warning when off"
"$DL" swap-protection on >/dev/null 2>&1

# ---------------------------------------------------------------- N. 1.4 naming style (Title-Version-Date)
step "N. naming: original casing, date only as a suffix, Title-Version-Date"
NAM="$WORK/naming"
"$DPY" - "$NAM" <<'PYEOF'
import sys
from pathlib import Path
root = Path(sys.argv[1])
for rel in ("Docs/Field Report 2024-03-01 v2.txt", "Docs/budget_2023-11_rev3.txt", "Docs/Field Guide v2 2024-03-01.txt",
            "Docs/iPhone Setup Notes.txt", "Docs/HAM-radio-log-2024-05.txt", "Docs/My_Report.txt", "Docs/2024-07-04 BBQ plan.txt"):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text("synthetic " + rel)
PYEOF
if "$DL" tidy "$NAM" --list >"$WORK/naming.log" 2>&1; then
  grep "Field Report v2 2024-03-01.txt" "$WORK/naming.log" >/dev/null && pass "version moved before the date suffix (Title-Version-Date)" || fail "version/date order"
  grep "budget_rev3_2023-11.txt" "$WORK/naming.log" >/dev/null && pass "underscore style and lower-case casing kept" || fail "separator/casing kept"
  grep "BBQ plan 2024-07-04.txt" "$WORK/naming.log" >/dev/null && pass "leading date becomes a suffix" || fail "leading date"
  if grep -E "(Field Guide v2 2024-03-01|iPhone Setup Notes|HAM-radio-log-2024-05|My_Report)\.txt ->" "$WORK/naming.log" >/dev/null; then
    fail "a good name was proposed"; else pass "good names untouched (incl. iPhone / HAM casing, dash and underscore styles)"; fi
else sed 's/^/  | /' "$WORK/naming.log"; fail "naming tidy failed"; fi

# ---------------------------------------------------------------- P. 1.4 partitioning (small, resumable parts)
step "P. partitioning: small reviewable parts, resumable"
PRT="$WORK/parts"
"$DPY" - "$PRT" <<'PYEOF'
import sys
from pathlib import Path
root = Path(sys.argv[1])
def w(rel, t):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(t)
for i in range(320): w(f"Library/Novel {i:04d}.txt", f"synthetic novel {i}")
for i in range(90): w(f"Library/Poetry/Poem {i:03d}.txt", f"synthetic poem {i}")
for i in range(60): w(f"Radio/Antenna {i:03d}.txt", f"synthetic antenna {i}")
for i in range(40): w(f"Tips/Tip {i:03d}.txt", f"synthetic tip {i}")
w("Library/Novel 0007 copy.txt", "synthetic novel 7")
w("Radio/2024-02-02 Contest Log.txt", "synthetic log")
w("Tips/Tip 001 (1).txt", "synthetic tip 1 variant")
w("loose notes.txt", "synthetic loose")
PYEOF
PSNAP0=$(snap "$PRT")
if "$DL" partition "$PRT" --by both --max-files 120 >"$WORK/part.log" 2>&1; then
  NP=$(grep -c -E '^ +(p[0-9]+|dupes|final) ' "$WORK/part.log")
  sed -n '1p' "$WORK/part.log" | sed 's/^/  | /'
  [ "$NP" -ge 6 ] && pass "$NP parts at most 120 files each" || fail "partition built $NP parts"
  [ "$(grep -E '^ +(p[0-9]+|dupes|final) ' "$WORK/part.log" | head -1 | awk '{print $1}')" = "dupes" ] \
    && [ "$(grep -E '^ +(p[0-9]+|dupes|final) ' "$WORK/part.log" | tail -1 | awk '{print $1}')" = "final" ] \
    && pass "first part: duplicates across the whole folder; last part: names of split folders" || fail "dupes/final order"
  "$DPY" - "$PRT" <<'PYEOF' && pass "every slice ≤ 120 files, every file in exactly one part" || fail "part sizes / coverage"
import json, sys
from pathlib import Path
d = json.loads((Path(sys.argv[1]) / ".dirlume" / "partitions.json").read_text())
seen = {}
for p in d["parts"]:
    if p["kind"] in ("dupes", "final"):
        continue
    assert p["count"] <= 120, p["count"]
    if p["files"] is not None:
        for f in p["files"]:
            assert f not in seen, f
            seen[f] = p["id"]
PYEOF
else sed 's/^/  | /' "$WORK/part.log"; fail "partition failed"; fi
run_part() {   # tidy the next part; accept, hash and apply it when it proposes anything
  "$DL" tidy "$PRT" --part next --json >"$WORK/part-tidy.json" 2>"$WORK/part-tidy.err" || return 1
  N=$("$DPY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["items"])' "$WORK/part-tidy.json") || return 1
  if [ "$N" -gt 0 ]; then
    "$DL" review "$PRT" --accept-all >/dev/null 2>&1 || return 1
    H=$("$DL" plan-hash "$PRT" 2>/dev/null)
    "$DL" apply-plan "$PRT" --hash "$H" -y >/dev/null 2>&1 || return 1
  fi
  return 0
}
pfinished() { "$DL" partition "$PRT" --json 2>/dev/null | "$DPY" -c 'import json,sys; print(json.load(sys.stdin)["progress"]["finished"])'; }
PTOTAL=$("$DL" partition "$PRT" --json 2>/dev/null | "$DPY" -c 'import json,sys; print(json.load(sys.stdin)["progress"]["total"])')
run_part && run_part && [ "$(pfinished)" = "2" ] && pass "two parts done; progress saved (2 of $PTOTAL)" || fail "first parts"
# an interrupted scan (Esc / swap stop) leaves its part pending; a new process resumes with the next unfinished part
I=0; OK=1
while [ "$I" -lt 40 ] && [ "$(pfinished)" != "$PTOTAL" ]; do run_part || { OK=0; break; }; I=$((I + 1)); done
[ "$OK" = "1" ] && [ "$(pfinished)" = "$PTOTAL" ] && pass "resumed in new processes until every part finished ($PTOTAL parts)" || fail "resume ($(pfinished) of $PTOTAL)"
NF=$("$DPY" -c 'import sys,pathlib; print(sum(1 for p in pathlib.Path(sys.argv[1]).rglob("*") if p.is_file() and ".dirlume" not in p.parts))' "$PRT")
[ "$NF" = "514" ] && pass "no file lost across the parts ($NF files)" || fail "file count after parts ($NF)"
[ -f "$PRT/_Duplicates/Library/Novel 0007 copy.txt" ] && [ -f "$PRT/Radio/Contest Log 2024-02-02.txt" ] \
  && pass "duplicate across the folder moved aside; bad name fixed inside its part" || fail "part results on disk"
"$DL" tidy "$PRT" --json >"$WORK/part-again.json" 2>/dev/null
"$DPY" -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["items"] == 0 else 1)' "$WORK/part-again.json" \
  && pass "a whole-folder tidy afterwards proposes nothing (idempotent)" || fail "whole tidy after parts still proposes"
"$DL" undo "$PRT" >/dev/null 2>&1
[ "$(pfinished)" = "$((PTOTAL - 1))" ] && pass "undo of a part's apply sets that part back to pending" || fail "undo did not reopen the part"
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do "$DL" undo "$PRT" >/dev/null 2>&1 || break; done
[ "$(snap "$PRT")" = "$PSNAP0" ] && pass "undo of every part restored the tree byte-for-byte" || fail "undo of all parts"

# ---------------------------------------------------------------- E. 1.4 stray suggestions with a local embedding model
step "E. stray files: local AI (embeddings) into EXISTING sibling folders"
STR="$WORK/stray"
"$DPY" - "$STR" <<'PYEOF'
import sys
from pathlib import Path
root = Path(sys.argv[1])
def w(rel, t):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(t)
for i in range(6): w(f"Radio/Antenna build {i}.txt", f"antenna dipole radio coax antenna, build {i}")
for i in range(6): w(f"Kitchen/Recipe {i}.txt", f"recipe cake flour oven recipe number {i}")
w("Kitchen/Weekend project.txt", "antenna dipole radio coax mast for the weekend")
w("Field notes.txt", "dipole antenna radio notes from the field day")
w("Groceries.txt", "flour sugar eggs")
PYEOF
"$DL" tidy "$STR" --json >"$WORK/stray-off.json" 2>/dev/null
"$DPY" -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["stray"] == 0 else 1)' "$WORK/stray-off.json" \
  && pass "stray suggestions are off by default" || fail "stray ran without being asked"
if "$DL" tidy "$STR" --stray --stray-method embed --embed-model mock-embed-kw --endpoint "$MOCK" --list >"$WORK/stray.log" 2>&1; then
  grep "Kitchen/Weekend project.txt -> Radio/Weekend project.txt" "$WORK/stray.log" >/dev/null && grep "Field notes.txt -> Radio/Field notes.txt" "$WORK/stray.log" >/dev/null \
    && pass "outliers proposed into the existing sibling folder" || { sed -n '1,12p' "$WORK/stray.log" | sed 's/^/  | /'; fail "stray proposals"; }
  grep "content is closest to 'Radio' (similarity" "$WORK/stray.log" >/dev/null && pass "each suggestion has a reason and a confidence" || fail "stray reason"
  if grep -E "(Groceries|Recipe [0-9]|Antenna build [0-9])\.txt -> " "$WORK/stray.log" >/dev/null; then fail "a file that fits was proposed"; else pass "files that fit (or score below the threshold) stay"; fi
  grep "\-> [^ ]*Inbox\|-> 0[0-4] " "$WORK/stray.log" >/dev/null && fail "a new folder was proposed" || pass "only existing folders are targets"
else sed 's/^/  | /' "$WORK/stray.log"; fail "stray with embeddings failed"; fi
"$DL" tidy "$STR" --stray --stray-method embed --embed-model x --endpoint https://api.x.ai/v1 >"$WORK/stray-cloud.log" 2>&1 \
  && fail "stray accepted a cloud endpoint" || { grep "local-only" "$WORK/stray-cloud.log" >/dev/null && pass "stray embeddings refuse a cloud endpoint" || fail "stray cloud message"; }
rm -rf "$STR/.dirlume" "$XDG_CACHE_HOME/dirlume"
printf '100' >"$WORK/swap.sim"; : >"$WORK/swap.grow"
DIRLUME_SWAP_SIM="$WORK/swap.sim" "$DL" tidy "$STR" --stray --stray-method embed --embed-model mock-embed-kw --endpoint "$MOCK" >"$WORK/stray-stop.log" 2>&1; RC=$?
rm -f "$WORK/swap.grow"
[ "$RC" -eq 4 ] && [ ! -e "$STR/.dirlume/review/plan.json" ] && pass "swap protection guards the embedding pass (exit 4, no plan written)" \
  || { sed -n '1,4p' "$WORK/stray-stop.log" | sed 's/^/  | /'; fail "stray swap stop (exit $RC)"; }

# ---------------------------------------------------------------- Q. 1.4 quiet PDF / font warnings
step "Q. PDF/pypdf/fontTools warnings go to a log file, not the terminal"
QP="$WORK/quiet"
"$DPY" - "$QP" <<'PYEOF'
import sys
from pathlib import Path
root = Path(sys.argv[1]); (root / "Docs").mkdir(parents=True)
body = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        b"4 0 obj<</Length 44>>stream\nBT /F1 12 Tf 10 10 Td (Synthetic text) Tj ET\nendstream endobj\n"
        b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Bogus/Encoding/Nope>>endobj\nxref\n0 6\n0000000000 65535 f \n"
        + b"0000000999 00000 n \n" * 5 + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n9999\n%%EOF\n")
for i in range(5):
    (root / "Docs" / f"scan{i:04d}.pdf").write_bytes(body.replace(b"Synthetic text", b"Synthetic text %d" % i))
PYEOF
rm -f "$XDG_CACHE_HOME/dirlume/extract-warnings.log"
"$DL" deep-scan --para "$QP" --rules-only --no-ocr >"$WORK/quiet.out" 2>"$WORK/quiet.err"
if grep -iE "startxref|pypdf|fonttools|not implemented" "$WORK/quiet.out" "$WORK/quiet.err" >/dev/null; then fail "library warnings reached the terminal"
else pass "no PDF/font library warning on the terminal"; fi
[ -s "$XDG_CACHE_HOME/dirlume/extract-warnings.log" ] && pass "they are in the log file ($(wc -l <"$XDG_CACHE_HOME/dirlume/extract-warnings.log" | tr -d ' ') lines)" \
  || fail "warnings log missing"
grep "extraction warnings:" "$WORK/quiet.out" >/dev/null && pass "the summary shows only their count and the log path" || fail "summary count line"

# ---------------------------------------------------------------- I. 1.5 identical files by content
step "I. identical files: by content, never by name; consolidate / Trash / PERMANENT delete"
IDT="$WORK/identical"
mk_ident() {
"$DPY" - "$1" <<'PYEOF'
import os, sys
from pathlib import Path
root = Path(sys.argv[1])
def w(rel, data, age=0):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    if age:
        t = 1700000000 - age; os.utime(p, (t, t))
    return p
w("Letters/Harbour Report.txt", "synthetic lantern harbour bytes", 100)
w("Letters/Old/Harbour Report (1).txt", "synthetic lantern harbour bytes", 900)       # renamed + nested copy
w("Archive/x/y/unrelated name.txt", "synthetic lantern harbour bytes", 50)           # triplicate
for i in range(30):
    w(f"Alpha/Note {i:03d}.txt", f"synthetic alpha {i}")
    w(f"Beta/Item {i:03d}.txt", f"synthetic beta {i}")
w("Beta/Alpha note copy.txt", "synthetic alpha 7")                                   # a copy in another partition part
w("Sizes/A.txt", "abcdefghij"); w("Sizes/B.txt", "abcdefghiJ")                       # same size, different bytes
big = bytearray(b"z" * 300000); w("Sizes/big1.bin", bytes(big)); big[150000] = 0x79; w("Sizes/big2.bin", bytes(big))
w("Empty/zero one.txt", b""); w("Empty/zero two.txt", b"")                           # zero-byte: listed, never copies
w("Cloud/.Report.pdf.icloud", "synthetic stub")                                       # placeholder: never read
a = w("Links/linked.txt", "synthetic hard link bytes"); os.link(a, root / "Links/linked again.txt")
(root / "Links/sym.txt").symlink_to(a)
w("Tool/pyproject.toml", "[project]\nname = 'synthetic'\n"); w("Tool/docs/manual.txt", "synthetic manual bytes")
w("Loose/manual.txt", "synthetic manual bytes")                                       # keeper = the project copy
w("Repo/.git/HEAD", "ref"); w("Repo/x.txt", "synthetic only in projects"); w("Tool/y.txt", "synthetic only in projects")
PYEOF
}
jget() { "$DPY" -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }
nfiles() { "$DPY" -c 'import sys,pathlib; print(sum(1 for p in pathlib.Path(sys.argv[1]).rglob("*") if p.is_file() and not p.is_symlink() and ".dirlume" not in p.parts))' "$1"; }
swap_mb() { if command -v sysctl >/dev/null 2>&1 && sysctl -n vm.swapusage >/dev/null 2>&1; then sysctl -n vm.swapusage | sed 's/.*used = \([0-9.]*\)M.*/\1/'; else echo "n/a"; fi; }
SW0=$(swap_mb)
mk_ident "$IDT"
ISNAP0=$(snap "$IDT"); IN0=$(nfiles "$IDT")
if "$DL" tidy "$IDT" --json >"$WORK/ident.json" 2>"$WORK/ident.err"; then
  G=$(jget "$WORK/ident.json" identical_groups); X=$(jget "$WORK/ident.json" identical_extras)
  echo "  | groups $G · extra copies $X · bytes $(jget "$WORK/ident.json" identical_bytes) · report-only $(jget "$WORK/ident.json" identical_report_only)"
  [ "$G" = "3" ] && [ "$X" = "4" ] && pass "3 groups, 4 extra copies (renamed, nested, triplicate, cross-part, project keeper)" || fail "groups $G / extras $X (want 3 / 4)"
  [ "$(jget "$WORK/ident.json" identical_report_only)" = "1" ] && pass "a group with every copy inside project folders is report-only" || fail "report-only project group"
  [ "$(jget "$WORK/ident.json" zero_byte)" = "2" ] && pass "zero-byte files listed, not treated as copies" || fail "zero-byte"
  [ "$(jget "$WORK/ident.json" hardlinks)" = "2" ] && [ "$(jget "$WORK/ident.json" symlinks)" = "1" ] && [ "$(jget "$WORK/ident.json" placeholders)" = "1" ] \
    && pass "hard links, symlinks and the iCloud placeholder skipped and counted" || fail "skip counts"
  [ "$(jget "$WORK/ident.json" identical_mode)" = "consolidate" ] && pass "consolidate is the default mode" || fail "default mode"
else sed 's/^/  | /' "$WORK/ident.err"; fail "identical tidy failed"; fi
"$DL" tidy "$IDT" --list >"$WORK/ident.list" 2>&1
grep "Letters/Old/Harbour Report (1).txt -> _Duplicates/Letters/Old/Harbour Report (1).txt" "$WORK/ident.list" >/dev/null \
  && pass "extra copy mirrored into _Duplicates/<old folder>" || fail "_Duplicates target"
grep "keeper Letters/Harbour Report.txt" "$WORK/ident.list" >/dev/null && pass "keeper rule: the clean, shallow name stays (reason shown)" || fail "keeper rule"
if grep -E "^t[0-9]+ +[a-z]+ +[a-z]+ +(Tool|Repo)/" "$WORK/ident.list" >/dev/null; then fail "a file inside a project folder was proposed"; else pass "project folder files never move"; fi
grep "identical Sizes/" "$WORK/ident.list" >/dev/null && fail "same size, different content proposed" || pass "same size / same head+tail but different bytes: not identical"
"$DL" review "$IDT" --accept-all >/dev/null 2>&1; HC=$("$DL" plan-hash "$IDT" 2>/dev/null)
if "$DL" apply-plan "$IDT" --hash "$HC" -y >"$WORK/ident-apply.log" 2>&1; then
  [ "$(nfiles "$IDT")" = "$IN0" ] && [ -f "$IDT/_Duplicates/Beta/Alpha note copy.txt" ] && pass "consolidated; no file lost ($IN0 files)" || fail "consolidate result"
  "$DL" tidy "$IDT" --json >"$WORK/ident2.json" 2>/dev/null
  [ "$(jget "$WORK/ident2.json" items)" = "0" ] && pass "second run proposes 0 (_Duplicates is excluded)" || fail "second run proposes $(jget "$WORK/ident2.json" items)"
  "$DL" undo "$IDT" >/dev/null 2>&1 && [ "$(snap "$IDT")" = "$ISNAP0" ] && [ ! -e "$IDT/_Duplicates" ] && pass "undo restored the tree byte-for-byte" || fail "consolidate undo"
else sed 's/^/  | /' "$WORK/ident-apply.log"; fail "consolidate apply"; fi
# delete to the Trash (here a private folder via DIRLUME_TRASH_DIR, same volume; on a Mac without it: the real Trash)
TRB="$WORK/trashbin"; mkdir -p "$TRB"
DIRLUME_TRASH_DIR="$TRB" "$DL" tidy "$IDT" --delete-identical --json >"$WORK/ident-t.json" 2>/dev/null
[ "$(jget "$WORK/ident-t.json" trash)" = "4" ] && pass "--delete-identical = Trash mode for this run (4 copies)" || fail "trash mode items"
"$DL" review "$IDT" --accept-all >/dev/null 2>&1; HT=$("$DL" plan-hash "$IDT" 2>/dev/null)
[ "$HT" != "$HC" ] && pass "the plan hash covers the mode (consolidate and Trash plans differ)" || fail "hash does not cover the mode"
"$DL" apply-plan "$IDT" --hash "$HT" --dry-run 2>&1 | grep "to the Trash" >/dev/null && pass "dry run and warning name the Trash" || fail "trash warning"
if DIRLUME_TRASH_DIR="$TRB" "$DL" apply-plan "$IDT" --hash "$HT" -y >"$WORK/ident-t.log" 2>&1; then
  [ "$(find "$TRB" -type f | wc -l | tr -d ' ')" = "4" ] && grep "trashed 4" "$WORK/ident-t.log" >/dev/null && pass "4 copies in the Trash (journaled)" || fail "trash count"
  ls "$IDT/.dirlume/identical/"deleted-*.csv >/dev/null 2>&1 && pass "manifest (CSV + JSON) written in .dirlume/identical" || fail "manifest"
  "$DL" undo "$IDT" >"$WORK/ident-tu.log" 2>&1 && grep "Restored 4 identical copies from the Trash" "$WORK/ident-tu.log" >/dev/null && [ "$(snap "$IDT")" = "$ISNAP0" ] \
    && pass "undo restored every copy from the Trash byte-for-byte" || fail "undo from the Trash"
else sed 's/^/  | /' "$WORK/ident-t.log"; fail "trash apply"; fi
# re-verify: the keeper changes after review -> its copies are skipped, nothing deleted
DIRLUME_TRASH_DIR="$TRB" "$DL" tidy "$IDT" --delete-identical >/dev/null 2>&1
"$DL" review "$IDT" --accept-all >/dev/null 2>&1; HR=$("$DL" plan-hash "$IDT" 2>/dev/null)
printf 'changed keeper' >"$IDT/Letters/Harbour Report.txt"
DIRLUME_TRASH_DIR="$TRB" "$DL" apply-plan "$IDT" --hash "$HR" -y >"$WORK/ident-r.log" 2>&1
grep "skipped after re-verify 2" "$WORK/ident-r.log" >/dev/null && [ -f "$IDT/Letters/Old/Harbour Report (1).txt" ] \
  && pass "re-verify right before each delete: changed keeper -> its 2 copies skipped" || fail "re-verify skip"
"$DL" undo "$IDT" >/dev/null 2>&1; printf 'synthetic lantern harbour bytes' >"$IDT/Letters/Harbour Report.txt"
# PERMANENT delete: on a fresh synthetic copy only
PRM="$WORK/identical-permanent"; mk_ident "$PRM"; PN0=$(nfiles "$PRM")
"$DL" tidy "$PRM" --delete-identical=permanent >"$WORK/ident-p0.log" 2>&1
grep "PERMANENTLY DELETED (no undo)" "$WORK/ident-p0.log" >/dev/null && pass "permanent mode is a separate opt-in with a red warning" || fail "permanent warning"
"$DL" review "$PRM" --accept-all >/dev/null 2>&1; HP=$("$DL" plan-hash "$PRM" 2>/dev/null)
PS0=$(snap "$PRM")
"$DL" apply-plan "$PRM" --hash "$HP" -y >/dev/null 2>&1; RC1=$?
"$DL" apply-plan "$PRM" --hash "$HP" --confirm "PERMANENTLY DELETE 3 FILES" >/dev/null 2>&1; RC2=$?
[ "$RC1" -ne 0 ] && [ "$RC2" -ne 0 ] && [ "$(snap "$PRM")" = "$PS0" ] && pass "no / wrong typed confirmation refused; nothing changed" || fail "confirmation refusal"
if "$DL" apply-plan "$PRM" --hash "$HP" --confirm "PERMANENTLY DELETE 4 FILES" >"$WORK/ident-p.log" 2>&1; then
  [ "$(nfiles "$PRM")" = "$((PN0 - 4))" ] && grep "permanently deleted 4" "$WORK/ident-p.log" >/dev/null && pass "exact confirmation: 4 copies permanently deleted, keepers kept" || fail "permanent result"
  "$DPY" - "$PRM" <<'PYEOF' && pass "journal + manifest hold path, size and SHA-256 of each deleted copy" || fail "permanent journal/manifest"
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
j = sorted((root / ".dirlume" / "journal").glob("journal-*.jsonl"))[-1]
rows = [json.loads(x) for x in j.read_text().splitlines() if x.strip()]
dl = [r for r in rows if r.get("kind") == "delete"]
assert len(dl) == 4 and all(r["src"] and r["size"] > 0 and len(r["sha256"]) == 64 for r in dl), dl
m = json.loads(sorted((root / ".dirlume" / "identical").glob("deleted-*.json"))[-1].read_text())["rows"]
assert len(m) == 4 and all(r["result"] == "deleted" for r in m)
PYEOF
  "$DL" undo "$PRM" 2>&1 | grep "UNDO IMPOSSIBLE for 4" >/dev/null && pass "undo reports that it is impossible for permanently deleted copies" || fail "undo-impossible message"
else sed 's/^/  | /' "$WORK/ident-p.log"; fail "permanent apply"; fi
# partitions: the dupes part covers every group, even copies in different parts
rm -rf "$IDT/.dirlume"
"$DL" partition "$IDT" --by both --max-files 20 >/dev/null 2>&1
"$DL" tidy "$IDT" --part next --json >"$WORK/ident-part.json" 2>/dev/null
[ "$(jget "$WORK/ident-part.json" identical_groups)" = "3" ] && [ -f "$IDT/.dirlume/identical/index.json" ] \
  && pass "partition: the dupes part finds every group across parts (global index in .dirlume/identical)" || fail "dupes part groups"
if [ "$(uname -s)" = "Darwin" ]; then
  # the real macOS Trash (NSFileManager), one synthetic copy: sent, located, restored by undo
  RT="$WORK/realtrash"; rm -rf "$RT"; mkdir -p "$RT/A" "$RT/B"
  printf 'dirlume qualify real-trash probe %s\n' "$$" > "$RT/A/probe.txt"; cp "$RT/A/probe.txt" "$RT/B/probe (1).txt"
  env -u DIRLUME_TRASH_DIR "$DL" tidy "$RT" --delete-identical --no-files --no-folders >/dev/null 2>&1
  "$DL" review "$RT" --accept-all >/dev/null 2>&1
  RTH=$("$DL" plan-hash "$RT" 2>/dev/null | grep -oE '[0-9a-f]{64}' | tail -1)
  env -u DIRLUME_TRASH_DIR "$DL" apply-plan "$RT" --hash "$RTH" -y >"$WORK/realtrash.log" 2>&1
  if grep "trashed 1 " "$WORK/realtrash.log" >/dev/null && [ ! -e "$RT/B/probe (1).txt" ] && "$DPY" - "$RT" <<'PYEOF'
import glob, json, os, sys
rows = json.load(open(sorted(glob.glob(sys.argv[1] + "/.dirlume/identical/deleted-*.json"))[-1]))["rows"]
sys.exit(0 if len(rows) == 1 and rows[0]["result"] == "trashed" and "/.Trash" in rows[0]["location"] and os.path.exists(rows[0]["location"]) else 1)
PYEOF
  then pass "real macOS Trash: the copy is in the Trash at the journaled location"
  else fail "real macOS Trash: copy not trashed / location not journaled (see $WORK/realtrash.log)"; fi
  "$DL" undo "$RT" >"$WORK/realtrash-undo.log" 2>&1
  grep "Restored 1 identical" "$WORK/realtrash-undo.log" >/dev/null && cmp -s "$RT/A/probe.txt" "$RT/B/probe (1).txt" \
    && pass "real macOS Trash: undo put the copy back" || fail "real macOS Trash: undo did not restore the copy"
else
  skip "real macOS Trash round trip (not macOS; the Trash steps above used a test folder)"
fi
SW1=$(swap_mb)
echo "  | used swap (MB): before $SW0 · after $SW1 (hashing uses no models)"

kill "$MOCK_PID" 2>/dev/null; MOCK_PID=""

# ---------------------------------------------------------------- 5. OCR (optional)
step "5. OCR (tesseract)"
if [ "$HAVE_IMG" = "0" ]; then
  skip "OCR: no synthetic image (Pillow missing in the helper python)"
elif command -v tesseract >/dev/null 2>&1; then
  if "$DL" deep-scan --para "$DEMO" --rules-only >"$WORK/deep-ocr.log" 2>&1 && grep "OCR [1-9]" "$WORK/deep-ocr.log" >/dev/null; then
    pass "tesseract OCR read the synthetic receipt image"
  else fail "tesseract present but OCR produced nothing"; fi
else skip "tesseract not installed (optional: brew install tesseract poppler)"; fi

# ---------------------------------------------------------------- 6. real local Ollama (optional, timed)
step "6. local Ollama (timing)"
OLLAMA=${OLLAMA_URL:-http://127.0.0.1:11434}
TMIN=${DIRLUME_QUALIFY_TIMEOUT:-5}
case "$TMIN" in 1|3|5|10) ;; *) TMIN=5 ;; esac
TAGS=$(curl -s --max-time 3 "$OLLAMA/api/tags" 2>/dev/null || true)
if [ -n "$TAGS" ] && printf '%s' "$TAGS" | "$DPY" -c 'import json,sys; json.load(sys.stdin)' 2>/dev/null; then
  pick() { printf '%s' "$TAGS" | "$DPY" -c "import json,sys; n=[m['name'] for m in json.load(sys.stdin).get('models',[])]; w='$1'; print(next((x for x in n if x==w or x.startswith(w+':')), ''))"; }
  if [ -n "${DIRLUME_QUALIFY_CHAT:-}" ]; then CHAT=$(pick "$DIRLUME_QUALIFY_CHAT")
  else CHAT=$(OLLAMA_HOST="$OLLAMA" "$DL" models --json 2>/dev/null | "$DPY" -c 'import json,sys; d=json.load(sys.stdin); print(next((m["id"] for m in d["models"] if m.get("recommended") and m["server"]=="ollama"), ""))' 2>/dev/null)
  fi
  EMB=${DIRLUME_QUALIFY_EMBED:-}; [ -n "$EMB" ] && EMB=$(pick "$EMB")
  VIS=${DIRLUME_QUALIFY_VISION:-}; [ -n "$VIS" ] && VIS=$(pick "$VIS")
  if [ -n "$CHAT" ]; then
    T0=$(date +%s)
    "$DL" deep-scan --para "$DEMO" --vault "$VAULT" --endpoint "$OLLAMA" --chat-model "$CHAT" ${EMB:+--embed-model "$EMB"} ${VIS:+--vision-model "$VIS"} \
      --timeout "$TMIN" --strict-model >"$WORK/deep-real.log" 2>&1; RC=$?
    T1=$(date +%s); sed -n '1,6p' "$WORK/deep-real.log" | sed 's/^/  | /'
    if [ "$RC" -eq 0 ] && grep "model [1-9]" "$WORK/deep-real.log" >/dev/null; then
      if grep "^WARNING:" "$WORK/deep-real.log" >/dev/null; then warn "$CHAT answered only part of the demo tree in $((T1 - T0)) s (see WARNING above)"
      else pass "$CHAT proposed for the demo tree in $((T1 - T0)) s${EMB:+ (+ $EMB)}${VIS:+ (+ $VIS)} (timeout $TMIN min)"; fi
    elif [ "$RC" -eq 3 ]; then fail "$CHAT produced ZERO proposals in $((T1 - T0)) s — rules did everything (see WARNING above)"
    else tail -3 "$WORK/deep-real.log"; fail "deep scan with local Ollama failed"; fi
  else skip "Ollama reachable but no chat model chosen/fitting (set DIRLUME_QUALIFY_CHAT); nothing is pulled"; fi
  [ -z "${VIS:-}" ] && skip "no vision model configured (captions; set DIRLUME_QUALIFY_VISION to an installed one)"
else skip "no local Ollama at $OLLAMA"; fi

# ---------------------------------------------------------------- 6b. 1.2.2 memory: swap reading + real-model soak
step "6b. memory: used swap, runner RSS, soak"
if [ "$(uname -s)" = "Darwin" ]; then
  SW=$(sysctl vm.swapusage 2>/dev/null)
  USED=$("$DPY" -c 'import sys; from dirlume.memguard import parse_swapusage as p; v=p(sys.argv[1]); print("" if v is None else f"{v:.0f}")' "$SW" 2>/dev/null)
  if [ -n "$USED" ]; then pass "swap guard reads USED swap: $USED MB (not the reserved total) — $(printf '%s' "$SW" | sed 's/^vm.swapusage: //')"
  else fail "swap guard could not parse: $SW"; fi
else
  "$DPY" -c 'from dirlume.memguard import used_swap_mb; import sys; sys.exit(0 if used_swap_mb() is None else 1)' 2>/dev/null \
    && pass "swap guard is a clean no-op on $(uname -s)" || fail "swap guard acted on a non-macOS system"
fi
rss_now() { "$DPY" -c 'from dirlume.memguard import runner_rss_mb as r; v=r(); print(0 if v is None else int(v))' 2>/dev/null; }
swap_now() { "$DPY" -c 'from dirlume.memguard import used_swap_mb as u; v=u(); print(0 if v is None else int(v))' 2>/dev/null; }
SOAK=${DIRLUME_QUALIFY_SOAK:-60}
CTX=${DIRLUME_QUALIFY_CONTEXT:-2048}
case "$SOAK" in ''|*[!0-9]*) SOAK=60 ;; esac
if [ -n "${CHAT:-}" ] && [ "$SOAK" -gt 0 ]; then
  SOAKD="$WORK/soak"
  "$DPY" - "$SOAKD" "$SOAK" <<'PYEOF'
import random, sys
from pathlib import Path
root, n = Path(sys.argv[1]), int(sys.argv[2])
words = ("garden invoice lease recipe meeting notes river budget harbour violin quarterly lantern compost "
         "orchard ledger receipt syllabus warranty itinerary manual").split()
for i in range(n):
    rnd = random.Random(i)
    d = root / ("Topic-%d" % (i % 6)); d.mkdir(parents=True, exist_ok=True)
    (d / ("fictional-doc-%03d.txt" % i)).write_text(" ".join(rnd.choice(words) for _ in range(400)))
print(f"  {n} synthetic soak files")
PYEOF
  command -v ollama >/dev/null 2>&1 && ollama stop "$CHAT" >/dev/null 2>&1
  S0=$(swap_now)
  "$DL" deep-scan --para "$SOAKD" --endpoint "$OLLAMA" --chat-model "$CHAT" --no-ocr --timeout "$TMIN" --context "$CTX" >"$WORK/soak.log" 2>&1 &
  SPID=$!
  : >"$WORK/soak-samples.txt"
  while kill -0 "$SPID" 2>/dev/null; do printf '%s %s\n' "$(rss_now)" "$(swap_now)" >>"$WORK/soak-samples.txt"; sleep 5; done
  wait "$SPID"; SRC=$?
  sed -n '1,2p' "$WORK/soak.log" | sed 's/^/  | /'; grep -E '^(WARNING|passes|STOPPED)' "$WORK/soak.log" | sed 's/^/  | /'
  STATS=$("$DPY" - "$WORK/soak-samples.txt" "$S0" <<'PYEOF'
import sys
rows = [tuple(int(x) for x in l.split()) for l in open(sys.argv[1]) if len(l.split()) == 2]
s0 = int(sys.argv[2])
rss = [r for r, _ in rows if r > 0]
if not rss:
    print(len(rows), 0, 0, 0, max([s for _, s in rows] + [s0]) - s0); sys.exit()
third = max(1, len(rss) // 3)
print(len(rows), max(rss), max(rss[:third]), max(rss[-third:]), max([s for _, s in rows] + [s0]) - s0)
PYEOF
)
  set -- $STATS; NS=$1; RPEAK=$2; REARLY=$3; RLATE=$4; SGROW=$5
  echo "  soak: $NS samples · runner RSS peak ${RPEAK} MB (first third max ${REARLY}, last third max ${RLATE}) · used swap +${SGROW} MB · context $CTX"
  if [ "$SRC" -eq 4 ]; then fail "swap guard STOPPED the soak (exit 4): memory is still not flat on this machine"
  elif [ "$SRC" -ne 0 ]; then tail -3 "$WORK/soak.log"; fail "soak deep scan failed (exit $SRC)"
  elif ! grep "model [1-9]" "$WORK/soak.log" >/dev/null; then fail "soak: the chat model produced no proposals"
  elif [ "$RPEAK" -eq 0 ]; then warn "soak finished, but no llama-server/runner process was visible to ps (RSS not measured)"
  elif [ $((RLATE - REARLY)) -gt 1536 ] || [ "$SGROW" -gt 256 ]; then
    warn "soak: memory grew (runner last-first $((RLATE - REARLY)) MB, used swap +$SGROW MB) — paste this output"
  else pass "soak: runner memory flat (last-first third $((RLATE - REARLY)) MB) and used swap +$SGROW MB over $SOAK files"; fi
  command -v ollama >/dev/null 2>&1 && ollama stop "$CHAT" >/dev/null 2>&1
else skip "memory soak (needs a local Ollama chat model; DIRLUME_QUALIFY_SOAK=0 disables)"; fi

# ---------------------------------------------------------------- 7. review, plan hash, tamper refusal
step "7. review + plan hash"
"$DL" deep-scan --para "$DEMO" --vault "$VAULT" --rules-only --no-ocr >/dev/null 2>&1
"$DL" review "$DEMO" --accept-all --learn-rules >"$WORK/review.log" 2>&1 && pass "review: accept all + save decisions as rules" || fail "review failed"
HASH=$("$DL" plan-hash "$DEMO" --export "$WORK/plan.sha256" 2>/dev/null)
case "$HASH" in
  [0-9a-f]*) [ ${#HASH} -eq 64 ] && pass "plan hash $HASH" || fail "bad plan hash" ;;
  *) fail "no plan hash" ;;
esac
PLAN="$DEMO/.dirlume/review/plan.json"
cp "$PLAN" "$WORK/plan.bak"
"$DPY" - "$PLAN" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1])); d["items"][0]["dest"] = "../escape.txt"; json.dump(d, open(sys.argv[1], "w"))
PYEOF
if "$DL" apply-plan "$DEMO" --hash "$HASH" --dry-run >/dev/null 2>&1; then fail "tampered plan was accepted"; else pass "tampered plan refused"; fi
cp "$WORK/plan.bak" "$PLAN"
if "$DL" apply-plan "$DEMO" --hash "$(printf '%064d' 0)" --dry-run >/dev/null 2>&1; then fail "wrong hash accepted"; else pass "wrong hash refused"; fi

# ---------------------------------------------------------------- 8. dry-run apply, then apply + undo on the demo copy
step "8. apply"
if "$DL" apply-plan "$DEMO" --hash "$HASH" --dry-run >"$WORK/dry.log" 2>&1 && [ "$(snap)" = "$SNAP0" ]; then
  pass "dry-run apply: $(grep -c ' -> ' "$WORK/dry.log") moves listed, nothing changed"
else fail "dry-run apply"; fi
UDEST=$("$DPY" -c 'import json,sys; d=json.load(open(sys.argv[1])); print(next(i["dest"] for i in d["items"] if i.get("kind")=="unit" and i["src"].endswith("toy-app")))' "$PLAN" 2>/dev/null)
if "$DL" apply-plan "$DEMO" --hash "$HASH" -y >/dev/null 2>&1 && [ "$(snap)" != "$SNAP0" ]; then
  [ -n "$UDEST" ] && [ "$(snap "$DEMO/$UDEST")" = "$USNAP0" ] && pass "coding project moved as ONE folder, inside byte-for-byte identical" \
    || fail "project folder was not moved whole"
  if "$DL" undo "$DEMO" >/dev/null 2>&1 && [ "$(snap)" = "$SNAP0" ]; then pass "apply (journaled) then undo restored the demo tree byte-for-byte"
  else fail "undo did not restore the demo tree"; fi
else fail "apply failed"; fi

# ---------------------------------------------------------------- 9. approved hand-off (manual placement)
step "9. hand-off manifest + approved export"
EXP="$WORK/export-staging"
"$DL" handoff "$DEMO" --hash "$HASH" --vault "$VAULT" --files-dir "$WORK/files" --staging "$EXP" >"$WORK/ho.log" 2>&1
MH=$(sed -n 's/^manifest hash \([0-9a-f]\{64\}\)$/\1/p' "$WORK/ho.log")
sed -n '1,2p' "$WORK/ho.log" | sed 's/^/  | /'
if [ ${#MH} -eq 64 ] && [ ! -e "$EXP" ]; then pass "hashed manifest shown; nothing written before approval"; else fail "manifest step"; fi
if "$DL" handoff "$DEMO" --hash "$HASH" --vault "$VAULT" --files-dir "$WORK/files" --staging "$EXP" --approve deadbeefdeadbeef >/dev/null 2>&1; then
  fail "a wrong approval was accepted"; else pass "wrong approval refused"; fi
if "$DL" handoff "$DEMO" --hash "$HASH" --vault "$VAULT" --files-dir "$WORK/files" --staging "$EXP" --approve "$(printf '%.12s' "$MH")" >"$WORK/exp.log" 2>&1; then
  B=$(ls -d "$EXP"/dirlume-export-* 2>/dev/null | head -1)
  M=$("$DPY" -c 'import os,stat,sys; print(oct(stat.S_IMODE(os.stat(sys.argv[1]).st_mode)))' "$B" 2>/dev/null)
  [ -f "$B/PLACEMENT.md" ] && [ "$M" = "0o700" ] && pass "approved export: verified copies + PLACEMENT.md, batch mode 700" || fail "export layout"
  [ "$(snap "$VAULT")" = "$VSNAP0" ] && [ ! -e "$WORK/files" ] && pass "nothing written to the vault or the files folder" || fail "export wrote outside staging"
else sed 's/^/  | /' "$WORK/exp.log"; fail "approved export"; fi
[ "$(snap)" = "$SNAP0" ] && pass "demo sources unchanged after hand-off" || fail "sources changed"

# ---------------------------------------------------------------- 10. sb-para adapter (real CLI shape)
step "10. sb-para adapter: propose · list · apply N · pull · cleanup"
FAKE="$WORK/bin/sb-para"; mkdir -p "$WORK/bin"
# 1.3: the fake is a .py file started by a /bin/sh wrapper with the Python path quoted (paths with spaces work),
# its call log path comes from the environment, and $WORK/bin goes first on PATH so a real sb-para never answers.
cat >"$WORK/bin/fake_sb_para.py" <<'PYEOF'
import json, os, sys
cmd = sys.argv[1] if len(sys.argv) > 1 else ""
if cmd not in ("propose", "list", "apply", "pull", "cleanup"): sys.exit(64)
with open(os.environ["DIRLUME_QUALIFY_SBLOG"], "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "xai": "XAI_API_KEY" in os.environ, "remote": os.environ.get("SB_PARA_REMOTE", "")}) + "\n")
print("fake sb-para", cmd, "ok")
PYEOF
printf '#!/bin/sh\nexec "%s" "%s" "$@"\n' "$DPY" "$WORK/bin/fake_sb_para.py" >"$FAKE"
chmod 755 "$FAKE"
DIRLUME_QUALIFY_SBLOG="$WORK/sbpara-calls.jsonl"; export DIRLUME_QUALIFY_SBLOG
: >"$DIRLUME_QUALIFY_SBLOG"
REAL_SBP=$(command -v sb-para || true)
PATH="$WORK/bin:$PATH"; export PATH
sbrun() { "$DL" sb-para "$DEMO" "$@" --sb-para "$FAKE" --staging "$WORK/sb-staging"; }
if sbrun list >"$WORK/sb-list.log" 2>&1 && sbrun propose >>"$WORK/sb-list.log" 2>&1; then
  pass "list / propose run without approval (read-only)"
else sed -n '1,8p' "$WORK/sb-list.log" | sed 's/^/  | /'; fail "sb-para list/propose"; fi
if sbrun pull >/dev/null 2>&1; then fail "pull ran without approval"; else pass "pull refused without approval"; fi
sbrun apply 1 --hash "$HASH" --vault "$VAULT" --files-dir "$WORK/files" --approve "$(printf '%.12s' "$MH")" >/dev/null 2>&1 \
  && pass "apply 1 ran only with the manifest approval" || fail "approved apply"
if sbrun list --remote otherhost:/srv/x >/dev/null 2>&1; then fail "SSH remote accepted"; else pass "remote with ':' (SSH) refused by default"; fi
"$DPY" - "$WORK/sbpara-calls.jsonl" <<'PYEOF' && pass "argv = real subcommands only; no XAI key; local remote (no colon)" || fail "sb-para invocation (see the lines above)"
import json, os, sys
if not os.path.exists(sys.argv[1]) or not os.path.getsize(sys.argv[1]):
    print("  | the fake sb-para was never called (no call log)"); sys.exit(1)
rows = [json.loads(x) for x in open(sys.argv[1])]
assert [r["argv"] for r in rows] == [["list"], ["propose"], ["apply", "1"]], rows
assert not any(r["xai"] for r in rows) and all(r["remote"] and ":" not in r["remote"] for r in rows)
PYEOF
SBP=${SB_PARA:-$REAL_SBP}
if [ -n "$SBP" ]; then
  "$DL" sb-para "$DEMO" list --sb-para "$SBP" --staging "$WORK/sb-real" >"$WORK/sb-real.log" 2>&1 \
    && pass "real sb-para: read-only list ran ($(head -1 "$WORK/sb-real.log"))" || warn "real sb-para list returned non-zero (see its output)"
else skip "real sb-para not installed here (set SB_PARA=/path/to/sb-para; only 'list' is run)"; fi

# ---------------------------------------------------------------- J. 1.6 sensitive files (synthetic fixtures only)
step "J. sensitive files: PII, private keys, credentials -> _Sensitive_Data (proposals, undoable, never deleted)"
SEN="$WORK/sensitive"
"$DPY" - "$SEN" <<'PYEOF'
import os, random, sys
from pathlib import Path
root = Path(sys.argv[1])
def w(rel, data):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
rnd = random.Random(7)
def b64(n):
    return "".join(rnd.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/") for _ in range(n))
dash = "-" * 5
def pem(kind):      # assembled at run time: no key material is stored in this script
    return f"{dash}BEGIN {kind}PRIVATE KEY{dash}\n{b64(64)}\n{b64(64)}\n{dash}END {kind}PRIVATE KEY{dash}\n"
key = pem("OPENSSH ")
w("Keys/deploy key.txt", key); w("Archive/old deploy key.txt", key)
w("Notes/backup.pem", pem("RSA ")); w("Notes/id_ed25519", pem("OPENSSH ")); w("Notes/id_ed25519.pub", "ssh-ed25519 " + b64(68) + " synthetic\n")
w("Vault/store.kdbx", b"\x03\xd9\xa2\x9a" + bytes(rnd.getrandbits(8) for _ in range(508)))   # KeePass magic (1.6.2: by content)
w("Archive/tests/key copy.txt", key)      # 1.6.2: weak by itself (tests tree) -> handled as an identical copy of a strong hit
w("Notes/id_rsa", "synthetic placeholder bytes for a key-like name\n"); w("Archive/random.txt", "synthetic placeholder bytes for a key-like name\n")
w("Config/.env", "API_" + "KEY=" + b64(24).replace("+", "x").replace("/", "y") + "\n")
w("Config/settings.txt", "aws id " + "AKIA" + "QZSYNTHETIC7TEST" + "\n")
w("Config/.netrc", "machine example.invalid login synthetic password " + b64(12).replace("/", "z") + "\n")
w("Config/chat.txt", "bot " + "xox" + "b-" + "1234567890-" + b64(20).replace("+", "a").replace("/", "b") + "\n")
w("People/record.txt", "Employee SSN: " + "219-09-" + "9998" + "\n")
w("People/2024-01-05 Passport.txt", "Passport\nPassport No: " + "X" + "1234567" + "\nSurname SYNTHETIC\n")
w("Money/card.txt", "Visa card " + "4539 1488 " + "0343 6467" + " exp 01/30\n")
w("Misc/testcard.txt", "Visa test card " + "4111 " + "1111 " * 2 + "1111" + " exp 01/30\n")   # well-known test number: ignored
w("Misc/config.yaml", "db:\n  password: changeme\n  token: ${API_TOKEN}\n")                   # placeholders: nothing
w("Misc/login.py", "password = form.password\ntoken = get_token()\n")                          # code identifiers: nothing
w("Money/bank.txt", "Routing number " + "0110" + "00015" + " Account " + "1234567" + "8901\n")
w("Health/visit.txt", "Patient: Synthetic Person\nDate of birth: 1900-01-01\nDiagnosis: synthetic example\n")
w("Misc/order.txt", "Order " + "4111" * 3 + "1112" + " shipped\n")                    # fails Luhn
w("Misc/meeting.txt", "Meeting 123-11-2024 in room 4\n")                               # SSN-looking date
w("Misc/routing.txt", "Routing number 011000016 account 1234567\n")                   # fails the ABA checksum
w("Misc/prose.txt", "Remember to change your password regularly; a long password is a good password.\n")
w("Misc/plain.txt", "synthetic ordinary text\n")
w("Proj/pyproject.toml", "[project]\nname = 'synthetic'\n"); w("Proj/.env", "PASS" + "WORD=" + b64(16).replace("/", "q") + "\n")
PYEOF
SSNAP0=$(snap "$SEN"); SN0=$(nfiles "$SEN")
if "$DL" tidy "$SEN" --json >"$WORK/sens.json" 2>"$WORK/sens.err"; then
  "$DPY" - "$WORK/sens.json" <<'PYEOF' && pass "per category: Keys 6 · Credentials 3 · Identity 2 · Financial 2 · Medical 1 (14) · copies 1 · report-only 1 · weak by reason" || fail "sensitive counts (see above)"
import json, sys
d = json.load(open(sys.argv[1]))
c = d["sensitive_by_category"]
print("  | " + " · ".join(f"{k} {v}" for k, v in c.items()) + f" · identical copies {d['sensitive_duplicates']} · report-only {d['sensitive_report_only']}")
print("  | report-only by reason: " + " · ".join(f"{k} {v}" for k, v in d["sensitive_report_only_by_reason"].items()))
assert c == {"Keys": 6, "Credentials": 3, "Identity": 2, "Financial": 2, "Medical": 1, "Other": 0}, c
assert d["sensitive"] == 14 and d["sensitive_duplicates"] == 1 and d["sensitive_report_only"] == 1, d
ro = d["sensitive_report_only_by_reason"]
assert ro.get("filename_only") == 1 and ro.get("keyword_kv") == 1 and ro.get("in_project") == 1, ro
assert d["identical_groups"] == 0 and d["renames"] == 0, (d["identical_groups"], d["renames"])
PYEOF
else sed 's/^/  | /' "$WORK/sens.err"; fail "sensitive tidy failed"; fi
"$DL" tidy "$SEN" --list >"$WORK/sens.list" 2>&1
grep "Keys/deploy key.txt -> _Sensitive_Data/Keys/Keys/deploy key.txt" "$WORK/sens.list" >/dev/null && pass "proposed into _Sensitive_Data/<category>/<old folder>/" || fail "sensitive target"
grep "People/2024-01-05 Passport.txt -> _Sensitive_Data/Identity/People/2024-01-05 Passport.txt" "$WORK/sens.list" >/dev/null \
  && pass "a sensitive match wins over renaming (name kept)" || fail "precedence over renames"
if grep -E "Misc/|id_ed25519.pub|Proj/|Notes/id_rsa|Config/.env" "$WORK/sens.list" >/dev/null; then fail "false positive: Misc/*, .pub or a project file proposed"; else
  pass "no false positives: Luhn-failing / test card numbers, SSN-looking date, bad routing checksum, prose 'password', placeholders, code identifiers, .pub key, project .env; name-only and config key=value report-only"; fi
"$DPY" - "$SEN" "$WORK/sens.list" "$WORK/sens.json" <<'PYEOF' && pass "no matched text in the output, the plan or .dirlume" || fail "matched text leaked"
import sys
from pathlib import Path
root = Path(sys.argv[1])
needles = [b"PRIVATE KEY", b"AKIA", b"219-09-", b"4111 1111", b"0110000", b"xoxb-", b"X1234567"]
for f in [Path(sys.argv[2]), Path(sys.argv[3]), *[p for p in (root / ".dirlume").rglob("*") if p.is_file()]]:
    data = f.read_bytes()
    bad = [n for n in needles if n in data]
    assert not bad, f"{f.name}: {len(bad)} needle(s)"
PYEOF
TRB2="$WORK/trashbin2"; mkdir -p "$TRB2"
DIRLUME_TRASH_DIR="$TRB2" "$DL" tidy "$SEN" --delete-identical --json >"$WORK/sens-t.json" 2>/dev/null
[ "$(jget "$WORK/sens-t.json" trash)" = "0" ] && [ "$(jget "$WORK/sens-t.json" sensitive)" = "14" ] \
  && pass "Trash mode never deletes a sensitive file or a copy of one (0 delete rows)" || fail "sensitive copy offered for delete"
"$DL" tidy "$SEN" --json >/dev/null 2>&1
"$DL" review "$SEN" --accept-all >/dev/null 2>&1; HS=$("$DL" plan-hash "$SEN" 2>/dev/null)
if "$DL" apply-plan "$SEN" --hash "$HS" -y >"$WORK/sens-apply.log" 2>&1; then
  NS=$(find "$SEN/_Sensitive_Data" -type f | wc -l | tr -d ' ')
  MODE=$("$DPY" -c 'import os,stat,sys; print(oct(stat.S_IMODE(os.stat(sys.argv[1]).st_mode)))' "$SEN/_Sensitive_Data")
  [ "$NS" = "14" ] && [ "$(nfiles "$SEN")" = "$SN0" ] && [ -f "$SEN/Proj/.env" ] && pass "applied: 14 files in _Sensitive_Data, none lost, project .env untouched" || fail "apply result ($NS)"
  [ "$MODE" = "0o700" ] && pass "_Sensitive_Data is mode 700 (journaled)" || fail "_Sensitive_Data mode $MODE"
  "$DL" tidy "$SEN" --json >"$WORK/sens2.json" 2>/dev/null
  [ "$(jget "$WORK/sens2.json" items)" = "0" ] && pass "second run proposes 0 (_Sensitive_Data is excluded)" || fail "second run proposes $(jget "$WORK/sens2.json" items)"
  "$DL" undo "$SEN" >/dev/null 2>&1 && [ "$(snap "$SEN")" = "$SSNAP0" ] && [ ! -e "$SEN/_Sensitive_Data" ] && pass "undo restored the tree byte-for-byte" || fail "sensitive undo"
else sed 's/^/  | /' "$WORK/sens-apply.log"; fail "sensitive apply"; fi
"$DL" tidy "$SEN" --no-sensitive --json >"$WORK/sens-off.json" 2>/dev/null
[ "$(jget "$WORK/sens-off.json" sensitive_mode)" = "off" ] && [ "$(jget "$WORK/sens-off.json" identical_groups)" = "2" ] \
  && pass "--no-sensitive turns detection off (the copies are ordinary identical files again)" || fail "--no-sensitive"

# ---------------------------------------------------------------- summary
printf '\n== summary\n'
if [ "$FAIL" -eq 0 ] && [ "$WARN" -eq 0 ]; then
  printf 'QUALIFY Dirlume 2.0.0-a4: PASS (%d passed, %d skipped, 0 warnings, 0 failed)\n' "$PASS" "$SKIP"; exit 0
elif [ "$FAIL" -eq 0 ]; then
  printf 'QUALIFY Dirlume 2.0.0-a4: PASS WITH WARNINGS (%d passed, %d skipped, %d warnings, 0 failed)\n' "$PASS" "$SKIP" "$WARN"; exit 0
else
  printf 'QUALIFY Dirlume 2.0.0-a4: FAIL (%d passed, %d skipped, %d warnings, %d failed)\n' "$PASS" "$SKIP" "$WARN" "$FAIL"; exit 1
fi
