"""User-entered paths (1.2.1): any folder, any machine — nothing hard-coded.

Every path Dirlume uses (organise root, PARA vault, files/attachments folder, staging, export folder)
is typed by the user in the app, the CLI or settings. check_path() validates one:
  * ~ is expanded; the result is absolute and resolved
  * ~/Desktop (and anything below it) is refused for every role
  * iCloud placeholders (`.Name.icloud`, dataless folders) are refused; writable roles (staging, export)
    are also refused inside iCloud Drive (~/Library/Mobile Documents), where files may be evicted
  * writable roles must not be inside the organise root or the vault — Dirlume never writes to a vault
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from .scan import SF_DATALESS

ROLES = {
    "root": "folder to organise",
    "vault": "PARA vault (read-only)",
    "files": "files/attachments folder",
    "staging": "staging folder",
    "export": "export folder",
}
WRITABLE = {"staging", "export"}


class PathRefused(ValueError):
    pass


def _under(p: Path, base: Path) -> bool:
    return p == base or base in p.parents


def desktop() -> Path:
    return (Path.home() / "Desktop").resolve()


def icloud_drive() -> Path:
    return (Path.home() / "Library" / "Mobile Documents").resolve()


def check_path(value: str | os.PathLike, role: str, must_exist: bool = False, avoid: Sequence[str | os.PathLike] | None = None,
               allow_empty: bool = False) -> Path | None:
    """Validated absolute path for a role, or None when empty and allowed. Raises PathRefused (a ValueError)."""
    what = ROLES.get(role, role)
    text = str(value or "").strip()
    if not text:
        if allow_empty:
            return None
        raise PathRefused(f"Type the {what} path.")
    if "\0" in text:
        raise PathRefused(f"The {what} path contains an invalid character.")
    p = Path(text).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    p = p.resolve()
    if _under(p, desktop()):
        raise PathRefused(f"Refusing ~/Desktop for the {what}. Use a work folder instead.")
    if p.name.endswith(".icloud") and p.name.startswith("."):
        raise PathRefused(f"The {what} is an iCloud placeholder (not downloaded). Download it in Finder first.")
    try:
        st = p.stat()
        if getattr(st, "st_flags", 0) & SF_DATALESS:
            raise PathRefused(f"The {what} is an iCloud placeholder (dataless). Download it in Finder first.")
    except FileNotFoundError:
        if must_exist:
            raise PathRefused(f"The {what} does not exist: check the path.") from None
    except OSError as exc:
        raise PathRefused(f"The {what} cannot be read ({type(exc).__name__}).") from None
    if must_exist and not p.is_dir():
        raise PathRefused(f"The {what} is not a folder.")
    if role in WRITABLE:
        if _under(p, icloud_drive()):
            raise PathRefused(f"Refusing iCloud Drive for the {what}: files there can be evicted. Use a local folder.")
        for other in avoid or []:
            if not other:
                continue
            o = Path(other).expanduser().resolve()
            if _under(p, o):
                raise PathRefused(f"The {what} must be outside {o.name or o} (Dirlume never writes into the scanned folder or the vault).")
    return p
