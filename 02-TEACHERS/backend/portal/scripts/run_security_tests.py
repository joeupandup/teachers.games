#!/usr/bin/env python3
"""Run isolated Portal or full-workspace Python verification with explicit scope."""
from __future__ import annotations

import argparse
from io import StringIO
import json
import logging
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_SECRET = "isolated-security-suite-fixture-secret-2026!"


class ServerTracebackResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        self._before = len(self.errors) + len(self.failures)
        self._tracebacks = StringIO()
        self._handler = logging.StreamHandler(self._tracebacks)
        self._handler.addFilter(lambda record: bool(record.exc_info))
        logging.getLogger("app.factory").addHandler(self._handler)

    def stopTest(self, test):
        logging.getLogger("app.factory").removeHandler(self._handler)
        if len(self.errors) + len(self.failures) > self._before and self._tracebacks.getvalue():
            self.stream.writeln(f"Server traceback for {test.id()}")
            self.stream.write(self._tracebacks.getvalue())
        super().stopTest(test)


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("portal", "workspace"), default="workspace")
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from tests.security_workspace import WORKSPACE, AUDIT_ROOT, workspace_test
    if not shutil.which("node"):
        parser.error("Node is required for the Worker tests")
    if args.scope == "workspace":
        required = [WORKSPACE / "!~Dynamic Engine/package-lock.json",
                    WORKSPACE / "!~Sandbox Page/classboardgames.com/package-lock.json",
                    ROOT.parent / "cloudflare/player-worker.js", AUDIT_ROOT / "security-audit.json"]
        if any(not p.is_file() for p in required):
            parser.error("Full workspace missing. Set CBG_WORKSPACE_ROOT and CBG_SECURITY_AUDIT_ROOT; no integration checks were run.")
    with tempfile.TemporaryDirectory(prefix="cbg-python-suite-") as tmp:
        os.environ.update(CBG_SKIP_DOTENV="1", CBG_DEV="1", BASE_PATH="", DATABASE_URL="",
                          STORAGE_ROOT=tmp, DATABASE_PATH=str(Path(tmp) / "suite.sqlite3"),
                          SECRET_KEY=TEST_SECRET,
                          SESSION_COOKIE_SECURE="0", TERMINAL_LAUNCH_ENABLED="0")
        suite = unittest.defaultTestLoader.discover("tests")
        tests = list(flatten(suite))
        ids = [test.id() for test in tests]
        if len(ids) != len(set(ids)):
            parser.error("Duplicate test IDs collected")
        assigned = []
        selected = []
        for test in tests:
            if args.scope == "portal" and workspace_test(test.id()):
                assigned.append(test.id())
            else:
                selected.append(test)
        # Do not instantiate out-of-scope class fixtures: several read the
        # actual deployable Worker in setUpClass, before a method can skip.
        collected = len(tests)
        suite = unittest.TestSuite(selected)
        # Let unittest release each fixture when its test finishes.
        del tests, selected
        result = unittest.TextTestRunner(verbosity=2, resultclass=ServerTracebackResult).run(suite)
        summary = {"scope": args.scope, "collected": collected, "run": result.testsRun,
                   "failures": len(result.failures), "errors": len(result.errors),
                   "skips": [{"id": test.id(), "reason": why} for test, why in result.skipped],
                   "assigned_to_workspace_gate": assigned,
                   "external_audits_enabled": os.environ.get("CBG_RUN_EXTERNAL_AUDITS") == "1",
                   "successful": result.wasSuccessful()}
        if args.summary:
            args.summary.parent.mkdir(parents=True, exist_ok=True)
            args.summary.write_text(json.dumps(summary, indent=2) + "\n")
        return int(not result.wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(main())
