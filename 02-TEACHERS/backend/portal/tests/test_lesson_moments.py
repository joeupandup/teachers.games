"""Quick starts by lesson moment (the owner's proposal, 7 Nov 2026).

Creators tick the moments of a lesson their game suits (a warm-up, a review, a team game, getting the class
moving) when they publish or edit it. The home page offers one tap per moment that has published games,
and the Games page filters by moment. Synthetic games and accounts only; nothing here touches a real
database. The real browser taps a quick start in scripts/verify_player_browser.mjs
(home_quick_start_filters_games).
"""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures
from test_home_page import NODE, function_source

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
MOMENTS = ["warmup", "review", "team", "moving"]


class LessonMomentTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def create(self, title, moments=(), action="publish"):
        data = {"title": title, "ingest_path": "paste", "html": fixtures.HTML, "licence_id": str(self.fx.licence),
                "action": action, "ownership_attested": "1", "moments_present": "1", "moments": list(moments)}
        with self.fx.post(self.fx.owner, "/dashboard/games/new", data) as response:
            self.assertEqual(response.status_code, 302, response.data[:300])
        with self.fx.db() as db:
            return dict(self.fx.fetchone(db, "SELECT * FROM games WHERE title=?", (title,)))

    def ticks(self, game):
        from app.services import lesson_moments
        with self.fx.db() as db:
            return lesson_moments.for_game(db, game["id"])

    def read(self, client, path):
        with client.get(path) as response:
            self.assertEqual(response.status_code, 200, path)
            return response.get_json()

    def test_migration_20_adds_one_empty_table_and_runs_twice_safely(self):
        from app.migrations import MIGRATIONS, MOMENT_TABLES, _m020_game_moments
        self.assertIn((20, "game_moments"), [migration[:2] for migration in MIGRATIONS])
        with self.fx.db() as db:
            _m020_game_moments(db)
            _m020_game_moments(db)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_moments").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT name FROM schema_migrations WHERE version=20").fetchone()[0], "game_moments")
            self.assertIn("idx_game_moments_moment", {row[1] for row in db.execute("PRAGMA index_list(game_moments)")})
            db.execute("INSERT INTO game_moments (game_id, moment) VALUES (1, 'team')")
            with self.assertRaises(sqlite3.IntegrityError, msg="one row per game and moment"):
                db.execute("INSERT INTO game_moments (game_id, moment) VALUES (1, 'team')")
            db.rollback()
        script = (PORTAL / "scripts/rollback_moments_table.py").read_text(encoding="utf-8")
        self.assertIn('MOMENT_TABLES = ("game_moments",)', script)
        self.assertEqual(MOMENT_TABLES, ("game_moments",))

    def test_ticks_keep_a_fixed_order_and_anything_else_is_ignored(self):
        game = self.create("Moment Order Quiz", ["team", "warmup", "team", "dance", "WARMUP", "", "review'--"])
        self.assertEqual(self.ticks(game), ["warmup", "team"])
        from werkzeug.datastructures import MultiDict
        from app.services import lesson_moments
        self.assertEqual(lesson_moments.read(MultiDict([("moments", "moving"), ("moments", "review")])), ["review", "moving"])
        self.assertEqual(lesson_moments.read({}), [], "a form without the field means no ticks")
        self.assertEqual(lesson_moments.MOMENTS, tuple(MOMENTS))

    def test_editing_keeps_the_ticks_unless_the_form_shows_them(self):
        game = self.create("Moment Edit Relay", ["review"])
        with self.fx.edit(game, "save") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.ticks(game), ["review"], "a client without the field never erases the ticks")
        with self.fx.edit(game, "save", moments_present="1", moments=["moving", "warmup"]) as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.ticks(game), ["warmup", "moving"])
        with self.fx.edit(game, "save", moments_present="1") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.ticks(game), [], "unticking every box clears them")
        with self.fx.edit(game, "save", moments_present="1", moments="team") as response:
            self.assertEqual(response.status_code, 302)
        with self.fx.owner.get(f"/dashboard/games/{game['id']}/edit?classic=1") as response:
            page = response.get_data(as_text=True)
        self.assertIn('<input type="hidden" name="moments_present" value="1">', page)
        self.assertIn('value="team" checked', page)
        self.assertNotIn('value="warmup" checked', page)
        with self.fx.owner.get("/dashboard/games/new?classic=1") as response:
            fresh = response.get_data(as_text=True)
        self.assertEqual(fresh.count('name="moments"'), 4)
        self.assertNotIn('name="moments" value="warmup" checked', fresh)

    def test_a_form_error_shows_the_ticks_sent_or_else_the_saved_ones(self):
        game = self.create("Moment Error Hunt", ["review"])
        form = {"action": "save", "title": "No", "licence_id": str(self.fx.licence), "ownership_attested": "1"}
        with self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/edit", form) as response:
            self.assertEqual(response.status_code, 200)
            page = response.get_data(as_text=True)
        self.assertIn('value="review" checked', page, "a client without the field sees the saved ticks again")
        with self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/edit",
                          {**form, "moments_present": "1", "moments": ["team"]}) as response:
            page = response.get_data(as_text=True)
        self.assertIn('value="team" checked', page, "the teacher's own ticks come back after an error")
        self.assertNotIn('value="review" checked', page)
        self.assertEqual(self.ticks(game), ["review"], "nothing is saved while the form has an error")

    def test_quick_start_counts_and_the_filter_follow_the_catalogue(self):
        shown = self.create("Moment Warm Team", ["warmup", "team"])
        self.create("Moment Team Only", ["team"])
        self.create("Moment Draft", ["warmup", "moving"], action="draft")
        hidden = self.create("Moment Hidden Mover", ["moving"])
        self.create("Moment Untagged")
        self.fx.moderate(hidden, "unpublished")
        expected = {"warmup": 1, "review": 0, "team": 2, "moving": 0}
        for prefix, client in (("/api/studio/", self.fx.owner), ("/api/library/", self.fx.anon)):
            self.assertEqual(self.read(client, prefix + "moments"), {"moments": expected}, "only published games count")

        def titles(query):
            return sorted(game["title"] for game in self.read(self.fx.anon, "/api/library/catalogue?" + query)["games"])
        self.assertEqual(titles("moment=team"), ["Moment Team Only", "Moment Warm Team"])
        self.assertEqual(titles("moment=warmup"), ["Moment Warm Team"])
        self.assertEqual(titles("moment=moving"), [], "a draft or unpublished game never shows")
        self.assertEqual(titles("moment=team&q=warm"), ["Moment Warm Team"], "the moment narrows the other filters")
        everything = titles("")
        self.assertEqual(titles("moment=dance"), everything, "an unknown moment is ignored")
        self.assertEqual(titles("moment=team')--"), everything)
        for prefix, client in (("/api/studio/", self.fx.owner), ("/api/library/", self.fx.anon)):
            self.assertEqual(self.read(client, prefix + "game/" + shown["slug"])["moments"], ["warmup", "team"])

    def test_the_classic_games_page_names_the_moment_it_filters_by(self):
        self.create("Moment Classic Team", ["team"])
        self.create("Moment Classic Other")
        with self.fx.anon.get("/games?moment=team&sort=newest&classic=1&lang=en") as response:
            self.assertEqual(response.status_code, 200)
            page = response.get_data(as_text=True)
        self.assertIn("Moment Classic Team", page)
        self.assertNotIn("Moment Classic Other", page)
        self.assertIn('aria-label="Remove the filter Team game">Team game · Clear</a>', page,
                      "a chip names the moment and removes only it")
        with self.fx.anon.get("/games?moment=team&sort=newest&classic=1&lang=zh-TW") as response:
            self.assertIn('aria-label="移除篩選：分組競賽"', response.get_data(as_text=True), "in the page's language")
        self.assertIn('aria-label="Filters, 1 active"', page)
        with self.fx.anon.get("/games?moment=dance&sort=newest&classic=1&lang=en") as response:
            other = response.get_data(as_text=True)
        self.assertNotIn("catalog-active-chip", other, "an unknown moment gets no chip, as it gets no filter")

    def test_a_remix_copies_the_ticks_and_deleting_a_game_removes_them(self):
        parent = self.create("Moment Parent Hunt", ["warmup", "moving"])
        remixer = self.fx.login("operator")
        with self.fx.post(remixer, f"/dashboard/games/{parent['id']}/remix-from") as response:
            self.assertEqual(response.status_code, 302, response.data[:300])
        with self.fx.db() as db:
            remix = dict(self.fx.fetchone(db, "SELECT * FROM games WHERE parent_game_id=?", (parent["id"],)))
        self.assertEqual(self.ticks(remix), ["warmup", "moving"])
        # A game with remixes cannot be deleted, so a second game shows the clean-up.
        alone = self.create("Moment Lonely Lines", ["review", "team"])
        with self.fx.post(self.fx.owner, f"/dashboard/games/{alone['id']}/delete",
                          {"confirm_title": alone["title"], "confirm": alone["title"]}) as response:
            self.assertIn(response.status_code, (302, 303))
        with self.fx.db() as db:
            self.assertIsNone(self.fx.fetchone(db, "SELECT id FROM games WHERE id=?", (alone["id"],)), "the game is gone")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_moments WHERE game_id=?", (alone["id"],)).fetchone()[0], 0)
        self.assertEqual(self.ticks(parent), ["warmup", "moving"], "other games keep their ticks")
        self.assertEqual(self.ticks(remix), ["warmup", "moving"])


class MomentRollbackTests(unittest.TestCase):
    def test_the_ledger_row_and_the_table_go_together_under_the_startup_lock(self):
        db_source = (PORTAL / "app/db.py").read_text(encoding="utf-8")
        self.assertIn('lock_name = "classboard_games_portal_startup_v32"', db_source)
        self.assertRegex(db_source, r'execute\(\s*"SELECT GET_LOCK\(\?, \?\)",\s*\(lock_name, 30\)')
        for name in ("rollback_moments_table.py", "rollback_carousel_table.py"):
            script = (PORTAL / "scripts" / name).read_text(encoding="utf-8")
            drop = script[script.index("def _drop("):script.index("def main(")]
            self.assertIn('STARTUP_LOCK = "classboard_games_portal_startup_v32"', script, name)
            self.assertIn('db.execute("SELECT GET_LOCK(?, ?)", (STARTUP_LOCK, 30))', drop, name)
            self.assertEqual(drop.count("db.commit()"), 1, f"{name}: one commit for the ledger row and the tables")
            self.assertLess(drop.index("DELETE FROM schema_migrations"), drop.index("DROP TABLE"), name)
            self.assertIn("db.rollback()", drop, name)
        moments = (PORTAL / "scripts/rollback_moments_table.py").read_text(encoding="utf-8")
        self.assertIn("roll the code back first", moments, "with this code deployed, --drop breaks every game page until a restart")

    def test_dry_run_export_and_drop_touch_only_the_moments(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        database = folder / "portal.sqlite3"
        db = sqlite3.connect(database)
        db.executescript("""CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT);
            INSERT INTO schema_migrations VALUES (19,'game_carousel','x'),(20,'game_moments','x');
            CREATE TABLE games (id INTEGER PRIMARY KEY, title TEXT); INSERT INTO games VALUES (7,'Kept');
            CREATE TABLE game_carousel (game_id INTEGER PRIMARY KEY); INSERT INTO game_carousel VALUES (7);
            CREATE TABLE game_moments (game_id INTEGER NOT NULL, moment VARCHAR(16) NOT NULL, PRIMARY KEY (game_id, moment));
            INSERT INTO game_moments VALUES (7, 'team'), (7, 'warmup');""")
        db.commit()
        db.close()
        script = [sys.executable, str(PORTAL / "scripts/rollback_moments_table.py"), "--sqlite", str(database)]
        dry = json.loads(subprocess.run(script, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(dry, {"tables": {"game_moments": 2}, "missing": [], "ledger_row_20": True,
                               "dropped": False, "exported": None})
        for refused in (script + ["--drop"], script + ["--drop", "--confirm", "drop game carousel"]):
            self.assertNotEqual(subprocess.run(refused, capture_output=True, text=True).returncode, 0)
        export = folder / "moments.json"
        export.write_text("kept", encoding="utf-8")
        self.assertNotEqual(subprocess.run(script + ["--export", str(export)], capture_output=True, text=True).returncode, 0,
                            "an existing file is never overwritten")
        self.assertEqual(export.read_text(encoding="utf-8"), "kept")
        export = folder / "moments-new.json"
        done = json.loads(subprocess.run(script + ["--export", str(export), "--drop", "--confirm", "drop lesson moments"],
                                         capture_output=True, text=True, check=True).stdout)
        self.assertTrue(done["dropped"])
        self.assertEqual(sorted(row["moment"] for row in json.loads(export.read_text())["game_moments"]), ["team", "warmup"])
        self.assertEqual(export.stat().st_mode & 0o777, 0o600)
        db = sqlite3.connect(database)
        self.assertEqual(db.execute("SELECT title FROM games").fetchall(), [("Kept",)])
        self.assertEqual(db.execute("SELECT game_id FROM game_carousel").fetchall(), [(7,)])
        self.assertEqual(db.execute("SELECT version FROM schema_migrations").fetchall(), [(19,)])
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='game_moments'").fetchone())
        db.close()


MOMENT_STUBS = r"""
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<i data-icon="${name}"></i>`;
const url = (view, args = {}) => '/' + view + (Object.keys(args).length ? '?' + new URLSearchParams(args) : '');
const text = (key, params = {}) => key.replace(/\{(\w+)\}/g, (m, k) => params[k] ?? m);
const T = (key, params = {}) => `<span data-t="${esc(key)}">${esc(text(key, params))}</span>`;
const A = (key, params = {}) => `data-a="${esc(key)}" aria-label="${esc(text(key, params))}"`;
"""


def moments_node(body):
    script = (MOMENT_STUBS + "const MOMENTS=" + MOMENTS_SOURCE + ";\n"
              + "\n".join(function_source(name) for name in ("quickStarts", "momentChip", "momentField")) + body)
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
MOMENTS_SOURCE = APP_JS[APP_JS.index("const MOMENTS=") + len("const MOMENTS="):APP_JS.index(";\nfunction quickStarts(")]


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class MomentPageTests(unittest.TestCase):
    """The real app.js functions, run in Node: the home page's tiles, the Games page's chip and the form."""

    def test_the_home_page_shows_one_tile_per_moment_that_has_games(self):
        out = moments_node("""console.log(JSON.stringify({none:quickStarts(null),empty:quickStarts({warmup:0,review:0}),
            some:quickStarts({moving:'2',review:0,team:3,warmup:-1,dance:9})}));""")
        self.assertEqual(out["none"], "")
        self.assertEqual(out["empty"], "", "no games for any moment: no row at all")
        some = out["some"]
        self.assertIn('<section class="quick-starts" aria-labelledby="quick-starts-heading">', some)
        self.assertIn('<h2 class="qs-label" id="quick-starts-heading"><span data-t="Quick starts">', some)
        self.assertEqual([tile.split('"')[0] for tile in some.split('class="qs-tile qs-')[1:]], ["team", "moving"],
                         "the fixed order; empty, negative and unknown moments stay hidden")
        self.assertIn('href="/games?moment=team"', some)
        self.assertIn('<span data-t="{count} games">3 games</span>', some)
        self.assertIn('<i data-icon="move"></i>', some)

    def test_the_games_page_chip_takes_the_moment_off_and_keeps_the_rest(self):
        out = moments_node("""console.log(JSON.stringify({
            chip:momentChip(new URLSearchParams('moment=team&subject=Phonics&page=3&view=list&q=a"b')),
            unknown:momentChip(new URLSearchParams('moment=dance&subject=Phonics')),
            none:momentChip(new URLSearchParams('subject=Phonics'))}));""")
        self.assertEqual(out["unknown"], "")
        self.assertEqual(out["none"], "")
        chip = out["chip"]
        self.assertTrue(chip.startswith('<a data-nav class="chip moment-chip" href="/games?subject=Phonics&amp;q=a%22b"'), chip)
        self.assertIn('aria-label="Remove the filter Team game"', chip)
        self.assertIn('<i data-icon="users"></i><span data-t="Team game">Team game</span><i data-icon="close"></i></a>', chip)

    def test_the_publish_form_ticks_what_the_game_already_has(self):
        out = moments_node("""console.log(JSON.stringify({fresh:momentField({}),edit:momentField({moments:['review','dance']})}));""")
        for form in out.values():
            self.assertIn('<input type="hidden" name="moments_present" value="1">', form)
            self.assertEqual([part.split('"')[0] for part in form.split('name="moments" value="')[1:]], MOMENTS)
        self.assertNotIn("checked", out["fresh"])
        self.assertEqual(out["edit"].count("checked"), 1)
        self.assertIn('value="review" checked', out["edit"])
        self.assertNotIn("dance", out["edit"])

    def test_the_games_page_and_the_home_page_use_them(self):
        home = APP_JS[APP_JS.index("async function home(){"):APP_JS.index("async function home(){") + 3000]
        self.assertIn("api('moments').catch(()=>null)", home, "the home page never fails because of the tiles")
        self.assertIn("${quickStarts(moments?.moments)}", home)
        self.assertIn("${momentChip(params)}", APP_JS)
        self.assertIn('<select name="moment">', APP_JS)
        self.assertIn("${momentField(g)}", function_source("publishPage"))
        css = (REVIVAL / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".catalogue-filters>.chip:not([aria-pressed=true]){display:none}", css)
        self.assertGreater(css.index(".catalogue-filters>.chip.moment-chip{display:inline-flex}"),
                           css.index(".catalogue-filters>.chip:not([aria-pressed=true]){display:none}"),
                           "phones hide the subject chips that are not chosen, never the moment chip")


class MomentPhraseTests(unittest.TestCase):
    SPA = ["Quick starts", "Warm-up", "Review", "Team game", "Get moving", "Lesson moments", "Lesson moment",
           "All moments", "Remove the filter {name}", "{count} games",
           "Tick the moments of a lesson your game suits. Teachers find it under Quick starts on the home page."]
    SERVER = ["creator.field.moments", "creator.moments.hint"] + ["creator.moment." + key for key in MOMENTS]

    def test_every_phrase_exists_in_all_ten_languages(self):
        for locale in LOCALES:
            spa = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertEqual([key for key in self.SPA if not spa.get(key)], [], locale)
            server = json.loads((PORTAL / "app/static/i18n" / f"{locale}.json").read_text(encoding="utf-8"))["messages"]
            self.assertEqual([key for key in self.SERVER if not (server.get(key) or {}).get("value")], [], locale)
        for locale in ("ru", "es"):
            spa = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertIsInstance(spa["{count} games"], dict, locale + " counts its games with plural forms")
        taiwan = json.loads((REVIVAL / "locales/zh-TW.json").read_text(encoding="utf-8"))
        self.assertEqual(taiwan["Review"], "複習", "a lesson review, not a moderation review")


if __name__ == "__main__":
    unittest.main()
