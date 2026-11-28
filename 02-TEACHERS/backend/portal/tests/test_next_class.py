"""Next class (the owner's proposal, 7 Nov 2026): a teacher links a curriculum folder to a class and its days once,
on the board; the board's first tile then shows that class's next week in the folder's teaching order.

The folder's weeks come from a read-only lookup with the folder's own visibility rules; the class links stay in
the board's browser. Node runs the real app.js functions with the clock fixed; the browser gate plays a week
(next_class_tile_week_and_play). Synthetic folders, games and accounts only. The review of 7 Nov 2026 added:
weeks found by their folder's id, plays counted only on the class's day, a fresh tile on a board left open,
classes with and without a time on the same day, the 12-class limit and one query for the whole lookup.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures
from test_home_page import NODE, function_source

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
CSS = (REVIVAL / "styles.css").read_text(encoding="utf-8")
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
FOLDER = "a" * 32
W = ["1" * 32, "2" * 32, "3" * 32, "4" * 32, "5" * 32]


class FolderWeekTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def folder(self, client, public_id):
        with client.get(f"/api/studio/collections/{public_id}") as response:
            return response.get_json()

    def make(self, title, parent=None, visibility="private", kind="folder"):
        form = {"title": title, "kind": kind, "visibility": visibility}
        if parent:
            form.update(parent=parent, revision=str(self.folder(self.fx.owner, parent)["revision"]))
        elif visibility == "public":
            form["share_confirm"] = "1"
        with self.fx.post(self.fx.owner, "/api/community/collections", form) as response:
            self.assertIn(response.status_code, (200, 201), response.get_data(as_text=True))
            return response.get_json()["public_id"]

    def add(self, public_id, game):
        with self.fx.post(self.fx.owner, f"/api/community/collections/{public_id}/items",
                          {"kind": "game", "target_id": str(game["id"]), "revision": str(self.folder(self.fx.owner, public_id)["revision"])}) as response:
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))

    def weeks(self, client, public_id, prefix="/api/studio/"):
        with client.get(f"{prefix}collection-weeks/{public_id}") as response:
            return response.status_code, response.get_json()

    def test_the_weeks_come_in_teaching_order_with_their_path(self):
        games = [self.fx.create_game(title=f"Week Game {n}") for n in range(5)]
        draft = self.fx.create_game(title="Week Draft", action="draft")
        root = self.make("E1 Phonics", visibility="public", kind="curriculum")
        self.add(root, games[0])
        unit = self.make("Unit 3", parent=root)
        week4 = self.make("Week 4", parent=unit)
        week5 = self.make("Week 5", parent=unit)
        empty = self.make("Week 6", parent=unit)
        for game in games[1:3]:
            self.add(week4, game)
        self.add(week5, games[3])
        self.add(week5, draft)
        status, data = self.weeks(self.fx.anon, root, "/api/library/")
        self.assertEqual(status, 200)
        self.assertEqual(data["title"], "E1 Phonics")
        self.assertEqual([(w["title"], w["path"], [g["title"] for g in w["games"]]) for w in data["weeks"]], [
            ("E1 Phonics", [], ["Week Game 0"]),
            ("Week 4", ["Unit 3"], ["Week Game 1", "Week Game 2"]),
            ("Week 5", ["Unit 3"], ["Week Game 3"]),
        ], "the folder itself first, then its subfolders in order; empty weeks and drafts left out")
        self.assertNotIn(empty, [w["public_id"] for w in data["weeks"]])
        self.assertEqual(set(data["weeks"][1]["games"][0]), {"slug", "title"}, "only what the board needs")

    def test_one_query_reads_every_week_however_many_games(self):
        from app.services import collections

        def count(per_week):
            root = self.make(f"Counted plan {per_week}", visibility="public", kind="curriculum")
            for n in range(3):
                week = self.make(f"Week {n}", parent=root)
                for m in range(per_week):
                    self.add(week, self.fx.create_game(title=f"Counted {per_week} {n} {m}"))
            calls = []
            real_all, real_one = collections.fetchall, collections.fetchone
            collections.fetchall = lambda *a, **k: calls.append(a[1]) or real_all(*a, **k)
            collections.fetchone = lambda *a, **k: calls.append(a[1]) or real_one(*a, **k)
            try:
                with self.fx.db() as db:
                    data = collections.weeks(db, root, None, public_only=True)
            finally:
                collections.fetchall, collections.fetchone = real_all, real_one
            self.assertEqual([len(w["games"]) for w in data["weeks"]], [per_week] * 3)
            return len(calls)
        self.assertEqual(count(1), count(4), "the number of queries does not grow with the games")

    def test_private_folders_open_for_their_owner_only(self):
        game = self.fx.create_game(title="Private Week Game")
        root = self.make("My private plan")
        self.add(root, game)
        self.assertEqual(self.weeks(self.fx.owner, root)[0], 200)
        self.assertEqual(self.weeks(self.fx.anon, root, "/api/library/")[0], 404)
        self.assertEqual(self.weeks(self.fx.owner, root, "/api/library/")[0], 404, "the public API never uses a sign-in")
        self.assertEqual(self.weeks(self.fx.anon, "not-a-folder", "/api/library/")[0], 404)
        self.assertEqual(self.weeks(self.fx.anon, "b" * 32, "/api/library/")[0], 404)


PAGE = r"""
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<i data-icon="${name}"></i>`;
const text = (key, params = {}) => key.replace(/\{(\w+)\}/g, (m, k) => params[k] ?? m);
const T = (key, params = {}) => `<span data-t="${esc(key)}">${esc(text(key, params))}</span>`;
const A = (key, params = {}) => `data-a="${esc(key)}" aria-label="${esc(text(key, params))}"`;
const url = (view, args = {}) => '/' + view + '?' + new URLSearchParams(args);
let saved = [], language = 'en', onMain = false, nextClassData = null, keep = true;
const state = {user: null}, signInHref = () => '/login';
const storedList = () => saved, storeList = (key, list) => { if (keep) saved = JSON.parse(JSON.stringify(list)); };
"""


def node(body, extra=()):
    script = (PAGE + APP_JS[APP_JS.index("const CLASSES_KEY="):APP_JS.index(";\n", APP_JS.index("const CLASSES_KEY=")) + 2]
              + "\n".join(function_source(name) for name in ("readClasses", "saveClasses", "localDay", "nextClass", "classWeek",
                                                              "weekTitle", "nextClassBlock") + tuple(extra))
              + body)
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class NextClassTests(unittest.TestCase):
    def test_saved_classes_are_checked(self):
        out = node(f"""saved = [{{id:'c1', name:'E1 <b>\\u0000', folder:'{FOLDER}', days:[1,4,4,9,'2'], time:'9:00', week:-3, played:'yesterday', weekId:'x', private:'yes'}},
            {{id:'c2', name:'', folder:'{FOLDER}', days:[1]}}, {{id:'c3', name:'K1', folder:'nope', days:[1]}}, {{id:'c4', name:'K2', folder:'{FOLDER}', days:[]}},
            {{id:'c5', name:'E3', folder:'{FOLDER}', days:[0], time:'13:05', week:'2', played:'2026-11-06', weekId:'{W[2]}', playedWeek:'{W[2]}', private:true}}];
            console.log(JSON.stringify(readClasses()));""")
        self.assertEqual(out, [
            {"id": "c1", "name": "E1 <b>", "folder": FOLDER, "folderTitle": "", "days": [1, 4, 2], "time": "", "week": 0, "weekId": "",
             "played": "", "playedWeek": "", "private": False},
            {"id": "c5", "name": "E3", "folder": FOLDER, "folderTitle": "", "days": [0], "time": "13:05", "week": 2, "weekId": W[2],
             "played": "2026-11-06", "playedWeek": W[2], "private": True},
        ])

    def test_the_next_class_follows_the_device_clock(self):
        out = node(f"""const at = when => {{ const n = nextClass(readClasses(), new Date(when)); return n && [n.c.name, n.at.getDay(), n.today]; }};
            saved = [{{id:'a', name:'Mon 9', folder:'{FOLDER}', days:[1], time:'09:00'}}, {{id:'b', name:'Thu', folder:'{FOLDER}', days:[4]}},
                     {{id:'c', name:'Mon 13', folder:'{FOLDER}', days:[1], time:'13:00'}}];
            console.log(JSON.stringify([at('2026-11-09T08:00:00'), at('2026-11-09T09:45:00'), at('2026-11-09T10:30:00'), at('2026-11-09T14:30:00'), at('2026-11-10T08:00:00'),
              (saved = [], at('2026-11-09T08:00:00'))]));""")
        monday_early, monday_late_morning, monday_after_nine, monday_afternoon, tuesday, none = out
        self.assertEqual(monday_early, ["Mon 9", 1, True], "today's earliest class first")
        self.assertEqual(monday_late_morning, ["Mon 9", 1, True], "a class stays next for an hour after it starts")
        self.assertEqual(monday_after_nine, ["Mon 13", 1, True], "more than an hour later, the next class that day")
        self.assertEqual(monday_afternoon, ["Thu", 4, False], "after both Monday classes, Thursday is next")
        self.assertEqual(tuesday, ["Thu", 4, False])
        self.assertIsNone(none)

    def test_two_classes_on_one_day_both_get_their_turn(self):
        out = node(f"""const at = when => {{ const n = nextClass(readClasses(), new Date(when)); return n && n.c.name; }};
            const results = [];
            saved = [{{id:'a', name:'E1 untimed', folder:'{FOLDER}', days:[1]}}, {{id:'b', name:'E2 13:00', folder:'{FOLDER}', days:[1], time:'13:00'}}];
            results.push(at('2026-11-09T12:00:00'), at('2026-11-09T13:05:00'), at('2026-11-09T14:30:00'));
            saved = [{{id:'a', name:'E1 9:00', folder:'{FOLDER}', days:[1], time:'09:00'}}, {{id:'b', name:'E2 9:40', folder:'{FOLDER}', days:[1], time:'09:40'}}];
            results.push(at('2026-11-09T09:20:00'), at('2026-11-09T09:45:00'));
            saved = [{{id:'a', name:'E1 played', folder:'{FOLDER}', days:[1], played:'2026-11-09'}}, {{id:'b', name:'E2', folder:'{FOLDER}', days:[1]}}];
            results.push(at('2026-11-09T15:00:00'));
            saved = [{{id:'a', name:'Only class played', folder:'{FOLDER}', days:[1], played:'2026-11-09'}}];
            results.push(at('2026-11-09T15:00:00'));
            console.log(JSON.stringify(results));""")
        self.assertEqual(out[:3], ["E2 13:00", "E2 13:00", "E1 untimed"], "a class without a time waits behind a timed one that day")
        self.assertEqual(out[3:5], ["E1 9:00", "E2 9:40"], "once the next class has started, the earlier one steps aside")
        self.assertEqual(out[5], "E2", "a class played today steps aside while another of today's is still to come")
        self.assertEqual(out[6], "Only class played", "the day's only class stays, so the board can say it was played")

    def test_the_week_is_found_by_its_id_and_moves_on_once(self):
        out = node(f"""const weeks = {json.dumps([{"public_id": w} for w in W])};
            const day = '2026-11-09';
            console.log(JSON.stringify([
              classWeek({{week:2, played:''}}, weeks, day),
              classWeek({{week:2, played:day}}, weeks, day),
              classWeek({{week:2, played:'2026-11-06'}}, weeks, day),
              classWeek({{week:4, played:'2026-11-06'}}, weeks, day),
              classWeek({{week:9, played:''}}, weeks, day),
              classWeek({{week:0, weekId:'{W[3]}', played:''}}, weeks, day),
              classWeek({{week:3, weekId:'{W[3]}', played:''}}, weeks.filter(w => w.public_id !== '{W[0]}'), day),
              classWeek({{week:3, weekId:'{'9' * 32}', played:'2026-11-06'}}, weeks, day),
              classWeek({{week:1, weekId:'{W[1]}', played:'2026-11-06', playedWeek:'{W[0]}'}}, weeks, day),
              classWeek({{week:1, weekId:'{W[1]}', played:'2026-11-06', playedWeek:'{W[1]}'}}, weeks, day),
              classWeek({{week:3, played:''}}, [], day)]));""")
        index = [item["index"] for item in out]
        self.assertEqual(index[:5], [2, 2, 3, 4, 4], "the same day keeps the week; the last week stays; a stale pointer is kept in range")
        self.assertEqual(index[5], 3, "the id wins over the position")
        self.assertEqual(index[6], 2, "a week taken out before it: the class stays on its own week")
        self.assertEqual((index[7], out[7]["lost"], out[7]["moved"]), (3, True, False), "a missing week is reported, never moved on")
        self.assertEqual(index[8], 1, "stepped away from the played week: the teacher's choice stays")
        self.assertEqual(index[9], 2, "played week, an earlier day: moves on")
        self.assertEqual(out[10], {"index": 0, "moved": False, "lost": False})

    def test_the_tile_shows_the_week_and_never_starts_a_game(self):
        out = node(f"""const c = {{id:'c1', name:'E1 <i>', folder:'{FOLDER}', days:[4], time:'09:00', week:1, played:'', playedWeek:''}};
            const weeks = [{{public_id:'{W[0]}', title:'Week 4', path:['Unit 3'], games:[{{slug:'a', title:'A'}}]}},
                           {{public_id:'{W[1]}', title:'Week 5', path:['Unit 3'], games:[{{slug:'b', title:'B'}}, {{slug:'c', title:'C'}}]}}];
            const at = new Date(2026, 10, 12, 9, 0), today = localDay();
            const played = {{...c, played: today, playedWeek: '{W[1]}'}};
            console.log(JSON.stringify([nextClassBlock({{c, at, weeks}}), nextClassBlock({{c, at, weeks: []}}), nextClassBlock({{c, at, weeks: null}}), nextClassBlock(null),
              nextClassBlock({{c: played, at, weeks, today: true}}), nextClassBlock({{c: played, at, weeks, today: false}}),
              nextClassBlock({{c, at, weeks, lost: true}}), nextClassBlock({{c: {{...c, private: true}}, at, weeks: null}}),
              nextClassBlock({{c, at, weeks: [{{...weeks[1], title: 'A very long week title about the long vowels review and the whole class team relay race in the hall'}}]}})]));""")
        tile, empty, missing, none, played_today, played_other_day, lost, private, long_title = out
        self.assertIn('<span class="nc-label"><span data-t="Next class">Next class</span></span> E1 &lt;i&gt; · Thu 9:00 AM</h3>', tile)
        self.assertIn('<p class="nc-week">Unit 3 · Week 5 · <span data-t="{count} games">2 games</span></p>', tile)
        self.assertIn('<span class="nc-count">2 / 2</span>', tile)
        self.assertIn('data-step="1" disabled', tile, "no › after the last week")
        self.assertIn('href="/lesson-play?games=b%2Cc&amp;title=Week+5"', tile, "only the week's title travels; the class name stays on the board")
        self.assertIn('data-class-play="c1"', tile)
        self.assertNotIn("autoplay", tile)
        self.assertIn("This folder has no games yet.", empty)
        self.assertIn("This folder could not be opened.", missing)
        self.assertEqual(none, "")
        self.assertIn("Played today", played_today)
        self.assertNotIn("Played today", played_other_day, "only on the class's own day")
        self.assertIn("This class’s week was moved or archived.", lost)
        self.assertIn("Sign in to open this private folder.", private)
        self.assertIn('href="/login"', private)
        self.assertIn("title=A+very+long+week+title+about+the+long+vowels+review+and+the+whole+class+team%E2%80%A6", long_title,
                      "cut at a word near 80 characters, with an ellipsis")

    def test_play_in_order_counts_only_on_the_class_day_and_steps_keep_the_mark(self):
        out = node(f"""const weeks = [{{public_id:'{W[0]}'}}, {{public_id:'{W[1]}'}}, {{public_id:'{W[2]}'}}];
            saved = [{{id:'c1', name:'E1', folder:'{FOLDER}', days:[1], week:0}}];
            const read = () => readClasses()[0];
            nextClassData = {{c: read(), weeks, today: false}};
            markClassPlayed('c1'); const otherDay = read();
            nextClassData = {{c: read(), weeks, today: true}};
            markClassPlayed('c1'); const classDay = read();
            console.log(JSON.stringify({{otherDay, classDay}}));""", extra=("markClassPlayed",))
        self.assertEqual((out["otherDay"]["played"], out["otherDay"]["weekId"]), ("", ""), "a look on another day changes nothing")
        self.assertEqual((out["classDay"]["weekId"], out["classDay"]["playedWeek"]), (W[0], W[0]))
        self.assertTrue(out["classDay"]["played"])
        step = function_source("stepClassWeek")
        self.assertIn("{...c,week,weekId:weeks[week].public_id}", step, "a step keeps the played mark and its week")
        self.assertNotIn("played:''", step)

    def test_storage_that_does_not_keep_and_the_twelve_class_limit(self):
        out = node(f"""keep = false; const kept = saveClasses([{{id:'c1'}}]); keep = true; const ok = saveClasses([{{id:'c1'}}]);
            console.log(JSON.stringify([kept, ok]));""")
        self.assertEqual(out, [False, True], "a save is read back")
        form = function_source("saveClassForm")
        self.assertIn("if(!old&&list.length>=CLASSES_MAX){say('This board keeps up to 12 classes. Remove one first.');return;}", form)
        self.assertNotIn("slice(-12)", form, "never deletes the oldest class silently")
        self.assertIn("if(!saveClasses(", form)
        self.assertIn("if(!HEX32.test(folder))", form)
        dialog = function_source("openClassDialog")
        self.assertIn("if(id&&!found){toast('This class was removed.');", dialog)
        self.assertIn("const linked=c.id?[]:list.filter(item=>item.folder===c.folder);", dialog, "a folder's page lists its classes here")

    def test_the_board_and_the_folder_page_offer_it(self):
        self.assertIn("next:onMain?null:nextClassData", function_source("readyContent"), "not on the main site (its own storage)")
        self.assertIn("${nextClassBlock(ready.next)}${lesson}${played}", function_source("readyView"), "the first tile")
        home = function_source("home")
        self.assertIn("const nextLoad=loadNextClass();", home, "the weeks load alongside the page")
        self.assertIn("await Promise.race([nextLoad,new Promise(done=>setTimeout(done,1500))]);", home, "and never hold it up for long")
        self.assertIn("showReady=!g||Boolean(ready.next?.weeks?.length)||readyByDefault&&(ready.lesson.length>0||ready.played.length>0)", function_source("todayBoard"),
                      "a class whose folder could not be opened never makes Ready for class the default")
        for listener in ("document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')freshenNextClass();});",
                         "addEventListener('storage',event=>{if(event.key===CLASSES_KEY||event.key===null)freshenNextClass(true);});",
                         "globalThis.setInterval?.(()=>freshenNextClass(),60000);"):
            self.assertIn(listener, APP_JS, "a board left open keeps the tile fresh")
        collections = (REVIVAL / "collections.js").read_text(encoding="utf-8")
        self.assertIn("${(playable.length||c.folders.length)&&ui.openClass?button('use-for-class','Use for a class','board'):''}", collections)
        self.assertIn("ui.openClass?.({public_id:current.public_id,title:current.title,visibility:current.visibility})", collections)
        self.assertNotIn("fetch(", function_source("saveClassForm") + function_source("markClassPlayed") + function_source("stepClassWeek"),
                         "class links never leave the board")

    def test_the_tile_fits_beside_the_other_blocks(self):
        self.assertIn(".ready-block.next-class{gap:6px}", CSS, "one column like the others, so nothing is squeezed or cut off")
        self.assertIn(".nc-days label>span{display:grid;", CSS, "the days' legend is not drawn as a button")
        self.assertIn(".class-dialog form>.row{position:sticky;", CSS, "Save class stays in view")
        self.assertIn(".nc-label{font-size:.72em;font-weight:900;letter-spacing:.06em;text-transform:uppercase;color:#ffc861}", CSS)

    def test_the_phrases_exist_in_all_ten_languages(self):
        keys = ["Next class", "Use for a class", "Edit class", "Class name", "Which days?", "Time (optional)", "Save class", "Remove class",
                "Previous week", "Next week", "Played today", "This folder has no games yet.", "This folder could not be opened.",
                "Give the class a name.", "Choose at least one day.", "Class saved.", "Class removed.",
                "This class’s week was moved or archived. Check it with ‹ ›.", "Sign in to open this private folder.",
                "This board keeps up to 12 classes. Remove one first.", "This class was removed.", "This browser could not keep the class.",
                "Already on this board:", "This folder is private: it opens on this board only while you are signed in."]
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertEqual([key for key in keys if not catalog.get(key)], [], locale)
            if locale != "en":
                self.assertEqual([key for key in keys if catalog[key] == key], [], locale)


if __name__ == "__main__":
    unittest.main()
