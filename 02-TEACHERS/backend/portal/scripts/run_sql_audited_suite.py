#!/usr/bin/env python3
"""Record SQL shapes from the ordinary suite, with no parameter values."""
import atexit
import json
import os
from pathlib import Path
import runpy
import sqlite3
import sys

PORTAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORTAL))

seen = set()
connection = sqlite3.Connection
original_connect = sqlite3.connect


class AuditedConnection(connection):
    @staticmethod
    def record(sql, count):
        # Exclude fixture mutations and SQLite statements issued by unittest itself.
        caller = sys._getframe(2)
        path = Path(caller.f_code.co_filename)
        if path.is_relative_to(PORTAL / "app") or path.is_relative_to(PORTAL / "scripts"):
            seen.add((sql, count))

    def execute(self, sql, parameters=()):
        self.record(sql, len(parameters))
        return super().execute(sql, parameters)

    def executemany(self, sql, parameters):
        def items():
            for row in parameters:
                self.record(sql, len(row))
                yield row

        return super().executemany(sql, items())

    def executescript(self, script):
        from app.db import split_sql_statements

        for statement in split_sql_statements(script):
            self.record(statement, 0)
        return super().executescript(script)


def connect(*args, **kwargs):
    kwargs.setdefault("factory", AuditedConnection)
    return original_connect(*args, **kwargs)


def main():
    destination = Path(os.environ["CBG_SQL_AUDIT_TRACE"])
    atexit.register(lambda: destination.write_text(json.dumps(sorted(seen))))
    sqlite3.connect = connect
    if driver := os.environ.get("CBG_SQL_AUDIT_RUNNER"):
        runpy.run_path(driver, run_name="__main__")
    else:
        from scripts.run_security_tests import main as suite

        sys.exit(suite())


if __name__ == "__main__":
    main()
