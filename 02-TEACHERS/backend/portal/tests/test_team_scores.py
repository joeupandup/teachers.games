"""Team scores in the top bar (the owner's proposal, 7 Nov 2026): in board view, 2 to 4 teams keep their points
through every game of a lesson.

The real app.js functions run in Node with small stand-ins for the page; the browser gate
(scripts/verify_player_browser.mjs: board_view_team_scores) presses the real chips in Chrome.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_home_page import NODE, function_source

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
CSS = (REVIVAL / "styles.css").read_text(encoding="utf-8")
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")


def constant(name):
    start = APP_JS.index(f"const {name}=")
    return APP_JS[start:APP_JS.index(";\n", start) + 2]


PAGE = r"""
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<i data-icon="${name}"></i>`;
const text = (key, params = {}) => key.replace(/\{(\w+)\}/g, (m, k) => params[k] ?? m);
const T = (key, params = {}) => `<span data-t="${esc(key)}">${esc(text(key, params))}</span>`;
const store = new Map();
globalThis.localStorage = {getItem: key => store.has(key) ? store.get(key) : null, setItem: (key, value) => store.set(key, String(value))};
let boardView = true, now = Date.parse('2026-11-07T08:00:00Z'), paintedTeams = '';
Date.now = () => now;
globalThis.setTimeout = () => 0;
const element = () => ({innerHTML: '', textContent: '', dataset: {}, focused: false, focus() { this.focused = true; }});
const boxes = [element(), element()], strip = element(), panel = element(), said = element();
const root = {dataset: {}};
globalThis.document = {documentElement: root};
const $ = selector => ({'[data-team-strip]': strip, '[data-teams-panel]': panel, '[data-team-said]': said, '#header [data-team-said]': said})[selector] || null;
const $$ = selector => selector === '[data-team-chips]' ? boxes : [];
"""


def node(body):
    script = (PAGE + constant("BOARD_TEAMS") + constant("TEAM_SHAPES") + constant("TEAMS_KEY")
              + "\n".join(function_source(name) for name in ("readTeams", "saveTeams", "teamChips", "paintTeams")) + body)
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class TeamScoreTests(unittest.TestCase):
    def test_saved_points_are_checked_and_last_twelve_hours(self):
        out = node("""const read = value => { store.set(TEAMS_KEY, JSON.stringify(value)); return readTeams(); };
            console.log(JSON.stringify([
              read({count: 3, scores: [2, '5', -4, 9], hidden: false, at: now - 1000}),
              read({count: 5, scores: [1, 1], at: now}),
              read({count: 2, scores: 'oops', at: now}),
              read({count: 2, scores: [1e9, 1.7], hidden: 'yes', at: now}),
              read({count: 2, scores: [1, 2], at: now - 12 * 3600e3 - 1}),
              (store.set(TEAMS_KEY, '{broken'), readTeams())]));""")
        self.assertEqual(out[0], {"count": 3, "scores": [2, 5, 0, 9], "hidden": False},
                         "never below 0; a team not playing keeps its points for when it comes back")
        off = {"count": 0, "scores": [], "hidden": False}
        self.assertEqual(out[1], off, "2 to 4 teams only")
        self.assertEqual(out[2], off)
        self.assertEqual(out[3], {"count": 2, "scores": [999, 1, 0, 0], "hidden": False}, "whole points up to 999; hidden only when true")
        self.assertEqual(out[4], off, "yesterday's lesson does not come back")
        self.assertEqual(out[5], off)

    def test_each_chip_has_a_colour_a_shape_a_name_and_one_leader(self):
        out = node("""console.log(JSON.stringify([teamChips({count: 3, scores: [3, 5, 2]}), teamChips({count: 2, scores: [4, 4]}),
            teamChips({count: 2, scores: [0, 0]})]));""")
        lead, tie, zero = out
        self.assertEqual(lead.count('class="team-score team-'), 3)
        self.assertIn('<div class="team-score team-1 is-leading"><button type="button" class="team-chip" data-action="team-point" data-team="1" '
                      'aria-label="Blue team: 5 points"><svg class="team-shape" viewBox="0 0 24 24" aria-hidden="true"><circle', lead)
        self.assertIn('<span class="team-name"><span data-t="Red team">Red team</span></span><b>3</b>', lead)
        self.assertIn('<button type="button" class="team-minus" data-action="team-minus" data-team="2" aria-label="Take a point from Green team">−</button>', lead)
        self.assertEqual(lead.count("is-leading"), 1)
        self.assertIn('<b class="is-wide">120</b>', node("console.log(JSON.stringify(teamChips({count: 2, scores: [120, 4, 0, 0]})));"),
                      "three-digit points step down a size")
        self.assertNotIn("is-leading", tie, "a tie has no leader")
        self.assertNotIn("is-leading", zero)
        shapes = function_source("teamChips")
        self.assertIn("TEAM_SHAPES[shape]", shapes)
        self.assertEqual([name for name, _ in node("console.log(JSON.stringify(BOARD_TEAMS));")],
                         ["Red team", "Blue team", "Green team", "Yellow team"], "the Class Cup's own names")

    def test_they_show_only_on_the_board_and_can_be_hidden(self):
        out = node("""const shown = () => ({on: 'teamsOn' in root.dataset, strip: strip.innerHTML.includes('team-chip'),
              copies: boxes.every(box => box.innerHTML.includes('team-chip')), panel: panel.innerHTML});
            const seen = [];
            paintTeams(); seen.push(shown());
            saveTeams({count: 2, scores: [1, 0], hidden: false}); seen.push(shown());
            saveTeams({count: 2, scores: [1, 0], hidden: true}); seen.push(shown());
            boardView = false; saveTeams({count: 2, scores: [1, 0], hidden: false}); seen.push(shown());
            console.log(JSON.stringify(seen));""")
        off, on, hidden, desk = out
        self.assertEqual((off["on"], off["strip"], off["copies"]), (False, False, False), "off by default")
        self.assertIn('data-action="teams-count" data-count="2" aria-pressed="false"', off["panel"])
        self.assertNotIn("teams-round", off["panel"])
        self.assertEqual((on["on"], on["strip"], on["copies"]), (True, True, True), "the strip and every full-screen copy")
        self.assertIn('data-action="teams-count" data-count="2" aria-pressed="true"', on["panel"])
        self.assertIn('data-action="teams-round"', on["panel"])
        self.assertIn('<span data-t="Hide scores">', on["panel"])
        self.assertEqual((hidden["on"], hidden["strip"], hidden["copies"]), (False, False, False), "one tap hides them")
        self.assertIn('<span data-t="Show scores">', hidden["panel"])
        self.assertEqual((desk["on"], desk["strip"]), (False, False), "only in board view")

    def test_the_actions_keep_points_safe(self):
        action = function_source("teamAction")
        self.assertIn("teams.scores[i]=Math.min(999,Math.max(0,teams.scores[i]+(action==='team-point'?1:-1)))", action)
        self.assertIn("scores:BOARD_TEAMS.map((_,n)=>teams.scores[n]||0)", action, "changing the count keeps every team's points")
        self.assertIn("if(!teamsArmed(target,said,'Tap again to start a new round','New round'))return;", action, "two taps for a new round")
        self.assertIn("if(!teamsArmed(target,said,'Tap again to turn off team scores','Turn off team scores'))return;", action,
                      "two taps to turn them off")
        self.assertIn("if(!teams.count&&action!=='teams-count'){paintTeams();return;}", action,
                      "chips drawn before the points ran out (or were turned off in another tab) show the real state")
        self.assertIn("const said=target.closest('.quickplay,#player-shell,#lesson-stage-shell')?.querySelector('[data-team-said]')||$('#header [data-team-said]');",
                      action, "announced inside what is full screen")
        self.assertIn("addEventListener('storage',event=>{if(event.key===TEAMS_KEY||event.key===null)paintTeams();});", APP_JS)
        self.assertIn("if(!teams.hidden&&box?.matches('[data-team-strip]')){$('.teams-menu>summary')?.focus();return;}", action,
                      "hiding from the strip leaves focus on the Teams button")
        self.assertIn("said.textContent=text('{team}: {count} points',{team:name,count:teams.scores[i]})", action, "every point is announced")
        self.assertNotIn("fetch(", action + function_source("saveTeams"), "points never leave the device")
        cases = "case 'team-point':case 'team-minus':case 'teams-count':case 'teams-round':case 'teams-hidden':case 'teams-off':teamAction(target,target.dataset.action);break;"
        self.assertIn(cases, APP_JS)

    def test_the_count_and_turning_off_never_lose_points_by_one_tap(self):
        script = ("const target = data => ({dataset: {...data}, closest: () => null, isConnected: true, innerHTML: ''});\n"
                  + function_source("teamsArmed") + function_source("teamAction") + """
            saveTeams({count: 4, scores: [5, 2, 7, 3], hidden: false});
            teamAction(target({count: '3'}), 'teams-count'); const three = readTeams();
            teamAction(target({count: '4'}), 'teams-count'); const four = readTeams();
            const off = target({}); teamAction(off, 'teams-off'); const once = readTeams(), ask = said.textContent;
            teamAction(off, 'teams-off'); const twice = readTeams();
            teamAction(target({team: '0'}), 'team-point'); const stale = readTeams();
            console.log(JSON.stringify({three, four, once, ask, twice, stale}));""")
        out = node(script)
        self.assertEqual(out["three"], {"count": 3, "scores": [5, 2, 7, 3], "hidden": False}, "three teams; Yellow keeps its 3")
        self.assertEqual(out["four"]["scores"], [5, 2, 7, 3], "back to four: Yellow's points are there")
        self.assertEqual(out["once"]["count"], 4, "one tap on Turn off changes nothing")
        self.assertEqual(out["ask"], "Tap again to turn off team scores", "and says what the second tap does")
        off = {"count": 0, "scores": [], "hidden": False}
        self.assertEqual(out["twice"], off)
        self.assertEqual(out["stale"], off, "a chip left on the page after turning off gives no point")

    def test_the_chips_follow_every_game_of_the_lesson(self):
        self.assertIn('<div class="qp-teams" data-team-chips></div>', APP_JS, "in the full-screen play sheet")
        self.assertIn('<div class="player-teams" data-team-chips></div>', APP_JS, "in the game page's player bar")
        lessons = (REVIVAL / "lessons.js").read_text(encoding="utf-8")
        self.assertIn('<div class="lesson-teams" data-team-chips></div>', lessons, "in the lesson player's controls")
        self.assertIn('<div class="team-strip" data-team-strip></div><p class="sr-only" role="status" data-team-said></p>', function_source("shell"))
        block = CSS[CSS.index("/* Team scores (the owner's proposal"):]
        self.assertIn('[data-board-view][data-teams-on] .team-strip{display:block', block)
        self.assertIn('[data-board-view][data-teams-on] body[data-view="class-cup"] .team-strip{display:none}', block,
                      "the Class Cup keeps its own scores (outranking the rule that shows the strip)")
        self.assertIn(".player-toolbar>button{", CSS, "the game page's bar paints only its own button, never the chips")
        self.assertNotIn(".player-toolbar button{", CSS)
        self.assertIn(".qp-teams .team-chip,.player-teams .team-chip,.lesson-teams .team-chip{container-type:normal;flex:none;", block,
                      "chips beside a game take their own size and are never squeezed to a letter a line")
        self.assertIn(".player-shell:not(:fullscreen) .player-teams,.lesson-stage-shell:not(:fullscreen) .lesson-teams{display:none}", block,
                      "one scoreboard on screen: the strip, until the player is full screen")
        self.assertIn("[data-board-view][data-teams-on] .player-shell:not(:fullscreen){max-width:calc((100dvh - 300px) * 1.6)}", block,
                      "the player leaves room for the strip, so its controls stay on screen")
        self.assertIn(".team-score.is-leading{border-color:#0e1b34;box-shadow:0 0 0 3px var(--gold)}", block, "a leader ring that shows on yellow too")
        self.assertIn("@media(forced-colors:active){.teams-count button[aria-pressed=true]{border:4px double Highlight}", block)
        self.assertIn("@media(max-width:1279px){.teams-menu>summary>span{display:none}", block, "a narrow board keeps room for the search")
        lessons_js = (REVIVAL / "lessons.js").read_text(encoding="utf-8")
        for markup, where in ((APP_JS, '<div class="qp-teams" data-team-chips></div><p class="sr-only" role="status" data-team-said></p>'),
                              (APP_JS, '<div class="player-teams" data-team-chips></div><p class="sr-only" role="status" data-team-said></p>'),
                              (lessons_js, '<div class="lesson-teams" data-team-chips></div><p class="sr-only" role="status" data-team-said></p>')):
            self.assertIn(where, markup, "a live region inside what goes full screen")
        self.assertIn(".team-name{flex:1;min-width:0;font-size:clamp(12px,11cqi,18px);font-weight:800;line-height:1.15;overflow-wrap:break-word;line-break:strict}", block,
                      "names wrap between words where they can, never clipped")

    def test_the_phrases_exist_in_all_ten_languages(self):
        keys = ["Teams", "Team scores", "How many teams?", "New round", "Tap again to start a new round", "Hide scores", "Show scores",
                "Turn off team scores", "Tap again to turn off team scores", "Take a point from {team}", "{team}: {count} points",
                "Red team", "Blue team", "Green team", "Yellow team"]
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertEqual([key for key in keys if not catalog.get(key)], [], locale)
            self.assertIn("{team}", json.dumps(catalog["Take a point from {team}"], ensure_ascii=False), locale)


if __name__ == "__main__":
    unittest.main()
