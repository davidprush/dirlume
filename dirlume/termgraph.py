"""In-terminal graph rendering of a folder structure (current or proposed)."""

from __future__ import annotations

from rich.text import Text

from .themes import GRAPH_ACCENT, GRAPH_PALETTE

PALETTE = list(GRAPH_PALETTE)      # 1.7.2: the values live in themes.py


def render(children: dict[str, list[str]], counts: dict[str, int], title: str,
           max_lines: int = 400, show_files: bool = False, label=None,
           palette: tuple[str, ...] | list[str] | None = None, accent: str = GRAPH_ACCENT) -> Text:
    """children: folder -> child keys ('#id' for files). counts: folder -> files below."""
    label = label or (lambda k: k.rpartition("/")[2])
    colours = list(palette or PALETTE)
    total = max(1, counts.get("", 1))
    out = Text()
    out.append(f"◉ {title}", style=f"bold {accent}")
    out.append(f"  {counts.get('', 0)} files\n", style="dim")
    lines = 0

    def walk(node: str, prefix: str, depth: int, colour: str) -> None:
        nonlocal lines
        kids = [k for k in children.get(node, []) if show_files or not k.startswith("#")]
        for i, k in enumerate(kids):
            if lines >= max_lines:
                return
            last = i == len(kids) - 1
            branch = "╰─" if last else "├─"
            col = colours[i % len(colours)] if depth == 0 else colour
            out.append(prefix + branch, style="dim")
            if k.startswith("#"):
                out.append("· " + label(k) + "\n", style="dim")
            else:
                n = counts.get(k, 0)
                bar = "█" * max(1, round(18 * n / total)) if n else ""
                out.append("● ", style=col)
                out.append(label(k), style=f"bold {col}" if depth == 0 else col)
                out.append(f" {n} ", style="dim")
                out.append(bar + "\n", style=col)
            lines += 1
            if not k.startswith("#"):
                walk(k, prefix + ("   " if last else "│  "), depth + 1, col)

    walk("", "", 0, colours[0])
    if lines >= max_lines:
        out.append(f"… truncated at {max_lines} lines\n", style="dim italic")
    return out


def counts_for(paths: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for rel in paths:
        parent = rel.rpartition("/")[0]
        while True:
            counts[parent] = counts.get(parent, 0) + 1
            if not parent:
                break
            parent = parent.rpartition("/")[0]
    return counts
