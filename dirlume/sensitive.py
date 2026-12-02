"""1.6: sensitive-file detection (PII, private keys, credentials).

Deterministic detectors run first and need no model. Each file is read ONCE, through a bounded window (the first
WINDOW bytes); dataless / iCloud placeholders are never opened, and binary files are judged by their name and
extension only. Every hit carries a category (a subfolder of `_Sensitive_Data`) and a confidence.

Categories: Keys · Credentials · Identity · Financial · Medical · Other.

Privacy contract: nothing this module returns holds matched text. A Hit has a category, a rule id (e.g. "pem-private",
"luhn-card") and a confidence; the matched bytes never leave the function that read them. Callers log and report
counts per category only. The optional local classifier (classify_ai, only with --with-ai / sensitive_ai) is the one
place file text goes, and only to a LOCAL model server (localonly.check_endpoint) under the swap guard.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

FOLDER = "_Sensitive_Data"
CATEGORIES = ("Keys", "Credentials", "Identity", "Financial", "Medical", "Other")
PRIORITY = {c: i for i, c in enumerate(CATEGORIES)}
WINDOW = 256 * 1024             # bytes read per file, at most
MIN_CONFIDENCE = 0.6            # hits below this are not proposed (1.6.2: and weak hits never are)
AI_VERSION = "sensitive-ai-1"
AI_EXT = {"pdf", "doc", "docx", "txt", "md", "rtf", "odt", "csv", "xls", "xlsx", "json", "xml", "html", "htm", "eml"}
AI_SYSTEM = ("You check whether a document holds sensitive personal data. Reply with JSON only: "
             "{\"category\": \"none|Identity|Financial|Medical|Credentials|Other\", \"confidence\": 0.0-1.0}. "
             "Identity: passport, ID card, driver licence, birth certificate, social security. Financial: tax forms, bank or "
             "card statements, payslips, account numbers. Medical: health records, diagnoses, prescriptions, lab results, "
             "insurance claims. Credentials: passwords, keys, tokens. Other: other private personal data. "
             "Ordinary documents, articles, manuals and books are none.")


STRONG, WEAK = "strong", "weak"
# 1.6.2 reason codes (short, stable; shown in the review and counted in --json; never the matched text)
REASONS = {
    "pem-private": "pem_private_key", "openssh-private": "openssh_private_key", "pgp-private": "pgp_private_key",
    "putty-private": "putty_private_key", "certificate": "certificate", "keepass-db": "keepass_db", "keychain-db": "keychain_db",
    "java-keystore": "java_keystore", "pkcs12": "pkcs12_container", "aws-access-key": "aws_access_key", "aws-secret": "aws_secret_key",
    "gcp-service-account": "gcp_service_account", "google-api-key": "google_api_key", "github-token": "github_token",
    "github-pat": "github_token", "slack-token": "slack_token", "slack-webhook": "slack_webhook", "openai-key": "openai_key",
    "stripe-key": "stripe_key", "netrc-password": "netrc_password", "git-credentials": "git_credentials_url",
    "pgpass-entry": "pgpass_entry", "htpasswd-hash": "htpasswd_hash", "oauth-client-secret": "oauth_client_secret",
    "docker-auth": "docker_auth", "secret-assignment": "keyword_kv", "us-ssn": "ssn_valid", "luhn-card": "luhn_card",
    "bank-routing-account": "routing_account", "form-w2": "tax_form", "form-1040": "tax_form", "form-1099": "tax_form",
    "passport": "passport_doc", "driver-licence": "licence_doc", "medical-record": "medical_record",
    "local-classifier": "ai_classifier", "identical-copy": "identical_copy",
}


@dataclass(frozen=True)
class Hit:
    category: str
    rule: str
    confidence: float
    reason: str = ""            # 1.6.2: short reason code (pem_private_key, luhn_card, keyword_kv, filename_only, in_project …)
    strength: str = STRONG      # 1.6.2: strong = proposed; weak = report-only (never moved)

    @property
    def code(self) -> str:
        return self.reason or REASONS.get(self.rule, "filename_only" if self.rule.startswith(("name-", "ext-")) else self.rule)

    @property
    def strong(self) -> bool:
        return self.strength == STRONG

    def weak(self, reason: str = "") -> Hit:
        return Hit(self.category, self.rule, self.confidence, reason or self.code, WEAK)

    def why(self) -> str:
        """A reason line for the review: the reason code only, never the matched text."""
        return (f"sensitive ({self.category}): reason {self.code} ({self.strength}), confidence {self.confidence:.2f}; "
                "matched text is never shown")


def best(hits: list[Hit]) -> Hit | None:
    """Strong hits win over weak ones; then confidence, then category priority."""
    if not hits:
        return None
    return sorted(hits, key=lambda h: (not h.strong, h.code == "filename_only", -round(h.confidence, 2),
                                       PRIORITY.get(h.category, 99), h.rule))[0]


# ---------------------------------------------------------------- names and extensions
KEY_EXT = {"p12", "pfx", "kdbx", "kdb", "keychain", "keychain-db", "jks", "keystore", "ppk", "p8"}
CERT_EXT = {"pem", "crt", "cer", "der", "key", "asc"}
_SSH_NAME = re.compile(r"^id_(rsa|dsa|ecdsa|ed25519)(_sk)?([._-][\w.-]*)?$", re.I)
_CRED_NAMES = {".netrc": 0.95, "_netrc": 0.95, ".pgpass": 0.95, ".git-credentials": 0.95, ".pypirc": 0.8, ".htpasswd": 0.9,
               "credentials.json": 0.85, "client_secret.json": 0.9, "secrets.json": 0.75, "secrets.yaml": 0.75,
               "secrets.yml": 0.75, ".dockercfg": 0.8, "keystore.properties": 0.7}
_ENV = re.compile(r"^\.env(\.[\w-]+)?$", re.I)
_ENV_SAFE = re.compile(r"\.(example|sample|template|dist|defaults?|tpl)$", re.I)
_NAME_RULES = [
    ("Identity", "name-passport", re.compile(r"(?<![a-z])passports?(?![a-z])", re.I), 0.6),
    ("Identity", "name-licence", re.compile(r"driver'?s?[ _-]*licen[cs]e|(?<![a-z])dl[ _-]?scan(?![a-z])", re.I), 0.6),
    ("Identity", "name-ssn", re.compile(r"social[ _-]*security[ _-]*card|(?<![a-z])ssn(?![a-z])", re.I), 0.6),
    ("Financial", "name-taxform", re.compile(r"(?<![a-z0-9])(w-?2|1099(-[a-z]{1,4})?|1040(-?[a-z]{1,3})?)(?![a-z0-9])", re.I), 0.6),
]
_TAX_CTX = re.compile(r"(?<![a-z])(tax|irs|form|return|wages?)(?![a-z])|(?<!\d)(19|20)\d\d(?!\d)", re.I)


def name_hits(name: str) -> list[Hit]:
    low = name.lower()
    ext = low.rpartition(".")[2] if "." in low.lstrip(".") else ""
    out: list[Hit] = []
    if ext in KEY_EXT:
        out.append(Hit("Keys", f"ext-{ext}", 0.9))
    if _SSH_NAME.match(name) and not low.endswith(".pub"):
        out.append(Hit("Keys", "ssh-key-name", 0.85))
    if low in _CRED_NAMES:
        out.append(Hit("Credentials", "cred-file", _CRED_NAMES[low]))
    if _ENV.match(name) and not _ENV_SAFE.search(name):
        out.append(Hit("Credentials", "dotenv", 0.85))
    if low.startswith(("service-account", "service_account", "client_secret")) and ext == "json":
        out.append(Hit("Credentials", "cloud-cred-file", 0.75))
    stem = low.rpartition(".")[0] if ext else low
    for cat, rule, rx, conf in _NAME_RULES:
        if rx.search(stem) and (rule != "name-taxform" or _TAX_CTX.search(rx.sub(" ", stem))):
            out.append(Hit(cat, rule, conf))
    # 1.6.2: a name or an extension alone never proves anything -> every name hit is weak (report-only)
    return [Hit(h.category, h.rule, h.confidence, "filename_only", WEAK) for h in out]


# ---------------------------------------------------------------- 1.6.2 file context (where a hit is believable)
VENDOR_DIRS = {"node_modules", ".venv", "venv", "site-packages", "dist-packages", ".git", ".hg", ".svn", "__pycache__",
               "bower_components", "jspm_packages", "vendor", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "Pods",
               ".gradle", ".cargo", ".npm", ".yarn", "DerivedData", ".terraform", ".bundle", ".dirlume"}
LOCK_NAMES = {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "pipfile.lock", "cargo.lock",
              "gemfile.lock", "composer.lock", "go.sum", "uv.lock", "packages.lock.json", "mix.lock", "flake.lock", "podfile.lock"}
_MINIFIED = re.compile(r"\.(min\.(js|mjs|css)|bundle\.js|chunk\.js|map)$", re.I)
CONFIG_EXT = {"json", "jsonc", "json5", "yaml", "yml", "toml", "ini", "cfg", "conf", "config", "properties", "xml", "plist", "env",
              "npmrc", "yarnrc", "editorconfig", "tfvars", "service", "desktop", "reg", "gradle", "xcconfig", "pbxproj", "csproj",
              "sln", "iml"}
CODE_EXT = {"py", "pyw", "pyi", "ipynb", "js", "mjs", "cjs", "ts", "tsx", "jsx", "java", "kt", "kts", "scala", "go", "rb", "php",
            "c", "h", "cc", "cpp", "cxx", "hpp", "cs", "swift", "m", "mm", "rs", "sh", "bash", "zsh", "fish", "ps1", "psm1", "bat",
            "cmd", "sql", "r", "pl", "pm", "lua", "dart", "vue", "svelte", "html", "htm", "css", "scss", "sass", "less", "tf", "hcl",
            "groovy", "mk", "cmake", "ex", "exs", "erl", "hs", "clj", "jl", "nim", "zig", "vb", "vbs", "asm", "coffee", "elm", "ml",
            "fs", "gd", "applescript", "awk", "sed", "patch", "diff"}
CODE_NAMES = {"makefile", "dockerfile", "vagrantfile", "rakefile", "gemfile", "podfile", "jenkinsfile", "procfile", "brewfile",
              "cmakelists.txt", "docker-compose.yml", "docker-compose.yaml"}
EXAMPLE_DIRS = {"test", "tests", "__tests__", "spec", "specs", "fixtures", "fixture", "testdata", "test_data", "examples", "example",
                "samples", "sample", "docs", "doc", "documentation", "mocks", "mock", "__mocks__", "demo", "demos", "stubs"}
_EXAMPLE_DIRS_NOTES = {"tests", "__tests__", "fixtures", "testdata", "test_data", "examples", "__mocks__", "stubs"}
_EXAMPLE_NAME = re.compile(r"example|sample|template|dummy|fake|mock|fixture|placeholder|(^|[._-])(tests?|spec)([._-]|$)|"
                           r"^(readme|changelog|license|contributing|history|news)\b", re.I)
_PROJECT_MARKERS = {".git", "package.json", "pyproject.toml", "setup.py", "cargo.toml", "go.mod", "pom.xml", "build.gradle",
                    "gemfile", "composer.json", "makefile", ".xcodeproj"}


def kind_of(name: str) -> str:
    """'config', 'code' or 'doc' (plain text, notes, office documents, PDFs, anything else)."""
    low = name.lower()
    ext = low.rpartition(".")[2] if "." in low.lstrip(".") else ""
    if low in CODE_NAMES or ext in CODE_EXT:
        return "code"
    if ext in CONFIG_EXT or _ENV.match(name) or (low.startswith(".") and not ext) or low.endswith("rc"):
        return "config"
    return "doc"


def context_of(name: str, rel: str = "") -> str:
    """'skip' (vendor / lock / minified: never scanned), 'example' (tests, docs, samples, templates in code or config
    trees) or '' (ordinary)."""
    low = name.lower()
    parts = [x for x in rel.replace("\\", "/").split("/")[:-1] if x] if rel else []
    if any(x in VENDOR_DIRS for x in parts) or low in LOCK_NAMES or _MINIFIED.search(low):
        return "skip"
    k = kind_of(name)
    if k != "doc" or low.endswith((".txt", ".md", ".markdown")):
        stem = low.rpartition(".")[0] if "." in low.lstrip(".") else low
        dirs = EXAMPLE_DIRS if k != "doc" else _EXAMPLE_DIRS_NOTES      # a personal 'Docs' folder of notes is not a docs tree
        if any(x.lower() in dirs for x in parts) or _EXAMPLE_NAME.search(stem) or _ENV_SAFE.search(low):
            return "example"
    return ""


# ---------------------------------------------------------------- content rules (text only)
_PEM_PRIV = re.compile(rb"-----BEGIN ((?:RSA |EC |DSA |ENCRYPTED |OPENSSH )?)PRIVATE KEY-----")
_PEM_BLOCK = re.compile(rb"-----BEGIN ((?:RSA |EC |DSA |ENCRYPTED |OPENSSH )?)PRIVATE KEY-----[ \t]*\r?\n"
                        rb"(?:[A-Za-z-]+:[^\n]*\r?\n)*(?:\r?\n)?((?:[A-Za-z0-9+/=]{16,}[ \t]*\r?\n){2,})"
                        rb"-----END \1PRIVATE KEY-----")
_PGP_BLOCK = re.compile(rb"-----BEGIN PGP PRIVATE KEY BLOCK-----[ \t]*\r?\n(?:[A-Za-z-]+:[^\n]*\r?\n)*\r?\n"
                        rb"((?:[A-Za-z0-9+/=]{16,}[ \t]*\r?\n){2,})")
_PGP_PRIV = re.compile(rb"-----BEGIN PGP PRIVATE KEY BLOCK-----")
_PEM_CERT = re.compile(rb"-----BEGIN CERTIFICATE-----")
_PUTTY = re.compile(rb"^PuTTY-User-Key-File-\d", re.M)
_PUTTY_PRIV = re.compile(rb"^Private-Lines: *\d+\r?\n[A-Za-z0-9+/=]{16,}", re.M)
_TOKENS = [     # (rule, regex, confidence, group holding the random part, minimum Shannon entropy of that part)
    ("aws-access-key", re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)([0-9A-Z]{16})(?![A-Z0-9])"), 0.9, 1, 3.0),
    ("aws-secret", re.compile(r"(?i)aws_?secret_?access_?key\s*[=:]\s*[\"']?([A-Za-z0-9/+=]{40})(?![A-Za-z0-9/+=])"), 0.95, 1, 4.0),
    ("google-api-key", re.compile(r"(?<![\w-])AIza([0-9A-Za-z_\-]{35})(?![\w-])"), 0.85, 1, 3.8),
    ("github-token", re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_([A-Za-z0-9]{36,255})(?![A-Za-z0-9_])"), 0.95, 1, 4.0),
    ("github-pat", re.compile(r"(?<![A-Za-z0-9_])github_pat_([A-Za-z0-9_]{60,255})"), 0.95, 1, 4.0),
    ("slack-token", re.compile(r"(?<![A-Za-z0-9])xox[baprse]-([A-Za-z0-9-]{20,250})"), 0.9, 1, 3.5),
    ("slack-webhook", re.compile(r"hooks\.slack\.com/services/T[A-Z0-9]{6,}/B[A-Z0-9]{6,}/([A-Za-z0-9]{16,})"), 0.9, 1, 3.5),
    ("openai-key", re.compile(r"(?<![A-Za-z0-9_-])sk-(?:proj-|svcacct-|ant-(?:api\d\d-)?)?([A-Za-z0-9_\-]{32,})(?![A-Za-z0-9_-])"),
     0.85, 1, 4.0),
    ("stripe-key", re.compile(r"(?<![A-Za-z0-9])[sr]k_live_([0-9A-Za-z]{20,})"), 0.95, 1, 3.8),
]
_GCP_SA = re.compile(r"\"type\"\s*:\s*\"service_account\"[\s\S]{0,4000}\"private_key\"\s*:\s*\"-----BEGIN PRIVATE KEY-----"
                     r"(?:\\n)?([A-Za-z0-9+/=\\n]{200,})")
_ASSIGN = re.compile(
    r"(?im)^[ \t]*(?:export[ \t]+|set[ \t]+)?[\"']?[A-Za-z0-9_.\- ]{0,30}?(password|passwd|pwd|passphrase|secret|api[_-]?key|apikey|"
    r"access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key|bearer)[\"']?[ \t]*[:=][ \t]*[\"']?([^\s\"'#,;]{8,})")
_PLACEHOLDER = re.compile(r"^(?:\$\{?|<|\{\{|%\(|\*{3,}|x{3,}|\.{3}|#\{)|change.?me|your[_-]|example|placeholder|dummy|redacted|sample|"
                          r"test|fake|secret|password|passw|todo|fixme|replace|insert|enter|default|^(?:none|null|nil|true|false|"
                          r"undefined|string|required|optional|env|os\.environ)$|getenv|environ|process\.env|\(|\)|\[|\]|\{|\}|=>|->",
                          re.I)
_IDENT = re.compile(r"^(?:[a-z_][a-z0-9_]*|[A-Z_][A-Z0-9_]*|[a-z]+(?:[A-Z][a-z0-9]+)+)$")   # code identifiers, CONSTANTS, camelCase
_NETRC = re.compile(r"(?m)\bmachine\s+\S+[\s\S]{0,300}?\bpassword\s+(\S{6,})")
_GITCRED = re.compile(r"https?://[^\s:/@]+:([^\s@/]{8,})@[\w.-]+")
_PGPASS = re.compile(r"(?m)^[^#\s:][^:\n]*:[^:\n]*:[^:\n]*:[^:\n]+:([^:\n]{6,})$")
_HTPASSWD = re.compile(r"(?m)^[^:#\s]+:(\$apr1\$|\$2[aby]\$|\{SHA\}|\$[56]\$)[./A-Za-z0-9$=+]{20,}$")
_CLIENT_SECRET = re.compile(r"\"client_secret\"\s*:\s*\"([A-Za-z0-9_\-]{20,})\"")
_DOCKER_AUTH = re.compile(r"\"auth\"\s*:\s*\"([A-Za-z0-9+/=]{20,})\"")
_SSN = re.compile(r"(?<![\d-])(\d{3})([- ])(\d{2})\2(\d{4})(?![\d-])")
_SSN_CTX = re.compile(r"(?i)\b(ssn|social\s+security|soc\.?\s*sec|ss#|taxpayer\s+id|tin)\b")
_SSN_BAD = {"078-05-1120", "219-09-9999", "123-45-6789"}
_CARD = re.compile(r"(?<![\d-])(\d(?:[ -]?\d){12,18})(?![\d-])")
_CARD_CTX = re.compile(r"(?i)(card|visa|master\s?card|amex|american\s+express|discover|cvv|cvc|exp(?:iry|iration)?\b|credit|debit)")
TEST_CARDS = {"4111111111111111", "4242424242424242", "4012888888881881", "5555555555554444", "5105105105105100", "378282246310005",
              "371449635398431", "6011111111111117", "6011000990139424", "3530111333300000", "3566002020360505", "30569309025904",
              "38520000023237", "4000056655665556", "5200828282828210", "2223003122003222", "4000000000000002", "4222222222222",
              "4000000000000077", "4000000000009995", "5454545454545454", "4917610000000000", "6011000000000004"}
_ROUTING = re.compile(r"(?<!\d)(\d{9})(?!\d)")
_ROUTING_CTX = re.compile(r"(?i)\b(routing|aba|rtn|transit)\b")
_ACCOUNT_CTX = re.compile(r"(?i)\b(account|acct|a/c)\b[^\n\d]{0,20}\d{4,17}")
_FORMS = [
    ("Financial", "form-w2", re.compile(r"(?i)\bW-?2\b"), re.compile(r"(?i)wage\s+and\s+tax\s+statement"), 0.85),
    ("Financial", "form-1040", re.compile(r"(?i)\bform\s+1040"), re.compile(r"(?i)individual\s+income\s+tax\s+return"), 0.85),
    ("Financial", "form-1099", re.compile(r"(?i)\b(form\s+)?1099(-[A-Z]{1,4})?\b"),
     re.compile(r"(?i)\bpayer'?s?\b[\s\S]{0,600}\brecipient'?s?\b|\brecipient'?s?\b[\s\S]{0,600}\bpayer'?s?\b"), 0.8),
    ("Identity", "passport", re.compile(r"(?i)\bpassport\b"),
     re.compile(r"(?i)passport\s*(?:no|number|#)\.?\s*[:#]?\s*[A-Z0-9]{6,9}\b|P<[A-Z]{3}[A-Z<]{5,}"), 0.85),
    ("Identity", "driver-licence", re.compile(r"(?i)driver'?s?\s+licen[cs]e"),
     re.compile(r"(?i)(?:licen[cs]e|\bDL)\s*(?:no|number|#)\.?\s*[:#]?\s*[A-Z0-9-]{5,}|\b(?:DOB|date\s+of\s+birth)\b"), 0.8),
]
_MED_A = re.compile(r"(?i)\bpatient\b")
_MED_B = re.compile(r"(?i)\b(date\s+of\s+birth|DOB)\b")
_MED_C = re.compile(r"(?i)\b(diagnos[ie]s|MRN|medical\s+record\s+(no|number)|ICD-?10|prescri(bed|ption))\b")
# rules that are believable only in documents / plain-text notes: in config or source code they are report-only
DOC_ONLY = {"secret-assignment", "git-credentials", "form-w2", "form-1040", "form-1099", "passport", "driver-licence", "medical-record"}


def entropy(s: str | bytes) -> float:
    """Shannon entropy in bits per symbol (random base64 ≈ 6, English ≈ 4, 'aaaa' = 0)."""
    import math
    if not s:
        return 0.0
    c = Counter(s)
    n = len(s)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def _looks_random(val: str, min_bits: float) -> bool:
    low = val.lower()
    if "example" in low or "xxxx" in low or ("abcdef" in low and len(set(low)) < 12):
        return False
    if len(val) < 30 and ("0000000" in val or "1234567" in val):
        return False
    if len(set(val)) < max(4, len(val) // 5):
        return False
    return entropy(val) >= min_bits


def plausible_secret(val: str) -> bool:
    """A key=value value that could be a real secret: not a placeholder, identifier, path, URL or reference."""
    v = val.strip().strip("\"'`")
    if len(v) < 8 or _PLACEHOLDER.search(v) or _IDENT.match(v) or "/" in v[:1] or v.startswith(("http", "~", ".")):
        return False
    if v.replace(".", "").replace("-", "").isdigit() and len(v) < 10:
        return False
    classes = sum(bool(re.search(rx, v)) for rx in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    return classes >= 2 and entropy(v) >= 3.0 and len(set(v)) >= 6


def luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def card_iin_ok(d: str) -> bool:
    n = len(d)
    if len(set(d)) == 1:
        return False
    if d[0] == "4":
        return n in (13, 16, 19)
    two, four = int(d[:2]), int(d[:4])
    if 51 <= two <= 55 or 2221 <= four <= 2720:
        return n == 16
    if two in (34, 37):
        return n == 15
    if d.startswith("6011") or two == 65 or 644 <= int(d[:3]) <= 649:
        return 16 <= n <= 19
    if 3528 <= four <= 3589:
        return 16 <= n <= 19
    if 300 <= int(d[:3]) <= 305 or two in (36, 38):
        return n == 14 or n == 16
    return False


def is_card(raw: str) -> bool:
    seps = {c for c in raw if not c.isdigit()}
    if len(seps) > 1:
        return False
    d = re.sub(r"\D", "", raw)
    if seps:                     # grouped: every group 4 digits except an Amex 4-6-5 / Diners 4-6-4 / a short last group
        groups = re.split(r"[ -]", raw)
        if not (all(len(g) == 4 for g in groups[:-1]) or [len(g) for g in groups] in ([4, 6, 5], [4, 6, 4])):
            return False
    return 13 <= len(d) <= 19 and card_iin_ok(d) and luhn_ok(d)


def ssn_ok(area: str, group: str, serial: str) -> bool:
    a = int(area)
    return not (a == 0 or a == 666 or a >= 900 or group == "00" or serial == "0000")


def routing_ok(d: str) -> bool:
    if len(d) != 9 or len(set(d)) == 1:
        return False
    p = int(d[:2])
    if not (0 <= p <= 12 or 21 <= p <= 32 or 61 <= p <= 72 or p == 80):
        return False
    w = [3, 7, 1] * 3
    return sum(int(c) * k for c, k in zip(d, w, strict=True)) % 10 == 0


def _window(text: str, start: int, end: int, pad: int = 60) -> str:
    return text[max(0, start - pad):end + pad]


def _h(cat: str, rule: str, conf: float, strength: str = STRONG) -> Hit:
    return Hit(cat, rule, conf, REASONS.get(rule, rule), strength)


def text_hits(text: str, ext: str = "", name: str = "") -> list[Hit]:
    """Rules over decoded text. Returns hits only (category, rule id, reason code, strength) — never what matched.
    Strength here is for an ordinary document; contextualize() demotes hits in config, code, examples and projects."""
    out: list[Hit] = []
    low = (name or "").lower()
    for rule, rx, conf, grp, bits in _TOKENS:
        for m in rx.finditer(text):
            body = m.group(grp)
            if rule == "openai-key" and not (re.search(r"\d", body) and re.search(r"[A-Za-z]{3}", body)):
                continue
            if _looks_random(body, bits):
                out.append(_h("Credentials", rule, conf))
                break
    m = _GCP_SA.search(text)
    if m and _looks_random(m.group(1).replace("\\n", ""), 4.5):
        out.append(_h("Credentials", "gcp-service-account", 0.95))
    # credential files whose FORMAT is validated (name-gated: the format only means something in that file)
    if low in (".netrc", "_netrc"):
        mm = _NETRC.search(text)
        if mm and plausible_secret(mm.group(1)):
            out.append(_h("Credentials", "netrc-password", 0.95))
    if low == ".pgpass" and any(plausible_secret(v) for v in _PGPASS.findall(text)):
        out.append(_h("Credentials", "pgpass-entry", 0.95))
    if low == ".htpasswd" and _HTPASSWD.search(text):
        out.append(_h("Credentials", "htpasswd-hash", 0.9))
    if low in ("credentials.json", "client_secret.json") or low.startswith("client_secret"):
        mm = _CLIENT_SECRET.search(text)
        if mm and _looks_random(mm.group(1), 3.5):
            out.append(_h("Credentials", "oauth-client-secret", 0.9))
    if low in (".dockercfg", "config.json") and _DOCKER_AUTH.search(text):
        mm = _DOCKER_AUTH.search(text)
        if mm and _looks_random(mm.group(1), 3.5):
            out.append(_h("Credentials", "docker-auth", 0.85))
    for mm in _GITCRED.finditer(text):
        if plausible_secret(mm.group(1)):
            out.append(_h("Credentials", "git-credentials", 0.9 if low == ".git-credentials" else 0.8))
            break
    # key = value: a secret-ish key name AND a non-placeholder value of plausible entropy (keyword alone: nothing)
    for mm in _ASSIGN.finditer(text):
        if plausible_secret(mm.group(2)):
            out.append(_h("Credentials", "secret-assignment", 0.75))
            break
    # SSN (dashes or spaces required; date-like and known-invalid numbers rejected; strong only next to an SSN label)
    ssn_valid = 0
    ssn_ctx = False
    for m in _SSN.finditer(text):
        area, sep, group, serial = m.group(1), m.group(2), m.group(3), m.group(4)
        if not ssn_ok(area, group, serial) or f"{area}-{group}-{serial}" in _SSN_BAD:
            continue
        ctx = bool(_SSN_CTX.search(_window(text, m.start(), m.end(), 40)))
        datey = 1 <= int(group) <= 12 and 1900 <= int(serial) <= 2099
        if datey and not ctx:
            continue
        if sep == " " and not ctx:
            continue
        ssn_valid += 1
        ssn_ctx = ssn_ctx or ctx
    if ssn_valid:
        out.append(_h("Identity", "us-ssn", 0.95) if ssn_ctx else _h("Identity", "us-ssn", 0.75 if ssn_valid >= 2 else 0.6, WEAK))
    # card numbers (Luhn + IIN + length; well-known test numbers ignored; strong only next to card words)
    card_weak = False
    for m in _CARD.finditer(text):
        raw = m.group(1)
        if is_card(raw) and re.sub(r"\D", "", raw) not in TEST_CARDS:
            if _CARD_CTX.search(_window(text, m.start(), m.end(), 60)):
                out.append(_h("Financial", "luhn-card", 0.9))
                card_weak = False
                break
            card_weak = True
    if card_weak:
        out.append(_h("Financial", "luhn-card", 0.7, WEAK))
    # bank routing (ABA checksum) next to an account number
    for m in _ROUTING.finditer(text):
        if routing_ok(m.group(1)):
            w = _window(text, m.start(), m.end(), 80)
            if _ROUTING_CTX.search(w) and _ACCOUNT_CTX.search(_window(text, m.start(), m.end(), 160)):
                out.append(_h("Financial", "bank-routing-account", 0.85))
                break
    for cat, rule, a, b, conf in _FORMS:
        if a.search(text) and b.search(text):
            out.append(_h(cat, rule, conf))
    if _MED_A.search(text) and _MED_B.search(text) and _MED_C.search(text):
        out.append(_h("Medical", "medical-record", 0.7))
    return out


def binary_hits(head: bytes, ext: str) -> list[Hit]:
    """Private-key blocks (validated: header, a real base64 body, the matching END line) and key containers (by magic)."""
    out: list[Hit] = []
    for m in _PEM_BLOCK.finditer(head):
        body = re.sub(rb"\s", b"", m.group(2))
        if len(body) >= 120 and entropy(body) >= 4.5:
            out.append(Hit("Keys", "pem-private", 0.99, "openssh_private_key" if m.group(1) == b"OPENSSH " else "pem_private_key"))
            break
    else:
        if _PEM_PRIV.search(head):          # a header without a believable body (a snippet, a doc, a truncated example)
            out.append(Hit("Keys", "pem-private", 0.7, "pem_header_only", WEAK))
    m = _PGP_BLOCK.search(head)
    if m and len(re.sub(rb"\s", b"", m.group(1))) >= 120 and entropy(re.sub(rb"\s", b"", m.group(1))) >= 4.5:
        out.append(_h("Keys", "pgp-private", 0.99))
    elif _PGP_PRIV.search(head):
        out.append(Hit("Keys", "pgp-private", 0.7, "pgp_header_only", WEAK))
    if _PUTTY.search(head):
        out.append(_h("Keys", "putty-private", 0.95) if _PUTTY_PRIV.search(head) else Hit("Keys", "putty-private", 0.6, "putty_header_only", WEAK))
    if ext in ("kdbx", "kdb") and head[:4] == b"\x03\xd9\xa2\x9a":
        out.append(_h("Keys", "keepass-db", 0.95))
    if ext in ("keychain", "keychain-db") and head[:4] == b"kych":
        out.append(_h("Keys", "keychain-db", 0.95))
    if ext in ("jks", "keystore") and head[:4] in (b"\xfe\xed\xfe\xed", b"\xce\xce\xce\xce"):
        out.append(_h("Keys", "java-keystore", 0.9))
    if ext in ("p12", "pfx") and len(head) > 64 and head[:1] == b"\x30" and head[1:2] in (b"\x80", b"\x82", b"\x83", b"\x84"):
        out.append(_h("Keys", "pkcs12", 0.9))
    if ext in CERT_EXT and _PEM_CERT.search(head) and not out:
        out.append(_h("Keys", "certificate", 0.6, WEAK))
    return out


def contextualize(hits: list[Hit], name: str, rel: str = "", in_project: bool = False) -> list[Hit]:
    """1.6.2: demote hits that are not believable where the file lives. In a project folder or an example / test / docs
    tree everything is report-only; in config files and source code only strong signals (validated private-key blocks,
    validated high-entropy tokens, SSN / card / routing numbers passing their checks next to a label) stay proposable."""
    if in_project:
        return [h.weak("in_project") for h in hits]
    ctx = context_of(name, rel)
    if ctx == "skip":
        return []
    if ctx == "example":
        return [h.weak("example_or_test") for h in hits]
    if kind_of(name) in ("config", "code"):
        return [h.weak() if h.strong and h.rule in DOC_ONLY else h for h in hits]
    return hits


def is_text(head: bytes) -> bool:
    if not head:
        return False
    if b"\0" in head[:8192]:
        return False
    return not head.startswith((b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"\xd0\xcf\x11\xe0"))


def _decode(head: bytes) -> str:
    for enc in ("utf-8", "utf-16") if head.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8",):
        try:
            return head.decode(enc)
        except UnicodeDecodeError:
            continue
    return head.decode("latin-1", "replace")


def detect(path: Path | str, name: str | None = None, st: os.stat_result | None = None, window: int = WINDOW,
           rel: str = "", in_project: bool = False) -> Hit | None:
    """The best hit for one file (strong before weak), or None. Never opens a dataless / iCloud placeholder or a symlink;
    vendor folders, lockfiles and minified bundles are not scanned at all."""
    from .scan import placeholder_reason
    p = Path(path)
    name = name or p.name
    if not in_project and context_of(name, rel) == "skip":
        return None
    try:
        st = st or p.lstat()
    except OSError:
        return None
    import stat as _stat
    if not _stat.S_ISREG(st.st_mode) or placeholder_reason(name, st):
        return None
    low = name.lower()
    ext = low.rpartition(".")[2] if "." in low.lstrip(".") else ""
    hits = name_hits(name)
    head = b""
    if st.st_size > 0:
        try:
            with open(p, "rb") as fh:
                head = fh.read(max(1024, int(window)))
        except OSError:
            head = b""
    if ext == "key" and head.startswith(b"PK"):       # a Keynote document, not a key
        hits = [h for h in hits if h.rule != "ext-key"]
    if _SSH_NAME.match(name) and (head.lstrip().startswith((b"ssh-", b"ecdsa-")) or b"PUBLIC KEY" in head[:200]):
        hits = [h for h in hits if h.rule != "ssh-key-name"]   # a public key that lost its .pub
    hits += binary_hits(head, ext)
    if is_text(head):
        hits += text_hits(_decode(head), ext, name)
    return best(contextualize([h for h in hits if h.confidence > 0], name, rel, in_project))


# ---------------------------------------------------------------- optional local classifier (phi4-mini, --with-ai)
def classify_ai(text: str, model: str, endpoint: str, timeout: float = 120.0, num_ctx: int = 2048, max_text: int = 1500,
                post=None) -> Hit | None:
    """Ask a LOCAL chat model (Ollama) whether text is sensitive. The text goes to that local server only; nothing is
    cached except the answer (category + confidence). post(url, body, timeout) -> dict lets tests inject a fake."""
    from .deepscan import _post_json
    from .localonly import check_endpoint
    url = check_endpoint(endpoint.rstrip("/").removesuffix("/v1") + "/api/chat", "model server")
    body = {"model": model, "stream": False, "format": "json", "think": False, "keep_alive": "5m",
            "options": {"num_ctx": int(num_ctx), "temperature": 0.0, "num_predict": 40},
            "messages": [{"role": "system", "content": AI_SYSTEM}, {"role": "user", "content": text[: int(max_text)]}]}
    data = (post or _post_json)(url, body, float(timeout))
    content = str((data.get("message") or {}).get("content") or data.get("response") or "")
    from .llm import extract_json
    try:
        row = extract_json(content)
    except Exception:
        return None
    cat = str(row.get("category") or "none").strip().title()
    try:
        conf = max(0.0, min(1.0, float(row.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    if cat not in CATEGORIES or cat == "Keys":
        return None
    return Hit(cat, "local-classifier", round(min(conf, 0.85), 2), "ai_classifier")


def counts(hits: list[Hit]) -> dict[str, int]:
    """Counts per category (the only thing logs and summaries ever show)."""
    c = Counter(h.category for h in hits)
    return {k: c.get(k, 0) for k in CATEGORIES}


def reason_counts(hits) -> dict[str, int]:
    """1.6.2: counts per reason code (sorted, biggest first). Never names or contents."""
    c = Counter(h.code for h in hits)
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def unload(model: str, endpoint: str, timeout: float = 30.0) -> bool:
    """Unload the classifier now (what `ollama stop` sends: keep_alive 0). Never raises."""
    import json
    import urllib.error
    import urllib.request

    from .localonly import check_endpoint
    try:
        url = check_endpoint(endpoint.rstrip("/").removesuffix("/v1") + "/api/generate", "model server")
        req = urllib.request.Request(url, data=json.dumps({"model": model, "keep_alive": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
        return True
    except (OSError, ValueError, urllib.error.URLError):
        return False
