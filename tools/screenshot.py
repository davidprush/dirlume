#!/usr/bin/env python3
"""Make the README screenshots on a Linux box with Xvfb + Kitty + Chromium.

  tools/screenshot.py ui     OUT.png   Kitty window: menubar open (Organize) + HUD + activity panel
  tools/screenshot.py models OUT.png   Kitty window: first-run model picker (fake Ollama server with 3 models)
  tools/screenshot.py 3d     OUT.png [--braille]   Kitty window: 3D view of a proposal (Kitty graphics, or Braille)
  tools/screenshot.py web    OUT.png   headless Chromium (WebGL via SwiftShader) with the HUD strip
  tools/screenshot.py themes OUT.png   collage of the 3D render in all 22 themes

Env: DISPLAY (an X server, e.g. Xvfb :2), KITTY (kitty binary), DIRLUME (dirlume binary), TREE (folder).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DIRLUME = os.environ.get("DIRLUME") or shutil.which("dirlume") or "dirlume"
KITTY = os.environ.get("KITTY") or shutil.which("kitty") or "kitty"
TREE = Path(os.environ.get("TREE", "/tmp/dirlume-shot-tree"))


def ensure_tree() -> None:
    if not TREE.exists():
        subprocess.run([DIRLUME, "demo-tree", str(TREE), "--files", "600"], check=True, capture_output=True)


def xdo(*a: str) -> str:
    return subprocess.run(["xdotool", *a], capture_output=True, text=True, check=False).stdout.strip()


def tui(out: str, mode: str, braille: bool = False) -> None:
    import json

    from PIL import ImageGrab
    ensure_tree()
    cfg = Path(tempfile.mkdtemp())
    (cfg / "kitty.conf").write_text("font_size 11\nremember_window_size no\ninitial_window_width 1500\n"
                                    "initial_window_height 900\nconfirm_os_window_close 0\n")
    (cfg / "dirlume").mkdir()
    settings = {"model_chosen": mode != "models", "view": {"strategies_after_scan": False}}
    (cfg / "dirlume" / "settings.json").write_text(json.dumps(settings))
    title = f"dirlume-shot-{os.getpid()}"
    env = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR", "TMUX")}
    env.update(XDG_CONFIG_HOME=str(cfg), XDG_CACHE_HOME=str(cfg / "cache"), LIBGL_ALWAYS_SOFTWARE="1",
               DIRLUME_GRAPHICS="braille" if braille else "auto")
    fake = None
    if mode == "models":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
        from fakellm import FakeLLM
        fake = FakeLLM()
        env["OLLAMA_HOST"] = fake.url
    else:
        env["OLLAMA_HOST"] = "127.0.0.1:9"
    proc = subprocess.Popen([KITTY, "--config", str(cfg / "kitty.conf"), "--title", title, DIRLUME, str(TREE), "--port", "0"],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        win = ""
        for _ in range(100):
            win = xdo("search", "--name", title).split("\n")[0]
            if win:
                break
            time.sleep(0.2)
        xdo("windowmove", win, "0", "0")
        xdo("windowactivate", win)
        time.sleep(8)
        seq = {"models": [],
               "3d": ["p", "Right", "Right", "Up", "bracketright", "bracketright", "bracketright", "bracketright", "Return"],
               "ui": ["p", "n", "Right", "Up", "bracketright", "bracketright", "Return", "alt+g"]}[mode]
        for k in seq:
            xdo("key", "--window", win, k)
            time.sleep(0.8)
        time.sleep(3)
        info = subprocess.run(["xwininfo", "-id", win], capture_output=True, text=True).stdout
        val = {k: int(ln.split(":")[1]) for ln in info.splitlines() for k in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height")
               if ln.strip().startswith(k + ":")}
        x, y = val["Absolute upper-left X"], val["Absolute upper-left Y"]
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).crop((x, y, x + val["Width"], y + val["Height"])).save(out)
    finally:
        proc.terminate()
        proc.wait(10)
        if fake:
            fake.close()
    print("wrote", out)


def collage(out: str) -> None:
    from PIL import Image, ImageDraw
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from dirlume import themes
    from dirlume.graph3d import Camera, Scene, render_image
    from dirlume.workspace import Workspace
    ensure_tree()
    ws = Workspace(TREE)
    ws.scan()
    ws.propose()
    kids, counts, label, title = ws.children(ws.selected)
    scene = Scene.build(kids, counts, label, title, set(), 900)
    cam = Camera()
    cam.rotate(0.5, 0.25)
    tw, th, cols = 420, 270, 4
    rows = -(-len(themes.PALETTES) // cols)
    sheet = Image.new("RGB", (tw * cols, th * rows), "black")
    for i, p in enumerate(themes.PALETTES):
        img = render_image(scene, cam, tw, th, p, None, title=p.name).convert("RGB")
        d = ImageDraw.Draw(img)
        d.rectangle((0, th - 22, tw, th), fill=p.surface)
        d.text((8, th - 18), f"{p.name}  ({p.id})", fill=p.accent)
        sheet.paste(img, ((i % cols) * tw, (i // cols) * th))
    sheet.save(out)
    print("wrote", out)


def web(out: str) -> None:
    from playwright.sync_api import sync_playwright
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from dirlume.web import WebServer
    from dirlume.workspace import Workspace
    ensure_tree()
    ws = Workspace(TREE)
    ws.scan()
    ws.propose()
    srv = WebServer(ws, port=0).start()
    args = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--no-sandbox"]
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(args=args)
        except Exception:
            b = p.chromium.launch(args=args, executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"))
        page = b.new_page(viewport={"width": 1500, "height": 900})
        page.goto(srv.url)
        page.wait_for_function("!!(window.dirlume && window.dirlume.g3)", timeout=30000)
        page.select_option("#which", ws.selected)
        page.wait_for_timeout(5000)
        page.evaluate("""() => { const n = window.dirlume.full.nodes.find(n => n.data.type === 'dir' && n.data.depth === 2);
                         if (n) window.dirlume.select(n.data.id); window.dirlume.g3.zoomToFit(0, 30); }""")
        page.wait_for_timeout(1500)
        page.wait_for_selector("#statusbar span[data-hud=theme]")
        page.screenshot(path=out)
        b.close()
    srv.stop()
    print("wrote", out)


if __name__ == "__main__":
    what, dest = sys.argv[1], sys.argv[2]
    if what == "web":
        web(dest)
    elif what == "themes":
        collage(dest)
    else:
        tui(dest, what, "--braille" in sys.argv)
