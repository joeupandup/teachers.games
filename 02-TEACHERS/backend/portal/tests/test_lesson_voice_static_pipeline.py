"""The disabled voice command exits before opening the portal or its storage."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PORTAL = Path(__file__).resolve().parents[1]


class LessonVoiceStaticPipelineTests(unittest.TestCase):
    def test_off_worker_exits_without_app_initialization(self):
        with tempfile.TemporaryDirectory(prefix="cbg-off-voice-") as scratch:
            database = Path(scratch) / "unused.sqlite3"
            storage = Path(scratch) / "unused-storage"
            env = {
                **os.environ,
                "CBG_DEV": "0",
                "CBG_SKIP_DOTENV": "1",
                "DATABASE_URL": "",
                "DATABASE_PATH": str(database),
                "STORAGE_ROOT": str(storage),
                "LESSON_VOICE": "off",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            env.pop("SECRET_KEY", None)
            run = subprocess.run(
                [sys.executable, "-B", str(PORTAL / "scripts/run_lesson_voice_worker.py")],
                cwd=PORTAL, env=env, capture_output=True, text=True, timeout=15, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout), {"mode": "off", "processed": 0})
            self.assertEqual(run.stderr, "")
            self.assertEqual(list(Path(scratch).iterdir()), [])
