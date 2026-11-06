"""Tokens and request guards: LAN-only clients, Host (DNS-rebinding) and Origin (CSRF) checks."""
import hashlib
import ipaddress
import secrets
from urllib.parse import urlsplit

LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _ip(host: str | None):
    try:
        ip = ipaddress.ip_address(host or "")
    except ValueError:
        return None
    return ip.ipv4_mapped or ip if ip.version == 6 else ip


def is_lan_client(host: str | None) -> bool:
    """Only loopback, private and link-local peers may talk to SyncLink."""
    ip = _ip(host)
    return bool(ip and (ip.is_private or ip.is_loopback or ip.is_link_local))


def is_loopback(host: str | None) -> bool:
    ip = _ip(host)
    return bool(ip and ip.is_loopback)


def host_name(host_header: str) -> str | None:
    try:
        return urlsplit("//" + host_header).hostname
    except ValueError:
        return None


def host_ok(host_header: str, pc_name: str) -> bool:
    """Reject DNS-rebinding: the Host must be an IP literal or this machine's own name."""
    name = host_name(host_header)
    if not name:
        return False
    if _ip(name):
        return True
    pc = pc_name.lower()
    return name in {"localhost", pc, pc + ".local"}


def origin_ok(origin: str | None, host_header: str) -> bool:
    """Browsers always send Origin cross-site; it must match our own Host. No Origin = non-browser client."""
    if origin is None:
        return True
    try:
        return urlsplit(origin).netloc.lower() == host_header.lower()
    except ValueError:
        return False


def is_admin(client_host: str | None, host_header: str) -> bool:
    """The dashboard is only reachable from this PC, addressed as localhost."""
    return is_loopback(client_host) and host_name(host_header) in LOOPBACK_NAMES


def check(client_host: str | None, host_header: str, origin: str | None, method: str, pc_name: str) -> str | None:
    """Returns a rejection reason, or None when the request may proceed."""
    if not is_lan_client(client_host):
        return "local network only"
    if not host_ok(host_header, pc_name):
        return "bad host"
    if method not in ("GET", "HEAD", "OPTIONS") and not origin_ok(origin, host_header):
        return "bad origin"
    return None


def security_headers(host_header: str) -> dict[str, str]:
    return {
        "Content-Security-Policy": (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
            f"font-src 'self'; connect-src 'self' ws://{host_header}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        ),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }
