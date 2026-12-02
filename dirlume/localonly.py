"""Local-only AI (1.2.0): file contents may only go to model servers on this machine or the LAN.

Enforced, not just defaulted: cloud providers (Grok / x.ai and any other remote host) are not
offered, probed, listed or called, and XAI_API_KEY is never read. Allowed endpoints are
loopback (localhost, 127.0.0.0/8, ::1), private/link-local IP literals (10/8, 172.16/12,
192.168/16, 169.254/16, fc00::/7, fe80::/10) and LAN host names (*.local, *.lan,
*.home.arpa, *.internal, or a single-label host name such as `airhub`).
Host names are not resolved here (no DNS lookups), so the check cannot be fooled by a
public name and never leaks anything to a resolver.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

DEFAULT_OLLAMA = "http://127.0.0.1:11434"
CLOUD_PROVIDERS = frozenset({"grok"})
REFUSED_HOST_SUFFIXES = (
    "x.ai", "openai.com", "anthropic.com", "googleapis.com", "groq.com", "mistral.ai", "together.ai",
    "together.xyz", "deepseek.com", "openrouter.ai", "perplexity.ai", "cohere.ai", "cohere.com", "fireworks.ai",
    "azure.com", "amazonaws.com",
)
LAN_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localdomain")


class LocalOnlyError(ValueError):
    """An endpoint or provider would send content off this machine / LAN."""


def host_of(url: str) -> str:
    try:
        return (urlsplit(url.strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def is_local_host(host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    if not host:
        return False
    if any(host == s or host.endswith("." + s) for s in REFUSED_HOST_SUFFIXES):
        return False
    if host in ("localhost", "ip6-localhost") or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if host.endswith(LAN_SUFFIXES):
            return True
        return "." not in host and host.replace("-", "").isalnum()  # single-label LAN name, e.g. airhub
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private or ip.is_link_local


def is_local_url(url: str) -> bool:
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and is_local_host(parts.hostname or "")


def check_endpoint(url: str, what: str = "model server") -> str:
    """Return url unchanged when it is local/LAN; raise LocalOnlyError with what to type otherwise."""
    if not is_local_url(url):
        host = host_of(url) or url
        raise LocalOnlyError(
            f"Refused {what} {host!r}: Dirlume is local-only, so file contents never leave this machine or LAN. "
            f"Use a local address such as {DEFAULT_OLLAMA} (Ollama) or http://192.168.x.y:11434.")
    return url


def check_provider(provider: str) -> None:
    if (provider or "").lower() in CLOUD_PROVIDERS:
        raise LocalOnlyError(f"Cloud provider {provider!r} is disabled: Dirlume 1.2 uses local models only "
                             f"(Ollama at {DEFAULT_OLLAMA}, LM Studio, or a LAN OpenAI-compatible server).")
