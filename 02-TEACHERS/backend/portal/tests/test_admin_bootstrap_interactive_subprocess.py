from __future__ import annotations

import errno
import os
import pty
import select
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = "scripts/bootstrap_staging_admin_interactive.py"
PROMPT_SEQUENCE = (
    b"Staging administrator username: ",
    b"Confirm staging administrator username: ",
    b"Staging administrator email: ",
    b"Confirm staging administrator email: ",
    b"Staging administrator password: ",
    b"Confirm staging administrator password: ",
)
TEST_INPUTS = (
    b"pty_stage_operator",
    b"pty_stage_operator",
    b"pty-stage-operator@test.invalid",
    b"pty-stage-operator@test.invalid",
    b"PtyOnly!42Password",
    b"PtyOnly!42Password",
)


class DirectInteractiveLauncherSubprocessTests(unittest.TestCase):
    @staticmethod
    def _child_environment(storage_root: str) -> dict[str, str]:
        """Return a secret-free environment that refuses before database use."""
        environment = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "CBG_SKIP_DOTENV": "1",
            "CBG_ENVIRONMENT": "production",
            "CBG_DEV": "1",
            "BASE_PATH": "",
            "PUBLIC_BASE_URL": "http://127.0.0.1:8000",
            "PORTAL_ORIGIN": "http://127.0.0.1:8000",
            "TERMINAL_ORIGIN": "",
            "TERMINAL_LAUNCH_ENABLED": "0",
            "SESSION_COOKIE_SECURE": "0",
            "MAX_GAME_PACKAGE_BYTES": "52428800",
            "SECRET_KEY": "test-only-direct-pty-secret-long-enough",
            "DATABASE_URL": "",
            "DATABASE_PATH": str(Path(storage_root) / "unused.sqlite3"),
            "STORAGE_ROOT": storage_root,
        }
        if os.environ.get("LC_ALL"):
            environment["LC_ALL"] = os.environ["LC_ALL"]
        return environment

    @staticmethod
    def _read_until(
        descriptor: int,
        transcript: bytearray,
        marker: bytes,
        deadline: float,
    ) -> None:
        while marker not in transcript:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError("launcher prompt deadline expired")
            readable, _writable, _errors = select.select(
                [descriptor], [], [], remaining
            )
            if not readable:
                raise AssertionError("launcher prompt was not emitted")
            try:
                chunk = os.read(descriptor, 4096)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    raise AssertionError("launcher closed before all prompts") from None
                raise
            if not chunk:
                raise AssertionError("launcher closed before all prompts")
            transcript.extend(chunk)

    @staticmethod
    def _wait_and_drain(
        process_id: int,
        descriptor: int,
        transcript: bytearray,
        deadline: float,
    ) -> int:
        while time.monotonic() < deadline:
            readable, _writable, _errors = select.select(
                [descriptor], [], [], 0.05
            )
            if readable:
                try:
                    chunk = os.read(descriptor, 4096)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                else:
                    if chunk:
                        transcript.extend(chunk)

            ended, status = os.waitpid(process_id, os.WNOHANG)
            if ended == process_id:
                while True:
                    readable, _writable, _errors = select.select(
                        [descriptor], [], [], 0
                    )
                    if not readable:
                        break
                    try:
                        chunk = os.read(descriptor, 4096)
                    except OSError as exc:
                        if exc.errno == errno.EIO:
                            break
                        raise
                    if not chunk:
                        break
                    transcript.extend(chunk)
                return os.waitstatus_to_exitcode(status)
        raise AssertionError("launcher subprocess did not exit")

    def test_exact_direct_command_prompts_six_times_then_delegates(self):
        with tempfile.TemporaryDirectory() as storage_root:
            environment = self._child_environment(storage_root)
            process_id, master = pty.fork()
            if process_id == 0:  # pragma: no cover - assertions run in parent
                try:
                    os.chdir(ROOT)
                    os.execve(
                        sys.executable,
                        [sys.executable, "-B", LAUNCHER],
                        environment,
                    )
                except BaseException:
                    os._exit(126)

            transcript = bytearray()
            reaped = False
            try:
                deadline = time.monotonic() + 20
                for prompt, test_input in zip(PROMPT_SEQUENCE, TEST_INPUTS):
                    self._read_until(master, transcript, prompt, deadline)
                    os.write(master, test_input + b"\n")

                exit_code = self._wait_and_drain(
                    process_id,
                    master,
                    transcript,
                    deadline,
                )
                reaped = True
            finally:
                if not reaped:
                    try:
                        os.kill(process_id, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        os.waitpid(process_id, 0)
                    except ChildProcessError:
                        pass
                os.close(master)

        self.assertEqual(exit_code, 2)
        for prompt in PROMPT_SEQUENCE:
            self.assertEqual(
                transcript.count(prompt),
                1,
                "direct launcher did not emit each fixed prompt exactly once",
            )
        self.assertTrue(
            b'{"status":"refused_environment"}' in transcript,
            "direct launcher did not reach the delegated fail-closed operation",
        )
        self.assertFalse(
            any(test_input in transcript for test_input in TEST_INPUTS),
            "hidden PTY input appeared in the launcher transcript",
        )


if __name__ == "__main__":
    unittest.main()
