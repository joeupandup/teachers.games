"""Exercise the database-free E12 writer against the consumer's shared vectors."""
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

PORTAL = Path(__file__).resolve().parents[1]
DIRECT_EXECUTABLES = ("scripts/cbg-kill", "scripts/cbg-kill-enforce")
VECTORS = PORTAL.parents[2] / "03-SHARED/integrations/kill-log-vectors.json"


class KillLogVectors(unittest.TestCase):
    def test_kill_commands_are_recorded_executable_for_fresh_checkouts(self):
        if not shutil.which("git"):
            self.skipTest("Git is unavailable. The deploy-only checkout has no index to inspect.")
        inside = subprocess.run(["git", "-C", PORTAL, "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True, check=False)
        if inside.returncode or inside.stdout.strip() != "true":
            self.skipTest("No Git checkout. Inspect the installed tool modes during deployment.")
        index = subprocess.run(["git", "-C", PORTAL, "ls-files", "-s", "-z", "--", *DIRECT_EXECUTABLES],
                               capture_output=True, text=True, check=True).stdout
        modes = {}
        for entry in index.split("\0"):
            if entry:
                facts, name = entry.split("\t", 1)
                mode, _, stage = facts.split()
                if stage == "0":
                    modes[name] = mode
        self.assertEqual(modes, {tool: "100755" for tool in DIRECT_EXECUTABLES})

    def test_e12_writer_matches_shared_bytes_and_allocates_valid_event_fields(self):
        suite = json.loads(VECTORS.read_text())
        self.assertEqual(suite["format"], "cbg-kill-log-vectors/1")
        for case in suite["cases"]:
            with self.subTest(case=case["id"]), TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                public, private, control = (root / name for name in ("public", "private", "control"))
                for directory in (public, private, control):
                    directory.mkdir()
                for name, contents in case["sidecars"].items():
                    (private / "lessons").mkdir(exist_ok=True)
                    (private / "lessons" / name).write_text(contents)
                for name, contents in case["control_files"].items():
                    (control / name).write_text(contents)
                for typed, status in zip(case["instructions"], case["exit_codes"], strict=True):
                    if case["source"] == "phone":
                        (control / "kill-list.txt").write_bytes(typed.encode())
                        command = [PORTAL / "scripts/cbg-kill-enforce", public, private, control]
                    else:
                        command = [PORTAL / "scripts/cbg-kill", public, private, control, typed]
                    result = subprocess.run(command, env={"PATH": os.environ["PATH"]}, timeout=15,
                                            capture_output=True)
                    self.assertEqual(result.returncode, status, result.stderr)
                log = control / "kill-log"
                contents = log.read_bytes() if log.exists() else b""
                actual = contents.splitlines()
                self.assertEqual(len(actual), len(case["log_lines"]))
                self.assertEqual(contents, b"".join(line + b"\n" for line in actual))
                event_ids = set()
                for got, expected in zip(actual, case["log_lines"], strict=True):
                    event_id, issued, rest = got.split(b"\t", 2)
                    self.assertRegex(event_id, rb"^[0-9a-f]{64}$")
                    datetime.strptime(issued.decode("ascii"), "%Y-%m-%dT%H:%M:%SZ")
                    self.assertNotIn(event_id, event_ids)
                    event_ids.add(event_id)
                    self.assertEqual(rest, expected.encode().split(b"\t", 2)[2])
                self.assertEqual((control / "pause").exists(), case["paused"])
