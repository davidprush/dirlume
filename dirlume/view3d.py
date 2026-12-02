"""Textual widget: interactive 3D graph (Kitty/Sixel images or a Braille wireframe)."""

from __future__ import annotations

import math

from textual.binding import Binding
from textual.containers import Vertical
from textual.events import MouseDown, MouseMove, MouseScrollDown, MouseScrollUp, MouseUp, Resize
from textual.message import Message
from textual.timer import Timer
from textual.widgets import Static

from . import themes
from .graph3d import Camera, Scene, render_braille, render_image
from .remote import NO_3D
from .termgfx import Graphics


class View3D(Vertical, can_focus=True):
    """Arrows rotate · shift+arrows pan · +/- zoom · [ ] select · enter expand · space spin ·
    Home reset · g graphics/braille. Mouse: drag rotates, right-drag pans, wheel zooms, click selects."""

    DEFAULT_CSS = """
    View3D > #v3d-hud { color: $text-muted; background: $panel; }
    View3D:focus > #v3d-hud { color: $text; background: $primary 30%; }
    """
    BINDINGS = [
        Binding("left", "rotate(-1, 0)", "Rotate", show=False),
        Binding("right", "rotate(1, 0)", "Rotate", show=False),
        Binding("up", "rotate(0, -1)", "Rotate", show=False),
        Binding("down", "rotate(0, 1)", "Rotate", show=False),
        Binding("shift+left", "pan(-1, 0)", "Pan", show=False),
        Binding("shift+right", "pan(1, 0)", "Pan", show=False),
        Binding("shift+up", "pan(0, 1)", "Pan", show=False),
        Binding("shift+down", "pan(0, -1)", "Pan", show=False),
        Binding("plus,equals_sign", "zoom(1.2)", "Zoom in", show=False),
        Binding("minus,underscore", "zoom(0.8333)", "Zoom out", show=False),
        Binding("left_square_bracket", "step(-1)", "Prev node", show=False),
        Binding("right_square_bracket", "step(1)", "Next node", show=False),
        Binding("backspace", "parent", "Parent", show=False),
        Binding("enter", "expand", "Expand", show=False),
        Binding("space", "spin", "Spin", show=False),
        Binding("home", "reset", "Reset view", show=False),   # 1.6.9: was 0, which hid the app key 0 (Actions tab)
        Binding("g", "toggle_mode", "Graphics/Braille", show=False),
    ]

    class Selected(Message):
        def __init__(self, view: View3D, key: str | None) -> None:
            super().__init__()
            self.view = view
            self.key = key

    def __init__(self, graphics: Graphics, *, id: str | None = None):
        super().__init__(id=id)
        if graphics.pixels:     # 1.7.5: no Kitty / Sixel images (no U+10EEEE placeholders): Braille cells, as in 1.6.4
            graphics = Graphics("braille", graphics.reason, text_ok=graphics.text_ok)
        self.graphics = graphics
        self.mode = "pixels" if graphics.pixels else "braille"
        self.cam = Camera()
        self.scene: Scene | None = None
        self.selected: int | None = None
        self.expanded: set[str] = set()
        self.title = ""
        self.palette = themes.get(None)
        self._source: tuple | None = None
        self._drag: tuple[int, int, int] | None = None
        self._dirty = False
        self._spin: Timer | None = None
        self.render_count = 0

    def compose(self):
        yield Static("", id="v3d-canvas")
        if self.graphics.widget is not None:
            img = self.graphics.widget(id="v3d-image")
            img.display = self.mode == "pixels"
            yield img
        yield Static("", id="v3d-hud")

    def on_mount(self) -> None:
        self.query_one("#v3d-canvas").display = self.mode == "braille"

    # ------------------------------------------------------------ data
    def set_source(self, children, counts, label, title: str, max_nodes: int = 1500) -> None:
        self._source = (children, counts, label, max_nodes)
        self.title = title
        key = self.selected_key()
        self.scene = Scene.build(children, counts, label, title, self.expanded, max_nodes)
        self.selected = self.scene.index.get(key) if key is not None else None
        self.schedule()

    def rebuild(self) -> None:
        if self._source:
            children, counts, label, max_nodes = self._source
            self.set_source(children, counts, label, self.title, max_nodes)

    def selected_key(self) -> str | None:
        if self.scene is None or self.selected is None or self.selected >= len(self.scene.nodes):
            return None
        return self.scene.nodes[self.selected].key

    def select_key(self, key: str | None) -> None:
        if self.scene is None:
            return
        i = self.scene.index.get(key) if key is not None else None
        if i != self.selected:
            self.selected = i
            self.schedule()

    def set_palette(self, pal: themes.Palette) -> None:
        self.palette = pal
        self.schedule()

    # ------------------------------------------------------------ drawing
    def schedule(self) -> None:
        if not self._dirty:
            self._dirty = True
            self.call_after_refresh(self.redraw)

    def on_resize(self, event: Resize) -> None:
        self.schedule()

    def redraw(self) -> None:
        self._dirty = False
        if self.scene is None or not self.is_mounted or not self.is_on_screen:
            return
        canvas = self.query_one("#v3d-canvas", Static)
        size = canvas.size if self.mode == "braille" else self.query_one("#v3d-image").size
        cols, rows = max(10, size.width), max(4, size.height)
        if (self.mode == "braille" or self.graphics.widget is None) and not getattr(self.graphics, "text_ok", True):
            canvas.update(NO_3D)       # 1.7.2: Braille would arrive as '?' glyphs (non-UTF-8 SSH session)
        elif self.mode == "braille" or self.graphics.widget is None:
            canvas.update(render_braille(self.scene, self.cam, cols, rows, self.palette, self.selected))
        else:
            cw, ch = self.graphics.cell
            w, h = cols * cw, rows * ch
            scale = min(1.0, 1600 / max(w, 1), 1000 / max(h, 1))
            img = render_image(self.scene, self.cam, int(w * scale), int(h * scale), self.palette, self.selected,
                               title=self.title)
            self.query_one("#v3d-image").image = img  # type: ignore[attr-defined]
        self.render_count += 1
        self._hud()

    def _hud(self) -> None:
        sel = ""
        if self.scene is not None and self.selected is not None:
            nd = self.scene.nodes[self.selected]
            sel = f" · selected: {nd.label}" + (f" ({nd.count} files)" if nd.kind != "file" else "")
        mode = (self.graphics.mode if self.mode == "pixels" else "braille")
        n = len(self.scene.nodes) if self.scene else 0
        self.query_one("#v3d-hud", Static).update(
            f"3D {mode} · {n} nodes · zoom {self.cam.zoom:.1f}{sel} · ←→↑↓ rotate ⇧ pan +/- zoom [ ] select enter expand ␣ spin g mode")

    # ------------------------------------------------------------ actions
    def action_rotate(self, dx: float, dy: float) -> None:
        self.cam.rotate(dx * math.radians(12), dy * math.radians(9))
        self.schedule()

    def action_pan(self, dx: float, dy: float) -> None:
        self.cam.pan(dx * 0.08, dy * 0.08)
        self.schedule()

    def action_zoom(self, factor: float) -> None:
        self.cam.zoom_by(float(factor))
        self.schedule()

    def action_reset(self) -> None:
        self.cam.reset()
        self.schedule()

    def action_step(self, d: int) -> None:
        if self.scene is None:
            return
        order = self.scene.order()
        pos = order.index(self.selected) if self.selected in order else -1
        self._select(order[(pos + d) % len(order)])

    def action_parent(self) -> None:
        if self.scene is not None and self.selected is not None and self.scene.nodes[self.selected].parent >= 0:
            self._select(self.scene.nodes[self.selected].parent)

    def action_expand(self) -> None:
        """Expand or collapse the files of the selected folder (level of detail)."""
        if self.scene is None or self.selected is None:
            return
        nd = self.scene.nodes[self.selected]
        if nd.kind == "file":
            return
        if nd.key in self.expanded:
            self.expanded.discard(nd.key)
        else:
            self.expanded.add(nd.key)
        self.rebuild()

    def action_spin(self) -> None:
        if self._spin is None:
            self._spin = self.set_interval(0.08, lambda: self.action_rotate(0.25, 0))
        else:
            self._spin.stop()
            self._spin = None

    def action_toggle_mode(self) -> None:
        if self.graphics.widget is None:
            self.app.notify("No Kitty/Sixel graphics in this terminal; Braille mode only.", severity="warning")
            return
        self.mode = "braille" if self.mode == "pixels" else "pixels"
        self.query_one("#v3d-canvas").display = self.mode == "braille"
        self.query_one("#v3d-image").display = self.mode == "pixels"
        self.schedule()

    def _select(self, i: int | None) -> None:
        self.selected = i
        self.schedule()
        self.post_message(self.Selected(self, self.selected_key()))

    # ------------------------------------------------------------ mouse
    def _frac(self, x: int, y: int) -> tuple[float, float]:
        w, h = max(1, self.size.width), max(1, self.size.height - 1)
        return (x + 0.5) / w, (y + 0.5) / h

    def on_mouse_down(self, event: MouseDown) -> None:
        self.focus()
        self._drag = (event.x, event.y, event.button)
        self._moved = False
        self.capture_mouse()

    def on_mouse_move(self, event: MouseMove) -> None:
        if self._drag is None:
            return
        x0, y0, button = self._drag
        dx, dy = event.x - x0, event.y - y0
        if not dx and not dy:
            return
        self._moved = True
        if button == 3 or event.shift:
            self.cam.pan(dx * 0.02, -dy * 0.04)
        else:
            self.cam.rotate(math.radians(4) * dx, math.radians(6) * dy)
        self._drag = (event.x, event.y, button)
        self.schedule()

    def on_mouse_up(self, event: MouseUp) -> None:
        self.release_mouse()
        drag, self._drag = self._drag, None
        if drag is not None and not getattr(self, "_moved", False) and self.scene is not None:
            fx, fy = self._frac(event.x, event.y)
            i = self.scene.pick(fx, fy)
            if i is not None:
                self._select(i)

    def on_mouse_scroll_up(self, event: MouseScrollUp) -> None:
        self.action_zoom(1.15)
        event.stop()

    def on_mouse_scroll_down(self, event: MouseScrollDown) -> None:
        self.action_zoom(1 / 1.15)
        event.stop()
