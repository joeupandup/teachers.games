"""Remote session ownership, fail-closed configuration and credential boundary."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time
import types
import unittest
from unittest import mock

from tests import test_security_remediation as fixtures


class CloudflareScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import cloudflare_screenshots, screenshot_renderer
        self.cf, self.renderer = cloudflare_screenshots, screenshot_renderer
        self.f.config.AUTO_SCREENSHOT_BACKEND = "cloudflare"
        self.f.config.AUTO_SCREENSHOT_CF_ACCOUNT_ID = "a" * 32
        self.f.config.AUTO_SCREENSHOT_CF_API_TOKEN = "synthetic-test-token-not-a-real-key"
        self.identifier = "12345678-1234-1234-1234-123456789abc"
        self.base = "/client/v4/accounts/" + "a" * 32 + "/browser-run/devtools/browser"

    def test_acquire_denies_direct_egress_and_deletes_only_its_session(self):
        with mock.patch.object(self.cf, "_request", side_effect=[{
                "sessionId": self.identifier,
                "webSocketDebuggerUrl": "wss://untrusted.invalid/do-not-use"}, {}]) as request:
            with self.cf.session(deadline=time.monotonic() + 40) as connection:
                self.assertEqual(connection["endpoint"], "wss://api.cloudflare.com" + self.base + "/" + self.identifier)
                self.assertNotIn(self.f.config.AUTO_SCREENSHOT_CF_API_TOKEN, connection["endpoint"])
            self.assertEqual(request.call_args_list[0].kwargs["payload"], {"guardrails": {"allowedDomains": []}})
            self.assertIn("recording=false", request.call_args_list[0].args[1])
            self.assertEqual(request.call_args_list[1].args[:2], ("DELETE", self.base + "/" + self.identifier))

    def test_timeout_still_closes_remote_and_never_falls_back_to_local(self):
        with mock.patch.object(self.cf, "_request", side_effect=[{"sessionId": self.identifier}, {}]) as request:
            with mock.patch.object(self.renderer, "_run_browser", side_effect=subprocess.TimeoutExpired("private-child", 30)) as child:
                with self.assertRaises(subprocess.TimeoutExpired):
                    self.renderer.run_browser({"preflight": True})
            self.assertEqual(child.call_count, 1)
            self.assertIn("cdp", child.call_args.args[0])
            self.assertLessEqual(child.call_args.kwargs["timeout"], 34)
            self.assertEqual(request.call_args_list[-1].args[0], "DELETE")

    def test_failed_cleanup_does_not_report_capture_success(self):
        with mock.patch.object(self.cf, "_request", side_effect=[{"sessionId": self.identifier}, RuntimeError("unavailable")]):
            with mock.patch.object(self.renderer, "_run_browser", return_value=b"image"):
                with self.assertRaises(RuntimeError):
                    self.renderer.run_browser({"preflight": True})

    def test_invalid_configuration_and_session_identity_fail_closed(self):
        for account in ("", "../another-account", None):
            with mock.patch.object(self.f.config, "AUTO_SCREENSHOT_CF_ACCOUNT_ID", account):
                with mock.patch.object(self.cf, "_request") as request, self.assertRaises(RuntimeError):
                    with self.cf.session(deadline=time.monotonic() + 40):
                        self.fail("invalid account accepted")
                request.assert_not_called()
        with mock.patch.object(self.cf, "_request", return_value={"sessionId": "../../other-session"}) as request:
            with self.assertRaises(RuntimeError):
                with self.cf.session(deadline=time.monotonic() + 40):
                    self.fail("invalid session accepted")
            self.assertEqual(request.call_count, 1)

    def test_credentials_only_use_private_pipe_not_environment_or_command(self):
        process = mock.Mock(pid=987654, returncode=0)
        process.communicate.return_value = (b"aW1hZ2U=", b"")
        job = {"cdp": {"endpoint": "wss://api.cloudflare.com/private-session",
                        "headers": {"Authorization": "Bearer private-control-token"}}, "preflight": True}
        with mock.patch.object(self.renderer.subprocess, "Popen", return_value=process) as popen:
            with mock.patch.object(self.renderer.os, "killpg"):
                self.assertEqual(self.renderer._run_browser(job, timeout=30), b"image")
        self.assertNotIn("private-control-token", str(popen.call_args))
        self.assertEqual(json.loads(process.communicate.call_args.args[0])["cdp"], job["cdp"])

    def test_fixed_tls_api_never_follows_redirect_or_exposes_error_body(self):
        connection = mock.Mock()
        response = connection.getresponse.return_value
        response.status = 302
        response.read.return_value = b"private token and URL must not appear"
        with mock.patch.object(self.cf.http.client, "HTTPSConnection", return_value=connection) as factory:
            with self.assertRaisesRegex(RuntimeError, "^Cloudflare screenshot session request failed\\.$"):
                self.cf._request("POST", self.base, "synthetic-control-token")
        self.assertEqual(factory.call_args.args, ("api.cloudflare.com",))
        self.assertEqual(connection.request.call_count, 1)
        connection.close.assert_called_once()

    def test_provider_capacity_auth_and_outages_have_safe_retry_signals(self):
        for status, reason, retry in [(429, 'capacity', 3600), (401, 'configuration', 900),
                                      (403, 'configuration', 900), (503, 'provider', 120)]:
            with self.subTest(status=status):
                connection = mock.Mock()
                response = connection.getresponse.return_value
                response.status = status
                response.read.return_value = b'private token and provider diagnostic'
                response.getheader.return_value = '86400' if status == 429 else None
                with mock.patch.object(self.cf.http.client, 'HTTPSConnection', return_value=connection):
                    with self.assertRaises(self.cf.ScreenshotServiceUnavailable) as caught:
                        self.cf._request('POST', self.base, 'synthetic-control-token')
                self.assertEqual(caught.exception.reason, reason)
                self.assertEqual(caught.exception.retry_after, retry)
                self.assertNotIn('private', str(caught.exception))
                connection.close.assert_called_once()
        connection = mock.Mock()
        connection.request.side_effect = OSError('private connection details')
        with mock.patch.object(self.cf.http.client, 'HTTPSConnection', return_value=connection):
            with self.assertRaises(self.cf.ScreenshotServiceUnavailable) as caught:
                self.cf._request('POST', self.base, 'synthetic-control-token')
        self.assertEqual(caught.exception.reason, 'network')
        self.assertEqual(caught.exception.retry_after, 120)
        self.assertNotIn('private', str(caught.exception))

    def test_retry_after_is_bounded_and_accepts_http_date(self):
        with mock.patch.object(self.cf.time, 'time', return_value=0):
            self.assertEqual(self.cf._retry_delay('Thu, 01 Jan 1970 00:10:00 GMT', 120), 600)
        self.assertEqual(self.cf._retry_delay('0', 120), 60)
        self.assertEqual(self.cf._retry_delay('86400', 120), 3600)
        self.assertEqual(self.cf._retry_delay('not a date', 120), 120)


class RemoteBrowserBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        sys.path.insert(0, str(scripts))
        try:
            spec = importlib.util.spec_from_file_location("cbg_remote_browser_tests", scripts / "screenshot_browser.py")
            cls.browser = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.browser)
        finally:
            sys.path.remove(str(scripts))

    def test_remote_context_is_fresh_offline_and_never_given_auth_headers(self):
        options = self.browser.context_options(True)
        self.assertTrue(options["offline"])
        self.assertNotIn("proxy", options)
        self.assertEqual(options["service_workers"], "block")
        self.assertFalse(options["accept_downloads"])
        self.assertNotIn("extra_http_headers", options)
        self.assertNotIn("storage_state", options)
        self.assertNotIn("offline", self.browser.context_options(False))

    def test_guardrails_probe_requires_status_and_both_provider_headers(self):
        for status, headers, succeeds in (
                (403, {"cf-mitigated": "guardrails", "cf-brapi-guardrails-reason": "not-in-allowlist"}, True),
                (403, {"cf-mitigated": "guardrails"}, False),
                (403, {"cf-brapi-guardrails-reason": "not-in-allowlist"}, False),
                (200, {"cf-mitigated": "guardrails", "cf-brapi-guardrails-reason": "not-in-allowlist"}, False)):
            browser = mock.Mock()
            probe = browser.new_context.return_value
            probe.new_page.return_value.goto.return_value = mock.Mock(status=status, headers=headers)
            with self.subTest(status=status, headers=headers):
                if succeeds:
                    self.browser.verify_remote_guardrails(browser)
                else:
                    with self.assertRaises(self.browser.ScreenshotIsolationUnavailable):
                        self.browser.verify_remote_guardrails(browser)
                options = browser.new_context.call_args.kwargs
                self.assertFalse(options["offline"])
                self.assertFalse(options["java_script_enabled"])
                self.assertNotIn("proxy", options)
                self.assertNotIn("extra_http_headers", options)
                self.assertNotIn("storage_state", options)
                probe.route.assert_not_called()
                probe.close.assert_called_once()

    def test_guardrails_network_error_fails_closed_and_closes_probe(self):
        browser = mock.Mock()
        probe = browser.new_context.return_value
        probe.new_page.return_value.goto.side_effect = RuntimeError("private-token private-url timeout")
        with self.assertRaises(self.browser.ScreenshotIsolationUnavailable) as raised:
            self.browser.verify_remote_guardrails(browser)
        self.assertNotIn("private", str(raised.exception))
        probe.close.assert_called_once()

    def test_probe_cleanup_failure_cannot_be_claimed_as_verified(self):
        browser = mock.Mock()
        probe = browser.new_context.return_value
        probe.new_page.return_value.goto.return_value = mock.Mock(status=403,
            headers={"cf-mitigated": "guardrails", "cf-brapi-guardrails-reason": "not-in-allowlist"})
        probe.close.side_effect = RuntimeError("private cleanup detail")
        with self.assertRaises(self.browser.ScreenshotIsolationUnavailable):
            self.browser.verify_remote_guardrails(browser)

    def test_every_remote_capture_closes_verified_probe_before_game_context(self):
        for valid, empty in ((True, False), (False, False), (True, True)):
            with self.subTest(valid=valid, empty=empty):
                events = []
                browser, probe, game_context = mock.Mock(), mock.Mock(), mock.Mock()
                headers = {"cf-mitigated": "guardrails", "cf-brapi-guardrails-reason": "not-in-allowlist"} if valid else {}
                probe.new_page.return_value.goto.return_value = mock.Mock(status=403, headers=headers)
                probe.close.side_effect = lambda: events.append("probe-closed")
                def new_context(**options):
                    events.append("offline-context" if options.get("offline") else "empty-online-context")
                    return game_context if options.get("offline") else probe
                browser.new_context.side_effect = new_context
                page = game_context.new_page.return_value
                def navigate(*args, **kwargs):
                    events.append("game-navigation")
                    return mock.Mock(status=200)
                page.goto.side_effect = navigate
                page.screenshot.return_value = b"synthetic-image"
                page.evaluate.return_value = empty
                manager = mock.MagicMock()
                manager.__enter__.return_value.chromium.connect_over_cdp.return_value = browser
                api = types.ModuleType("playwright.sync_api")
                api.sync_playwright = lambda: manager
                api.TimeoutError = RuntimeError
                api.Error = RuntimeError
                with mock.patch.dict(sys.modules, {"playwright.sync_api": api}), mock.patch.object(self.browser, "local_resource") as resource:
                    job = {"cdp": {"endpoint": "synthetic"}, "root": "/never-read", "entry": "game.html"}
                    if valid:
                        if empty:
                            with self.assertRaisesRegex(ValueError, "Game interface has not rendered"):
                                self.browser.capture(job)
                            page.screenshot.assert_not_called()
                        else:
                            self.assertEqual(self.browser.capture(job), b"synthetic-image")
                        self.assertEqual(events, ["empty-online-context", "probe-closed", "offline-context", "game-navigation"])
                        game_context.add_init_script.assert_called_once_with(self.browser.REMOTE_INIT)
                        game_context.route_web_socket.assert_called_once()
                    else:
                        with self.assertRaises(self.browser.ScreenshotIsolationUnavailable):
                            self.browser.capture(job)
                        self.assertEqual(events, ["empty-online-context", "probe-closed"])
                        game_context.new_page.assert_not_called()
                        resource.assert_not_called()
                    browser.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
