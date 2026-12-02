"""3D scene of a folder structure: layout, camera, picking, and two renderers.

* ``render_image`` draws an anti-aliased image with Pillow (shown in the terminal through the
  Kitty graphics protocol or Sixel, and used for screenshots).
* ``render_braille`` draws a coloured wireframe out of Unicode Braille characters (2x4 dots per
  cell) that works in any terminal, including over SSH.

Pure Python (no numpy). The layout is a 3D cone tree: each folder's children fan out on a
golden-angle spiral inside a cone around the parent's direction, so it costs O(n) and stays
legible. Level of detail: files are shown only for expanded folders once the scene is large.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from rich.cells import get_character_cell_size
from rich.style import Style
from rich.text import Text

from .themes import Palette, mix, rgb

GOLDEN = math.pi * (3 - math.sqrt(5))


@dataclass
class Node3D:
    key: str            # '' root, folder path, or '#fid'
    parent: int         # index of parent, -1 for root
    kind: str           # root | dir | file
    label: str
    count: int = 0      # files below (dirs) / 1 (files)
    depth: int = 0
    branch: int = 0     # index of the top-level branch, for colour
    hidden: int = 0     # files hidden by level of detail
    pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    children: list[int] = field(default_factory=list)


@dataclass
class Camera:
    yaw: float = 0.6
    pitch: float = -0.35
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    distance: float = 3.2

    def rotate(self, dyaw: float, dpitch: float) -> None:
        self.yaw = (self.yaw + dyaw) % (2 * math.pi)
        self.pitch = max(-1.55, min(1.55, self.pitch + dpitch))

    def zoom_by(self, factor: float) -> None:
        self.zoom = max(0.2, min(12.0, self.zoom * factor))

    def pan(self, dx: float, dy: float) -> None:
        self.pan_x += dx / self.zoom
        self.pan_y += dy / self.zoom

    def reset(self) -> None:
        self.__init__()  # type: ignore[misc]


class Scene:
    def __init__(self, nodes: list[Node3D]):
        self.nodes = nodes
        self.index = {n.key: i for i, n in enumerate(nodes)}
        self._proj: list[tuple[float, float, float] | None] = []

    # ------------------------------------------------------------ building
    @classmethod
    def build(cls, children: dict[str, list[str]], counts: dict[str, int], label, root_label: str,
              expanded: set[str] | None = None, max_nodes: int = 1500) -> Scene:
        expanded = expanded or set()
        n_dirs = sum(1 for k in children if k)
        n_files = sum(1 for kids in children.values() for k in kids if k.startswith("#"))
        show_all_files = n_dirs + n_files + 1 <= max_nodes
        nodes = [Node3D("", -1, "root", root_label, counts.get("", 0))]
        queue = [0]
        while queue:
            i = queue.pop(0)
            nd = nodes[i]
            kids = children.get(nd.key, [])
            for k in kids:
                is_file = k.startswith("#")
                if is_file and not (show_all_files or nd.key in expanded or (nd.kind == "root" and "" in expanded)):
                    nd.hidden += 1
                    continue
                child = Node3D(k, i, "file" if is_file else "dir", label(k), 1 if is_file else counts.get(k, 0),
                               nd.depth + 1)
                child.branch = len(nd.children) if nd.kind == "root" else nd.branch
                nodes.append(child)
                nd.children.append(len(nodes) - 1)
                if not is_file:
                    queue.append(len(nodes) - 1)
        scene = cls(nodes)
        scene.layout()
        return scene

    def layout(self) -> None:
        nodes = self.nodes
        weight = [1.0] * len(nodes)
        for i in range(len(nodes) - 1, 0, -1):  # BFS order: children after parents
            weight[nodes[i].parent] += weight[i] * 0.5
        dirs: dict[int, tuple[float, float, float]] = {0: (0.0, 1.0, 0.0)}
        nodes[0].pos = (0.0, 0.0, 0.0)
        for i, nd in enumerate(nodes):
            kids = nd.children
            if not kids:
                continue
            n = len(kids)
            kids_sorted = sorted(kids, key=lambda c: -weight[c])
            if nd.kind == "root":
                for j, c in enumerate(kids_sorted):  # Fibonacci sphere
                    y = 1 - 2 * (j + 0.5) / n if n > 1 else 0.0
                    r = math.sqrt(max(0.0, 1 - y * y))
                    th = GOLDEN * j
                    dirs[c] = (math.cos(th) * r, y, math.sin(th) * r)
            else:
                d = dirs[i]
                u, v = _basis(d)
                sub = [c for c in kids_sorted if nodes[c].kind == "dir"]
                files = [c for c in kids_sorted if nodes[c].kind == "file"]
                # folders: a cone around the parent's direction; files: a wide "dandelion" cap
                for group, spread in (
                        (sub, min(1.25, 0.35 + 0.12 * math.sqrt(len(sub) or 1)) / (1 + 0.15 * nd.depth)),
                        (files, min(2.3, 0.9 + 0.1 * math.sqrt(len(files) or 1)))):
                    m = len(group)
                    for j, c in enumerate(group):
                        rr = spread * math.sqrt((j + 0.5) / m) if m > 1 else 0.0
                        ph = GOLDEN * j + (0.7 if group is files else 0.0)
                        cr, sr = math.cos(rr), math.sin(rr)
                        cp, sp = math.cos(ph), math.sin(ph)
                        dirs[c] = _norm(tuple(d[k] * cr + (u[k] * cp + v[k] * sp) * sr for k in range(3)))
            n_files = sum(1 for c in kids if nodes[c].kind == "file")
            for c in kids:
                ch = nodes[c]
                if ch.kind == "file":
                    length = (0.32 + 0.08 * math.sqrt(n_files)) / (1 + 0.2 * nd.depth)
                else:
                    length = (2.4 / (1 + 0.45 * nd.depth)) * (0.8 + 0.12 * math.log1p(weight[c]))
                dd = dirs[c]
                ch.pos = (nd.pos[0] + dd[0] * length, nd.pos[1] + dd[1] * length, nd.pos[2] + dd[2] * length)
        radii = sorted(math.sqrt(x * x + y * y + z * z) for x, y, z in (n.pos for n in nodes))
        radius = radii[int(len(radii) * 0.9)] if radii else 1.0
        radius = radius or 1.0
        for nd in nodes:
            nd.pos = (nd.pos[0] / radius, nd.pos[1] / radius, nd.pos[2] / radius)

    # ------------------------------------------------------------ camera
    def project(self, cam: Camera, w: float, h: float) -> list[tuple[float, float, float] | None]:
        """Screen (x, y, depth) per node; None if behind the camera."""
        cy, sy = math.cos(cam.yaw), math.sin(cam.yaw)
        cp, sp = math.cos(cam.pitch), math.sin(cam.pitch)
        f = min(w, h) * 0.46 * cam.distance * cam.zoom
        out: list[tuple[float, float, float] | None] = []
        for nd in self.nodes:
            x, y, z = nd.pos
            x, z = x * cy - z * sy, x * sy + z * cy
            y, z = y * cp - z * sp, y * sp + z * cp
            z += cam.distance
            if z < 0.15:
                out.append(None)
                continue
            out.append((w / 2 + (x / z + cam.pan_x) * f, h / 2 - (y / z + cam.pan_y) * f, z))
        self._proj = out
        self._wh = (w, h)
        return out

    def pick(self, fx: float, fy: float, max_frac: float = 0.06) -> int | None:
        """Nearest node to a point given as fractions (0..1) of the viewport."""
        if not self._proj:
            return None
        w, h = self._wh
        px, py = fx * w, fy * h
        best, best_d = None, (max_frac * max(w, h)) ** 2
        for i, p in enumerate(self._proj):
            if p is None:
                continue
            d = (p[0] - px) ** 2 + (p[1] - py) ** 2
            if d < best_d:
                best, best_d = i, d
        return best

    def order(self) -> list[int]:
        """Navigation order for next/previous selection: depth-first."""
        out: list[int] = []
        stack = [0]
        while stack:
            i = stack.pop()
            out.append(i)
            stack.extend(reversed(self.nodes[i].children))
        return out

    def colour(self, i: int, pal: Palette) -> str:
        nd = self.nodes[i]
        if nd.kind == "root":
            return pal.secondary
        return pal.branches[nd.branch % len(pal.branches)]

    def label_set(self, selected: int | None, limit: int) -> set[int]:
        dirs = sorted((i for i, n in enumerate(self.nodes) if n.kind == "dir"),
                      key=lambda i: (self.nodes[i].depth, -self.nodes[i].count))
        keep = {0, *dirs[:limit]}
        if selected is not None:
            keep.add(selected)
        return keep


def _norm(v):
    m = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / m, v[1] / m, v[2] / m)


def _basis(d):
    a = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 0.0, 1.0)
    u = _norm((d[1] * a[2] - d[2] * a[1], d[2] * a[0] - d[0] * a[2], d[0] * a[1] - d[1] * a[0]))
    v = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0])
    return u, v


def _fog(t: float) -> float:
    return max(0.0, min(0.75, t))


# ---------------------------------------------------------------- image renderer
_FONTS: dict[int, object] = {}


def _font(size: int):
    from PIL import ImageFont

    if size not in _FONTS:
        for name in _FONT_CANDIDATES:
            try:
                _FONTS[size] = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        else:
            try:
                _FONTS[size] = ImageFont.load_default(size=size)
            except TypeError:  # Pillow < 10.1
                _FONTS[size] = ImageFont.load_default()
    return _FONTS[size]


# Unicode-capable fonts on Linux and macOS, tried in order.
_FONT_CANDIDATES = (
    "DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/SFNS.ttf", "NotoSans-Regular.ttf",
)


def render_image(scene: Scene, cam: Camera, w: int, h: int, pal: Palette, selected: int | None = None,
                 labels: int = 18, title: str = ""):
    """Return a PIL.Image of the scene."""
    from PIL import Image, ImageDraw

    w, h = max(64, int(w)), max(48, int(h))
    img = Image.new("RGB", (w, h), rgb(pal.background))
    draw = ImageDraw.Draw(img, "RGBA")
    proj = scene.project(cam, w, h)
    zs = [p[2] for p in proj if p]
    zmin, zmax = (min(zs), max(zs)) if zs else (1.0, 2.0)
    span = (zmax - zmin) or 1.0
    unit = min(w, h) / 600
    edges = []
    for i, nd in enumerate(scene.nodes):
        if nd.parent >= 0 and proj[i] and proj[nd.parent]:
            edges.append(((proj[i][2] + proj[nd.parent][2]) / 2, i))
    for z, i in sorted(edges, reverse=True):
        a, b = proj[i], proj[scene.nodes[i].parent]
        col = mix(scene.colour(i, pal), pal.background, _fog((z - zmin) / span) + 0.2)
        width = max(1, round((2.2 if scene.nodes[i].kind == "dir" else 1.0) * unit * 1.4 / z))
        draw.line([(a[0], a[1]), (b[0], b[1])], fill=rgb(col), width=width)
    order = sorted((p[2], i) for i, p in enumerate(proj) if p)
    for z, i in reversed(order):
        nd, p = scene.nodes[i], proj[i]
        t = _fog((z - zmin) / span)
        col = mix(scene.colour(i, pal), pal.background, t)
        if nd.kind == "file":
            r = 2.0 * unit * 3.0 / z
        else:
            r = (3.0 + 0.8 * math.sqrt(nd.count)) * unit * 3.0 / z
            r = min(r, 18 * unit)
        if nd.kind == "root":
            r = 11 * unit * 2.4 / z
        draw.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=rgb(col),
                     outline=rgb(mix(col, pal.foreground, 0.35)) if nd.kind != "file" else None)
        if nd.hidden:
            draw.ellipse([p[0] - r - 3, p[1] - r - 3, p[0] + r + 3, p[1] + r + 3], outline=rgb(mix(col, pal.background, 0.4)))
    if selected is not None and proj[selected]:
        p = proj[selected]
        r = 16 * unit
        draw.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], outline=rgb(pal.warning), width=max(2, round(2 * unit)))
    font = _font(max(10, round(13 * unit)))
    boxes: list[tuple[float, float, float, float]] = []
    chosen = sorted(scene.label_set(selected, labels), key=lambda i: (i != selected, scene.nodes[i].depth))
    for i in chosen:
        p = proj[i]
        if not p:
            continue
        nd = scene.nodes[i]
        text = nd.label + (f"  {nd.count}" if nd.kind == "dir" else "")
        if nd.hidden:
            text += f" (+{nd.hidden})"
        x, y = p[0] + 9 * unit, p[1] - 8 * unit
        x0, y0, x1, y1 = draw.textbbox((x, y), text, font=font)
        box = (x0 - 3, y0 - 2, x1 + 3, y1 + 2)
        if i != selected and any(not (box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3]) for b in boxes):
            continue
        boxes.append(box)
        col = pal.warning if i == selected else mix(pal.foreground, pal.background, _fog((p[2] - zmin) / span) * 0.5)
        draw.rounded_rectangle(box, radius=4, fill=(*rgb(pal.surface), 200))
        draw.text((x, y), text, fill=rgb(col), font=font)
    if title:
        draw.text((10 * unit, 8 * unit), title, fill=rgb(pal.muted), font=_font(max(10, round(12 * unit))))
    return img


# ---------------------------------------------------------------- braille renderer
_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))


class _Canvas:
    def __init__(self, cols: int, rows: int):
        self.cols, self.rows = cols, rows
        self.W, self.H = cols * 2, rows * 4
        self.bits = [0] * (cols * rows)
        self.col: list[str | None] = [None] * (cols * rows)
        self.z = [1e9] * (cols * rows)
        self.text: dict[int, tuple[str, str]] = {}

    def dot(self, x: float, y: float, colour: str, z: float) -> None:
        xi, yi = int(x), int(y)
        if 0 <= xi < self.W and 0 <= yi < self.H:
            c = (yi >> 2) * self.cols + (xi >> 1)
            self.bits[c] |= _DOTS[yi & 3][xi & 1]
            if z <= self.z[c]:
                self.z[c], self.col[c] = z, colour

    def line(self, x0, y0, x1, y1, colour, z) -> None:
        steps = int(max(abs(x1 - x0), abs(y1 - y0)))
        if steps > 4000:  # far off-screen: clip by sampling
            steps = 4000
        if steps == 0:
            self.dot(x0, y0, colour, z)
            return
        dx, dy = (x1 - x0) / steps, (y1 - y0) / steps
        for s in range(steps + 1):
            self.dot(x0 + dx * s, y0 + dy * s, colour, z)

    def disk(self, x, y, r, colour, z) -> None:
        ri = math.ceil(r)
        for oy in range(-ri, ri + 1):
            for ox in range(-ri, ri + 1):
                if ox * ox + oy * oy <= r * r + 0.5:
                    self.dot(x + ox, y + oy, colour, z - 0.001)

    def put_text(self, cx: int, cy: int, s: str, colour: str, force: bool = False) -> bool:
        """Write a label into cells; wide (CJK) characters take two cells. Returns False if it
        would overlap another label (unless force)."""
        widths = [get_character_cell_size(ch) for ch in s]
        total = sum(widths)
        if not (0 <= cy < self.rows) or cx >= self.cols:
            return False
        span = range(cy * self.cols + max(cx - 1, 0), cy * self.cols + min(self.cols, cx + total + 1))
        if not force and any(i in self.text for i in span):
            return False
        x = cx
        for ch, wd in zip(s, widths, strict=False):
            if wd == 0:
                continue
            if x < 0 or x + wd > self.cols:
                x += wd
                continue
            for j in range(x, x + wd):  # never leave half of an overwritten wide character behind
                i = cy * self.cols + j
                old = self.text.get(i)
                if old and old[0] == "" and j == x and (i - 1) in self.text:
                    self.text[i - 1] = (" ", self.text[i - 1][1])
                if old and old[0] and get_character_cell_size(old[0]) == 2 and j == x + wd - 1 and (i + 1) in self.text:
                    self.text[i + 1] = (" ", self.text[i + 1][1])
            self.text[cy * self.cols + x] = (ch, colour)
            if wd == 2:
                self.text[cy * self.cols + x + 1] = ("", colour)
            x += wd
        return True

    def to_text(self, pal: Palette) -> Text:
        out = Text(no_wrap=True, overflow="crop")
        bg = pal.background
        for r in range(self.rows):
            run: list[str] = []
            run_style: Style | None = None
            for c in range(self.cols):
                i = r * self.cols + c
                if i in self.text:
                    ch, colour = self.text[i]
                    style = Style(color=colour, bold=True, bgcolor=bg)
                elif self.bits[i]:
                    ch = chr(0x2800 + self.bits[i])
                    style = Style(color=self.col[i] or pal.foreground, bgcolor=bg)
                else:
                    ch, style = " ", Style(bgcolor=bg)
                if style != run_style and run:
                    out.append("".join(run), run_style)
                    run = []
                run_style = style
                run.append(ch)
            if run:
                out.append("".join(run), run_style)
            if r < self.rows - 1:
                out.append("\n")
        return out


def render_braille(scene: Scene, cam: Camera, cols: int, rows: int, pal: Palette, selected: int | None = None,
                   labels: int = 14) -> Text:
    cols, rows = max(10, cols), max(4, rows)
    cv = _Canvas(cols, rows)
    proj = scene.project(cam, cv.W, cv.H)
    zs = [p[2] for p in proj if p]
    zmin, zmax = (min(zs), max(zs)) if zs else (1.0, 2.0)
    span = (zmax - zmin) or 1.0
    for i, nd in enumerate(scene.nodes):
        if nd.parent < 0 or not proj[i] or not proj[nd.parent]:
            continue
        a, b = proj[i], proj[nd.parent]
        z = (a[2] + b[2]) / 2
        cv.line(a[0], a[1], b[0], b[1], mix(scene.colour(i, pal), pal.background, _fog((z - zmin) / span) * 0.8 + 0.15), z)
    for i, nd in enumerate(scene.nodes):
        p = proj[i]
        if not p:
            continue
        col = mix(scene.colour(i, pal), pal.background, _fog((p[2] - zmin) / span) * 0.7)
        if nd.kind == "file":
            cv.dot(p[0], p[1], col, p[2] - 0.01)
        else:
            r = 2.5 if nd.kind == "root" else min(2.5, 0.6 + 0.25 * math.sqrt(nd.count))
            cv.disk(p[0], p[1], r * min(2.0, cam.zoom ** 0.5), col, p[2])
    if selected is not None and proj[selected]:
        p = proj[selected]
        cv.disk(p[0], p[1], 3.0, pal.warning, -1)
    for i in sorted(scene.label_set(selected, labels), key=lambda i: (i != selected, scene.nodes[i].depth)):
        p = proj[i]
        if not p:
            continue
        nd = scene.nodes[i]
        s = ("▶ " if i == selected else "") + nd.label[:28] + (f" {nd.count}" if nd.kind == "dir" else "")
        if nd.hidden:
            s += f"+{nd.hidden}"
        col = pal.warning if i == selected else mix(pal.foreground, pal.background, _fog((p[2] - zmin) / span) * 0.5)
        cv.put_text(int(p[0] / 2) + 2, int(p[1] / 4), s, col, force=i == selected)
    return cv.to_text(pal)
