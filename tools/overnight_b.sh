#!/bin/zsh
# Dirlume 1.6.9 — overnight run B (unattended, AlphaPro, tmux). Runs the FINAL_TESTING CLI steps against the Temp COPY only.
#
#   zsh overnight_b.sh [--with-ai] [FOLDER]     FOLDER defaults to "/Volumes/Work/Temp/Documents/03 Resources"
#
# Safety:
#   * Refuses to run unless the real (symlink-resolved) folder lies below /Volumes/Work/Temp/, and refuses anything under
#     ~/Documents, /Volumes/Work/SecondBrain or ~/Desktop.
#   * Identical copies: consolidate (default) and delete-to-Trash only, each applied change undone again. No other delete
#     mode is used anywhere in this script.
#   * The log holds counts only: every raw Dirlume output (which may contain names) goes to files inside the copy, in
#     .dirlume/overnight/<time>/. Dirlume runs with a clean default config there (saved TUI options do not leak in).
#   * Swap guard: used swap is read every 10 s; more than +1024 MB over the baseline stops the running dirlume, unloads
#     phi4-mini and nomic-embed-text, undoes what this run applied, and exits non-zero.
#   * Sensitive files (1.6, steps 23/24): the log shows counts per category only — never names or matched text.
#     Step 23 applies the proposals into _Sensitive_Data and undoes them again; step 24 (--with-ai) is review only.
# Log: ~/Downloads/dirlume-1.6.9-overnight-<HHMM>.txt (ends with a SUMMARY block and an OVERALL line).
# Completion: when the run ends (also after a refusal) it signals `tmux wait-for -S dirlume-overnight`, so a paste block
#   can wait with `tmux wait-for dirlume-overnight` (the signal is remembered if nobody is waiting yet).
#
# TESTING ONLY (never set these on AlphaPro):
#   DIRLUME_OVERNIGHT_ALLOW_PREFIX  replaces /Volumes/Work/Temp as the allowed prefix (synthetic test trees)
#   DIRLUME_OVERNIGHT_SWAP_INTERVAL seconds between swap readings (default 10)

[ -n "${ZSH_VERSION:-}" ] && setopt NO_NOMATCH 2>/dev/null
umask 077

WITH_AI=0
R_ARG=""
for a in "$@"; do
  case "$a" in
    --with-ai) WITH_AI=1 ;;
    -h|--help) sed -n '2,22p' "$0" 2>/dev/null; exit 0 ;;
    -*) printf 'overnight_b: unknown option %s\n' "$a" >&2; signal_done; exit 2 ;;
    *) R_ARG="$a" ;;
  esac
done
R="${R_ARG:-/Volumes/Work/Temp/Documents/03 Resources}"

signal_done() { command -v tmux >/dev/null 2>&1 && tmux wait-for -S dirlume-overnight >/dev/null 2>&1; return 0; }
refuse() { printf 'overnight_b: REFUSED: %s\n' "$1" >&2; signal_done; exit 2; }
realdir() { (cd -P -- "$1" 2>/dev/null && pwd -P); }

# ------------------------------------------------------------------ path checks (before anything is written)
ALLOW="/Volumes/Work/Temp"
TESTMODE=0
if [ -n "${DIRLUME_OVERNIGHT_ALLOW_PREFIX:-}" ]; then
  ALLOW="${DIRLUME_OVERNIGHT_ALLOW_PREFIX%/}"; TESTMODE=1
fi
ALLOW_REAL=$(realdir "$ALLOW")
[ -n "$ALLOW_REAL" ] || refuse "the allowed prefix $ALLOW does not exist (is the Work volume mounted?)"
RR=$(realdir "$R")
[ -n "$RR" ] || refuse "folder not found: $R"
case "$RR" in
  "$ALLOW_REAL"/?*) ;;
  *) refuse "the real path $RR is not below $ALLOW_REAL/ (the Temp copy only)" ;;
esac
case "$RR" in
  /Volumes/Work/Temp/*|"$ALLOW_REAL"/*) ;;
  *) refuse "not the Temp copy: $RR" ;;
esac
for bad in "$HOME/Documents" "/Volumes/Work/SecondBrain" "$HOME/Desktop"; do
  for b in "$bad" "$(realdir "$bad")"; do
    [ -n "$b" ] || continue
    case "$RR/" in "$b"/*) refuse "the real path $RR is inside a protected folder ($bad)" ;; esac
  done
done

DL=$(command -v dirlume 2>/dev/null)
[ -n "$DL" ] || refuse "dirlume is not on PATH (pipx install it first)"
VER=$("$DL" --version 2>/dev/null)
case "$VER" in *2.0.0-a4*) ;; *) refuse "dirlume --version says '$VER' (want 2.0.0-a4)" ;; esac
command -v python3 >/dev/null 2>&1 || refuse "python3 not found"

# ------------------------------------------------------------------ files
mkdir -p "$HOME/Downloads"
LOG="$HOME/Downloads/dirlume-1.6.9-overnight-$(date +%H%M).txt"
RUN="$(date +%Y%m%d-%H%M%S)"
OUT="$RR/.dirlume/overnight/$RUN"
ST="$OUT/state"
mkdir -p "$ST" "$OUT/config" || refuse "cannot write inside the copy (.dirlume/overnight)"
: > "$ST/summary"
echo 0 > "$ST/maxdelta"
REAL_XDG_CONFIG="${XDG_CONFIG_HOME:-}"
export XDG_CONFIG_HOME="$OUT/config"          # clean default settings for every dirlume call below
PLAN="$RR/.dirlume/review/plan.json"
INTERVAL="${DIRLUME_OVERNIGHT_SWAP_INTERVAL:-10}"
LIMIT_MB=1024
APPLIED=0
FAILED_APPLY=0
STOPPED=0

set_applied() { APPLIED="$1"; echo "$1" > "$ST/applied"; }   # kept in a file: the parent restores from it after a crash
echo 0 > "$ST/applied"
ts() { date '+%Y-%m-%d %H:%M:%S'; }
log() { printf '%s  %s\n' "$(ts)" "$*" | tee -a "$LOG"; }
rec() { printf '%-5s %-4s %s\n' "$1" "$2" "$3" >> "$ST/summary"; log "$1 step $2: $3"; }
rel() { printf '.dirlume/overnight/%s/%s' "$RUN" "$1"; }   # a path inside the copy, without the copy's own name

# ------------------------------------------------------------------ counts-only helper (python3)
H="$ST/h.py"
cat > "$H" <<'PYEOF'
import collections, glob, json, os, re, sys
a = sys.argv[1:]
cmd = a[0]


def load(p):
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def mb(b):
    return f"{int(b) / 1048576:.1f}"


if cmd == "get":                       # get FILE KEY  -> value (counts only)
    v = load(a[1])
    for k in a[2].split("."):
        v = v.get(k, "") if isinstance(v, dict) else ""
    print(v)
elif cmd == "tidy":                    # tidy JSON -> one counts line
    d = load(a[1])
    print(f"files {d['files']} · folders {d['dirs']} · good names {d['good']} · renames {d['renames']} · folder renames "
          f"{d['folders']} · identical files {d['identical_groups']} groups / {d['identical_extras']} extra copies / "
          f"{mb(d['identical_bytes'])} MB (mode {d['identical_mode']}) · unfixable {d['unfixable']} · junk {d['junk']} · "
          f"empty folders {d['empty']} · name taken {d['name_taken']} · sensitive {d.get('sensitive', 0)} · proposals {d['items']}")
elif cmd == "sens":                    # sens TIDY-JSON -> counts per category only (never names or matched text)
    d = load(a[1])
    c = d.get("sensitive_by_category") or {}
    ai = d.get("sensitive_ai") or {}
    print(f"sensitive {d.get('sensitive', 0)} (" + " · ".join(f"{k} {v}" for k, v in c.items()) + ")"
          f" · identical copies {d.get('sensitive_duplicates', 0)} · report-only in projects {d.get('sensitive_report_only', 0)}"
          + (f" · classifier asked {ai.get('asked', 0)} / cached {ai.get('cached', 0)} / found {ai.get('found', 0)}" if ai else ""))
elif cmd == "senssplit":               # senssplit TIDY-JSON -> 1.6.1 proposed vs report-only per category (counts only)
    d = load(a[1])
    sp = d.get("sensitive_split") or {}
    pr = sum(int(v.get("proposed", 0)) for v in sp.values()); ro = sum(int(v.get("report_only", 0)) for v in sp.values())
    print(f"proposed {pr} / report-only {ro} (" + " · ".join(f"{k} {v.get('proposed', 0)}/{v.get('report_only', 0)}"
          for k, v in sp.items() if v.get("proposed") or v.get("report_only")) + ")"
          + f" · classifier report-only {d.get('sensitive_ai_report_only', 0)}")
elif cmd == "sensfiles":               # sensfiles ROOT -> files inside _Sensitive_Data (count)
    top = os.path.join(a[1], "_Sensitive_Data")
    print(sum(len(fs) for _, _, fs in os.walk(top)) if os.path.isdir(top) else 0)
elif cmd == "sensmode":                # sensmode ROOT -> octal mode of _Sensitive_Data ("none" when missing)
    import stat as st_
    top = os.path.join(a[1], "_Sensitive_Data")
    print(oct(st_.S_IMODE(os.stat(top).st_mode)) if os.path.isdir(top) else "none")
elif cmd == "sensacc":                 # sensacc PLAN -> accepted sensitive rows
    print(sum(1 for i in load(a[1]).get("items") or [] if i.get("status") == "accepted" and i.get("sensitive")))
elif cmd == "report":
    d = load(a[1])
    print(f"junk {d['junk']} · empty folders {d['empty']} · zero-byte {d['zero_byte']} · unfixable {d['unfixable']} · "
          f"name taken {d['name_taken']} · report-only groups {d['identical_report_only']} · hard links {d['hardlinks']} · "
          f"symlinks {d['symlinks']} · placeholders {d['placeholders']}")
elif cmd == "ident":                   # ident PLAN -> counts; exit 1 when a row lies in a project folder
    p = load(a[1])
    ident = (p.get("report") or {}).get("identical") or {}
    groups = [g for g in ident.get("groups") or [] if not g.get("report_only") and not g.get("sensitive")]
    projects = [x.rstrip("/") for x in ident.get("projects") or []]
    rows = [i for i in p.get("items") or [] if i.get("change") == "identical" or i.get("action") in ("trash",)]
    inproj = sum(1 for i in rows if any(i["src"] == x or i["src"].startswith(x + "/") for x in projects))
    reasons = collections.Counter(g.get("reason", "?") for g in groups)
    extras = sum(len(g.get("members") or []) - 1 for g in groups)
    tot = ident.get("totals") or {}
    print(f"groups {len(groups)} · extra copies {extras} · rows {len(rows)} · {mb(tot.get('bytes', 0))} MB reclaimable · "
          f"keeper reasons: " + (" · ".join(f"{k} {v}" for k, v in sorted(reasons.items())) or "none")
          + f" · rows inside project folders {inproj} (expected 0) · report-only groups {tot.get('report_only', 0)}")
    sys.exit(0 if inproj == 0 and len(rows) == extras else 1)
elif cmd == "parts":                   # parts JSON -> counts line
    d = load(a[1])
    c = collections.Counter(x["status"] for x in d["parts"])
    big = max([x["files"] for x in d["parts"]] or [0])
    print(f"parts {len(d['parts'])} · largest {big} files · " + " · ".join(f"{s} {c.get(s, 0)}" for s in
          ("pending", "planned", "applied", "done", "skipped")))
elif cmd == "status":                  # status JSON ID
    d = load(a[1])
    print(next((x["status"] for x in d["parts"] if x["id"] == a[2]), "missing"))
elif cmd == "count":                   # count JSON STATUS
    d = load(a[1])
    print(sum(1 for x in d["parts"] if x["status"] == a[2]))
elif cmd == "nowdone":                 # nowdone OLD NEW -> ids pending in OLD that are 'done' in NEW (ids only)
    old = {x["id"]: x["status"] for x in load(a[1])["parts"]}
    print(" ".join(x["id"] for x in load(a[2])["parts"] if x["status"] == "done" and old.get(x["id"]) == "pending"))
elif cmd == "samestatus":              # samestatus OLD NEW -> exit 0 when every part has its old status
    old = {x["id"]: x["status"] for x in load(a[1])["parts"]}
    new = {x["id"]: x["status"] for x in load(a[2])["parts"]}
    diff = sum(1 for k in old if new.get(k) != old[k])
    print(f"parts {len(new)} (step 11: {len(old)}) · status differences {diff}")
    sys.exit(0 if diff == 0 and len(old) == len(new) else 1)
elif cmd == "threshold":
    print(load(a[1]).get("threshold", 0.7))
elif cmd == "accepted":                # accepted PLAN -> "<accepted> <identical accepted>"
    items = load(a[1]).get("items") or []
    acc = [i for i in items if i.get("status") == "accepted"]
    print(len(acc), sum(1 for i in acc if i.get("change") == "identical"))
elif cmd == "manifests":               # manifests ROOT -> number of deleted-*.json
    print(len(glob.glob(os.path.join(a[1], ".dirlume", "identical", "deleted-*.json"))))
elif cmd == "manifest":                # manifest ROOT -> "rows trashed present unverifiable skipped" of the newest one
    fs = sorted(glob.glob(os.path.join(a[1], ".dirlume", "identical", "deleted-*.json")))
    if not fs:
        print("0 0 0 0 0")
        sys.exit(0)
    rows = load(fs[-1]).get("rows") or []
    tr = [r for r in rows if r.get("result") == "trashed"]
    present = unver = 0
    for r in tr:
        try:
            os.stat(r.get("location") or "\0")
            present += 1
        except PermissionError:
            unver += 1
        except (OSError, ValueError):
            pass
    print(len(rows), len(tr), present, unver, sum(1 for r in rows if r.get("result") == "skipped"))
elif cmd == "compare":                 # compare A B -> exit 0 when the counts match
    x, y = load(a[1]), load(a[2])
    keys = ("files", "dirs", "renames", "folders", "identical_groups", "identical_extras", "unfixable", "junk", "empty", "name_taken")
    bad = [k for k in keys if x.get(k) != y.get(k)]
    print("all counts match" if not bad else "differs: " + ", ".join(f"{k} {x.get(k)} -> {y.get(k)}" for k in bad))
    sys.exit(0 if not bad else 1)
elif cmd == "picksub":                 # picksub ROOT -> the top-level subfolder with the most subfolders (NEVER logged)
    best, n = "", -1
    for e in sorted(os.scandir(a[1]), key=lambda e: e.name):
        if e.is_dir(follow_symlinks=False) and not e.name.startswith((".", "_Duplicates", "_Sensitive_Data")):
            k = sum(len(ds) for _, ds, _ in os.walk(e.path))
            if k > n:
                best, n = e.name, k
    sys.stdout.write(best)
elif cmd == "pickunfix":               # pickunfix PLAN -> the top-level subfolder with the most unfixable names (NEVER logged)
    c = collections.Counter(u["src"].split("/")[0] for u in (load(a[1]).get("report") or {}).get("unfixable") or [] if "/" in u["src"])
    sys.stdout.write(c.most_common(1)[0][0] if c else "")
elif cmd == "stray":                   # stray PLAN ROOT
    items = [i for i in load(a[1]).get("items") or [] if i.get("change") == "stray"]
    sc = [float(i.get("conf_para", 0)) for i in items]
    new = sum(1 for i in items if not os.path.isdir(os.path.join(a[2], i.get("para", ""))))
    print(f"stray suggestions {len(items)} · score {min(sc):.2f}–{max(sc):.2f}" if sc else "stray suggestions 0",
          f"· targets that are not an existing folder {new} (expected 0)")
    sys.exit(0 if new == 0 else 1)
elif cmd == "titles":
    items = [i for i in load(a[1]).get("items") or [] if i.get("source") == "model"]
    df = sum(1 for i in items if re.match(r"^\d{4}[-_. ]?\d{2}", i.get("name", "")))
    print(f"model titles {len(items)} · starting with a date {df} (expected 0)")
    sys.exit(0 if df == 0 else 1)
PYEOF
h() { python3 "$H" "$@"; }

# ------------------------------------------------------------------ swap reading and guard
swap_mb() {
  sysctl vm.swapusage 2>/dev/null | sed -n 's/.*used = \([0-9.]*\)\([KMG]\).*/\1 \2/p' \
    | awk '{v=$1; if ($2=="G") v*=1024; if ($2=="K") v/=1024; printf "%d\n", v}'
}
ollama_stop() {
  if command -v ollama >/dev/null 2>&1; then
    ollama stop phi4-mini >/dev/null 2>&1; ollama stop nomic-embed-text >/dev/null 2>&1
  fi
}
guard_loop() {
  while [ ! -f "$ST/finished" ]; do
    u=$(swap_mb)
    if [ -n "$u" ]; then
      d=$((u - BASE))
      m=$(cat "$ST/maxdelta" 2>/dev/null); [ -n "$m" ] || m=0
      [ "$d" -gt "$m" ] && echo "$d" > "$ST/maxdelta"
      if [ "$d" -gt "$LIMIT_MB" ]; then
        echo "$d" > "$ST/swapstop"
        log "SWAP-GUARD STOP: used swap +$d MB over the baseline (limit +$LIMIT_MB MB): stopping dirlume, unloading models"
        p=$(cat "$ST/cur.pid" 2>/dev/null)
        [ -n "$p" ] && kill -TERM "$p" 2>/dev/null
        ollama_stop
        return 0
      fi
    fi
    sleep "$INTERVAL"
  done
}
stopped() { [ -f "$ST/swapstop" ]; }

# run_dl NAME args...  -> stdout to NAME.out, stderr to NAME.err (inside the copy); returns dirlume's exit code
run_dl() {
  local name="$1"; shift
  if stopped; then return 99; fi
  nice -n 10 "$DL" "$@" >"$OUT/$name.out" 2>"$OUT/$name.err" &
  local pid=$!
  echo "$pid" > "$ST/cur.pid"
  wait "$pid"
  local rc=$?
  rm -f "$ST/cur.pid"
  if stopped; then return 99; fi
  return $rc
}

snapshot() {   # snapshot FILE : the FINAL_TESTING snapshot (sizes + paths hashed; the file holds only the hash)
  if [ "$(uname -s)" = "Darwin" ]; then
    (cd "$RR" && find . -path ./.dirlume -prune -o -type f -print0 | xargs -0 stat -f '%z %N' | LC_ALL=C sort | shasum -a 256) > "$1"
  else
    (cd "$RR" && find . -path ./.dirlume -prune -o -type f -print0 | xargs -0 stat -c '%s %n' | LC_ALL=C sort | shasum -a 256) > "$1"
  fi
}
dupcount() { if [ -d "$RR/_Duplicates" ]; then find "$RR/_Duplicates" -type f | wc -l | tr -d ' '; else echo 0; fi; }

# accept_apply NAME : accept the confident items of the current plan, finalise the hash, dry run, apply. APPLIED+1 on success.
accept_apply() {
  local n="$1" thr hash
  thr=$(h threshold "$PLAN")
  run_dl "$n-accept" review "$RR" --accept-all --min-confidence "$thr" || return 1
  run_dl "$n-hash" plan-hash "$RR" || return 1
  hash=$(grep -oE '^[0-9a-f]{64}$' "$OUT/$n-hash.out" | tail -1)
  [ -n "$hash" ] || return 1
  run_dl "$n-dryrun" apply-plan "$RR" --hash "$hash" --dry-run || return 1
  run_dl "$n-apply" apply-plan "$RR" --hash "$hash" -y
  local rc=$?
  if [ $rc -eq 0 ]; then set_applied $((APPLIED + 1)); return 0; fi
  FAILED_APPLY=1
  return 1
}

restore_all() {   # undo everything this run applied (newest first), roll back an interrupted apply, compare with step 10
  log "restore: rolling back interrupted applies and undoing $APPLIED applied change(s) of this run"
  rm -f "$ST/cur.pid"
  nice -n 10 "$DL" recover "$RR" >"$OUT/restore-recover.out" 2>"$OUT/restore-recover.err"
  log "restore: recover exit $? ($(grep -c '^interrupted' "$OUT/restore-recover.out" 2>/dev/null) interrupted journal(s))"
  local i=0
  while [ "$APPLIED" -gt 0 ]; do
    i=$((i + 1))
    if nice -n 10 "$DL" undo "$RR" >"$OUT/restore-undo-$i.out" 2>"$OUT/restore-undo-$i.err"; then
      set_applied $((APPLIED - 1))
      log "restore: undo $i: $(grep -oE 'Reverted [0-9]+ moves \([0-9]+ files\)|Restored [0-9]+ identical copies' "$OUT/restore-undo-$i.out" | tr '\n' ' ')"
    else
      log "restore: undo $i FAILED (see $(rel "restore-undo-$i.err") inside the copy)"; break
    fi
  done
  if [ -f "$HOME/Downloads/dl16-before.txt" ]; then
    snapshot "$HOME/Downloads/dl16-after-restore.txt"
    if diff -q "$HOME/Downloads/dl16-before.txt" "$HOME/Downloads/dl16-after-restore.txt" >/dev/null; then
      rec PASS R "restore: tree IDENTICAL to the step-10 snapshot"
    else
      rec FAIL R "restore: tree DIFFERS from the step-10 snapshot (undo left $APPLIED change(s); see the files in .dirlume/overnight)"
    fi
  fi
}

finish() {
  touch "$ST/finished"
  [ -n "${GUARD_PID:-}" ] && kill "$GUARD_PID" 2>/dev/null
  [ -n "${CAF_PID:-}" ] && kill "$CAF_PID" 2>/dev/null
  local end; end=$(swap_mb)
  log "used swap at the end: ${end:-n/a} MB · baseline ${BASE:-n/a} MB · max delta +$(cat "$ST/maxdelta") MB (guard limit +$LIMIT_MB MB)"
  {
    printf '\n==================== SUMMARY (Dirlume 1.6.9 overnight B · %s) ====================\n' "$(ts)"
    cat "$ST/summary"
    printf 'swap: baseline %s MB · end %s MB · max delta +%s MB%s\n' "${BASE:-n/a}" "${end:-n/a}" "$(cat "$ST/maxdelta")" \
      "$(stopped && echo ' · SWAP-GUARD STOP')"
    if [ "$1" -ne 0 ] || grep '^FAIL' "$ST/summary" >/dev/null; then echo "OVERALL: FAIL"; else echo "OVERALL: PASS"; fi
  } | tee -a "$LOG"
  trap - INT TERM HUP
  if [ "$1" -ne 0 ]; then exit "$1"; fi
  grep '^FAIL' "$ST/summary" >/dev/null && exit 1
  exit 0
}


swap_abort() {   # called after a step when the guard fired
  rec FAIL "$1" "stopped by the SWAP-GUARD (used swap over +$LIMIT_MB MB)"
  restore_all
  finish 3
}

# ------------------------------------------------------------------ the steps (run in a subshell, see the end)
main() {
trap 'exit 130' INT TERM HUP
log "Dirlume 1.6.9 overnight run B · $VER · $(uname -sm) · zsh ${ZSH_VERSION:-n/a} · ai $([ $WITH_AI -eq 1 ] && echo on || echo off)"
log "folder: the Temp copy (real path checked below the allowed prefix$([ $TESTMODE -eq 1 ] && echo ' — TEST PREFIX OVERRIDE'))"
log "raw outputs (may contain names) stay inside the copy in $(rel '')"
if command -v caffeinate >/dev/null 2>&1; then caffeinate -i -w $$ & CAF_PID=$!; log "caffeinate -i: on"; else log "caffeinate: not present"; fi

BASE=$(swap_mb)
if [ -n "$BASE" ]; then
  guard_loop & GUARD_PID=$!
  log "swap guard: baseline used swap $BASE MB · every $INTERVAL s · stop above +$LIMIT_MB MB"
else
  log "swap guard: no 'sysctl vm.swapusage' reading here (not macOS) — guard idle"
fi

# 0. Dirlume's own swap protection (the user's real settings, and the clean config used by this run)
SP_USER=$(XDG_CONFIG_HOME="$REAL_XDG_CONFIG" "$DL" swap-protection status 2>&1 | grep -oE 'Swap protection: (ON|OFF)')
SP_RUN=$("$DL" swap-protection status 2>&1 | grep -oE 'Swap protection: (ON|OFF)')
if [ "$SP_USER" = "Swap protection: ON" ] && [ "$SP_RUN" = "Swap protection: ON" ]; then
  rec PASS 0 "Dirlume swap protection ON (your settings and this run)"
else
  rec FAIL 0 "Dirlume swap protection: your settings '${SP_USER:-?}' · this run '${SP_RUN:-?}' (turn it on: dirlume swap-protection on)"
fi

# non-interactive reviewed apply available?
READONLY=0; RO_WHY=""
if ! "$DL" review --help 2>/dev/null | grep -- '--accept-all' >/dev/null || ! "$DL" apply-plan --help 2>/dev/null | grep -- '--yes' >/dev/null; then
  READONLY=1; RO_WHY="this dirlume has no non-interactive reviewed apply (review --accept-all / apply-plan --yes)"
fi

# 6. tidy scan (whole folder, defaults, identical consolidate)
T0=$(date +%s)
run_dl 06-tidy tidy "$RR" --json; RC=$?
stopped && swap_abort 6
if [ $RC -eq 0 ] && [ "$(h get "$OUT/06-tidy.out" identical_mode)" = "consolidate" ]; then
  cp "$PLAN" "$OUT/06-plan.json"
  rec PASS 6 "tidy scan in $(( $(date +%s) - T0 )) s: $(h tidy "$OUT/06-tidy.out")"
  S6=1
else
  rec FAIL 6 "tidy scan exit $RC (see $(rel 06-tidy.err) inside the copy)"; S6=0
fi

# 8. identical files (consolidate)
if [ $S6 -eq 1 ]; then
  if LINE=$(h ident "$OUT/06-plan.json"); then rec PASS 8 "identical files: $LINE"; else rec FAIL 8 "identical files: $LINE"; fi
  # 9. tidy report
  rec PASS 9 "tidy report: $(h report "$OUT/06-tidy.out")"
else
  rec SKIP 8 "no tidy scan"; rec SKIP 9 "no tidy scan"
fi

# 10. snapshot before any apply
snapshot "$HOME/Downloads/dl16-before.txt"
DUPS0=$(dupcount)
if grep -E '^[0-9a-f]{64}' "$HOME/Downloads/dl16-before.txt" >/dev/null; then
  rec PASS 10 "snapshot saved to ~/Downloads/dl16-before.txt (hash only) · files already in _Duplicates: $DUPS0"
else
  rec FAIL 10 "snapshot failed"; READONLY=1; RO_WHY="no snapshot"
fi

# 11. partition by subfolder and file count, at most 500
run_dl 11-partition partition "$RR" --by both --max-files 500 --json; RC=$?
stopped && swap_abort 11
if [ $RC -eq 0 ]; then
  cp "$OUT/11-partition.out" "$OUT/11-parts.json"
  rec PASS 11 "partition (both, max 500): $(h parts "$OUT/11-parts.json")"
  PRE_APPLIED=$(h count "$OUT/11-parts.json" applied)
  if [ "$PRE_APPLIED" -gt 0 ]; then
    READONLY_PARTS=1; log "note: $PRE_APPLIED part(s) were already applied before this run: steps 12–14 skipped (undo them first)"
  else READONLY_PARTS=0; fi
else
  rec FAIL 11 "partition exit $RC (see $(rel 11-partition.err) inside the copy)"; READONLY_PARTS=1
fi

# 12–14. two parts: review (accept confident) → hash → dry run → apply; idempotency; undo both; compare
if [ $READONLY -eq 1 ]; then
  rec SKIP 12 "read-only mode: $RO_WHY"; rec SKIP 13 "read-only mode"; rec SKIP 14 "read-only mode"
elif [ $READONLY_PARTS -eq 1 ]; then
  rec SKIP 12 "parts already applied before this run (or no partition)"; rec SKIP 13 "see 12"; rec SKIP 14 "see 12"
else
  A0=$APPLIED; DONE_PART=""; P2=""
  # 12. the dupes part (identical files across the whole folder)
  if [ "$(h status "$OUT/11-parts.json" dupes)" = "pending" ] || [ "$(h status "$OUT/11-parts.json" dupes)" = "planned" ]; then
    run_dl 12-tidy tidy "$RR" --part dupes --json; RC=$?
    stopped && swap_abort 12
    N=$(h get "$OUT/12-tidy.out" items 2>/dev/null)
    if [ $RC -ne 0 ]; then rec FAIL 12 "dupes part scan exit $RC"
    elif [ "${N:-0}" -eq 0 ]; then rec PASS 12 "dupes part: no identical files (0 proposals; part marked nothing-to-change)"; DONE_PART="dupes"
    elif accept_apply 12; then
      read ACC IDACC <<< "$(h accepted "$PLAN")"
      D12=$(( $(dupcount) - DUPS0 ))
      if [ "$D12" -eq "$IDACC" ]; then
        rec PASS 12 "dupes part applied: $N proposals · accepted $ACC · moved into _Duplicates $D12 (= identical moves)"
      else
        rec FAIL 12 "dupes part applied but _Duplicates gained $D12 files for $IDACC identical moves"
      fi
    else
      stopped && swap_abort 12
      rec FAIL 12 "dupes part apply failed (see $(rel '12-*.err') inside the copy)"
    fi
  else
    rec SKIP 12 "dupes part is not pending (status $(h status "$OUT/11-parts.json" dupes))"
  fi
  # 13. the next part with proposals (parts with 0 proposals are marked nothing-to-change and reset afterwards)
  if [ $FAILED_APPLY -eq 0 ]; then
    i=0
    TOTAL=$(python3 -c 'import json,sys;print(len(json.load(open(sys.argv[1]))["parts"]))' "$OUT/11-parts.json")
    while [ $i -lt "$TOTAL" ]; do
      i=$((i + 1))
      run_dl "13-next-$i" tidy "$RR" --part next --json; RC=$?
      stopped && swap_abort 13
      [ $RC -eq 0 ] || break
      PID_=$(sed -n 's/^Part \([A-Za-z0-9_-]*\):.*/\1/p' "$OUT/13-next-$i.err" | head -1)
      [ -n "$PID_" ] || break
      N=$(h get "$OUT/13-next-$i.out" items)
      if [ "${N:-0}" -gt 0 ]; then P2="$PID_"; break; fi
    done
    if [ -z "$P2" ]; then
      rec SKIP 13 "no further part has proposals ($i part(s) scanned: nothing to change)"
    elif accept_apply 13; then
      run_dl 13-parts partition "$RR" --json
      S_D=$(h status "$OUT/13-parts.out" dupes); S_2=$(h status "$OUT/13-parts.out" "$P2")
      AP=$(h count "$OUT/13-parts.out" applied)
      # idempotency: both parts again
      run_dl 13-rerun tidy "$RR" --part "$P2" --json; N2=$(h get "$OUT/13-rerun.out" items)
      ND=0; if [ "$S_D" = "applied" ]; then run_dl 13-rerun-dupes tidy "$RR" --part dupes --json; ND=$(h get "$OUT/13-rerun-dupes.out" items); fi
      stopped && swap_abort 13
      run_dl 13-parts2 partition "$RR" --json
      AP2=$(h count "$OUT/13-parts2.out" applied)
      if [ "$N2" = "0" ] && [ "$ND" = "0" ] && [ "$AP2" -eq "$AP" ] && [ "$AP" -eq $((APPLIED - A0)) ]; then
        rec PASS 13 "part $P2 applied ($N proposals) · parts applied $AP · re-run proposals $N2 (part) / $ND (dupes) · still applied after the re-run $AP2"
      else
        rec FAIL 13 "part $P2: applied parts $AP (want $((APPLIED - A0))) · re-run proposals $N2 / $ND (want 0) · applied after the re-run $AP2"
      fi
    else
      stopped && swap_abort 13
      rec FAIL 13 "part $P2 apply failed (see $(rel '13-*.err') inside the copy)"
    fi
  else
    rec SKIP 13 "step 12 failed"
  fi
  # 14. undo both parts; parts pending again; tree identical; _Duplicates back to its old count
  MSGS=""; UFAIL=0
  while [ "$APPLIED" -gt "$A0" ]; do
    j=$((APPLIED - A0))
    if run_dl "14-undo-$j" undo "$RR"; then
      set_applied $((APPLIED - 1)); MSGS="${MSGS}[$(grep -oE 'Reverted [0-9]+ moves \([0-9]+ files\)' "$OUT/14-undo-$j.out")] "
    else
      stopped && swap_abort 14
      UFAIL=1; break
    fi
  done
  # parts this run marked nothing-to-change go back to pending (their scope was only looked at)
  run_dl 14-parts partition "$RR" --json
  for pid in $(h nowdone "$OUT/11-parts.json" "$OUT/14-parts.out") $DONE_PART; do
    [ -n "$pid" ] && run_dl "14-reset-$pid" partition "$RR" --reset "$pid"
  done
  run_dl 14-parts-final partition "$RR" --json
  snapshot "$HOME/Downloads/dl16-after.txt"
  if diff -q "$HOME/Downloads/dl16-before.txt" "$HOME/Downloads/dl16-after.txt" >/dev/null; then SAME=IDENTICAL; else SAME=DIFFERENT; fi
  DUPS1=$(dupcount)
  if [ $UFAIL -eq 0 ] && [ "$SAME" = IDENTICAL ] && [ "$DUPS1" -eq "$DUPS0" ] && PS=$(h samestatus "$OUT/11-parts.json" "$OUT/14-parts-final.out"); then
    rec PASS 14 "undo: ${MSGS:-nothing to undo} · parts back to their step-11 status ($PS) · snapshot IDENTICAL · _Duplicates files $DUPS1 (before $DUPS0)"
  else
    PS=$(h samestatus "$OUT/11-parts.json" "$OUT/14-parts-final.out")
    rec FAIL 14 "undo: ${MSGS:-none} · undo failure $UFAIL · $PS · snapshot $SAME · _Duplicates files $DUPS1 (before $DUPS0)"
  fi
fi
[ $FAILED_APPLY -eq 1 ] && { log "an apply failed: restoring the copy"; restore_all; }

# 15. identical copies: delete to the Trash (restorable), apply, check, undo, compare
if [ $READONLY -eq 1 ] || [ $FAILED_APPLY -eq 1 ]; then
  rec SKIP 15 "read-only mode or an earlier apply failed"
else
  run_dl 15-tidy tidy "$RR" --delete-identical --no-files --no-folders --json; RC=$?
  stopped && swap_abort 15
  MODE=$(h get "$OUT/15-tidy.out" identical_mode); NT=$(h get "$OUT/15-tidy.out" trash); NX=$(h get "$OUT/15-tidy.out" identical_extras)
  if [ $RC -ne 0 ] || [ "$MODE" != "trash" ] || [ "$NT" != "$NX" ]; then
    rec FAIL 15 "Trash scan: exit $RC · mode ${MODE:-?} (want trash) · trash rows ${NT:-?} vs extra copies ${NX:-?}"
  elif [ "$NT" -eq 0 ]; then
    rec SKIP 15 "no identical copies to send to the Trash"
  else
    M0=$(h manifests "$RR")
    if accept_apply 15; then
      TR=$(grep -oE 'trashed [0-9]+' "$OUT/15-apply.out" | grep -oE '[0-9]+' | tail -1)
      SK=$(grep -oE 'skipped after re-verify [0-9]+' "$OUT/15-apply.out" | grep -oE '[0-9]+' | tail -1)
      M1=$(h manifests "$RR")
      read MROWS MTR MPRES MUNV MSK <<< "$(h manifest "$RR")"
      DRY=$(grep -c '\[TRASH\]' "$OUT/15-dryrun.out")
      if run_dl 15-undo undo "$RR"; then set_applied $((APPLIED - 1)); UOK=1; else UOK=0; fi
      stopped && swap_abort 15
      RS=$(grep -oE 'Restored [0-9]+ identical' "$OUT/15-undo.out" | grep -oE '[0-9]+'); [ -n "$RS" ] || RS=0
      EMP=$(grep -oE '[0-9]+ were already emptied' "$OUT/15-undo.out" | grep -oE '^[0-9]+'); [ -n "$EMP" ] || EMP=0
      UNK=$(grep -oE '[0-9]+ are in the Trash at a place' "$OUT/15-undo.out" | grep -oE '^[0-9]+'); [ -n "$UNK" ] || UNK=0
      snapshot "$HOME/Downloads/dl16-after-trash.txt"
      if diff -q "$HOME/Downloads/dl16-before.txt" "$HOME/Downloads/dl16-after-trash.txt" >/dev/null; then SAME=IDENTICAL; else SAME=DIFFERENT; fi
      DETAIL="dry-run [TRASH] rows $DRY · trashed ${TR:-?} · skipped after re-verify ${SK:-?} · manifests +$((M1 - M0)) (json; csv beside it) · manifest trashed $MTR / in the Trash now $MPRES / unverifiable $MUNV · undo restored $RS · already emptied $EMP · unknown place $UNK · snapshot $SAME"
      if [ "$TR" = "$MTR" ] && [ "$MTR" -eq $((MPRES + MUNV)) ] && [ "$RS" -eq "$MTR" ] && [ "$EMP" -eq 0 ] && [ "$UNK" -eq 0 ] && [ $UOK -eq 1 ] && [ "$SAME" = IDENTICAL ] && [ $((M1 - M0)) -eq 1 ]; then
        rec PASS 15 "Trash: $DETAIL"
      else
        rec FAIL 15 "Trash: $DETAIL"
        [ "$APPLIED" -gt 0 ] && restore_all
      fi
    else
      stopped && swap_abort 15
      rec FAIL 15 "Trash apply failed (see $(rel '15-*.err') inside the copy)"; restore_all
    fi
  fi
fi

# 23. sensitive files (1.6): detect -> counts per category -> apply into _Sensitive_Data -> mode 700 -> re-run 0 -> undo
run_dl 23-tidy tidy "$RR" --no-files --no-folders --no-duplicates --json; RC=$?
stopped && swap_abort 23
if [ $RC -ne 0 ]; then
  rec FAIL 23 "sensitive scan exit $RC (see $(rel 23-tidy.err) inside the copy)"
else
  SLINE=$(h sens "$OUT/23-tidy.out"); NSEN=$(h get "$OUT/23-tidy.out" sensitive)
  if [ $READONLY -eq 1 ] || [ $FAILED_APPLY -eq 1 ]; then
    rec PASS 23 "sensitive (review only: read-only mode or an earlier apply failed): $SLINE"
  elif [ "${NSEN:-0}" -eq 0 ]; then
    rec PASS 23 "sensitive: $SLINE (nothing to apply)"
  else
    SF0=$(h sensfiles "$RR"); SM0=$(h sensmode "$RR")
    if accept_apply 23; then
      SACC=$(h sensacc "$PLAN"); SF1=$(h sensfiles "$RR"); SM1=$(h sensmode "$RR")
      run_dl 23-rerun tidy "$RR" --no-files --no-folders --no-duplicates --json
      SR=$(h get "$OUT/23-rerun.out" sensitive)
      if run_dl 23-undo undo "$RR"; then set_applied $((APPLIED - 1)); UOK=1; else UOK=0; fi
      stopped && swap_abort 23
      SM2=$(h sensmode "$RR")
      snapshot "$HOME/Downloads/dl16-after-sensitive.txt"
      if diff -q "$HOME/Downloads/dl16-before.txt" "$HOME/Downloads/dl16-after-sensitive.txt" >/dev/null; then SAME=IDENTICAL; else SAME=DIFFERENT; fi
      DETAIL="$SLINE · accepted $SACC · moved into _Sensitive_Data $((SF1 - SF0)) · folder mode $SM1 · re-run proposals $SR · undo ok $UOK · folder after undo $SM2 (before $SM0) · snapshot $SAME"
      if [ "$((SF1 - SF0))" -eq "$SACC" ] && [ "$SM1" = "0o700" ] && [ "$SR" = "0" ] && [ $UOK -eq 1 ] && [ "$SM2" = "$SM0" ] && [ "$SAME" = IDENTICAL ]; then
        rec PASS 23 "sensitive: $DETAIL"
      else
        rec FAIL 23 "sensitive: $DETAIL"
        [ "$APPLIED" -gt 0 ] && restore_all
      fi
    else
      stopped && swap_abort 23
      rec FAIL 23 "sensitive apply failed (see $(rel '23-*.err') inside the copy)"; restore_all
    fi
  fi
fi

# 24. sensitive files with the local classifier (phi4-mini, --with-ai): review only, nothing applied
if [ $WITH_AI -eq 0 ]; then
  rec SKIP 24 "sensitive classifier (run with --with-ai)"
elif [ "$SP_RUN" != "Swap protection: ON" ]; then
  rec SKIP 24 "swap protection is not on"
else
  W0=$(swap_mb); T0=$(date +%s)
  run_dl 24-sens-ai tidy "$RR" --no-files --no-folders --no-duplicates --sensitive-ai --sensitive-model phi4-mini --json; RC=$?
  ollama_stop; W1=$(swap_mb)
  stopped && swap_abort 24
  if [ $RC -eq 0 ]; then
    rec PASS 24 "sensitive + local classifier (review only) in $(( $(date +%s) - T0 )) s: $(h sens "$OUT/24-sens-ai.out") · split $(h senssplit "$OUT/24-sens-ai.out") · used swap $W0 → $W1 MB"
  elif [ $RC -eq 4 ]; then rec FAIL 24 "stopped by Dirlume's swap protection (exit 4) · used swap $W0 → $W1 MB"
  else rec FAIL 24 "sensitive classifier exit $RC (see $(rel 24-sens-ai.err) inside the copy)"; fi
fi

# 16/17. optional AI steps (review only, nothing applied)
if [ $WITH_AI -eq 0 ]; then
  rec SKIP 16 "AI stray suggestions (run with --with-ai)"; rec SKIP 17 "AI titles (run with --with-ai)"
elif [ "$SP_RUN" != "Swap protection: ON" ]; then
  rec SKIP 16 "swap protection is not on"; rec SKIP 17 "swap protection is not on"
else
  SUB=$(h picksub "$RR")
  if [ -z "$SUB" ]; then rec SKIP 16 "no subfolder"; else
    W0=$(swap_mb); T0=$(date +%s)
    run_dl 16-stray tidy "$RR" --only "$SUB" --stray --stray-method embed --embed-model nomic-embed-text \
      --stray-embed-threshold 0.6 --no-files --no-folders --no-duplicates --json; RC=$?
    ollama_stop; W1=$(swap_mb)
    stopped && swap_abort 16
    if [ $RC -eq 0 ] && LINE=$(h stray "$PLAN" "$RR"); then
      rec PASS 16 "AI stray (review only, the subfolder with the most subfolders) in $(( $(date +%s) - T0 )) s: $LINE · used swap $W0 → $W1 MB"
    elif [ $RC -eq 4 ]; then rec FAIL 16 "stopped by Dirlume's swap protection (exit 4) · used swap $W0 → $W1 MB"
    else rec FAIL 16 "AI stray exit $RC: ${LINE:-} (see $(rel 16-stray.err) inside the copy)"; fi
  fi
  SUB2=$( [ -f "$OUT/06-plan.json" ] && h pickunfix "$OUT/06-plan.json")
  if [ -z "$SUB2" ]; then rec SKIP 17 "no subfolder with unfixable camera/scanner names"; else
    W0=$(swap_mb); T0=$(date +%s)
    run_dl 17-titles tidy "$RR" --only "$SUB2" --titles --chat-model phi4-mini --no-folders --no-duplicates --json; RC=$?
    ollama_stop; W1=$(swap_mb)
    stopped && swap_abort 17
    if [ $RC -eq 0 ] && LINE=$(h titles "$PLAN"); then
      rec PASS 17 "AI titles (review only) in $(( $(date +%s) - T0 )) s: $LINE · used swap $W0 → $W1 MB"
    elif [ $RC -eq 4 ]; then rec FAIL 17 "stopped by Dirlume's swap protection (exit 4) · used swap $W0 → $W1 MB"
    else rec FAIL 17 "AI titles exit $RC: ${LINE:-} (see $(rel 17-titles.err) inside the copy)"; fi
  fi
fi

# 18. PARA without the opt-in is refused
run_dl 18-deep deep-scan "$RR"; RC=$?
stopped && swap_abort 18
if [ $RC -eq 2 ] && grep -- '--para' "$OUT/18-deep.out" "$OUT/18-deep.err" >/dev/null; then
  rec PASS 18 "deep scan without --para refused (exit 2, PARA is opt-in)"
else
  rec FAIL 18 "deep scan without --para: exit $RC (want 2 and a refusal)"
fi

# 20. extraction warnings stay in their log
WL="${XDG_CACHE_HOME:-$HOME/.cache}/dirlume/extract-warnings.log"
if [ -f "$WL" ]; then rec PASS 20 "extract-warnings.log: $(wc -l < "$WL" | tr -d ' ') lines (any number is fine; never on screen)"
else rec PASS 20 "extract-warnings.log: not present (0 warnings)"; fi

# 21. CLI cross-check: counts again (tree restored) vs step 6, parts vs step 11
if [ $S6 -eq 1 ]; then
  run_dl 21-tidy tidy "$RR" --json; RC=$?
  stopped && swap_abort 21
  if [ $RC -eq 0 ] && LINE=$(h compare "$OUT/06-tidy.out" "$OUT/21-tidy.out"); then C1=1; else C1=0; fi
  run_dl 21-partition partition "$RR" --json
  if [ -f "$OUT/11-parts.json" ] && PLINE=$(h samestatus "$OUT/11-parts.json" "$OUT/21-partition.out"); then C2=1; else C2=0; fi
  if [ $C1 -eq 1 ] && [ $C2 -eq 1 ]; then rec PASS 21 "CLI tidy counts = step 6 ($LINE) · partition = step 11 ($PLINE)"
  else rec FAIL 21 "CLI tidy: ${LINE:-exit $RC} · partition: ${PLINE:-?}"; fi
else
  rec SKIP 21 "no step-6 counts"
fi

# 22. wrap-up: no models loaded, final swap
if command -v ollama >/dev/null 2>&1; then
  ollama_stop
  NM=$(ollama ps 2>/dev/null | tail -n +2 | grep -c .)
  [ "$NM" -eq 0 ] && rec PASS 22 "ollama ps: no models loaded" || rec FAIL 22 "ollama ps: $NM model(s) still loaded"
else
  rec SKIP 22 "ollama not installed (no models to unload)"
fi
[ "$APPLIED" -gt 0 ] && { log "this run still has $APPLIED applied change(s): restoring"; restore_all; }
finish 0
}

# The steps run in a subshell. If it ends without its SUMMARY (Ctrl-C, a kill, or a shell error), this parent undoes
# what the run applied (count kept in state/applied), compares with the step-10 snapshot and writes the SUMMARY.
SIGNALLED=0
trap 'SIGNALLED=1' INT TERM HUP
( main )
RC=$?
if [ ! -f "$ST/finished" ]; then
  APPLIED=$(cat "$ST/applied" 2>/dev/null); [ -n "$APPLIED" ] || APPLIED=0
  if [ $SIGNALLED -eq 1 ] || [ $RC -eq 130 ]; then
    log "interrupted (Ctrl-C or a signal): restoring the copy"
    rec FAIL X "interrupted before the end"
  else
    log "UNEXPECTED END of the steps (exit $RC): restoring the copy"
    rec FAIL X "the steps ended unexpectedly (exit $RC; a shell error is shown in the terminal)"
  fi
  restore_all
  ( finish 4 )
  RC=4
fi
signal_done
exit $RC
