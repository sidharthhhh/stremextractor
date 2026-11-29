"""
Basic SSRF protection: refuse URLs whose host resolves to a non-public address.

yt-dlp's generic extractor will happily fetch any URL, so without this a client
could make the server probe localhost or the internal network. This is a
best-effort guard (it does not cover redirects issued by a public host) and can
be disabled for purely local setups via ALLOW_PRIVATE_URLS=true.
"""

import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeURLError(ValueError):
    pass


def ensure_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURLError("Only http(s) URLs are supported")
    host = parts.hostname
    if not host:
        raise UnsafeURLError("URL has no host")

    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise UnsafeURLError(f"Could not resolve host '{host}'")

    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if not ip.is_global:
            raise UnsafeURLError("URLs pointing to private or local network addresses are not allowed")
