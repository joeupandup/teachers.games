"""Sound assets remain uploadable, private when drafted, and range-playable."""
from __future__ import annotations

import html
import io
from pathlib import Path
import re
import unittest
import zipfile

from tests import test_security_remediation as fixtures


SOUNDS = Path(__file__).parent / "fixtures" / "player-audio"


class PlayerAudioTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def upload(self, action):
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("index.html", '''<!doctype html><html><body>
                <audio controls src="sounds/tone.wav"></audio>
                <audio controls src="sounds/tone.mp3"></audio>
                <audio controls src="sounds/tone.ogg"></audio>
                </body></html>''')
            for extension in ("wav", "mp3", "ogg"):
                archive.write(SOUNDS / f"tone.{extension}", f"sounds/tone.{extension}")
        package.seek(0)
        with self.fixture.post(self.fixture.owner, "/dashboard/games/new", {
            "title": "Sound fixture", "ingest_path": "static_zip",
            "package": (package, "sound.zip"), "licence_id": str(self.fixture.licence),
            "action": action, "ownership_attested": "1",
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:200])
        with self.fixture.db() as db:
            return dict(db.execute("SELECT * FROM games WHERE title='Sound fixture'").fetchone())

    def assert_sound_assets(self, client, asset_base):
        for extension in ("wav", "mp3", "ogg"):
            with self.subTest(extension=extension):
                url = asset_base + f"sounds/tone.{extension}"
                with client.get(url) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.mimetype.startswith("audio/"), response.mimetype)
                    self.assertEqual(response.data, (SOUNDS / f"tone.{extension}").read_bytes())
                    self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")
                    self.assertNotIn("Access-Control-Allow-Credentials", response.headers)
                    self.assertNotIn("Set-Cookie", response.headers)
                with client.get(url, headers={"Range": "bytes=0-15"}) as response:
                    self.assertEqual(response.status_code, 206)
                    self.assertEqual(response.data, (SOUNDS / f"tone.{extension}").read_bytes()[:16])

    def test_published_audio_upload_mime_and_range_requests(self):
        game = self.upload("publish")
        self.assertEqual(game["status"], "published")
        base = f"/game-asset/{game['slug']}/_v/1/"
        self.assert_sound_assets(self.fixture.anon, base)
        with self.fixture.anon.get(f"/play-frame/{game['slug']}") as frame:
            self.assertIn("media-src 'self' data: blob:", frame.headers["Content-Security-Policy"])
            self.assertIn(f"connect-src {frame.request.host_url.rstrip('/')}{base} blob:;",
                          frame.headers["Content-Security-Policy"])
            self.assertNotIn("allow-same-origin", frame.headers["Content-Security-Policy"])

    def test_draft_audio_uses_owner_preview_and_stays_private(self):
        game = self.upload("draft")
        self.assertEqual(game["status"], "draft")
        with self.fixture.owner.get(f"/games/{game['slug']}/play") as play:
            source = html.unescape(re.search(r'<iframe\b[^>]*\bsrc="([^"]+)"', play.get_data(as_text=True)).group(1))
        with self.fixture.owner.get(source, follow_redirects=True) as frame:
            self.assertEqual(frame.status_code, 200)
            base = html.unescape(re.search(r'<base href="([^"]+)"', frame.get_data(as_text=True)).group(1))
            self.assertIn("/_preview_session/", base)
            self.assertIn(f"connect-src {frame.request.host_url.rstrip('/')}{base} blob:;",
                          frame.headers["Content-Security-Policy"])
        self.assert_sound_assets(self.fixture.owner, base)
        for extension in ("wav", "mp3", "ogg"):
            with self.fixture.anon.get(f"/game-asset/{game['slug']}/sounds/tone.{extension}") as response:
                self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
