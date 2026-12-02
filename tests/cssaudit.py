"""CSS audit helpers for the 1.6.3 layout pass: every colour declaration in Dirlume's TCSS and every theme variable,
normalised so that a layout-only change (sizes, spacing, border TYPE) leaves them identical."""
from __future__ import annotations

import importlib
import pkgutil
import re
from dataclasses import asdict, is_dataclass

COLOUR_PROPS = re.compile(r"^(color|background|background-tint|tint|border(-top|-right|-bottom|-left)?|outline(-top|-right|-bottom|-left)?|"
                          r"scrollbar-[a-z-]*color[a-z-]*|link-[a-z-]*(color|background)[a-z-]*|text-opacity|opacity|"
                          r"border-title-(color|background)|border-subtitle-(color|background)|keyline)$")
BORDER_TYPES = {"ascii", "blank", "dashed", "double", "heavy", "hidden", "hkey", "inner", "none", "outer", "panel", "round", "solid",
                "tall", "thick", "vkey", "wide", "block"}
LAYOUT_PROPS = re.compile(r"^(width|height|min-width|min-height|max-width|max-height|padding(-top|-right|-bottom|-left)?|"
                          r"margin(-top|-right|-bottom|-left)?|offset(-x|-y)?|grid-gutter|grid-size|grid-columns|grid-rows|"
                          r"line-pad|scrollbar-size(-vertical|-horizontal)?|column-span|row-span)$")


def css_blocks() -> dict[str, str]:
    """module:Class -> CSS text, for every DEFAULT_CSS / CSS string in the dirlume package."""
    import dirlume
    out: dict[str, str] = {}
    for m in pkgutil.iter_modules(dirlume.__path__):
        if m.name in ("__main__",):
            continue
        mod = importlib.import_module(f"dirlume.{m.name}")
        for name, obj in vars(mod).items():
            if isinstance(obj, type) and obj.__module__ == mod.__name__:
                for attr in ("DEFAULT_CSS", "CSS"):
                    css = obj.__dict__.get(attr)
                    if isinstance(css, str) and css.strip():
                        out[f"{m.name}:{name}.{attr}"] = css
    return out


def rules(css: str):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = " ".join(m.group(1).split())
        for decl in m.group(2).split(";"):
            if ":" in decl:
                prop, val = decl.split(":", 1)
                yield sel, prop.strip(), " ".join(val.split())


def colour_part(prop: str, val: str) -> str:
    if prop.startswith(("border", "outline")) and not prop.startswith(("border-title", "border-subtitle")):
        words = val.split()
        if words and words[0] in BORDER_TYPES:
            words = words[1:]
        return " ".join(words) or "(none)"
    return val


BUTTON_ROLE_SEL = re.compile(r"^Button\.btn-(primary|neutral|dismiss|danger)(:hover|:focus|:focus:hover|\.-active|:focus\.-active|:disabled)?$")


def is_button_role_decl(sel: str, prop: str, colour: str) -> bool:
    """1.6.7 exception: a button role/state declaration (``Button.btn-<role>[:hover|:focus|…]``) whose colour is a
    ``$btn-*`` theme variable (or no border). These are the only colour declarations allowed to differ from 1.6.2."""
    # 1.6.8: plus clearing Textual's own tints (``tint`` / ``background-tint: transparent``) so no face lightens to white
    return bool(BUTTON_ROLE_SEL.match(sel)) and (colour.startswith("$btn-") or colour == "(none)"
                                                 or (prop in ("tint", "background-tint", "background") and colour == "transparent"))
    # 1.7.0: outline buttons sit on the theme's own background (``background: transparent``)


def colour_decls(buttons: bool = True) -> list[tuple[str, str, str]]:
    """Sorted (selector, property, colour) for every colour-bearing declaration, border type stripped.
    ``buttons=False`` leaves out the 1.6.7 button role/state declarations."""
    out = []
    for css in css_blocks().values():
        for sel, prop, val in rules(css):
            if COLOUR_PROPS.match(prop):
                for s in sel.split(","):
                    d = (" ".join(s.split()), prop, colour_part(prop, val))
                    if buttons or not is_button_role_decl(*d):
                        out.append(d)
    return sorted(out)


def theme_variables(buttons: bool = False) -> dict[str, dict]:
    """Every theme's Textual fields; ``buttons=False`` (default) drops the 1.6.7 ``btn-*`` variables."""
    from dirlume import themes
    res = {}
    for p in themes.PALETTES:
        t = p.textual()
        d = asdict(t) if is_dataclass(t) else dict(vars(t))
        if not buttons:
            d["variables"] = {k: v for k, v in d["variables"].items() if not k.startswith("btn-")}
        d["variables"] = {k: v for k, v in d["variables"].items()
                          if k != "pane-fallback" and not k.startswith("block-cursor-")}   # a3 §6.4, a4 §2.5
        res[p.id] = {k: (str(v) if v is not None else None) for k, v in sorted(d.items())}
    return res


def resolved_theme_css(theme_id: str, buttons: bool = False) -> dict[str, str]:
    """The resolved CSS variables Textual derives from a Dirlume theme (all colours); ``btn-*`` left out by default."""
    from dirlume import themes
    t = themes.BY_ID[theme_id].textual()
    return {k: str(v) for k, v in sorted(t.to_color_system().generate().items())
            if (buttons or not k.startswith("btn-")) and k != "pane-fallback"}   # 2.0.0-a3 §6.4 variable left out
