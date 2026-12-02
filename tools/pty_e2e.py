#!/usr/bin/env python3
"""Drive the real `dirlume` TUI in a tmux pseudo-terminal, pressing every main-screen key and
checking the screen after each one (menubar, HUD, model picker, strategies, naming, tools, and the
1.2 deep-scan review queue at 160x48 and 80x24, the 1.3 Tidy flow + swap protection, the 1.4 partition flow and the
1.5 identical-files review at 120x36, the 1.6 sensitive-files review,
the 1.6.7 finalise-problem -> fix -> finalise path). Usage: pty_e2e.py [dirlume-binary] [tree-dir] [log]"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BIN = sys.argv[1] if len(sys.argv) > 1 else shutil.which("dirlume") or "dirlume"
TREE = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/dirlume-pty-tree")
LOG = Path(sys.argv[3] if len(sys.argv) > 3 else "/tmp/dirlume-pty.log")
S = f"dirlume-e2e-{os.getpid()}"
SOCKET = S
results: list[tuple[str, bool, str]] = []
sys.path.insert(0, str(Path(__file__).resolve().parent))
from frame_scan import scan_text  # noqa: E402  (1.6.6: doubled frames / open boxes on the real terminal)


def tmux(*a: str) -> str:
    return subprocess.run(["tmux", "-L", SOCKET, *a], capture_output=True, text=True, check=False).stdout


def screen() -> str:
    return tmux("capture-pane", "-p", "-t", S)


def keys(*k: str, lit: bool = False) -> None:
    tmux("send-keys", "-t", S, *(["-l"] if lit else []), *k)
    if "Escape" in k:  # let the terminal parser time out, or ESC+next key arrives as Alt+key
        time.sleep(0.5)


def wait(pred, timeout=15.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred(screen()):
            return True
        time.sleep(0.15)
    return False


def step(name: str, k: list[str] | None, pred, timeout=8.0, lit=False) -> bool:
    if k:
        keys(*k, lit=lit)
    ok = wait(pred, timeout)
    if not ok:
        Path(str(LOG) + f".fail-{len(results)}.txt").write_text(screen())
    last = [ln for ln in screen().splitlines() if ln.strip()]
    results.append((name, ok, (last[-2] if len(last) > 1 else "").strip()[:110]))
    print(("PASS " if ok else "FAIL ") + name, flush=True)
    return ok


def main() -> int:
    if TREE.exists():
        shutil.rmtree(TREE)
    subprocess.run([BIN, "demo-tree", str(TREE), "--files", "250"], check=True, capture_output=True)
    sess = TREE.parent / "pty-session.json"
    sess.unlink(missing_ok=True)
    shutil.rmtree(TREE.parent / "pty-cfg", ignore_errors=True)  # start from the default theme
    tmux("kill-session", "-t", S)
    env = (f"env -u NO_COLOR -u FORCE_COLOR XDG_CONFIG_HOME={TREE.parent}/pty-cfg XDG_CACHE_HOME={TREE.parent}/pty-cache "
           "OLLAMA_HOST=127.0.0.1:9 TERM=xterm-256color COLUMNS=160 LINES=48")
    tmux("new-session", "-d", "-s", S, "-x", "160", "-y", "48", f"{env} {BIN} {TREE} --port 0; sleep 30")
    st = lambda txt: (lambda s: txt in s)  # noqa: E731
    dlg = st
    hud = lambda txt: (lambda s: any(txt in ln for ln in s.splitlines()[-3:]))  # noqa: E731
    step("menubar is drawn, no footer", None, lambda s: s.splitlines()[0].lstrip().startswith("Dirlume") and "Organize" in s.splitlines()[0], 15)
    step("first run: model picker before scanning", None, st("Choose a model — before scanning"), 15)
    step("picker shows memory and probed servers", None, lambda s: "GiB total" in s and "Servers:" in s, 15)
    step("n chooses rules only, scan starts", ["n"], st("Suggested organisation strategies"), 30)
    step("strategy list is ranked with naming", None, lambda s: "Score" in s and "Naming" in s and "PARA" in s)
    time.sleep(0.5)
    step("enter uses the top strategy", ["Enter"], lambda s: "PROPOSAL  1/" in s and "Chronological" in s, 15)
    step("HUD shows server/model/RAM/theme", None, lambda s: all(k in s for k in ("SERVER", "MODEL", "RAM", "THEME", "PENDING")))
    step("p proposes every method", ["p"], hud("PROPOSAL  1/1"), 15)
    step("n next proposal", ["n"], hud("PROPOSAL  2/1"))
    step("N previous proposal", ["N"], hud("PROPOSAL  1/1"))
    step("v toggles current/proposal", ["v"], st("Current structure"))
    step("v back to proposal", ["v"], hud("PROPOSAL  1/1"))
    tabs = ["2D graph", "Details", "Compare", "Dry run", "Strategies", "Insights", "Search"]
    for k, tab in zip("2345678", tabs, strict=True):
        step(f"{k} opens the {tab} tab", [k], lambda s, tab=tab: tab in s)
    keys("Escape")
    step("1 back to 3D", ["1"], lambda s: any(0x2800 < ord(c) <= 0x28FF for c in s))
    step("F10 opens the File menu", ["F10"], st("Open folder…"))
    step("right arrow moves to Edit", ["Right"], st("Rename selection"))
    keys("Escape")
    for hot, item in [("g", "Hybrid builder"), ("n", "Name-Version-Date"), ("t", "Find duplicates"), ("y", "Undo latest change"),
                      ("m", "Choose model"), ("s", "Pick theme"), ("h", "About Dirlume")]:
        step(f"alt+{hot} opens its menu", [f"M-{hot}"], st(item))
        keys("Escape")
    step("arrows rotate the 3D view", ["Left", "Left", "Up"], st("zoom 1.0"))
    step("+ zooms in", ["+"], st("zoom 1.2"))
    step("Home resets the camera (1.6.9: was 0)", ["+", "Home"], st("zoom 1.0"))
    step("] selects the next node", ["]", "]"], st("selected:"))
    step("m opens move", ["m"], dlg("Move to folder"))
    keys("Escape")
    step("h opens the hybrid builder", ["h"], dlg("Top-level method"))
    keys("Escape")
    step("c opens naming conventions", ["c"], dlg("Naming conventions"))
    step("naming preview table", None, st("Current name"))
    keys("Escape")
    step("k opens strategies", ["k"], dlg("Suggested organisation strategies"))
    keys("Escape")
    step("D finds duplicates", ["D"], st("reclaimable"), 20)
    keys("Escape")
    step("R opens the rules editor", ["R"], dlg("Rules — conditions"))
    keys("Escape")
    step("i opens insights", ["i"], st("by kind"))
    step("d duplicates the proposal", ["d"], st("Duplicated"))
    step("A hides the activity panel", ["A"], lambda s: "log:" not in s)
    step("A shows it again", ["A"], st("log:"))
    step("t cycles the theme", ["t"], hud("THEME  Catpp"))  # the HUD may cut the name to "Catpp…" at 160 columns
    step("T opens the theme picker", ["T"], dlg("Kanagawa"))
    keys("Escape")
    step("? opens the key help", ["?"], st("(alt+f)"))
    keys("Escape")
    step("S opens scan settings", ["S"], dlg("Scan settings"))
    keys("Escape")
    step("M opens the model picker", ["M"], st("Choose a model"))
    keys("Escape")
    step("l without a model explains", ["l"], lambda s: "rules" in s.lower())
    step("U with nothing applied", ["U"], st("No applied changes"))
    step("w starts the web view", ["w"], st("Web view at http://"))
    step("w stops the web view", ["w"], st("Web view stopped"))
    step("a opens the apply dialog with a dry run", ["a"], dlg("dry run"))
    keys("Escape")
    step("ctrl+s asks for a session path", ["C-s"], dlg("Save session to"))
    time.sleep(0.4)
    keys("C-u")
    keys(str(sess), lit=True)
    step("session saved", ["Enter"], lambda s: sess.exists())
    step("ctrl+o asks for a session to load", ["C-o"], dlg("Load session from"))
    keys("Enter")
    step("session loaded", None, st("Loaded session"))
    step("o opens the folder picker", ["o"], dlg("Choose the folder to organise"))
    keys("Escape")
    step("s rescans (incremental)", ["s"], st("unchanged"), 20)
    # Real navigation, not just a widget-model check: leave Search and inspect
    # Strategies after arrowing to a nonfirst row and returning from another tab.
    step("6 focuses Strategies", ["6"], st("Naming"))
    keys("Home", "Down", "Down")
    time.sleep(0.8)
    marked = lambda s: [ln.strip() for ln in s.splitlines() if "*" in ln and "PARA" not in ln.split("*")[0]]  # noqa: E731
    chosen = marked(screen())
    step("nonfirst strategy remains marked", None, lambda s: bool(chosen) and marked(s) == chosen)
    step("2 leaves Strategies", ["2"], st("2D graph"))
    step("6 restores chosen strategy mark", ["6"], lambda s: bool(chosen) and marked(s) == chosen)
    # 1.2: deep scan -> per-file review queue -> plan hash, then the same queue at 80x24
    step("P opens the deep-scan dialog (PARA opt-in, local only)", ["P"], dlg("PARA mode (opt-in)"))
    step("Enter without the opt-in tick is refused", ["Tab", "Enter"], dlg("PARA mode is opt-in"))
    step("shift-tab returns to the opt-in box", ["BTab"], dlg("PARA mode (opt-in)"))
    step("space ticks the PARA opt-in", ["Space"], dlg("PARA mode (opt-in)"))
    step("tab moves to the server field", ["Tab"], dlg("PARA mode (opt-in)"))
    step("Enter starts a rules-only deep scan, queue opens", ["Enter"], lambda s: "pending" in s and "Accept (a)" in s and "Undo all" in s, 40)
    step("160x48: the queue has one frame (no doubled border, no open box)", None, lambda s: not scan_text(s))
    step("a accepts the first file", ["a"], st("1 accepted"))
    step("x rejects the next file", ["x"], st("1 rejected"))
    step("e opens the item editor", ["e"], dlg("Save + accept"))
    keys("Escape")
    step("esc closes the queue and saves", ["Escape"], st("Review saved"))
    step("q quits cleanly", ["q"], lambda s: "Organize" not in s, 10)
    # same folder in a fresh 80x24 terminal: the saved review queue must be fully usable
    tmux("kill-session", "-t", S)
    small = env.replace("COLUMNS=160 LINES=48", "COLUMNS=80 LINES=24")
    tmux("new-session", "-d", "-s", S, "-x", "80", "-y", "24", f"{small} {BIN} {TREE} --port 0; sleep 30")
    step("80x24: app starts with the menubar", None, lambda s: "Organize" in s.splitlines()[0], 20)
    wait(lambda s: "Suggested organisation strategies" in s, 20)
    keys("Escape")
    step("80x24: V reopens the saved queue with its button row", ["V"],
         lambda s: "1 accepted" in s and "1 rejected" in s and "Accept (a)" in s and "Close (esc)" in s
         and len(s.splitlines()) <= 24, 15)
    step("80x24: the queue has one frame (no doubled border, no open box)", None, lambda s: not scan_text(s))
    step("80x24: A accepts all confident files", ["A"], lambda s: "accepted" in s and "1 rejected" in s)
    step("80x24: h finalises and shows the plan hash", ["h"], dlg("Reviewed plan hash"))
    keys("Escape")
    step("80x24: q quits cleanly", ["q"], lambda s: "Organize" not in s, 10)
    # 1.3: Tidy is the first action — z → review before/after → accept all → hash → apply (menu) → undo
    tidy = TREE.parent / "tidy-tree"
    shutil.rmtree(tidy, ignore_errors=True)
    for rel, text in {"Projects Alpha/2024-03-01 Kickoff Notes.md": "fictional kickoff", "Projects Alpha/Good Name.txt": "good",
                      "Projects Alpha/Harbour Map (1).txt": "fictional map", "Reference/Report  draft.md": "draft",
                      "Reference/lantern.txt": "same", "Projects Alpha/Old/lantern-backup.txt": "same",
                      "2023-05-02 Trip Photos/beach.txt": "sand"}.items():
        (tidy / rel).parent.mkdir(parents=True, exist_ok=True)
        (tidy / rel).write_text(text)
    before = sorted(p.relative_to(tidy).as_posix() for p in tidy.rglob("*"))
    tmux("kill-session", "-t", S)
    mid = env.replace("COLUMNS=160 LINES=48", "COLUMNS=120 LINES=36")
    tmux("new-session", "-d", "-s", S, "-x", "120", "-y", "36", f"{mid} {BIN} '{tidy}' --port 0; sleep 30")
    step("tidy: app starts", None, lambda s: "Organize" in s.splitlines()[0], 20)
    wait(lambda s: "Suggested organisation strategies" in s, 20)
    keys("Escape")
    step("tidy: HUD shows swap protection on", None, hud("on 512/1024 MB"), 10)
    step("actions: the Actions tab is the landing tab, six numbered steps (1.6.8)", None,
         lambda s: "1 Scan / Tidy (z)" in s and "6 Undo / History (U)" in s and "Next: step" in s, 10)
    step("actions: disabled steps show their reason", None, st("disabled: Finalise the plan first"), 5)
    # 1.6.9: 0 returns to Actions from every tab (1.6.8: the 3D view's own 0 = reset won). Search (8) is left out: its
    # search box has the focus there, so a digit is typed into it, as it should be.
    for k in ("1", "2", "3", "4", "5", "6", "7", "9"):
        keys(k)
        time.sleep(0.4)
        step(f"actions: 0 returns to Actions from tab {k} (1.6.9)", ["0"], lambda s: "Next: step" in s and "1 Scan / Tidy (z)" in s, 5)
    step("tidy: alt+g lists Tidy first", ["M-g"], st("Tidy this folder (keeps structure, bad names only)"))
    keys("Escape")
    step("tidy: z opens the tidy dialog", ["z"], dlg("Tidy — keeps your folders"))
    step("tidy: dialog shows swap protection", None, st("Swap protection (protects Apple Silicon SSD from wear): on"))
    step("tidy: Enter scans; queue shows before → after", ["Enter"],
         lambda s: "Before" in s and "After" in s and "Kickoff Notes 2024-03-01.md" in s and "5 pending" in s, 40)
    step("tidy: A accepts all", ["A"], st("5 accepted"))
    step("tidy: h finalises the plan hash", ["h"], dlg("Reviewed plan hash"))
    keys("Escape")
    step("actions: step 3 shows the finalised hash, step 4 (dry run) is next", None,
         lambda s: "finalised · hash" in s and "disabled: Run the dry run for this hash first" in s, 10)
    keys("M-g")
    time.sleep(0.6)
    step("tidy: Organize ▸ Apply reviewed plan asks for the hash", ["Down", "Down", "Down", "Down", "Down", "Down", "Enter"],
         dlg("Approve plan hash"))
    step("tidy: Enter asks to confirm (Cancel focused)", ["Enter"], dlg("Apply now"))
    step("tidy: Apply now applies in place", ["BTab", "Enter"], lambda s: (tidy / "Trip Photos 2023-05-02" / "beach.txt").exists()
         and (tidy / "_Duplicates" / "Projects Alpha" / "Old" / "lantern-backup.txt").exists(), 20)
    step("tidy: u undoes it", ["u"], lambda s: sorted(p.relative_to(tidy).as_posix() for p in tidy.rglob("*")
                                                      if ".dirlume" not in p.relative_to(tidy).parts) == before, 20)
    # 1.6.5: the same accepted plan again, from Tools ▸ Apply changes… (counts + plan hash → dry run → apply → undo)
    step("apply: HUD shows the accepted changes and where to apply them", None, hud("ACCEPTED"), 10)
    keys("M-t")
    time.sleep(0.6)
    step("apply: Tools ▸ Apply changes… shows counts and the plan hash", ["Down", "Down", "Down", "Down", "Down", "Enter"],
         lambda s: "Apply changes — the reviewed plan" in s and "accepted changes" in s and "Plan hash" in s)
    step("apply: Dry run checks every file and changes nothing", ["Enter"],
         lambda s: "Dry run OK" in s and not (tidy / "Trip Photos 2023-05-02").exists(), 20)
    step("apply: a second Enter after the dry run does NOT apply (1.6.8)", ["Enter"],
         lambda s: "Apply changes — the reviewed plan" not in s and sorted(p.relative_to(tidy).as_posix() for p in tidy.rglob("*")
                                                                         if ".dirlume" not in p.relative_to(tidy).parts) == before)
    keys("M-t")
    time.sleep(0.6)
    step("apply: reopen Tools ▸ Apply changes…", ["Down", "Down", "Down", "Down", "Down", "Enter"],
         lambda s: "Apply changes — the reviewed plan" in s)
    step("apply: dry run again", ["Enter"], st("Dry run OK"), 20)
    step("apply: Apply asks to confirm (Cancel focused)", ["BTab", "Enter"], dlg("Apply now"))
    step("apply: Apply now applies in place", ["BTab", "Enter"], lambda s: (tidy / "Trip Photos 2023-05-02" / "beach.txt").exists(), 20)
    step("apply: u undoes it", ["u"], lambda s: sorted(p.relative_to(tidy).as_posix() for p in tidy.rglob("*")
                                                       if ".dirlume" not in p.relative_to(tidy).parts) == before, 20)
    # 1.5: identical files — the dialog offers consolidate / Trash / PERMANENT; review filter `identical`; k = another keeper
    step("identical: dialog offers Trash and PERMANENT delete (both unticked)", ["z"],
         lambda s: "Delete to the Trash (restorable)" in s and "PERMANENTLY delete (no undo)" in s)
    step("identical: Enter scans (consolidate is the default)", ["Enter"], lambda s: "5 pending" in s and "identical" in s, 40)
    step("identical: f f filters to identical files", ["f", "f"], st("showing identical files (1)"))
    step("identical: detail shows the keeper and its reason", None, lambda s: "keeper:" in s and "keeper stays" in s)
    step("identical: k makes the other copy the keeper", ["k"], lambda s: "chosen by you" in s or "Keeper is now" in s)
    keys("Escape")
    step("identical: HUD shows groups, extra copies and the mode", None, lambda s: "IDENT" in s and "1 groups" in s, 10)
    # 1.6: sensitive files — a synthetic routing + account line; review filter `sensitive`; category only, never the text
    sens_file = tidy / "Notes" / "synthetic bank.txt"
    sens_file.parent.mkdir(parents=True, exist_ok=True)
    sens_file.write_text("Routing number " + "0110" + "00015" + " Account " + "1234567" + "8901\n")
    step("sensitive: dialog offers the sensitive-files option (ticked)", ["z"],
         lambda s: "Sensitive files (PII, keys, credentials)" in s)
    step("sensitive: Enter scans", ["Enter"], lambda s: "6 pending" in s, 40)
    step("sensitive: f×4 filters to sensitive files", ["f", "f", "f", "f"], st("showing sensitive files (1)"))
    step("sensitive: row shows the category, Reason column + detail the reason code — never the matched text", None,
         lambda s: "S:Financ" in s and "routing_account" in s and "Reason" in s and "011000015" not in s)
    keys("Escape")
    sens_file.unlink()
    step("tidy: Tools menu has the swap protection setting", ["M-t"], st("Swap protection (protects Apple Silicon SSD from wear)"))
    keys("Escape")
    # 1.4: partitioning — W → build → parts table → n = next part opens the tidy dialog with a fixed scope
    step("parts: W opens the partition dialog", ["W"], dlg("Partition — work through a large folder"))
    step("parts: Enter builds the parts table", ["Enter"], lambda s: "Partition · by both" in s and "dupes" in s and "final" in s, 20)
    step("parts: n opens the next part in the tidy dialog", ["n"], st("Part dupes:"))
    keys("Escape")
    step("parts: W reopens the saved parts (resumable)", ["W"], st("parts finished"))
    keys("Escape")
    step("parts: Organize ▸ Deep scan says PARA is opt-in", ["P"], st("PARA mode (opt-in)"))
    keys("Escape")
    step("tidy: q quits cleanly", ["q"], lambda s: "Organize" not in s, 10)
    # 1.6.7: a plan saved with leading-date rows (as 1.6.6 saved them): Finalise fails -> the dialog names the row ->
    # Show the problem item -> Review filtered to problems -> d fixes each -> Finalise + hash succeeds
    lead = TREE.parent / "lead-tree"
    shutil.rmtree(lead, ignore_errors=True)
    subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "leading_date_tree.py"), str(lead), "--stale-plan"],
                   check=True, capture_output=True, env={**os.environ, "XDG_CONFIG_HOME": f"{TREE.parent}/pty-cfg",
                                                         "XDG_CACHE_HOME": f"{TREE.parent}/pty-cache", "OLLAMA_URL": "http://127.0.0.1:9"})
    tmux("kill-session", "-t", S)
    tmux("new-session", "-d", "-s", S, "-x", "140", "-y", "40",
         f"{env.replace('COLUMNS=160 LINES=48', 'COLUMNS=140 LINES=40')} {BIN} '{lead}' --port 0; sleep 30")
    step("problem: app starts on the leading-date tree", None, lambda s: "Organize" in s.splitlines()[0], 20)
    wait(lambda s: "Suggested organisation strategies" in s, 20)
    keys("Escape")
    step("problem: V opens the saved plan with 2 rows marked !", ["V"], lambda s: "2 problems (! rows" in s, 15)
    step("problem: h -> Finalise fails; the dialog names row, change and rule", ["h"],
         lambda s: "Finalise + hash — the reviewed plan" in s and "row 1 of 19" in s and "identical copy" in s
         and "rule broken" in s and "Show the problem item" in s, 15)
    step("problem: the error dialog has one frame", None, lambda s: not scan_text(s))
    step("problem: Enter (Show the problem item) opens Review filtered to problems", ["Enter"],
         lambda s: "showing problem rows (break a rule) (2)" in s and "! problem: name: no date at the start" in s, 15)
    step("problem: the filtered review has one frame", None, lambda s: not scan_text(s))
    step("problem: d moves the date to the end (1 problem left)", ["d"], lambda s: "1 problem (! rows" in s)
    step("problem: down + d fixes the second (no problems left)", ["Down", "d"],
         lambda s: "problems (" not in s and "problem (" not in s and "Shared Agenda 2024-03-15" in s.replace("_Duplicates/", ""))
    step("problem: h finalises and shows the plan hash", ["h"], dlg("Reviewed plan hash"), 15)
    keys("Escape")
    step("problem: q quits cleanly", ["q"], lambda s: "Organize" not in s, 10)
    cfg = TREE.parent / "pty-cfg" / "dirlume" / "settings.json"
    data = json.loads(cfg.read_text()) if cfg.exists() else {}
    results.append(("settings persisted (theme, model choice, activity)",
                    data.get("theme") == "catppuccin" and data.get("model_chosen") is True and data.get("view", {}).get("activity") is True,
                    str(cfg)))
    tmux("kill-session", "-t", S)
    tmux("kill-server")  # only this driver's private socket, never the shared tmux server
    ok = sum(r[1] for r in results)
    LOG.write_text(json.dumps({"binary": BIN, "passed": ok, "total": len(results), "steps": results}, indent=1))
    print(f"{ok}/{len(results)} steps passed; log {LOG}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    os.environ.pop("TMUX", None)
    raise SystemExit(main())
