"""1.5: send a file to the Trash (recoverable), never unlink it.

Order of methods:
  1. DIRLUME_TRASH_DIR (tests / qualify): a move into that folder with a unique name (same volume only);
  2. macOS: NSFileManager.trashItemAtURL — through PyObjC when it is installed, else through ctypes straight into the
     Objective-C runtime (Foundation only: no Finder automation, no permission prompt). 1.5 found on BotMachine that the
     JavaScript-for-Automation route (`osascript -l JavaScript`) moves the file and then crashes (exit 139) before it
     reports the new location, so it is not used;
  3. macOS fallback: a move into the volume's own Trash (~/.Trash on the home volume, <volume>/.Trashes/<uid> elsewhere);
  4. other systems: a move into ROOT/.dirlume/trash/<stamp>/ (same volume, so it is a rename).
The resulting location is returned so the journal can record it and undo can put the file back. If a method fails after
the file has already left its folder, the file is looked up in the volume's Trash by name; if it is not found there,
TrashLost is raised (the caller journals it as trashed with an unknown location, never as skipped). A move across volumes is
refused (it would be a copy + delete), never attempted.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

STATE_DIR = ".dirlume"

class TrashError(OSError):
    pass


class TrashLost(TrashError):
    """The file did go to the Trash, but where exactly is unknown (Finder ▸ Trash ▸ Put Back still works)."""


def _unique(folder: Path, name: str) -> Path:
    cand = folder / name
    if not os.path.lexists(cand):
        return cand
    stem, dot, ext = name.rpartition(".")
    if not stem:
        stem, dot, ext = name, "", ""
    stamp = time.strftime("%H.%M.%S")
    for n in range(1, 10000):
        suffix = f" {stamp}" if n == 1 else f" {stamp} {n}"
        cand = folder / (f"{stem}{suffix}{dot}{ext}")
        if not os.path.lexists(cand):
            return cand
    raise TrashError(f"No free name in {folder}")


def _move_into(path: Path, folder: Path) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    if os.stat(folder).st_dev != os.lstat(path).st_dev:
        raise TrashError("The Trash folder is on another volume; refusing a copy + delete.")
    dst = _unique(folder, path.name)
    os.rename(path, dst)
    return str(dst)


def _pyobjc(path: Path) -> str | None:
    try:
        from Foundation import NSURL, NSFileManager
    except Exception:
        return None
    ok, url, err = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(NSURL.fileURLWithPath_(str(path)), None, None)
    if not ok or url is None:
        raise TrashError(f"macOS refused to move the file to the Trash: {err}")
    return str(url.path())


def _ctypes_objc(path: Path) -> str | None:
    """NSFileManager.trashItemAtURL:resultingItemURL:error: through ctypes (no PyObjC, no subprocess)."""
    import ctypes
    import ctypes.util
    try:
        lib = ctypes.util.find_library("objc")
        if not lib:
            return None
        objc = ctypes.cdll.LoadLibrary(lib)
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Foundation.framework/Foundation")
    except OSError:
        return None
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    vp = ctypes.c_void_p

    def call(obj, sel: bytes, *args, restype=vp, argtypes=()):
        fn = ctypes.CFUNCTYPE(restype, vp, vp, *argtypes)(("objc_msgSend", objc))
        return fn(obj, objc.sel_registerName(sel), *args)

    pool = call(call(objc.objc_getClass(b"NSAutoreleasePool"), b"alloc"), b"init")
    try:
        fm = call(objc.objc_getClass(b"NSFileManager"), b"defaultManager")
        ns = call(objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", os.fsencode(str(path)), argtypes=(ctypes.c_char_p,))
        url = call(objc.objc_getClass(b"NSURL"), b"fileURLWithPath:", ns, argtypes=(vp,))
        if not (fm and ns and url):
            return None
        out, err = vp(), vp()
        ok = call(fm, b"trashItemAtURL:resultingItemURL:error:", url, ctypes.byref(out), ctypes.byref(err), restype=ctypes.c_bool,
                  argtypes=(vp, ctypes.POINTER(vp), ctypes.POINTER(vp)))
        if not ok:
            msg = "unknown error"
            if err.value:
                d = call(err.value, b"localizedDescription")
                if d:
                    msg = (ctypes.string_at(call(d, b"UTF8String")) or b"").decode("utf-8", "replace")
            raise TrashError(f"macOS refused to move the file to the Trash: {msg}")
        if not out.value:
            return None
        p = call(out.value, b"path")
        return os.fsdecode(ctypes.string_at(call(p, b"fileSystemRepresentation"))) if p else None
    finally:
        if pool:
            call(pool, b"drain", restype=None)


def _volume_trash(path: Path, st_dev: int | None = None) -> Path:
    home = Path.home()
    if st_dev is None:
        st_dev = os.lstat(path).st_dev
    try:
        if os.stat(home).st_dev == st_dev:
            return home / ".Trash"
    except OSError:
        pass
    mount = path.resolve().parent
    while mount != mount.parent and os.stat(mount.parent).st_dev == st_dev:
        mount = mount.parent
    return mount / ".Trashes" / str(os.getuid())


def _find_in(folder: Path, name: str, size: int) -> str:
    """The file left its folder, but the Trash call did not say where: look for it by name in the Trash."""
    stem, dot, ext = name.rpartition(".")
    if not stem:
        stem, dot, ext = name, "", ""
    cands = [folder / name] + [folder / f"{stem} {n}{dot}{ext}" for n in range(2, 50)]
    for c in cands:
        try:
            if c.is_file() and c.stat().st_size == size:
                return str(c)
        except OSError:
            continue
    raise TrashLost("The file went to the Trash, but macOS did not report where; use Finder ▸ Trash ▸ Put Back.")


def method(root: Path | str | None = None) -> str:
    """Which method send() will use here (for the summary and tests)."""
    if os.environ.get("DIRLUME_TRASH_DIR"):
        return "folder (DIRLUME_TRASH_DIR)"
    if sys.platform == "darwin":
        return "macOS Trash"
    return f"{STATE_DIR}/trash (no system Trash here)"


def send(path: Path | str, root: Path | str) -> str:
    """Move path to the Trash; return its new absolute location. Raises TrashError (the file stays where it was)."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        raise TrashError("Only regular files go to the Trash.")
    override = os.environ.get("DIRLUME_TRASH_DIR")
    if override:
        return _move_into(p, Path(override).expanduser())
    if sys.platform == "darwin":
        st = os.lstat(p)
        bin_ = _volume_trash(p, st.st_dev)
        failure: Exception | None = None
        for fn in (_pyobjc, _ctypes_objc):
            try:
                got = fn(p)
            except Exception as exc:          # any failure: check where the file is before deciding
                got, failure = None, exc
            if got:
                if os.path.lexists(p):
                    raise TrashError("The Trash reported success but the file is still in place.")
                return got
            if not os.path.lexists(p):
                return _find_in(bin_, p.name, st.st_size)
            if isinstance(failure, TrashError):
                raise failure
        return _move_into(p, bin_)
    return _move_into(p, Path(root) / STATE_DIR / "trash" / time.strftime("%Y%m%d-%H%M%S"))


def restore(location: str, dest: Path) -> None:
    """Put a trashed file back (undo). Raises FileNotFoundError when the Trash was emptied."""
    src = Path(location)
    if not os.path.lexists(src):
        raise FileNotFoundError(location)
    if os.path.lexists(dest):
        raise FileExistsError(str(dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dest)
    except OSError:
        import shutil
        shutil.move(str(src), str(dest))   # restoring from another volume's Trash: copy back, then remove the Trash copy
