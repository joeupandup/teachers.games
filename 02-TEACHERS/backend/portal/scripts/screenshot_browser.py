#!/usr/bin/env python3
"""One disposable browser job. No app import, DB or portal login session.

Called only by the site worker, never by a public web request. Local Chromium's
OS sandbox is mandatory. Remote jobs use a disposable Cloudflare-managed browser
with direct web egress denied and private resources fulfilled over CDP.

An approved game's job may ask for play (job["play"]): the game is started first,
the way a player would start it (screenshot_play.py), so its picture shows play
and not the menu. Only then does this disposable browser press anything.
"""
import base64
import json
import mimetypes
import os
from pathlib import Path
import sys
import time
from urllib.parse import quote, unquote, urlsplit

from screenshot_network import fetch
from player_html import force_base
from screenshot_play import PLAYER_NAME, PLAY_SECONDS, Play, verified_play

DIAGNOSTIC = False
DIAGNOSTIC_STAGE = "payload"


def diagnostic_stage(name):
    global DIAGNOSTIC_STAGE
    DIAGNOSTIC_STAGE = name
    if DIAGNOSTIC:
        sys.stderr.write("CBG_DIAG:" + json.dumps({"stage": name}) + "\n")
        sys.stderr.flush()


def diagnostic_error(error):
    if not DIAGNOSTIC:
        return
    allowed = {"Error", "TimeoutError", "ValueError", "RuntimeError", "ModuleNotFoundError", "ImportError",
               "ScreenshotConnectionUnavailable", "ScreenshotIsolationUnavailable"}
    kind = type(error).__name__
    result = {"stage": DIAGNOSTIC_STAGE, "error_type": kind if kind in allowed else "OtherError"}
    # Only constant labels leave the process; never exception text, token,
    # endpoint, session identity, headers or authored game content.
    message = str(error).lower()
    for needle, label in (("proxy", "proxy"), ("browser context", "browser-context"),
            ("browser.new_context", "browser-context"), ("permission", "permission"),
            ("protocol error", "cdp-protocol"), ("err_internet_disconnected", "offline"),
            ("timeout", "timeout"), ("not supported", "unsupported")):
        if needle in message:
            result.setdefault("labels", []).append(label)
    sys.stderr.write("CBG_DIAG:" + json.dumps(result) + "\n")
    sys.stderr.flush()


ORIGIN = "https://classboard-capture.invalid"
# The sandbox of the site's player (app/routes/api_play.py, _game_document_csp): a hosted game gets the same box
# here. Since D101 a game's own Submit buttons work in it; form-action 'none' keeps every form from sending anything.
# The other rules are stricter than the player's (no connect-src or worker-src), and the page is not a frame: a
# game whose form aims at another site keeps playing here, as in Firefox and Safari, while Chrome's player empties
# its frame.
HOSTED_CSP = (
    "sandbox allow-scripts allow-pointer-lock allow-forms; default-src 'none'; "
    "img-src 'self' data: blob: https:; media-src 'self' data: blob: https:; "
    "style-src 'unsafe-inline' 'self' https:; "
    "script-src 'unsafe-inline' 'unsafe-eval' 'self' https:; "
    "font-src 'self' data: https:; worker-src 'none'; connect-src 'none'; "
    "frame-src 'none'; child-src 'none'; form-action 'none'; object-src 'none'; base-uri 'self'"
)
# One file may be as large as a whole upload (app/services/upload_limits.py,
# GAME_PACKAGE_MAX_BYTES): single-file games with their pictures inside are
# common. A job's files together, with any public files, stay under JOB_BYTES.
ASSET_BYTES = 50 * 1024 * 1024
JOB_BYTES = 64 * 1024 * 1024
SAFE_ASSETS = frozenset({".js", ".mjs", ".css", ".json", ".png", ".jpg", ".jpeg", ".gif",
                         ".webp", ".svg", ".avif", ".ico", ".mp3", ".wav", ".ogg", ".mp4",
                         ".webm", ".woff", ".woff2", ".ttf", ".otf", ".wasm", ".txt"})
# In a remote browser (the cloudflare backend) every document also gets this policy, which intersects with its own,
# so there a hosted game has no Submit buttons either. In the local backend another site's page keeps only its own
# headers (open: the player's frame gives it allow-scripts allow-pointer-lock).
REMOTE_CSP = ("sandbox allow-scripts allow-pointer-lock; connect-src 'none'; "
              "frame-src 'none'; child-src 'none'; worker-src 'none'; "
              "form-action 'none'; object-src 'none'")
REMOTE_INIT = """(() => {
  // WebRTC does not use ordinary HTTP request routing. No game needs peer
  // connections for a thumbnail, and no new frame/worker may restore this API.
  for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'RTCDataChannel',
                       'WebTransport']) {
    Object.defineProperty(globalThis, name, {value: undefined, writable: false, configurable: false});
  }
})()"""

# Chromium's sandbox silently suppresses some modal prompts. A game relying
# on these should fail closed even where it receives the default response.
STRICT_INIT = """(() => {
  let requested = false;
  Object.defineProperty(window, '__captureDialog', {get: () => requested});
  for (const key of ['alert', 'confirm', 'prompt']) {
    Object.defineProperty(window, key, {value: () => {
      requested = true;
      return key === 'confirm' ? false : key === 'prompt' ? null : undefined;
    }});
  }
})()"""

# A gradient behind an empty React/Vue mount is not a completed game capture.
# Restrict this check to empty app mounts; canvas, SVG, text and CSS-only games
# with populated markup remain eligible. This never changes authored content.
LINK_BLOCKED = r"""() => {
  const text = [document.title, document.body?.innerText || ''].join(' ').slice(0,12000);
  if (/\b(sign in|sign up|log in|login|access denied|verify you are human|captcha|accept cookies|cookie settings|subscribe now|consent required|allow notifications|continue with google)\b/i.test(text)) return true;
  return !!Array.from(document.querySelectorAll('form, iframe, [role=dialog], [role=alertdialog], article, [contenteditable=true]'))
    .some(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden');
}"""

EMPTY_APP_MOUNT = """() => {
  const mounts = Array.from(document.querySelectorAll('#root, #app, #__next'));
  const body = document.body;
  if (!body || !mounts.length || body.innerText.trim()) return false;
  if (body.querySelector('canvas, svg, img, video, object, embed, iframe')) return false;
  return mounts.every(mount => !mount.childElementCount && !mount.textContent.trim());
}"""


class ScreenshotConnectionUnavailable(RuntimeError):
    """Sanitized pre-navigation CDP transport failure; never contains a URL."""


class ScreenshotIsolationUnavailable(RuntimeError):
    """The provider's pre-content isolation check failed; pause all jobs."""


class GameNotStarted(ValueError):
    """The game showed a start control that could not be got past, and a menu picture is not wanted."""


def answer_dialog(dialog, play):
    """Without play, every dialog is dismissed, as before. With it, a player's answer: a name, yes, OK."""
    if not play or dialog.type == "beforeunload":
        return dialog.dismiss()
    if dialog.type == "prompt":
        return dialog.accept(PLAYER_NAME)
    return dialog.accept()


def connect_remote(chromium, remote):
    try:
        return chromium.connect_over_cdp(
            remote["endpoint"], headers=remote.get("headers") or None, timeout=10000)
    except Exception as error:
        diagnostic_error(error)
        raise ScreenshotConnectionUnavailable("Remote screenshot connection unavailable.") from None


def context_options(remote=False):
    options = {"viewport": {"width": 1280, "height": 720},
               "device_scale_factor": 1, "service_workers": "block",
               "accept_downloads": False, "reduced_motion": "reduce", "permissions": []}
    if remote:
        # Intercepted fulfill() works offline. A missed route must fail, not go
        # directly to the web. Cloudflare session guardrails additionally deny
        # all direct HTTP/S for the whole browser, including default contexts.
        # Cloudflare rejects the CDP proxyServer option. Its session guardrail
        # is verified separately before any game bytes enter the browser.
        options.update(offline=True)
    return options


def verify_remote_guardrails(browser):
    """Prove provider enforcement in an empty, disposable online context."""
    probe = None
    try:
        diagnostic_stage("guardrail-new-context")
        options = context_options(False)
        options.update(offline=False, java_script_enabled=False)
        probe = browser.new_context(**options)
        diagnostic_stage("guardrail-new-page")
        page = probe.new_page()
        diagnostic_stage("guardrail-probe")
        response = page.goto("https://example.com/", wait_until="domcontentloaded", timeout=4000)
        if (not response or response.status != 403
                or response.headers.get("cf-mitigated") != "guardrails"
                or response.headers.get("cf-brapi-guardrails-reason") != "not-in-allowlist"):
            raise ValueError("Provider deny-all enforcement was not verified.")
    except Exception as error:
        diagnostic_error(error)
        raise ScreenshotIsolationUnavailable("Remote screenshot isolation unavailable.") from None
    finally:
        if probe is not None:
            diagnostic_stage("guardrail-close-context")
            try:
                probe.close()
            except Exception as error:
                diagnostic_error(error)
                raise ScreenshotIsolationUnavailable("Remote screenshot isolation unavailable.") from None
    diagnostic_stage("guardrails-verified")


def local_resource(job, url):
    path = unquote(urlsplit(url).path).lstrip("/")
    if not path or "\\" in path or "%" in path or any(p in ("", ".", "..") for p in path.split("/")):
        raise ValueError("Invalid game asset path.")
    root = Path(job["root"])
    target = root
    for part in path.split("/"):
        target = target / part
        if target.is_symlink():
            raise ValueError("Symbolic game asset.")
    target.resolve().relative_to(root.resolve())
    if target.name not in os.listdir(target.parent) or not target.is_file():
        raise ValueError("Game asset not found.")
    if target.stat().st_size > ASSET_BYTES:
        raise ValueError("Game asset too large.")
    if path == job["entry"] or (job.get("play") and target.suffix.lower() in (".html", ".htm")):
        # With play, another page of the game's own package opens as the site's player opens it: the same
        # policy, with its own folder as the base. Without play, only the entry page is ever served.
        folder = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        html = force_base(target.read_text(encoding="utf-8", errors="replace"), ORIGIN + "/" + quote(folder))
        return 200, {"content-type": "text/html; charset=utf-8", "content-security-policy": HOSTED_CSP}, html.encode()
    if target.suffix.lower() not in SAFE_ASSETS:
        raise ValueError("Unsupported game asset.")
    return 200, {"content-type": mimetypes.guess_type(target.name)[0] or "application/octet-stream",
                 "access-control-allow-origin": "*"}, target.read_bytes()


def capture(job):
    global DIAGNOSTIC
    DIAGNOSTIC = bool(job.get("diagnostic") and job.get("preflight") and job.get("cdp"))
    diagnostic_stage("playwright-import")
    from playwright.sync_api import sync_playwright, TimeoutError as BrowserTimeout, Error as BrowserError
    diagnostic_stage("driver-start")
    with sync_playwright() as playwright:
        options = {"headless": True, "chromium_sandbox": True,
                   # All allowed loads are intercepted/fulfilled. Even browser
                   # background traffic has no working direct network route.
                   "proxy": {"server": "http://127.0.0.1:9", "bypass": "<-loopback>"},
                   "args": ["--disable-quic", "--disable-background-networking",
                            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--mute-audio"]}
        if job.get("executable"):
            options["executable_path"] = job["executable"]
        remote = job.get("cdp")
        # Fetch the approved page and static assets, then freeze network before input.
        strict = bool(job.get("verify_gameplay"))
        linked = bool(strict and job.get("linked") and job.get("allow_remote")
                      and not job.get("root") and str(job.get("url", "")).startswith("https://"))
        play = bool(job.get("play") and (job.get("root") or linked) and not remote and not job.get("preflight"))
        if strict and (not play or (not linked and (job.get("url") or job.get("allow_remote")))):
            raise GameNotStarted("Gameplay verification requires an isolated local browser.")
        if remote:
            diagnostic_stage("cdp-connect")
            browser = connect_remote(playwright.chromium, remote)
        else:
            browser = playwright.chromium.launch(**options)
        try:
            if remote:
                # Every owned browser verifies the fixed session policy before
                # loading an original game, private resource, or broker output.
                verify_remote_guardrails(browser)
            try:
                diagnostic_stage("new-context")
                context = browser.new_context(**context_options(bool(remote) or strict))
                if remote or strict:
                    diagnostic_stage("context-isolation")
                    context.add_init_script(REMOTE_INIT)
                    if strict:
                        context.add_init_script(STRICT_INIT)
                    context.route_web_socket("**/*", lambda socket: socket.close())
                diagnostic_stage("new-page")
                page = context.new_page()
            except Exception as error:
                if not remote:
                    raise
                diagnostic_error(error)
                raise ScreenshotIsolationUnavailable("Remote screenshot isolation unavailable.") from None
            context.on("page", lambda extra: extra.close() if extra != page else None)
            rejected = False

            def dialog_handler(dialog):
                nonlocal rejected
                if strict:
                    rejected = True
                return answer_dialog(dialog, play and not strict)
            page.on("dialog", dialog_handler)
            if remote and job.get("preflight"):
                # Before installing our resource route, prove an ordinary web
                # navigation cannot leave the remote browser. No game content
                # or credentials exist in this fresh context during the probe.
                diagnostic_stage("offline-probe")
                try:
                    response = page.goto("https://example.com/", timeout=3000)
                except BrowserError as error:
                    if "ERR_INTERNET_DISCONNECTED" not in str(error):
                        diagnostic_error(error)
                        raise ScreenshotIsolationUnavailable("Screenshot offline isolation unavailable.") from None
                else:
                    raise ScreenshotIsolationUnavailable("Screenshot offline isolation unavailable.")
                diagnostic_stage("offline-verified")
            # Play needs longer: the game loads, starts, then runs for a few
            # seconds. The worker's own limit for this child is longer still.
            deadline = time.monotonic() + (PLAY_SECONDS if play else 24)
            budget = {"requests": 0, "bytes": 0}
            frozen = False

            def route_request(route):
                nonlocal rejected
                request = route.request
                if strict and request.resource_type == "document" and budget["requests"]:
                    # A game that leaves its entry page needs a teacher-provided screenshot.
                    rejected = True
                    return route.abort()
                if linked and (frozen or request.resource_type not in
                               {"document", "script", "image", "font", "stylesheet", "media"}):
                    return route.abort()
                budget["requests"] += 1
                if (request.method != "GET" or budget["requests"] > 150
                        or budget["bytes"] > JOB_BYTES or time.monotonic() >= deadline):
                    return route.abort()
                try:
                    url = request.url
                    if job.get("preflight") and urlsplit(url).netloc == urlsplit(ORIGIN).netloc:
                        # Prove HTML, CSS and script bytes can be delivered over
                        # CDP while the browser itself remains offline.
                        resources = {
                            "/check.html": ("text/html", '<!doctype html><link rel="stylesheet" href="check.css"><h1>Classboard screenshot check</h1><script src="check.js"></script>'),
                            "/check.css": ("text/css", "body{background:navy;color:white;font:48px Arial}"),
                            "/check.js": ("application/javascript", "document.documentElement.dataset.captureReady='yes'"),
                        }
                        mime, body = resources[urlsplit(url).path]
                        code, headers, body = 200, {"content-type": mime, "content-security-policy": HOSTED_CSP}, body.encode()
                    elif job.get("root") and urlsplit(url).netloc == urlsplit(ORIGIN).netloc:
                        code, headers, body = local_resource(job, url)
                    elif url.startswith("https://") and job.get("allow_remote"):
                        code, headers, body = fetch(url, timeout=max(1, min(5, deadline - time.monotonic())),
                                                    document=linked and request.resource_type == "document")
                        if linked and request.resource_type == "document":
                            mime = headers.get("content-type", "").split(";")[0].strip().lower()
                            if mime not in ("text/html", "application/xhtml+xml"):
                                rejected = True
                                return route.abort()
                    else:
                        return route.abort()
                    if budget["bytes"] + len(body) > JOB_BYTES:
                        return route.abort()
                    budget["bytes"] += len(body)
                    if strict and request.resource_type == "document":
                        headers["permissions-policy"] = "camera=(), microphone=(), geolocation=(), display-capture=(), payment=()"
                    if (remote or strict) and request.resource_type == "document":
                        # An additional CSP intersects with any provider policy;
                        # it never relaxes an original content-security-policy.
                        existing = headers.get("content-security-policy", "")
                        headers["content-security-policy"] = (existing + ", " if existing else "") + REMOTE_CSP
                    route.fulfill(status=code, headers=headers, body=body)
                except Exception:
                    route.abort()

            diagnostic_stage("install-resource-route")
            context.route("**/*", route_request)
            if job.get("preflight"):
                diagnostic_stage("private-resource-probe")
                page.goto(ORIGIN + "/check.html", wait_until="load", timeout=10000)
                if page.evaluate("document.documentElement.dataset.captureReady") != "yes":
                    raise ValueError("Private screenshot resource routing is unavailable.")
                if page.evaluate("getComputedStyle(document.body).backgroundColor") != "rgb(0, 0, 128)":
                    raise ValueError("Private screenshot stylesheet routing is unavailable.")
                if remote and not page.evaluate("typeof RTCPeerConnection === 'undefined' && typeof WebTransport === 'undefined'"):
                    raise ValueError("Screenshot network isolation is unavailable.")
                diagnostic_stage("private-resources-verified")
            else:
                url = ORIGIN + "/" + job["entry"] if job.get("root") else job["url"]
                response = page.goto(url, wait_until="domcontentloaded", timeout=20000)
                if not response or not 200 <= response.status < 300:
                    raise ValueError("Game page could not be loaded.")
                # Wait for the page and its visible assets, then allow canvas
                # animation to paint. Bound every wait for slow/broken hosts.
                # Original game files are never modified; game buttons are
                # pressed only with play, after this wait.
                try:
                    page.wait_for_load_state("load", timeout=5000)
                except BrowserTimeout:
                    pass
                page.evaluate("""() => Promise.race([
                    Promise.allSettled([
                        document.fonts ? document.fonts.ready : Promise.resolve(),
                        ...Array.from(document.images, image => image.decode().catch(() => {}))
                    ]),
                    new Promise(resolve => setTimeout(resolve, 3000))
                ])""")
                page.wait_for_timeout(1200)
                if page.evaluate(EMPTY_APP_MOUNT) is True:
                    raise ValueError("Game interface has not rendered.")
                if play:
                    diagnostic_stage("screenshot")
                    if linked:
                        frozen = True
                        if rejected or page.evaluate(LINK_BLOCKED):
                            raise GameNotStarted("Linked game needs interaction.")
                    origin = "https://" + urlsplit(job["url"]).netloc if linked else ORIGIN
                    player = Play(page, deadline=deadline - 2, trial=bool(job.get("trial")), origin=origin,
                                  shoot=lambda: page.screenshot(type="png", timeout=8000))
                    if strict:
                        image = None if rejected else verified_play(player)
                        if not image or rejected or (linked and page.evaluate(LINK_BLOCKED)):
                            raise GameNotStarted("No verified gameplay picture.")
                        diagnostic_stage("screenshot-complete")
                        sys.stderr.write("CBG_CAPTURE:verified-gameplay-v1\n")
                        return image
                    image, outcome = player.run()
                    # A fixed label only, never the game's text: gameplay,
                    # as-loaded (nothing asked to be pressed) or title.
                    sys.stderr.write("CBG_PLAY:" + json.dumps({"outcome": outcome}) + "\n")
                    if image is None:
                        raise ValueError("Game interface has not rendered.")
                    if outcome == "title" and not job.get("menu_ok"):
                        raise GameNotStarted("The game could not be started.")
                    diagnostic_stage("screenshot-complete")
                    return image
                if not job.get("root"):
                    title = page.title().strip().lower()
                    if title in ("just a moment...", "access denied", "sign in", "log in", "login"):
                        raise ValueError("The provider requires interaction.")
            diagnostic_stage("screenshot")
            result = page.screenshot(type="png", timeout=8000, animations="disabled")
            diagnostic_stage("screenshot-complete")
            return result
        finally:
            # Closing a connected Playwright browser only disconnects it; the
            # parent separately DELETEs the exact Cloudflare-owned session.
            browser.close()


if __name__ == "__main__":
    try:
        payload = json.loads(sys.stdin.buffer.read(20000))
        image = capture(payload)
        sys.stdout.write(base64.b64encode(image).decode("ascii"))
    except Exception as error:
        # Do not return raw remote content or exception strings to the worker.
        diagnostic_error(error)
        sys.stderr.write(type(error).__name__ + "\n")
        raise SystemExit(1)
