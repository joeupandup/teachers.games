"""The portal backstop for the accepted anonymous board budgets."""
from datetime import timedelta
import unittest
from unittest.mock import patch

from tests import test_security_remediation as fixtures

from app.services.security import iso, utcnow


class LessonBoardBudgetTests(unittest.TestCase):
    network = "192.0.2.20/32"
    other = "192.0.2.21/32"

    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        from app.services import lesson_board

        self.board = lesson_board
        context = self.fixture.app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.now = utcnow()
        self.clock = self.now
        clock = patch.object(self.board, "utcnow", side_effect=lambda: self.clock)
        clock.start()
        self.addCleanup(clock.stop)

    def seed(self, action, subject, count, *, age=0):
        stamped = self.clock - timedelta(seconds=age)
        with self.fixture.db() as db:
            db.execute("""INSERT INTO rate_limit_buckets(action,subject_hash,bucket_start,hit_count,updated_at)
                VALUES(?,?,?,?,?)""", (action, self.board.digest(subject), int(stamped.timestamp()), count, iso(stamped)))

    def test_search_miss_limits_use_rolling_global_and_network_windows(self):
        self.seed("lesson-search-miss", self.network, 600, age=59)
        self.assertEqual(self.board.search_budget(self.network, None), 1)
        self.assertEqual(self.board.search_budget(self.other, None), 0)
        self.seed("lesson-search-miss", "global", 1200, age=59)
        self.assertEqual(self.board.search_budget(self.other, None), 1)
        self.clock += timedelta(seconds=1)
        self.assertEqual(self.board.search_budget(self.network, None), 0)

    def test_token_day_and_minute_limits_and_expanding_anonymous_lane(self):
        token = "A" * 22
        self.seed("lesson-search-token-minute", token, 60, age=59)
        self.assertEqual(self.board.search_budget(self.network, token), 1)
        self.clock += timedelta(seconds=1)
        self.seed("lesson-search-token-day", token, 2000, age=120)
        self.assertEqual(self.board.search_budget(self.network, token), 86400 - 120)
        self.seed("lesson-search-anon", self.network, 120, age=20)
        self.assertEqual(self.board.search_budget(self.network, None), 40)
        self.seed("lesson-token-mint", self.network, 30)
        self.assertIsNone(self.board.issue_token(self.network))
        self.assertEqual(self.board.search_budget(self.network, None), 0)

    def test_durable_tokens_cap_issuance_and_expire_after_one_idle_day(self):
        initial = [self.board.issue_token(self.network) for _ in range(30)]
        self.assertTrue(all(initial))
        self.assertIsNone(self.board.issue_token(self.network))
        self.assertIsNotNone(self.board.issue_token(self.other))
        unissued = self.board._token_signer().dumps("A" * 22)
        self.assertIsNone(self.board.read_token(unissued))
        self.clock = self.now + timedelta(hours=1)
        self.assertTrue(all(self.board.issue_token(self.network) for _ in range(30)))
        self.clock = self.now + timedelta(hours=2)
        self.assertIsNone(self.board.issue_token(self.network))
        self.clock = self.now + timedelta(hours=23)
        token_id = self.board.read_token(initial[0])
        self.assertIsNotNone(token_id)
        self.clock = self.now + timedelta(days=1)
        self.assertIsNone(self.board.read_token(initial[1]))
        self.assertEqual(self.board.read_token(initial[0]), token_id)
        self.clock = self.now + timedelta(days=2)
        self.assertIsNone(self.board.read_token(initial[0]))

    def test_successful_lookup_volume_alerts_without_refusing_a_load(self):
        token = "B" * 22
        self.seed("lesson-lookup-success", self.network, 600, age=1)
        self.seed("lesson-lookup-success", token, 60, age=1)
        with patch.object(self.fixture.app.logger, "warning") as alert:
            self.assertIsNone(self.board.note_lookup(self.network, token))
            self.assertIsNone(self.board.note_lookup(self.network, token))
            alert.assert_called_once_with("Lesson board lookup success volume exceeded the monitored limit")
