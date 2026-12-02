"""Dirlume 1.3 naming policy: find BAD names with deterministic rules and clean only those.

Policy (David's, firm):
  * keep the ORIGINAL casing; only clean the text (trim, collapse separators, drop junk tokens);
  * a date is never at the start of a name; it may be a suffix. Shapes: Title, Title-Version,
    Title-Date, Title-Version-Date;
  * keep the separator style the name already uses (space, dash or underscore);
  * good names are never touched, and cleaning is idempotent (a cleaned name is a good name).

check_name() returns the problems and, when rules can fix them, the cleaned name. Camera,
scanner and default names (IMG_1234, scan0001, Untitled) have no title to keep: they are
flagged `needs_title`; a local model may suggest one (titled_name()), otherwise they are
only reported. The same rules apply to folders (no extension handling).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_LEN = 150            # longer names (incl. extension) are flagged as very long
TARGET_LEN = 120         # and shortened to at most this at a word boundary
MAX_BYTES = 255

ISSUE_LABELS = {
    "default": "camera / scanner / default name",
    "copy": "copy marker or (1) duplicate suffix",
    "leading-date": "date at the start (breaks alphabetical sorting)",
    "spaces": "extra whitespace",
    "separators": "repeated or mixed separators",
    "chars": "odd or invalid characters",
    "long": "very long name",
    "double-ext": "doubled extension",
    "junk": "website / download tag",
    "order": "version after the date (policy: Title-Version-Date)",
}

LEADING_DATE_RULE = "no date at the start (a date may be a suffix)"

SEPARATORS = {"auto": "", "space": " ", "dash": "-", "underscore": "_"}

_EXT = re.compile(r"^[A-Za-z0-9]{0,7}[A-Za-z][A-Za-z0-9]{0,7}$")
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_INVALID = re.compile(r'[<>"|?*\\]')
_PIN = re.compile(r"^[_!@#~+]+(?=[^\W_])", re.UNICODE)       # "_Archive", "!Read me": a deliberate sort pin
_DUNDER = re.compile(r"^__\w+__$")
_CAMERA = (r"(?:IMG|IMAG|DSC|DSCN|DSCF|DCIM|PXL|MVIMG|VID|MOV|GOPR|GH\d{2}|SAM|WP|PANO|BURST|P\d{3,})"
           r"[-_ ]?\d{3,}(?:[-_ ]?\d+)*(?:[-_ ](?:BURST\d+|COVER|MP|PORTRAIT|HDR|NIGHT))*")
_SCAN = r"(?:scan|scanned|scanner|scanned[ _-]document)(?:[-_ ]?\d+)*"
_DEFAULT = re.compile(
    r"^(?:"
    + _CAMERA + "|" + _SCAN
    + r"|(?:document|doc|untitled(?:[ _-](?:folder|document))?|new[ _-](?:folder|document|text[ _-]document|"
      r"microsoft[ _-]\w+[ _-]document)|image|img|file|download|downloads|photo|picture|pic|video|audio|"
      r"recording|new[ _-]recording|attachment|unnamed|unknown|noname|output|export|temp|tmp)(?:[-_ ]?\d+)*"
    + r"|(?:screenshot|screen[ _-]shot|bildschirmfoto|capture[ _-]d.[ée]cran|screen[ _-]recording)\b.*"
    + r"|whatsapp[ _-](?:image|video|audio)\b.*"
    + r"|(?:19|20)\d{6}[-_ T]?\d{4,6}(?:[-_ ]?\d+)*"          # bare timestamps 20240301_101112
    + r"|\d+"                                                 # numbers only
    + r")$", re.IGNORECASE)
_DEFAULT_PREFIX = re.compile(r"^(?:" + _CAMERA + "|" + _SCAN + r")[-_ ]+(?=.*[^\W\d_])", re.IGNORECASE | re.UNICODE)
_COPY_PREFIX = re.compile(r"^(?:copy[ _-]of|kopie[ _-]von|copie[ _-]de)[ _-]+(?=\S)", re.IGNORECASE)
_COPY_SUFFIX = re.compile(r"(?:\s*[-_]?\s*\b(?:copy|kopie|copie)(?:\s*\(?\d{1,3}\)?)?|\s*\(\d{1,3}\)|\s*\[\d{1,3}\])$", re.IGNORECASE)
_WEB_TAG = re.compile(r"\s*[\[(](?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:org|com|net|info|io|ru|to|me|cc|se|is|lol|li)[\])]",
                      re.IGNORECASE)
# 1.6.7: every leading-date shape (checked by proposers, the plan validator, live review validation and user edits alike):
# ISO-like (YYYY-MM-DD, YYYYMMDD, YYYY_MM_DD, YYYY.MM.DD, YYYY-MM), day/month first (DD-MM-YYYY, MM-DD-YYYY, DD.MM.YYYY),
# each with an optional time ("HH.MM.SS", "at HH.MM.SS" screenshot style, camera "_HHMMSS").
_LD_TIME = (r"(?:(?:[ _-]at[ _-]|[ T_-])(?P<t>[01]\d|2[0-3])[.:h-]?(?P<mi>[0-5]\d)(?:[.:-]?(?P<se>[0-5]\d))?)?")
_LD_TAIL = r"(?!\d)(?P<sep>[\s_.,;-]+)(?P<rest>.*)$"
_LEAD_DMY = re.compile(
    r"^(?P<a>0?[1-9]|[12]\d|3[01])(?P<s>[-_. ])(?P<b>0?[1-9]|[12]\d|3[01])(?P=s)(?P<y>(?:19|20)\d{2})" + _LD_TIME + _LD_TAIL,
    re.DOTALL | re.IGNORECASE)
_LEAD_ISO = re.compile(
    r"^(?P<y>(?:19|20)\d{2})(?P<s>[-_. ]?)(?P<m>0[1-9]|1[0-2])(?:(?P=s)(?P<d>0[1-9]|[12]\d|3[01]))?" + _LD_TIME + _LD_TAIL,
    re.DOTALL | re.IGNORECASE)


@dataclass
class LeadingDate:
    date: str          # ISO (YYYY-MM-DD / YYYY-MM) or, for an ambiguous DD-MM / MM-DD order, the date as written
    time: str          # "HH.MM.SS" / "HH.MM" or ""
    rest: str          # the name after the date
    sep: str           # the separator that followed the date
    iso: bool = True


def leading_date(stem: str) -> LeadingDate | None:
    """The date (and time) a name STARTS with, when a title follows it ("1984 Novel" is a title, not a date)."""
    for rx in (_LEAD_ISO, _LEAD_DMY):
        m = rx.match(stem or "")
        if not m or not re.search(r"[^\W\d_]", m.group("rest"), re.UNICODE):
            continue
        time_ = ".".join(x for x in (m.group("t"), m.group("mi"), m.group("se")) if x)
        if rx is _LEAD_ISO:
            return LeadingDate(iso_date(m.group("y"), m.group("m"), m.group("d")), time_, m.group("rest"), m.group("sep"))
        a, b = int(m.group("a")), int(m.group("b"))
        if a > 12 or (m.group("s") == "." and b <= 12):     # 25-03-2024 / 06.03.2024: day first (dots = European order)
            day, mon = a, b
        elif b > 12:                                          # 03-25-2024: month first
            day, mon = b, a
        else:                                                 # 04-03-2024: ambiguous, kept as written (moved, not guessed)
            raw = m.group(0)[: m.start("y") + 4 - m.start(0)]
            return LeadingDate(raw, time_, m.group("rest"), m.group("sep"), iso=False)
        if mon > 12:
            return None
        return LeadingDate(iso_date(m.group("y"), f"{mon:02d}", f"{day:02d}"), time_, m.group("rest"), m.group("sep"))
    return None


def move_date_to_end(name: str, is_dir: bool = False) -> str:
    """1.6.7: the same name with a leading date moved to the end (Title-Date); nothing else changes. Returns the name as
    it is when it does not start with a date. Used by every proposer, the review quick fix (d) and user edits."""
    stem, ext = split_ext(name, is_dir)
    ld = leading_date(stem)
    if ld is None:
        return name
    style = separator_style(ld.rest, "")
    if not style:
        style = "_" if "_" in ld.sep else "-" if ("-" in ld.sep and " " not in ld.sep) else " "
    rest = _collapse(ld.rest, style)
    tail = ld.date + (style + ld.time if ld.time else "")
    return f"{rest}{style}{tail}" + (f".{ext}" if ext else "")


_VERSION = r"(?:v|ver|version|rev|r)[ ._-]?\d+(?:\.\d+){0,3}[a-z]?"
# "Report 2024-03-01 v2" -> "Report v2 2024-03-01" (only a full date immediately followed by a version at the very end)
_DATE_THEN_VERSION = re.compile(
    r"^(?P<title>.*?[^\W_].*?)(?P<s1>[ _-]+)(?P<date>(?:19|20)\d{2}(?P<ds>[-_.]?)(?:0[1-9]|1[0-2])(?:(?P=ds)(?:0[1-9]|[12]\d|3[01]))?)"
    r"(?P<s2>[ _-]+)(?P<ver>" + _VERSION + r")$", re.IGNORECASE | re.UNICODE)
_DATE_ANY = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])(?:[-_.]?(0[1-9]|[12]\d|3[01]))?(?!\d)")


@dataclass
class NameCheck:
    name: str                                  # the name as it is
    new: str = ""                              # cleaned name ("" = leave as is)
    issues: list[str] = field(default_factory=list)
    needs_title: bool = False                  # rules cannot build a decent title (IMG_1234, Untitled, scan0001)
    date: str = ""                             # ISO date found in the name (kept as a suffix by titled_name)
    style: str = " "                           # separator style of the name

    @property
    def bad(self) -> bool:
        return bool(self.issues)

    def reason(self) -> str:
        return "; ".join(ISSUE_LABELS.get(i, i) for i in self.issues)


def split_ext(name: str, is_dir: bool = False) -> tuple[str, str]:
    """(stem, ext) — folders and names without a real extension have ext ''."""
    if is_dir:
        return name, ""
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem.strip(" .") or not _EXT.match(ext):
        return name, ""
    return stem, ext


def separator_style(text: str, default: str = " ") -> str:
    """The separator the text predominantly uses between words: ' ', '-' or '_'."""
    counts = {s: len(re.findall(rf"(?<=[^\W_]){re.escape(s)}+(?=[^\W_])", text, re.UNICODE)) for s in (" ", "-", "_")}
    best = max(counts.values())
    if best == 0:
        return default
    for s in (" ", "-", "_"):            # ties: space, then dash, then underscore
        if counts[s] == best:
            return s
    return default


def iso_date(y: str, m: str, d: str | None = None) -> str:
    return f"{y}-{m}" + (f"-{d}" if d else "")


def find_date(text: str) -> str:
    m = _DATE_ANY.search(text or "")
    return iso_date(m.group(1), m.group(2), m.group(3)) if m else ""


def _clean_chars(stem: str, style: str) -> str:
    s = _ZERO_WIDTH.sub("", stem)
    s = _CONTROL.sub(" ", s)
    s = s.replace("/", " - " if style == " " else "-")
    s = re.sub(r"\s*:\s+", " - " if style == " " else "-", s)
    s = s.replace(":", "-")
    return _INVALID.sub("", s)


def _collapse(stem: str, style: str) -> str:
    """Collapse whitespace and repeated / mixed separators; keep ' - ' (Title - Subtitle) and a leading sort pin."""
    pin = ""
    m = _PIN.match(stem)
    if m:
        pin, stem = m.group(0), stem[m.end():]
    s = re.sub(r"\s+", " ", stem)
    s = re.sub(r"_{2,}", "_", s)
    s = re.sub(r"(?<! )-{2,}(?! )", "-", s)
    s = re.sub(r" -{2,} ", " - ", s)
    s = re.sub(r"(?:_-|-_)[-_]*", "-", s)                      # _-_ / -_ / _- -> -
    s = re.sub(r" ?_ ", " ", s)                                  # "a _ b", "a_ b" -> "a b"
    s = re.sub(r" _(?=\S)", " ", s)                              # "a _b" -> "a b"
    s = re.sub(r"(?: - ){2,}| -(?: -)+ ", " - ", s)              # "a - - b" -> "a - b"
    s = re.sub(r"(?<=\S)- (?=\S)", " - " if style == " " else "-", s) if style != " " else s
    s = s.strip(" -_.,;")
    return pin + s


def _truncate(stem: str, keep_tail: str, limit: int) -> str:
    """Shorten stem to `limit` characters at a word boundary, keeping keep_tail (a date suffix)."""
    if len(stem) <= limit:
        return stem
    body = stem[: len(stem) - len(keep_tail)] if keep_tail and stem.endswith(keep_tail) else stem
    room = max(10, limit - len(keep_tail))
    cut = body[:room]
    sp = max(cut.rfind(" "), cut.rfind("-"), cut.rfind("_"))
    if sp > room // 2:
        cut = cut[:sp]
    cut = cut.rstrip(" -_.,;")
    return cut + keep_tail if keep_tail and stem.endswith(keep_tail) else cut


def check_name(name: str, is_dir: bool = False, move_dates: bool = True) -> NameCheck:
    """Classify a file or folder name. Hidden names (starting with '.') are never touched."""
    res = NameCheck(name)
    if not name or name.startswith(".") or name in (".", ".."):
        return res
    stem, ext = split_ext(name, is_dir)
    if _DUNDER.match(stem):
        return res
    issues: list[str] = []
    style = separator_style(stem)
    res.style = style
    s = stem

    if not is_dir and ext and s.lower().endswith("." + ext.lower()) and s[: -len(ext) - 1].strip(" ."):
        s = s[: -len(ext) - 1]
        issues.append("double-ext")
    t = _clean_chars(s, style)
    if t != s:
        issues.append("chars")
        s = t
    t = _WEB_TAG.sub("", s)
    if t != s and t.strip(" -_.,"):
        issues.append("junk")
        s = t
    # copy markers: "Copy of X", "X copy", "X - Copy (2)", "X (1)"
    t, hit = s, False
    for _ in range(4):
        if not (_COPY_PREFIX.search(t) or _COPY_SUFFIX.search(t)):
            break
        u = _COPY_SUFFIX.sub("", _COPY_PREFIX.sub("", t)).rstrip(" -_")
        if u == t or not u.strip(" -_."):
            break
        t, hit = u, True
    if hit:
        issues.append("copy")
        s = t
    # whitespace and separators
    t = re.sub(r"\s+", " ", s).strip()
    if t != s:
        issues.append("spaces")
        s = t
    t = _collapse(s, style)
    if t != s:
        issues.append("separators")
        s = t
    res.date = find_date(s)
    # camera/default names: no title to keep
    if _DEFAULT.match(s):
        issues.insert(0, "default")
        res.issues, res.needs_title = issues, True
        return res
    t = _DEFAULT_PREFIX.sub("", s)
    if t != s:                                   # "IMG_1234 Beach Trip" -> "Beach Trip"
        issues.insert(0, "default")
        pd = re.search(r"(?<!\d)((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", s[: len(s) - len(t)])
        if pd and not find_date(t):              # 1.6.7: "IMG_20240310 Beach Day" keeps its date as a suffix
            res.date = iso_date(pd.group(1), pd.group(2), pd.group(3))
            t = f"{t}{separator_style(t)}{res.date}"
        s = t
    # a date at the start moves to the end (only full dates with a title after them; "1984 Novel" is a title)
    ld = leading_date(s)
    if ld is not None and not move_dates:        # off = the date stays where it is (kept by choice); if another issue
        issues.append("leading-date")            # renames the file, tidy reports it instead of proposing it (1.6.7)
    elif ld is not None:
        issues.append("leading-date")
        rest = _collapse(ld.rest, style)
        rstyle = separator_style(rest, "")
        if not rstyle:
            sep = ld.sep
            rstyle = "_" if "_" in sep else "-" if ("-" in sep and " " not in sep) else " "
        date = ld.date + (rstyle + ld.time if ld.time else "")
        if ld.iso:
            res.date = ld.date
        s = f"{rest}{rstyle}{date}"
    # Title-Date-Version -> Title-Version-Date (the policy order; the date stays the suffix)
    m2 = _DATE_THEN_VERSION.match(s)
    if move_dates and m2 and "leading-date" not in issues:
        issues.append("order")
        s = f"{m2.group('title')}{m2.group('s2')}{m2.group('ver')}{m2.group('s1')}{m2.group('date')}"
    # very long names
    full = s + (f".{ext}" if ext else "")
    if len(full) > MAX_LEN or len(full.encode("utf-8")) > MAX_BYTES:
        issues.append("long")
        tail = ""
        if res.date and s.endswith(res.date):
            tail = s[len(s) - len(res.date) - 1:]
        limit = TARGET_LEN - (len(ext) + 1 if ext else 0)
        s = _truncate(s, tail, limit)
        while len((s + (f".{ext}" if ext else "")).encode("utf-8")) > MAX_BYTES - 10:
            s = s[:-1].rstrip(" -_.,;")
    s = s.strip(" ")
    res.issues = issues
    if issues and not s.strip(" -_.,;"):
        res.needs_title = True
        return res
    if issues:
        new = s + (f".{ext}" if ext else "")
        if new != name:
            res.new = new
        else:       # cosmetic detection only, or a leading date kept by choice (move_dates off): nothing changes
            res.issues = []
    return res


def titled_name(title: str, check: NameCheck, ext: str = "", separator: str = "auto", is_dir: bool = False) -> str:
    """A model-suggested title turned into a policy name: casing kept, cleaned, date only as a suffix."""
    t = str(title or "").strip()
    st, e = split_ext(t, is_dir)
    if e and ext and e.lower() == ext.lower():
        t = st
    t = re.sub(r"^\W*(?:19|20)\d{2}(?:[-_.]\d{2}){1,2}\W*", "", t).strip()     # never a leading date
    t = _WEB_TAG.sub("", _clean_chars(t, " "))
    t = re.sub(r"[^\w .,()&+'@#-]+", " ", t, flags=re.UNICODE)
    sep = SEPARATORS.get(separator, "") or (check.style if check.style != " " and not check.needs_title
                                            and separator_style(split_ext(check.name, is_dir)[0], "") else " ")
    words = t.split()[:10]
    if not words:
        return ""
    t = sep.join(words) if sep != " " else " ".join(words)
    t = _collapse(t, sep)
    if check.date and check.date not in t:
        t = f"{t}{sep}{check.date}"
    t = _truncate(t, "", TARGET_LEN - (len(ext) + 1 if ext else 0))
    name = t + (f".{ext}" if ext else "")
    again = check_name(name, is_dir)
    if again.needs_title:
        return ""
    return again.new or name


def name_problems(name: str, ext: str = "", is_dir: bool = False) -> list[str]:
    """Hard validity of a name a user typed or a plan holds (looser than the PARA check: any letters and punctuation
    a file system accepts, but no separators, control characters, leading dates or hidden names)."""
    out: list[str] = []
    if not name or not name.strip():
        return ["empty name"]
    if "/" in name or "\\" in name or ":" in name or "\0" in name:
        out.append("no path separators (/ \\ :)")
    if _CONTROL.search(name):
        out.append("no control characters")
    if name in (".", "..") or name.startswith((".", " ")) or name.endswith((" ", ".")):
        out.append("must not start with '.' or ' ' or end with ' ' or '.'")
    if len(name.encode("utf-8")) > MAX_BYTES:
        out.append(f"at most {MAX_BYTES} bytes")
    if ext and not is_dir and not name.lower().endswith("." + ext.lower()):
        out.append(f"keep the extension .{ext}")
    stem = split_ext(name, is_dir)[0]
    if leading_date(stem) is not None:
        out.append(LEADING_DATE_RULE)
    return out
