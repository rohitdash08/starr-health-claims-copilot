"""Strict evaluation URL policy. Keep both service-local copies aligned."""

import ipaddress
import os
import re
from urllib.parse import urlsplit

import httpx

Origin = tuple[str, str, int]
FIXTURE: Origin = ("http", "127.0.0.1", 18761)
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def public_address(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or "%" in value:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        # Global unicast only. Exclude translation and transition ranges.
        return (
            ip in ipaddress.IPv6Network("2000::/3")
            and ip not in ipaddress.IPv6Network("2001::/23")
            and ip not in ipaddress.IPv6Network("3fff::/20")
            and ip.sixtofour is None
        )
    # Cloud platform virtual IP and special-use space across Python patch levels.
    return str(ip) != "168.63.129.16" and ip not in ipaddress.IPv4Network(
        "192.0.0.0/24"
    )


def _parse(value: str, *, config: bool) -> tuple[Origin, httpx.URL]:
    if re.search(r"[\s\x00-\x1f\x7f\\#]|%(?![0-9a-fA-F]{2})", value):
        raise ValueError("Invalid file URL")
    parts = urlsplit(value)
    host = parts.hostname
    if (
        not host
        or not parts.netloc.isascii()
        or "@" in parts.netloc
        or "%" in parts.netloc
        or parts.netloc.endswith(":")
        or parts.port == 0
        or (config and (parts.path not in ("", "/") or "?" in value))
        or (not config and not parts.path.startswith("/"))
    ):
        raise ValueError("Invalid file authority or path")
    default = 443 if parts.scheme == "https" else 80
    port = parts.port or default
    origin = (parts.scheme, host, port)
    if origin != FIXTURE or os.getenv("CLAIMIQ_FIXTURE") != "1":
        if parts.scheme != "https":
            raise ValueError("HTTPS required")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if (
                "." not in host
                or host.endswith((".localhost", ".local", ".internal"))
                or len(host) > 253
                or not all(_LABEL.fullmatch(x) for x in host.split("."))
                or re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", host.split(".")[-1])
            ):
                raise ValueError("Invalid DNS hostname") from None
        else:
            if not public_address(host):
                raise ValueError("Non-public address")
    try:
        target = httpx.URL(value)
    except (httpx.InvalidURL, UnicodeError):
        raise ValueError("Invalid file URL") from None
    if (
        target.raw_host != host.encode("ascii")
        or target.scheme != parts.scheme
        or (target.port or default) != port
    ):
        raise ValueError("Ambiguous file URL")
    return origin, target


def trusted_origins() -> frozenset[Origin]:
    configured = os.getenv("EVAL_FILE_ORIGINS")
    entries = (
        configured.split(",")
        if configured is not None
        else [os.getenv("EVAL_FILE_ORIGIN", "")]
    )
    try:
        return frozenset(_parse(entry.strip(), config=True)[0] for entry in entries)
    except ValueError:
        raise ValueError("Invalid evaluation file origin configuration") from None


def document_url(value: str, allowed: frozenset[Origin]) -> httpx.URL:
    origin, target = _parse(value, config=False)
    if origin not in allowed:
        raise ValueError("Invalid file origin")
    return target
