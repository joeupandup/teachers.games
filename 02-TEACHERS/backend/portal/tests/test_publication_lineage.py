"""E8 keeps remix lineage private and withdraws descendants with their parent."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import demo_publish_locally as demo
from tests import test_security_gauntlet_w2d_authz as authz


class PublicationLineageTests(authz._AuthzApp):
    def setUp(self):
        super().setUp()
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.public = self.scratch / "public"
        self.publisher, self.clock, self.game_id, _ = demo.setup(self, self.public, self.scratch)

    def create(self, title, parent=None):
        from app.db import get_db

        with self._create_game(self.alice, title, action="publish", attested=True) as response:
            self.assertEqual(response.status_code, 302)
        slug = title.lower().replace(" ", "-")
        game_id = self._game(slug)["id"]
        if parent:
            with get_db() as db:
                db.execute("UPDATE games SET parent_game_id=? WHERE id=?", (parent, game_id))
        return game_id, slug

    def tick(self):
        from app.services.publication.producer import _current

        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        _, docs = _current(self.publisher.paths, self.publisher.signer)
        return {record["game_id"] for record in docs["games"][0]["records"]}, {
            entry["game_id"] for entry in docs["withdrawn"][0]["entries"]}

    def test_e8_private_parent_does_not_block_generation_or_leak(self):
        from app.db import get_db

        parent, _ = self.create("Privatetitlefixture")
        child, slug = self.create("Child remix", parent)
        _, release = demo.fixture_approval(self, slug)
        self.assertEqual(self.tick(), ({self.game_id}, set()))
        self.assertFalse((self.public / "r" / release).exists())
        from app.services.publication.producer import lineage_exclusions

        with get_db() as db:
            self.assertEqual(lineage_exclusions(db), [{
                "game_id": child, "title": "Child remix", "reason": "parent_not_listed"}])
        page = self.admin.get("/admin/listings?lang=zh-TW").get_data(as_text=True)
        self.assertIn("Child remix", page)
        self.assertIn("母遊戲", page)
        public_data = b"\n".join(p.read_bytes() for p in self.public.rglob("*") if p.is_file())
        for sentinel in (b'Privatetitlefixture', b'privatetitlefixture', f'"game_id":{parent}'.encode()):
            self.assertNotIn(sentinel, public_data)

    def test_e8_withdrawal_cascades_and_return_requires_new_approval(self):
        child, slug = self.create("Child remix", self.game_id)
        _, release = demo.fixture_approval(self, slug)
        grandchild, grand_slug = self.create("Grandchild remix", child)
        demo.fixture_approval(self, grand_slug)
        self.assertEqual(self.tick(), ({self.game_id, child, grandchild}, set()))
        response = self._post(self.admin, f"/admin/games/{self.game_id}/status", {"status": "unpublished"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.tick(), (set(), {self.game_id, child, grandchild}))
        self.assertFalse((self.public / "r" / release).exists())
        response = self._post(self.admin, f"/admin/games/{self.game_id}/status", {"status": "published"})
        self.assertEqual(response.status_code, 302)
        demo.fixture_approval(self)
        # Republish itself records a withdrawal barrier. Consume it against the
        # already-empty signed generation before considering the new approval.
        self.assertEqual(self.publisher.run(), "unchanged")
        self.assertEqual(self.tick(), ({self.game_id}, {child, grandchild}))
        demo.fixture_approval(self, slug)
        self.assertEqual(self.tick(), ({self.game_id, child}, {grandchild}))
