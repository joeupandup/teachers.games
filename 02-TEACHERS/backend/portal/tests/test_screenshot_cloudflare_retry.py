"""Cloudflare session transport: only unambiguous failures are repeated.

No network: http.client is replaced. A request that may have reached the
provider is never repeated, so no second billable session can be created.
"""
import time
import unittest
from unittest import mock

from tests import test_security_remediation as fixtures


def response(status=200, body=b'{"success": true, "result": {}}'):
    reply = mock.Mock(status=status)
    reply.read.return_value = body
    reply.getheader.return_value = None
    return reply


class CloudflareRetryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        from app.services import cloudflare_screenshots
        self.cf = cloudflare_screenshots
        self.f.config.AUTO_SCREENSHOT_CF_ACCOUNT_ID = "a" * 32
        self.f.config.AUTO_SCREENSHOT_CF_API_TOKEN = "synthetic-test-token-not-a-real-key"
        sleep = mock.patch.object(self.cf.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def connections(self, *connect_effects, reply=None):
        made = []
        for effect in connect_effects:
            connection = mock.Mock()
            connection.connect.side_effect = effect
            connection.getresponse.return_value = reply or response()
            made.append(connection)
        return made

    def test_refused_connection_is_retried_once_before_anything_is_sent(self):
        made = self.connections(ConnectionRefusedError("private"), None)
        with mock.patch.object(self.cf.http.client, "HTTPSConnection", side_effect=made) as factory:
            self.assertEqual(self.cf._request("POST", "/x", "synthetic-control-token", payload={}), {})
        self.assertEqual(factory.call_count, 2)
        made[0].request.assert_not_called()
        made[0].close.assert_called()
        made[1].request.assert_called_once()

    def test_connect_timeout_and_second_refusal_are_not_retried_further(self):
        for effects in ((TimeoutError("slow"),), (ConnectionResetError("a"), ConnectionResetError("b"))):
            made = self.connections(*effects)
            with self.subTest(effects=effects), \
                    mock.patch.object(self.cf.http.client, "HTTPSConnection", side_effect=made) as factory:
                with self.assertRaises(self.cf.ScreenshotServiceUnavailable) as raised:
                    self.cf._request("POST", "/x", "synthetic-control-token", payload={})
                self.assertEqual(raised.exception.reason, "network")
                self.assertEqual(factory.call_count, len(effects))
                for connection in made:
                    connection.request.assert_not_called()

    def test_failure_after_sending_is_never_repeated(self):
        made = self.connections(None)
        made[0].getresponse.side_effect = ConnectionResetError("private")
        with mock.patch.object(self.cf.http.client, "HTTPSConnection", side_effect=made) as factory:
            with self.assertRaises(self.cf.ScreenshotServiceUnavailable):
                self.cf._request("POST", "/x", "synthetic-control-token", payload={})
        self.assertEqual(factory.call_count, 1)
        made[0].request.assert_called_once()

    def session_with_delete(self, *delete_effects):
        identifier = "12345678-1234-1234-1234-123456789abc"
        effects = [{"sessionId": identifier}, *delete_effects]
        with mock.patch.object(self.cf, "_request", side_effect=effects) as request:
            try:
                with self.cf.session(deadline=time.monotonic() + 40):
                    pass
            finally:
                deletes = [call for call in request.call_args_list if call.args[0] == "DELETE"]
        return deletes

    def test_session_delete_is_repeated_once_after_a_transient_failure(self):
        deletes = self.session_with_delete(self.cf.ScreenshotServiceUnavailable("network", 120), {})
        self.assertEqual(len(deletes), 2)
        self.assertEqual(deletes[0].args[1], deletes[1].args[1])

    def test_unrecoverable_cleanup_still_fails_the_capture(self):
        for effects in ((self.cf.ScreenshotServiceUnavailable("provider", 120),
                         self.cf.ScreenshotServiceUnavailable("provider", 120)),
                        (self.cf.ScreenshotServiceUnavailable("configuration", 900),)):
            with self.subTest(reasons=[effect.reason for effect in effects]):
                with self.assertRaises(self.cf.ScreenshotServiceUnavailable):
                    self.session_with_delete(*effects)


if __name__ == "__main__":
    unittest.main()
