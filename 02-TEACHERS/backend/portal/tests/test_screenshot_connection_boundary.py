"""Only pre-navigation remote connection failures pause the global worker."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest import mock

from tests import test_security_remediation as fixtures


class ScreenshotConnectionTests(unittest.TestCase):
    def test_cdp_connect_error_is_sanitized_before_leaving_child(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        sys.path.insert(0, str(scripts))
        try:
            spec = importlib.util.spec_from_file_location("cbg_connection_boundary", scripts / "screenshot_browser.py")
            browser = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(browser)
        finally:
            sys.path.remove(str(scripts))
        chromium = mock.Mock()
        chromium.connect_over_cdp.side_effect = RuntimeError("private-token private-websocket-url")
        with self.assertRaisesRegex(browser.ScreenshotConnectionUnavailable, "^Remote screenshot connection unavailable\\.$"):
            browser.connect_remote(chromium, {"endpoint": "wss://private.invalid", "headers": {"Authorization": "Bearer private-token"}})

    def test_parent_maps_exact_remote_connection_marker_only(self):
        fixture = fixtures.SecurityRemediationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        from app.services import screenshot_renderer as renderer
        from app.services.cloudflare_screenshots import ScreenshotServiceUnavailable
        for remote, stderr, expected in (
                (True, b"ScreenshotConnectionUnavailable\n", ScreenshotServiceUnavailable),
                (True, b"ScreenshotIsolationUnavailable\n", ScreenshotServiceUnavailable),
                (True, b"TimeoutError\n", RuntimeError),
                (False, b"ScreenshotConnectionUnavailable\n", RuntimeError)):
            process = mock.Mock(pid=987654, returncode=1)
            process.communicate.return_value = (b"", stderr)
            with self.subTest(remote=remote, stderr=stderr):
                with mock.patch.object(renderer.subprocess, "Popen", return_value=process), mock.patch.object(renderer.os, "killpg"):
                    with self.assertRaises(expected) as raised:
                        renderer._run_browser({"cdp": {"endpoint": "private", "headers": {}}} if remote else {}, timeout=30)
                    if expected is RuntimeError:
                        self.assertNotIsInstance(raised.exception, ScreenshotServiceUnavailable)
                    else:
                        isolation = stderr == b"ScreenshotIsolationUnavailable\n"
                        self.assertEqual(raised.exception.reason, "configuration" if isolation else "network")
                        self.assertEqual(raised.exception.retry_after, 900 if isolation else 120)

    def test_optional_preflight_diagnostics_only_expose_bounded_enums(self):
        fixture = fixtures.SecurityRemediationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        from app.services import screenshot_renderer as renderer
        records = renderer.sanitised_diagnostics(
            b'CBG_DIAG:{"stage":"guardrail-probe","error_type":"Error","labels":["timeout","SECRET"],"message":"PRIVATE"}\n'
            b'CBG_DIAG:{"stage":["SECRET"],"error_type":[]}\n'
            b'CBG_DIAG:{"stage":"SECRET","message":"PRIVATE"}\n')
        self.assertEqual(records, [{"stage": "guardrail-probe", "error_type": "Error", "labels": ["timeout"]}])


if __name__ == "__main__":
    unittest.main()
