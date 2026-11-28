"""D101: a site form shown inside a game's frame cannot act as the teacher.

A game's own Submit buttons work inside its frame (allow-forms, always with form-action 'none'). A game may also send
its frame to one of the site's own pages, and WebKit (Safari) still sends the teacher's session there: seen on
27 Nov 2026 with WebKit 2287, where the site's Sign out form inside a game's frame signed the teacher out. The first
guard is that the site's pages refuse every frame unless they name their framers themselves, and those few carry no
site form (test_site_pages_refuse_frames.py). This is the second: the browser
marks a form sent from inside a frame, and the site refuses it before reading its token unless the frame's page is the
site's own (same-origin). Every other form is unaffected.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures  # noqa: E402

FROM_A_GAME_FRAME = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "cross-site",
                     "Origin": "null"}


class FramedSiteFormTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def signed_in(self, client):
        return client.get("/dashboard").status_code == 200

    def post(self, client, path, headers, data=None):
        return client.post(path, data={**(data or {}), "csrf_token": self.fx.csrf(client)}, headers=headers)

    def test_a_site_form_sent_from_inside_a_game_frame_is_refused(self):
        teacher = self.fx.login("creator")
        for dest in ("iframe", "frame"):
            with self.subTest(dest=dest):
                with self.post(teacher, "/logout", dict(FROM_A_GAME_FRAME, **{"Sec-Fetch-Dest": dest})) as response:
                    self.assertEqual(response.status_code, 400)
                self.assertTrue(self.signed_in(teacher), "the session must survive a refused form")
        with self.post(teacher, "/settings/profile", FROM_A_GAME_FRAME, {"display_name": "Changed from a game"}) as r:
            self.assertEqual(r.status_code, 400)
        # Safari 16.4 to 17 says "none" for a frame's form when its page sent no Referer.
        for site in ("none", "same-site"):
            with self.subTest(site=site):
                headers = dict(FROM_A_GAME_FRAME, **{"Sec-Fetch-Site": site})
                with self.post(teacher, "/settings/profile", headers, {"display_name": "Changed from a game"}) as r:
                    self.assertEqual(r.status_code, 400)
        with self.fx.db() as db:
            name = self.fx.fetchone(db, "SELECT display_name FROM users WHERE id=?", (self.fx.ids["creator"],))
        self.assertEqual(name["display_name"], "creator")

    def test_the_sites_own_forms_still_work(self):
        teacher = self.fx.login("creator")
        ordinary = (
            {},  # a browser without Fetch Metadata
            {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "same-origin"},
            # the site's own page inside one of its own frames
            {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "same-origin"},
            # a page with Referrer-Policy no-referrer sends Origin null for its own forms
            {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "same-origin", "Origin": "null"},
        )
        for headers in ordinary:
            with self.subTest(headers=headers):
                with self.post(teacher, "/settings/profile", headers, {"display_name": "Ms Lee"}) as response:
                    self.assertNotEqual(response.status_code, 400, response.data[:200])
        with self.post(teacher, "/logout", ordinary[1]) as response:
            self.assertEqual(response.status_code, 302)
        self.assertFalse(self.signed_in(teacher))

    def test_requests_that_are_not_framed_navigations_are_not_touched(self):
        from flask import Flask
        from app.services import csrf
        site = Flask("framed-forms")
        cases = {
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe"), ("Sec-Fetch-Site", "cross-site")): True,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "frame"), ("Sec-Fetch-Site", "cross-site")): True,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe"), ("Sec-Fetch-Site", "same-site")): True,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe"), ("Sec-Fetch-Site", "none")): True,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe")): True,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe"), ("Sec-Fetch-Site", "same-origin")): False,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document"), ("Sec-Fetch-Site", "none")): False,
            (("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document"), ("Sec-Fetch-Site", "cross-site")): False,
            (("Sec-Fetch-Mode", "cors"), ("Sec-Fetch-Dest", "empty"), ("Sec-Fetch-Site", "cross-site")): False,
            (): False,
        }
        for headers, refused in cases.items():
            with self.subTest(headers=headers), site.test_request_context("/", method="POST", headers=dict(headers)):
                self.assertIs(csrf._sent_from_a_framed_page_of_another_origin(), refused)


if __name__ == "__main__":
    unittest.main()
