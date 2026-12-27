from __future__ import annotations

import errno
import http.client
from functools import wraps
import ipaddress
import json
import socket
import ssl
import threading
from dataclasses import dataclass
from typing import Callable, Iterable
from urllib.parse import quote, urljoin, urlsplit

from .security import redact_url


class NetworkError(RuntimeError):
    def __init__(self, message: str, *, request_sent: bool = False):
        super().__init__(message)
        self.request_sent = bool(request_sent)


@dataclass(slots=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes
    final_url: str

    def json(self) -> object:
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise NetworkError("Remote endpoint returned invalid JSON.") from exc


def _is_public_ip(value: str) -> bool:
    # is_global also rejects shared CGNAT space (100.64.0.0/10),
    # documentation ranges and other non-routable special-use networks.
    return ipaddress.ip_address(value).is_global


class RouteConnectivityError(NetworkError):
    """Confirmed pre-request reachability failure, never a TLS/HTTP refusal."""


def _reachability_error(exc: BaseException) -> bool:
    return isinstance(exc, (TimeoutError, ConnectionRefusedError)) or (
        isinstance(exc, OSError) and not isinstance(exc, ssl.SSLError)
        and getattr(exc, "errno", None) in {
            errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT,
            errno.ECONNREFUSED, 10051, 10060, 10061, 10065,
        }
    )


def resolve_public(host: str, port: int) -> list[str]:
    try:
        rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        if exc.errno == getattr(socket, "EAI_AGAIN", -3):
            raise RouteConnectivityError(f"Temporary DNS failure for {host}.") from exc
        raise NetworkError(f"DNS resolution failed for {host}.") from exc
    addresses: list[str] = []
    for row in rows:
        address = row[4][0]
        if not _is_public_ip(address):
            raise NetworkError(f"Blocked non-public address for {host}.")
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise NetworkError(f"No usable public address for {host}.")
    return addresses

def _resolve_with_timeout(
    resolver: Callable[[str, int], list[str]],
    host: str,
    port: int,
    timeout: float,
) -> list[str]:
    """Bound DNS resolution without letting a stuck resolver freeze the worker.

    ``socket.getaddrinfo`` has no portable per-call timeout. Running it in a
    daemon thread gives the publication pipeline a real upper bound while a
    pathological OS resolver can finish (or die) in the background.
    """

    done = threading.Event()
    result: list[list[str]] = []
    errors: list[BaseException] = []

    def runner() -> None:
        try:
            result.append(resolver(host, port))
        except BaseException as exc:  # preserve the resolver's useful error
            errors.append(exc)
        finally:
            done.set()

    threading.Thread(target=runner, name=f"dns-{host}", daemon=True).start()
    dns_timeout = max(0.05, min(float(timeout), 12.0))
    if not done.wait(dns_timeout):
        raise RouteConnectivityError(f"DNS resolution timed out for {host} after {dns_timeout:.0f} seconds.")
    if errors:
        error = errors[0]
        if isinstance(error, NetworkError):
            raise error
        raise NetworkError(f"DNS resolution failed for {host}.") from error
    if not result:
        raise NetworkError(f"No DNS result for {host}.")
    return result[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, pinned_ip: str, port: int, timeout: float):
        super().__init__(host=host, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self._tunnel()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, pinned_ip: str, port: int, timeout: float):
        context = ssl.create_default_context()
        super().__init__(host=host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._server_hostname = host

    def connect(self) -> None:
        raw = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(raw, server_hostname=self._server_hostname)


def _content_type(headers: dict[str, str]) -> str:
    return headers.get("content-type", "").split(";", 1)[0].strip().lower()


def _fetch_url_raw(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 30.0,
    max_bytes: int = 5 * 1024 * 1024,
    allowed_content_types: Iterable[str] | None = None,
    max_redirects: int = 4,
    allow_http_errors: bool = False,
    resolver: Callable[[str, int], list[str]] = resolve_public,
    openrouter_local_proxy: bool = False,
) -> HttpResponse:
    current = url
    request_headers = {"User-Agent": "UAFreeTelegramAutopilot/0.1.0-rc32", "Accept": "*/*"}
    if headers:
        request_headers.update(headers)

    for redirect_index in range(max_redirects + 1):
        try:
            parts = urlsplit(current)
        except ValueError as exc:
            raise NetworkError("Invalid URL.") from exc
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise NetworkError("Only absolute HTTP/HTTPS URLs are allowed.")
        if parts.username or parts.password or parts.fragment:
            raise NetworkError("URL credentials and fragments are not allowed.")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if port not in {80, 443}:
            raise NetworkError("Only ports 80 and 443 are allowed.")
        host = parts.hostname.lower().rstrip(".")
        if openrouter_local_proxy:
            from .adaptive_transport import eligible
            if not eligible(current, max_redirects):
                raise NetworkError("Local proxy is restricted to official OpenRouter API endpoints.")
            addresses = ["127.0.0.1"]
        else:
            addresses = _resolve_with_timeout(resolver, host, port, timeout)
        # Percent-encode Unicode before sending to http.client's ASCII HTTP layer.
        # Preserve already escaped bytes and reserved URL delimiters.
        path = quote(parts.path or "/", safe="/%:@!$&()*+,;=-._~")
        if parts.query:
            path += "?" + quote(parts.query, safe="/?%:@!$&()*+,;=-._~")
        host_header = host if port in {80, 443} else f"{host}:{port}"
        outgoing_headers = dict(request_headers)
        outgoing_headers["Host"] = host_header

        # Large API endpoints often return both IPv6 and IPv4 addresses. On some
        # Windows hosts DNS returns a perfectly valid IPv6 address even though the
        # machine has no working IPv6 route. Try every public DNS address *before*
        # sending request bytes, then pin the request to the first reachable one.
        # We deliberately do not retry a POST after request bytes may have been sent.
        connection: http.client.HTTPConnection | None = None
        connect_errors: list[BaseException] = []
        for pinned_ip in addresses:
            if openrouter_local_proxy:
                candidate = http.client.HTTPSConnection("127.0.0.1", 40000, timeout=timeout, context=ssl.create_default_context())
                candidate.set_tunnel("openrouter.ai", 443)
            elif parts.scheme == "https":
                candidate: http.client.HTTPConnection = _PinnedHTTPSConnection(host, pinned_ip, port, timeout)
            else:
                candidate = _PinnedHTTPConnection(host, pinned_ip, port, timeout)
            try:
                candidate.connect()
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                connect_errors.append(exc)
                candidate.close()
                continue
            connection = candidate
            break
        if connection is None:
            if not openrouter_local_proxy and connect_errors and all(_reachability_error(exc) for exc in connect_errors):
                raise RouteConnectivityError(f"No reachable address for {host}.") from connect_errors[-1]
            raise NetworkError(
                f"Network connection failed for {host}: no reachable address among {len(addresses)} DNS result(s)."
            ) from (connect_errors[-1] if connect_errors else None)
        request_started = False
        try:
            request_started = True
            connection.request(method, path, body=body, headers=outgoing_headers)
            response = connection.getresponse()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            if response.status in {301, 302, 303, 307, 308}:
                location = response_headers.get("location")
                response.read(8192)
                if not location:
                    raise NetworkError("Redirect response has no Location header.")
                if redirect_index >= max_redirects:
                    raise NetworkError("Too many redirects.")
                current = urljoin(current, location)
                if response.status == 303:
                    method, body = "GET", None
                continue
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise NetworkError("Remote response exceeds the configured size limit.")
            if response.status >= 400 and not allow_http_errors:
                raise NetworkError(f"Remote request failed with HTTP {response.status}: {redact_url(current)}")
            if allowed_content_types:
                actual = _content_type(response_headers)
                normalized = {value.lower() for value in allowed_content_types}
                if actual not in normalized:
                    raise NetworkError(f"Unexpected content type: {actual or '<missing>'}.")
            return HttpResponse(response.status, response_headers, data, current)
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            raise NetworkError(
                f"Network request failed: {redact_url(current)}",
                request_sent=request_started,
            ) from exc
        finally:
            connection.close()
    raise NetworkError("Unreachable redirect state.")


from .adaptive_transport import AdaptiveTransport
from .tunnel_lifecycle import TunnelLifecycle
from .transport_profile import machine_profile
from .network_selftest import DirectSelfTest
from .free_vpn_transport import NativeVPNTransport, NativeRequestError

_adaptive_transport = AdaptiveTransport(lambda url, **kwargs: _fetch_url_raw(url, **kwargs), RouteConnectivityError, NetworkError, lifecycle=TunnelLifecycle(), profile=machine_profile)

_native_vpn_transport = NativeVPNTransport(lambda url, **kwargs: _adaptive_transport.fetch(url, **kwargs))


@wraps(_fetch_url_raw)
def fetch_url(url: str, **kwargs) -> HttpResponse:
    try:
        return _native_vpn_transport.fetch(url, **kwargs)
    except NativeRequestError as exc:
        raise NetworkError(str(exc), request_sent=exc.request_sent) from None


_direct_selftest = DirectSelfTest(lambda url, **kwargs: _fetch_url_raw(url, **kwargs), RouteConnectivityError)


def schedule_network_selftest(api_key: str) -> None:
    _direct_selftest.schedule(api_key)


def adaptive_network_status() -> dict:
    return {**_adaptive_transport.snapshot(), "direct_key_selftest": _direct_selftest.snapshot(),
            "native_free_vpn": _native_vpn_transport.snapshot()}


def free_vpn_refusal_wait(response: HttpResponse) -> int | None:
    """Seconds to the next VPN attempt, if only the missing VPN explains this refusal."""
    return _native_vpn_transport.direct_refusal_wait(response)


def invalidate_adaptive_network() -> None:
    _native_vpn_transport.close()
    _adaptive_transport.invalidate()
