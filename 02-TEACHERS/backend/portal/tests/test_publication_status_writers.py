"""IC 4. Inventory SQL writers that can change a publication decision."""
import ast
from collections import Counter
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WRITE = re.compile(r"^\s*(?:UPDATE|INSERT(?:\s+(?:OR\s+\w+|IGNORE))?\s+INTO|DELETE\s+FROM|REPLACE\s+INTO)\s+([\w]+)", re.I)
CARD_OR_TRUST = ("trusted-uploader:", "minimal-creator-card:", "public-card:")

# Counts guard against additional statements even inside an existing writer.
# Initial creation and email verification have no earlier approval to withdraw.
REVIEWED = {
    ("app/factory.py", "_seed_if_empty"): (1, "if not admin:"),
    ("app/routes/admin.py", "user_status"): (2, "publication_queue.withdraw("),
    ("app/routes/admin.py", "game_status"): (4, "publication_queue.withdraw("),
    ("app/routes/dashboard.py", "game_edit"): (3, "publication_queue.withdraw("),
    ("app/routes/dashboard.py", "game_delete"): (2, "publication_queue.withdraw("),
    ("app/routes/dashboard.py", "games_new"): (1, "register.reserve("),
    ("app/routes/dashboard.py", "remix_create"): (1, "register.reserve("),
    ("app/routes/publication.py", "_decide"): (6, "queue.outbox("),
    ("app/routes/publication.py", "_retain"): (1, "queue.withdraw("),
    ("app/services/auth_service.py", "register_user"): (1, "register.reserve("),
    ("app/services/auth_service.py", "verify_email_token"): (1, "AND status != 'suspended'"),
    # D94: an account suspension takes down and later restores exactly its published games.
    ("app/services/owner_holds.py", "hide_games"): (1, "publication_queue.withdraw("),
    ("app/services/copyright_check.py", "ban"): (2, "publication_queue.withdraw("),
    ("app/services/copyright_check.py", "hold"): (1, "publication_queue.withdraw("),
    ("app/services/copyright_check.py", "set_status"): (3, "publication_queue.withdraw("),
    ("app/services/owner_holds.py", "restore_games"): (1, "publication_queue.withdraw("),
    ("app/services/publication/operations.py", "apply_kills"): (2, "queue.withdraw("),
    ("app/services/publication/producer.py", "_tick"): (1, "_acknowledge("),
    ("app/services/publication_queue.py", "approve"): (1, "outbox("),
    ("app/services/publication_queue.py", "block"): (2, "withdraw("),
    ("app/services/publication_queue.py", "render_result"): (2, "render-proof:"),
    ("app/services/publication_queue.py", "sync_pending"): (2, "withdraw("),
    ("app/services/publication_queue.py", "withdraw"): (1, "outbox("),
    ("scripts/bootstrap_staging_admin_once.py", "bootstrap_once"): (1, "before[0]"),
    ("scripts/install_clean.py", "create_accounts"): (1, "clean.NO_PASSWORD"),
    ("scripts/drill_publication_restore.py", "rollback"): (2, "reconcile_gap("),
    ("scripts/drill_publication_restore.py", "r2"): (1, "drill.rewind("),
    ("scripts/verify_player_browser.py", "main"): (3, "fixture = SecurityRemediationTests()"),
}


def writes(path, source):
    tree = ast.parse(source)
    lines = source.splitlines()
    counts = Counter()
    bodies = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child.parent = parent
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            sql = node.value
        elif isinstance(node, ast.JoinedStr):
            sql = "".join(part.value if isinstance(part, ast.Constant) else "fixture_identifier" for part in node.values)
        else:
            continue
        table = WRITE.match(sql)
        if not table or isinstance(node.parent, ast.JoinedStr):
            continue
        scope = node.parent
        while not isinstance(scope, (ast.FunctionDef, ast.Module)):
            scope = scope.parent
        function = scope.name if isinstance(scope, ast.FunctionDef) else "<module>"
        body = "\n".join(lines[scope.lineno - 1:scope.end_lineno]) if function != "<module>" else source
        table = table[1].lower()
        relevant = (table in {"catalogue_listings", "game_carousel"}
                    or table in {"users", "games"} and re.search(r"\bstatus\b", re.split(r"\bWHERE\b", sql, flags=re.I)[0])
                    or table == "publication_state" and any(prefix in body for prefix in CARD_OR_TRUST))
        if relevant:
            counts[path, function] += 1
            bodies[path, function] = body
    return counts, bodies


class PublicationWriters(unittest.TestCase):
    def test_s32_source_inventory_requires_a_publication_hook(self):
        for unknown in (
            "UPDATE games SET status=? WHERE id=?",
            "DELETE FROM game_carousel WHERE game_id=?",
            "INSERT INTO catalogue_listings(game_id,state) VALUES (?,?)",
        ):
            count, _ = writes("fixture.py", f"def new_writer(db):\n    db.execute({unknown!r})")
            self.assertEqual(count, {("fixture.py", "new_writer"): 1})
        all_writes, bodies = Counter(), {}
        for folder in ("app", "scripts"):
            for path in (ROOT / folder).rglob("*.py"):
                counts, sources = writes(path.relative_to(ROOT).as_posix(), path.read_text())
                all_writes.update(counts)
                bodies.update(sources)
        creator = ROOT / "app/services/publication/producer.py"
        self.assertIn('_put(db, f"public-card:{owner}", receipt)', creator.read_text())
        install = (ROOT / "scripts/install_clean.py").read_text()
        self.assertLess(install.index("check_mariadb(data, empty=True)"),
                        install.index("create_accounts(origin, (admin, creator, name))"))
        self.assertLess(install.index("local_empty(db_path)"),
                        install.index("create_accounts(origin, (admin, creator, name))"))
        self.assertEqual(all_writes, {key: count for key, (count, _) in REVIEWED.items()})
        for key, (_, hook) in REVIEWED.items():
            self.assertIn(hook, bodies[key], key)
