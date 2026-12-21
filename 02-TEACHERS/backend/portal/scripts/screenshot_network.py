"""Read-only public HTTPS fetches for the isolated screenshot browser.

Every socket is pinned to an address that was checked as public. Chromium never
connects to submitted destinations itself; all page requests are fulfilled by
this broker. No portal cookies, environment credentials or proxy settings travel
with requests. Redirects stay in this broker and revalidate every destination;
Chromium's request interception does not intercept subsequent redirect hops.
"""
import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit

MAX_RESOURCE = 8 * 1024 * 1024
MAX_REDIRECTS = 5
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
DENIED_HOSTS = ("localhost", "local", "internal", "test", "invalid", "onion")


def public_target(url, *, resolver=socket.getaddrinfo):
    if not isinstance(url, str) or len(url) > 8192 or any(ord(c) < 33 for c in url) or "\\" in url:
        raise ValueError("Invalid resource URL.")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.port not in (None, 443)):
        raise ValueError("Only public HTTPS resources are allowed.")
    host = parsed.hostname.encode("idna").decode("ascii").lower()
    if host.endswith(".") or "." not in host or any(host == p or host.endswith("." + p) for p in DENIED_HOSTS):
        raise ValueError("Local resource names are not allowed.")
    answers = resolver(host, 443, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
    if not addresses or len(addresses) > 32:
        raise ValueError("No bounded public address set.")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ValueError("Non-public resource address.")
        if isinstance(ip, ipaddress.IPv6Address) and (ip.ipv4_mapped or ip.sixtofour or ip.teredo):
            raise ValueError("Transition addresses are not allowed.")
        if isinstance(ip, ipaddress.IPv6Address) and any(ip in network for network in (
                ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))):
            raise ValueError("Translation addresses are not allowed.")
    target = parsed.path or "/"
    if parsed.query:
        target += "?" + parsed.query
    return host, addresses[0], target


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        # Hostname is used only for SNI/certificate verification; connect never
        # resolves it a second time (DNS rebinding must not reach private hosts).
        raw = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def fetch(url, *, timeout=8, document=False):
    deadline = time.monotonic() + timeout
    remaining_bytes = MAX_RESOURCE
    seen = set()
    for hop in range(MAX_REDIRECTS + 1):
        if url in seen:
            raise ValueError("Screenshot resource redirect loop.")
        seen.add(url)
        remaining_time = deadline - time.monotonic()
        if remaining_time <= 0:
            raise TimeoutError("Screenshot resource deadline exceeded.")
        status, headers, body = _fetch_once(url, timeout=remaining_time, max_bytes=remaining_bytes)
        remaining_bytes -= len(body)
        if status not in REDIRECT_STATUSES:
            return status, headers, body
        if hop == MAX_REDIRECTS or not headers.get("location"):
            raise ValueError("Invalid screenshot resource redirect.")
        location = headers["location"]
        if len(location) > 8192 or any(ord(c) < 33 for c in location) or "\\" in location:
            raise ValueError("Invalid screenshot resource redirect.")
        # The next request always goes through public_target and a new pinned
        # TLS socket. Never hand a Location to the offline capture browser.
        dest = urljoin(url, location)
        if document:
            source_host, target_host = urlsplit(url).hostname, urlsplit(dest).hostname
            google_share = (source_host in {"g.co", "share.gemini.google"}
                            and target_host == "gemini.google.com"
                            and urlsplit(dest).path.startswith("/share/"))
            if target_host != source_host and not google_share:
                raise ValueError("Unexpected game host change.")
        url = dest
    raise ValueError("Too many screenshot resource redirects.")


def _fetch_once(url, *, timeout, max_bytes):
    host, address, target = public_target(url)
    connection = PinnedHTTPS(host, address, timeout)
    try:
        connection.request("GET", target, headers={
            "Host": host, "User-Agent": "Classboard-Screenshot/1.0",
            "Accept": "*/*", "Accept-Encoding": "identity", "Connection": "close",
        })
        response = connection.getresponse()
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("Compressed screenshot resource is not supported.")
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise ValueError("Screenshot resource is too large.")
        # No Set-Cookie, authentication, downloads or service-worker headers.
        headers = {"content-type": response.getheader("Content-Type", "application/octet-stream"),
                   "access-control-allow-origin": "*"}
        for name in ("location", "content-security-policy", "x-frame-options"):
            value = response.getheader(name)
            if value:
                headers[name] = value
        return response.status, headers, body
    finally:
        connection.close()
