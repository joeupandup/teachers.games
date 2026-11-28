"""Own one disposable Cloudflare CDP session; never expose API credentials to games.

The calling process owns cleanup independently of the disposable renderer. No
arbitrary API host, saved browser session, account listing or remote storage is
used. A failed response is never retried by silently creating another session.
Only a TCP/TLS connection that failed before any request byte was sent is tried
once more, and the idempotent session DELETE is repeated once.

The scheduler's tick deadline waits while a session is being created or
deleted, so it cannot strand a billable session; it interrupts the render in
between, and the session is deleted on the way out. The scheduler's hard exit
never waits, so a peer that answers a byte at a time cannot hold the worker.
The worker process is single-threaded.
"""
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
import http.client
import json
import re
import ssl
import time

from .. import config


API_HOST = "api.cloudflare.com"
ACCOUNT_ID = re.compile(r"^[a-f0-9]{32}$")
SESSION_ID = re.compile(r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")


class ScreenshotServiceUnavailable(RuntimeError):
    """Safe scheduler signal; never carry API response text or credentials."""
    def __init__(self, reason="provider", retry_after=300):
        self.reason = reason if reason in {"capacity", "configuration", "provider", "network"} else "provider"
        self.retry_after = max(60, min(3600, int(retry_after)))
        super().__init__("Cloudflare screenshot session request failed.")


def _retry_delay(value, default):
    if isinstance(value, str) and len(value) <= 128:
        try:
            seconds = int(value) if value.strip().isdigit() else int(parsedate_to_datetime(value).timestamp() - time.time())
            return max(60, min(3600, seconds))
        except (TypeError, ValueError, OverflowError):
            pass
    return default


def credentials():
    account = getattr(config, "AUTO_SCREENSHOT_CF_ACCOUNT_ID", "")
    token = getattr(config, "AUTO_SCREENSHOT_CF_API_TOKEN", "")
    if not isinstance(account, str) or not ACCOUNT_ID.fullmatch(account) or not isinstance(token, str) or not 20 <= len(token) <= 1024:
        raise ScreenshotServiceUnavailable("configuration", 900)
    if any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise ScreenshotServiceUnavailable("configuration", 900)
    return account, token


def _connect(timeout):
    """Open the fixed-host TLS connection; nothing has been sent yet.

    A refused/reset/unreachable connection is retried once after a short pause.
    A connection timeout is not, so a slow network cannot double the budget.
    """
    for attempt in (1, 2):
        connection = http.client.HTTPSConnection(API_HOST, timeout=timeout,
                                                context=ssl.create_default_context())
        try:
            connection.connect()
            return connection
        except OSError as error:
            connection.close()
            if attempt == 2 or isinstance(error, TimeoutError):
                raise
            time.sleep(0.5)


def _request(method, path, token, *, payload=None, timeout=5):
    """Fixed-host TLS, bounded response, no redirects or raw remote errors."""
    connection = None
    try:
        connection = _connect(timeout)
        body = json.dumps(payload).encode() if payload is not None else None
        connection.request(method, path, body=body, headers={
            "Authorization": "Bearer " + token, "Accept": "application/json",
            "Content-Type": "application/json", "Connection": "close",
        })
        response = connection.getresponse()
        data = response.read(65537)
        if method == "DELETE" and response.status in (404, 410):
            return {}  # The owned session has already expired/closed.
        if not 200 <= response.status < 300:
            reason = ("capacity" if response.status == 429 else
                      "configuration" if response.status in (400, 401, 403, 404) else "provider")
            default = 900 if reason in ("capacity", "configuration") else 120
            raise ScreenshotServiceUnavailable(reason, _retry_delay(response.getheader("Retry-After"), default))
        if len(data) > 65536:
            raise ScreenshotServiceUnavailable()
        value = json.loads(data) if data else {}
        if not isinstance(value, dict) or value.get("success") is False:
            raise ScreenshotServiceUnavailable()
        result = value.get("result", value)
        if not isinstance(result, dict):
            raise ScreenshotServiceUnavailable()
        return result
    except ScreenshotServiceUnavailable:
        raise
    except (OSError, http.client.HTTPException):
        raise ScreenshotServiceUnavailable("network", 120) from None
    except Exception:
        raise ScreenshotServiceUnavailable() from None
    finally:
        if connection is not None:
            connection.close()


class _DeadlineHold:
    """Open sessions, and a tick deadline that is waiting for one of them."""
    depth = 0
    interruptible = False
    pending = None


def hold_deadline(error):
    """For the scheduler's deadline handler: True when the deadline must wait.

    It waits while a session is being created or deleted, and is raised as
    soon as the session can be (or has been) deleted, so it never strands a
    session. The caller's own work inside the session (the render) is
    interrupted at once; the session is then deleted on the way out.
    """
    if _DeadlineHold.depth > 0 and not _DeadlineHold.interruptible:
        _DeadlineHold.pending = error
        return True
    return False


def _take_pending():
    pending, _DeadlineHold.pending = _DeadlineHold.pending, None
    return pending


@contextmanager
def session(*, deadline):
    """Acquire once, prohibit direct HTTP/S egress, delete exactly this session.

    A short inactivity lease bounds an ambiguous create response or process
    death; normal/error/timeout paths explicitly DELETE instead of waiting for
    expiry. The websocket URL is constructed, never accepted from a response.
    """
    account, token = credentials()
    base = f"/client/v4/accounts/{account}/browser-run/devtools/browser"
    if _DeadlineHold.depth == 0:
        _DeadlineHold.pending = None
    _DeadlineHold.depth += 1
    try:
        result = _request("POST", base + "?keep_alive=60000&recording=false", token,
                          payload={"guardrails": {"allowedDomains": []}},
                          timeout=min(5, max(0.5, deadline - time.monotonic() - 6)))
        identifier = result.get("sessionId", "")
        if not isinstance(identifier, str) or not SESSION_ID.fullmatch(identifier):
            raise ScreenshotServiceUnavailable()
        path = base + "/" + identifier
        try:
            _DeadlineHold.interruptible = True
            try:
                if _DeadlineHold.pending is not None:
                    raise _take_pending()  # it arrived during the create: delete, do not render
                yield {"endpoint": "wss://" + API_HOST + path,
                       "headers": {"Authorization": "Bearer " + token}}
            finally:
                _DeadlineHold.interruptible = False
        finally:
            _close(path, token, deadline)
    finally:
        _DeadlineHold.depth -= 1
        if _DeadlineHold.depth == 0 and _DeadlineHold.pending is not None:
            raise _take_pending()  # the tick deadline that waited for this DELETE


def _close(path, token, deadline):
    """DELETE exactly this session; repeat once after a transient failure.

    DELETE is idempotent (404/410 count as closed). If both attempts fail the
    error still propagates, so a capture is never reported with cleanup unknown.
    """
    try:
        _request("DELETE", path, token, timeout=min(5, max(0.5, deadline - time.monotonic())))
    except ScreenshotServiceUnavailable as error:
        if error.reason not in ("network", "provider"):
            raise
        time.sleep(0.5)
        _request("DELETE", path, token, timeout=3)
