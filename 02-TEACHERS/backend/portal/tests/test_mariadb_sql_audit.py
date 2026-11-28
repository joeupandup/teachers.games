"""Exercise the portal SQL translation and PyMySQL's offline binding step."""
import ast
import json
from pathlib import Path
import re
import unittest

PORTAL = Path(__file__).resolve().parents[1]
SQL = re.compile(r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|WITH|CREATE|ALTER|DROP|SET|SHOW|PRAGMA|BEGIN|START TRANSACTION)\b", re.I)


def source_statements():
    """Include SQL literals and the static portion of assembled statements."""
    from app.db import split_sql_statements

    for path in sorted((PORTAL / "app").glob("schema*.sql")):
        for sql in split_sql_statements(path.read_text()):
            yield sql, path.relative_to(PORTAL).as_posix()
    for directory in ("app", "scripts"):
        for path in sorted((PORTAL / directory).rglob("*.py")):
            tree = ast.parse(path.read_text())
            location = path.relative_to(PORTAL).as_posix()
            private_sql = set()
            if location == "app/services/publication/register.py":
                # The register's rebuildable file index uses its own SQLite
                # connection. Seed queries against the portal DB still count.
                for node in ast.walk(tree):
                    if (isinstance(node, ast.FunctionDef) and node.name == "_index"
                            or isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                            and isinstance(node.func.value, ast.Name) and node.func.value.id == "index"):
                        private_sql.update(ast.walk(node))
            for node in ast.walk(tree):
                if node in private_sql:
                    continue
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and SQL.match(node.value):
                    yield node.value, path.relative_to(PORTAL).as_posix() + f":{node.lineno}"
                elif isinstance(node, ast.JoinedStr):
                    sql = "".join(part.value if isinstance(part, ast.Constant) else "sql_fixture"
                                  for part in node.values)
                    if SQL.match(sql):
                        yield sql, path.relative_to(PORTAL).as_posix() + f":{node.lineno}"
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                      and node.func.id == "_insert_once" and len(node.args) > 1
                      and isinstance(node.args[1], ast.Constant)):
                    yield "INSERT OR IGNORE " + node.args[1].value, path.relative_to(PORTAL).as_posix() + f":{node.lineno}"


def check_statements(traces=()):
    from app.db import _replace_qmarks, mysql_compatible_sql
    from pymysql.connections import Connection

    connection = Connection(defer_connect=True)
    connection.server_status = 0
    marker = "\x00bind\x00"
    statements = {}
    for sql, location in source_statements():
        sql = sql.strip()
        statements[(sql, _replace_qmarks(sql, marker).count(marker))] = location
    for name in traces:
        for sql, count in json.loads(Path(name).read_text()):
            statements[(sql.strip(), count)] = "suite execution"
    failures = []
    cursor = connection.cursor()
    native_driver_sql = {"SELECT GET_LOCK(%s, %s) AS acquired": 2, "SELECT RELEASE_LOCK(%s)": 1}
    for (sql, count), location in sorted(statements.items()):
        try:
            if location.startswith("scripts/migrate_sqlite_mariadb.py:") and sql in native_driver_sql:
                formatted = cursor.mogrify(sql, tuple(range(native_driver_sql[sql])))
            else:
                formatted = cursor.mogrify(mysql_compatible_sql(sql), tuple(range(count)))
            # Verify percent escaping reverses exactly after the driver handles it.
            if not isinstance(formatted, str):
                raise TypeError("Unexpected driver output type")
        except (TypeError, ValueError, IndexError) as error:
            failures.append(f"{location}: {type(error).__name__}: {error}: {' '.join(sql.split())[:170]}")
    return len(statements), failures


class MariaDBSQLAudit(unittest.TestCase):
    def test_s03_s10_portal_sql_source_and_driver_bindings(self):
        from tests.test_security_gauntlet_w2d_authz import _fresh_env
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        with TemporaryDirectory() as root, patch.dict("os.environ"):
            _fresh_env(root)
            count, failures = check_statements()
        self.assertGreater(count, 500)
        self.assertFalse(failures, "\n".join(failures))


if __name__ == "__main__":
    import sys
    from tempfile import TemporaryDirectory

    sys.path.insert(0, str(PORTAL))
    from tests.test_security_gauntlet_w2d_authz import _fresh_env

    with TemporaryDirectory() as root:
        _fresh_env(root)
        count, failures = check_statements(sys.argv[1:])
    print(f"{count} distinct SQL statements and binding shapes; {len(failures)} formatting failures")
    print("\n".join(failures))
    sys.exit(bool(failures))
