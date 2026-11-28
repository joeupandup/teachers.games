"""Make a cartridge (the owner's names, 7 Nov 2026): the page, the prompt a teacher copies into her own chat tool,
and checking the pasted reply.

The real cartridges.js prompt function runs in Node; the server parts run through the portal with synthetic
accounts only. The browser gate (scripts/verify_player_browser.mjs) uses the real page in Chrome.
"""
import hashlib
import html
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures
from tests.publication_route_matrix import PUBLICATION_ROUTES
from tests.lesson_route_matrix import PHASE3_ROUTES, PHASE4_ROUTES, PHASE5_ROUTES
from test_home_page import NODE

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
CART_JS = (REVIVAL / "cartridges.js").read_text(encoding="utf-8")
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
PROMPTS = json.loads((PORTAL / "app/services/data/cartridge_prompts.json").read_text(encoding="utf-8"))
LESSON_PROMPTS = json.loads((PORTAL / "app/services/data/lesson_prompts.json").read_text(encoding="utf-8"))
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")


def prompt(choices, lang):
    """cartridges.js's own promptText, run in Node with the real prompt file."""
    start = CART_JS.index("  function promptText(")
    body = CART_JS[start:CART_JS.index("\n  }\n", start) + 4]
    script = f"const data = {json.dumps(LESSON_PROMPTS, ensure_ascii=False)};\n{body}\nconsole.log(JSON.stringify(promptText({json.dumps(choices)}, {json.dumps(lang)}, data)));"
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class PromptTests(unittest.TestCase):
    CHOICES = {"ages": "4–5", "meanings": "繁體中文", "questions": 10, "source": "photos", "from": "", "to": ""}

    def test_the_english_prompt_holds_the_teachers_choices(self):
        text = prompt({**self.CHOICES, "level": "Early years", "subject": "Phonics"}, "en")
        self.assertIn("Age: 4–5", text)
        self.assertIn("Level: Early years", text)
        self.assertIn("Subject: Phonics", text)
        self.assertIn("Meanings in: 國語", text)
        self.assertIn("Questions: 10", text)
        self.assertIn("No real people", text)
        self.assertIn("Text only: no emoji", text)
        self.assertIn("LESSON\nTitle:", text)
        self.assertTrue(text.endswith("END LESSON"))
        self.assertNotRegex(text, r"\bAI\b", "English never says AI")
        self.assertNotIn("{", text, "every blank is filled")

    def test_pages_no_meanings_and_the_mandarin_prompt(self):
        pdf = prompt({**self.CHOICES, "source": "pdf", "from": "12", "to": "15", "meanings": "none"}, "en")
        self.assertIn("Use pages 12 to 15 only.", pdf)
        self.assertIn("Meanings in: none", pdf)
        mandarin = prompt({**self.CHOICES, "source": "text"}, "zh-TW")
        self.assertIn("Questions: 10", mandarin)
        self.assertIn("不要學生或老師的姓名", mandarin)
        self.assertIn("\nLESSON\n", mandarin, "the format words stay English")
        self.assertNotIn("{", mandarin)

    def test_words_in_another_language_and_a_whole_pdf(self):
        mandarin = prompt({**self.CHOICES, "words": "繁體中文", "meanings": "English"}, "en")
        self.assertIn("Taught in: 國語\nMeanings in: English", mandarin)
        self.assertIn("Taught in: English", prompt(self.CHOICES, "en"))
        self.assertNotIn("Use pages", prompt({**self.CHOICES, "source": "pdf"}, "en"))
        self.assertNotIn("只使用第", prompt({**self.CHOICES, "source": "pdf"}, "zh-TW"))

    def test_every_answer_after_its_own_bar(self):
        for lang in ("en", "zh-TW"):
            text = prompt(self.CHOICES, lang)
            self.assertIn("a sentence with ___ in it | fill | fill", text)
            self.assertIn("question | right answer | wrong answer | wrong answer | wrong answer", text)
            self.assertNotIn("fill, fill", text)
            self.assertNotIn("wrong, wrong", text)
        self.assertIn("Touch your ___. | head | shoulders | knees | toes", LESSON_PROMPTS["sample"])

    def test_the_prompts_own_format_and_the_sample_read_back(self):
        sys.path.insert(0, str(PORTAL))
        import importlib.util
        spec = importlib.util.spec_from_file_location("cartridges_for_prompt", PORTAL / "app/services/cartridges.py")
        cartridges = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cartridges)
        sample = cartridges.read_text(PROMPTS["sample"])
        self.assertEqual(len(sample["cartridges"]), 1)
        cart = sample["cartridges"][0]
        self.assertEqual((cart["title"], cart["meanings_in"], len(cart["cards"]), len(cart["questions"])), ("My body", "zh-TW", 19, 8))
        self.assertEqual(cartridges.blocking(cartridges.checks(cart)), [], "the sample saves")
        self.assertNotIn("Hats On", PROMPTS["sample"], "no publisher's name in our sample")
        template = cartridges.read_text(PROMPTS["template"])
        self.assertEqual(len(template["cartridges"]), 1, "the empty template is a cartridge to fill in")


def run_page_part(start, end, script, setup=""):
    """A slice of cartridges.js (from one marker to another), run in Node with stand-ins for the page."""
    first = CART_JS.index(start)
    body = CART_JS[first:CART_JS.index(end, first)]
    code = setup + "\n" + body + "\n" + script
    done = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout) if done.stdout.strip() else None


STORAGE = """
class Store { getItem(k) { return Object.prototype.hasOwnProperty.call(this, k) ? this[k] : null; }
  setItem(k, v) { this[k] = String(v); } removeItem(k) { delete this[k]; } }
globalThis.localStorage = new Store(); globalThis.sessionStorage = new Store();
let user = null; const getState = () => ({user});
const MAX_CHARS = 100000, DRAFT_KEY = 'cbg-cartridge-draft';
"""


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class ReplyTests(unittest.TestCase):
    """The unsaved reply on a shared classroom board (review, 7 Nov 2026)."""

    def run_reply(self, script):
        return run_page_part("  function loadDraft() {", "  // Earlier builds kept the reply", script, STORAGE)

    def test_the_reply_stays_in_this_tab_for_its_teacher_only(self):
        out = self.run_reply("""
          const seen = {};
          user = {id: 7}; saveReply('GAME CARTRIDGE Ms Lin');
          seen.local = localStorage.getItem(DRAFT_KEY);
          seen.same = loadReply();
          user = null; seen.visitor = loadReply();
          seen.gone = sessionStorage.getItem('cbg-lesson-reply');
          user = null; saveReply('typed signed out');
          user = {id: 9}; seen.afterSignIn = loadReply();
          saveReply('now his'); user = {id: 7}; seen.otherTeacher = loadReply();
          user = {id: 9}; saveReply('old'); const kept = JSON.parse(sessionStorage.getItem('cbg-lesson-reply'));
          kept.at -= 13 * 3600 * 1000; sessionStorage.setItem('cbg-lesson-reply', JSON.stringify(kept)); seen.expired = loadReply();
          sessionStorage = new Proxy({}, {get() { throw Error('storage blocked'); }});
          saveReply('local fallback');
          keepReceived({by:'9', active:1, drafts:[{id:1, text:'received fallback', at:Date.now()}]});
          seen.memory = [loadReply(), loadReceived().drafts[0].text];
          discardDraftMemory();
          seen.afterSignout = [loadReply(), loadReceived().drafts.length];
          console.log(JSON.stringify(seen));""")
        self.assertIsNone(out["local"], "the reply is never kept with the page's choices")
        self.assertEqual(out["same"], "GAME CARTRIDGE Ms Lin")
        self.assertEqual(out["visitor"], "", "signed out, the next person never sees her reply")
        self.assertIsNone(out["gone"], "and it is dropped")
        self.assertEqual(out["afterSignIn"], "typed signed out", "a reply pasted signed out survives the sign-in")
        self.assertEqual(out["otherTeacher"], "", "another teacher never sees it")
        self.assertEqual(out["expired"], "", "12 hours at most")
        self.assertEqual(out["memory"], ["local fallback", "received fallback"])
        self.assertEqual(out["afterSignout"], ["", 0])

    def test_a_reply_pasted_signed_out_belongs_to_the_first_teacher_who_signs_in(self):
        # Review, 7 Nov 2026: she signs in, doesn't type, signs out on a server-drawn page; the next teacher never sees it.
        out = self.run_reply("""
          user = null; saveReply('pasted signed out');
          user = {id: 9}; const first = loadReply();
          user = {id: 7}; const next = loadReply();
          console.log(JSON.stringify({first, next}));""")
        self.assertEqual((out["first"], out["next"]), ("pasted signed out", ""))

    def test_server_drawn_sign_out_drops_the_kept_text_too(self):
        native = (REVIVAL / "native.js").read_text(encoding="utf-8")
        self.assertIn("if(!/\\/logout$/.test(path))return;", native)
        self.assertIn("/^cbg-(?:lesson|cartridge)-(?:reply$|edit-)/.test(key)", native)

    def test_the_play_bar_follows_what_the_game_really_plays(self):
        # A refusal, or a page the board answered "none" (no key): the chip says Own words, once per sheet, and a
        # screen reader still reads it.
        self.assertIn("if(chosen&&(result.fits===false||result.own===true))ownWords(frame,chosen);", APP_JS)
        own = APP_JS[APP_JS.index("function ownWords("):APP_JS.index("async function quickPlay(")]
        self.assertIn("if($('.qp-cartridge.is-off',sheet))return;", own)
        self.assertIn('<span class="sr-only">${T(\'Own words\')}</span>', own)
        self.assertIn("const said=$('[data-team-said]',sheet);if(said)said.textContent=message;", own)

    def test_choices_never_carry_a_reply(self):
        out = self.run_reply("""
          localStorage.setItem(DRAFT_KEY, JSON.stringify({ages: '4–5', reply: 'old reply'}));
          saveDraft({questions: 15});
          console.log(JSON.stringify({draft: JSON.parse(localStorage.getItem(DRAFT_KEY)), loaded: loadDraft()}));""")
        self.assertEqual(out["draft"], {"ages": "4–5", "questions": 15})
        self.assertNotIn("reply", out["loaded"])

    def test_archived_edit_migrates_with_its_revision_and_owner(self):
        out = self.run_reply("""
          user = {id: 7};
          const id = 'a'.repeat(32), other = 'b'.repeat(32);
          const old = 'cbg-cartridge-edit-' + id, oldOther = 'cbg-cartridge-edit-' + other;
          const draft = {text: 'Kept text', revision: 3, archived: true, by: '7', at: Date.now()};
          sessionStorage.setItem(old, JSON.stringify(draft));
          sessionStorage.setItem(oldOther, JSON.stringify({...draft, archived: false}));
          dropOtherEdits();
          const sameAfterList = sessionStorage.getItem(old) === JSON.stringify(draft);
          const migrated = keptEdit(id);
          const preserved = JSON.stringify(migrated) === JSON.stringify(draft);
          const oldGone = sessionStorage.getItem(old) === null;
          const otherGone = sessionStorage.getItem(oldOther) === null;
          user = {id: 8};
          const unseen = keptEdit(id) === null && sessionStorage.getItem(keptKey(id)) === null;
          console.log(JSON.stringify({sameAfterList, preserved, oldGone, otherGone, unseen}));
        """)
        self.assertEqual(out, dict(sameAfterList=True, preserved=True, oldGone=True, otherGone=True, unseen=True))

    def test_a_save_refused_by_newer_work_keeps_her_text_and_the_revision_it_met(self):
        # Review, 7 Nov 2026: a kept edit must never replace work saved elsewhere later without a second 409.
        storage = run_page_part("  function loadDraft() {", "  // Earlier builds kept the reply", "", STORAGE)
        self.assertIsNone(storage)
        save = CART_JS[CART_JS.index("  async function save() {"):CART_JS.index("  // ----- Insert into")]
        out = run_page_part("  function loadDraft() {", "  // Earlier builds kept the reply", save + """
          const id = 'a'.repeat(32), said = [];
          const box = {value: 'GAME CARTRIDGE mine'}, note = {innerHTML: ''};
          const $ = s => (s === '#cart-reply' ? box : s === '[data-cart-saved]' ? note : null), $$ = () => [];
          let editing = {public_id: id, revision: 1}, checkedChoices = {}, checkedText = 'GAME CARTRIDGE mine', lastCheck = null;
          const toast = m => said.push(m), T = s => s, esc = s => s, icon = () => '', url = () => '/x';
          const formChoices = () => ({});
          const transferActions = () => '';
          const listingLink = () => '';
          const selectedBatch = () => null;
          globalThis.history = {state: null, replaceState() {}};
          let answer;
          const post = async () => { if (answer) return answer; const e = new Error('This lesson changed in another tab or on another device.'); e.status = 409; e.reply = {revision: 3, status: 'active'}; throw e; };
          user = {id: 7};
          (async () => {
            await save();
            const kept = keptEdit(id), afterRefusal = {revision: editing.revision, kept, said: said.slice()};
            keepEdit('b'.repeat(32), 'other', 2); dropOtherEdits(id);
            const otherGone = sessionStorage.getItem('cbg-lesson-edit-' + 'b'.repeat(32));
            answer = {public_id: id, revision: 4, version: 2, title: 'Mine', summary: {cards: 1}};
            await save();
            console.log(JSON.stringify({afterRefusal, otherGone, afterSave: keptEdit(id), revision: editing.revision}));
          })();""", STORAGE)
        self.assertEqual(out["afterRefusal"]["revision"], 3, "she saves again knowingly over the version she met")
        self.assertEqual((out["afterRefusal"]["kept"]["text"], out["afterRefusal"]["kept"]["revision"]), ("GAME CARTRIDGE mine", 3),
                         "her text is kept with the revision it met, so later work elsewhere gets a 409 again")
        self.assertEqual(out["afterRefusal"]["said"], ["This lesson changed in another tab. Your text is still here: check it and save again to keep it."])
        self.assertIsNone(out["otherGone"], "another cartridge's kept edit goes")
        self.assertIsNone(out["afterSave"], "a successful save lets the kept edit go")
        self.assertEqual(out["revision"], 4)
        restore = CART_JS[CART_JS.index("  async function page() {"):CART_JS.index("  // ----- the checked result")]
        self.assertIn("if (kept.revision) editing.revision = kept.revision;", restore, "a restored edit saves against the revision it met")

    def test_an_edit_kept_because_its_cartridge_was_archived_survives_the_way_to_restore_it(self):
        # Final review, 7 Nov 2026: the message sends her to My cartridges to restore it; her text must still be there.
        out = run_page_part("  function loadDraft() {", "  // Earlier builds kept the reply", """
          user = {id: 7};
          const archivedId = 'c'.repeat(32), changedId = 'd'.repeat(32);
          keepEdit(archivedId, 'kept while archived', 4, 'archived');
          keepEdit(changedId, 'kept after a change', 5, 'active');
          dropOtherEdits();
          console.log(JSON.stringify({archived: keptEdit(archivedId), changed: keptEdit(changedId)}));""", STORAGE)
        self.assertEqual((out["archived"]["text"], out["archived"]["revision"], out["archived"]["archived"]), ("kept while archived", 4, True))
        self.assertIsNone(out["changed"], "an ordinary kept edit still goes when she leaves for My cartridges")
        save = CART_JS[CART_JS.index("  async function save() {"):CART_JS.index("  // ----- Insert into")]
        self.assertIn("keepEdit(editing.public_id, box.value, said.revision, said.status, form);", save)
        self.assertIn("dropEdit(reply.public_id);\n    $('.cart-kept')?.remove();", save, "a saved text's note goes")
        self.assertIn("if (action === 'use-saved' && editing) {\n      if (!confirm(text('Replace the text in the box?'))) return;", CART_JS,
                      "Use the saved version asks first, like every action that replaces her text")

    def test_each_message_is_said_once(self):
        view = CART_JS[CART_JS.index("  function resultView(data) {"):CART_JS.index("  async function check(")]
        self.assertNotIn("This text holds more than one lesson.", view,
                         "multiple lessons use the Save reason")
        quiz = CART_JS[CART_JS.index("  async function copyQuiz(button) {"):CART_JS.index("  // A ready game closes the dialog first")]
        self.assertIn("text(copied ? 'Open the free starter quiz, choose Question Manager, then Import JSON, and paste them.'", quiz)
        self.assertIn("sayIn(dialog, 'Questions copied.')", quiz)
        self.assertIn("semicolon_in_list: 'An answer can’t hold a ; here: put a | between separate answers, or use a comma.'", CART_JS)

    def test_flag_labels_keep_their_space_through_a_live_language_switch(self):
        styles = (REVIVAL / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".cart-flag-level,.cart-flag-line{margin-inline-end:.3em}", styles)
        self.assertIn("html:lang(zh) :is(.cart-flag-level,.cart-flag-line),html:lang(ja) :is(.cart-flag-level,.cart-flag-line){margin-inline-end:0}", styles)
        flag = CART_JS[CART_JS.index("  function flag(problem) {"):CART_JS.index("  function formChoices(")]
        self.assertNotIn("gap(", flag, "no space decided once from the language at check time")

    def test_focus_after_a_refused_insert_on_my_cartridges(self):
        quick = APP_JS[APP_JS.index("async function quickPlay(trigger){"):APP_JS.index("function closeQuickPlay(){")]
        self.assertIn("next=rows.find(row=>row.dataset.cartId===cartridgeId)||rows[Math.min(Math.max(place,0),rows.length-1)];", quick)
        self.assertIn("(next?.querySelector('[data-cart-row=\"insert\"]')||$('.cart-list-head .btn')||$('#main h1'))?.focus();", quick)

    def test_signing_out_drops_the_reply(self):
        self.assertIn("case 'logout':dropCartridgeDrafts();", APP_JS)
        drop = APP_JS[APP_JS.index("function dropCartridgeDrafts("):APP_JS.index("async function quickPlay(")]
        self.assertIn("/^cbg-(?:lesson|cartridge)-(?:reply$|edit-)/.test(key)", drop)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_the_page_is_public_and_carries_the_prompts(self):
        with self.fx.anon.get("/make-a-lesson?lang=en") as response:
            self.assertEqual(response.status_code, 200)
            page = response.get_data(as_text=True)
        self.assertIn('data-view="make-lesson"', page)
        self.assertIn("<title>Make a lesson", page)
        self.assertIn('name="robots" content="index,follow"', page)
        config = re.search(r'data-cartridge-prompts="([^"]*)"', page)
        self.assertTrue(config, "the prompts reach the page through #cbg-config")
        data = json.loads(html.unescape(config.group(1)))
        self.assertEqual(sorted(data), ["en", "sample", "template", "zh-TW"])
        self.assertIn("只用這一課教的內容", data["zh-TW"]["body"])
        self.assertNotIn("[[lesson]]", data["zh-TW"]["body"])
        self.assertIn("revival/cartridges.js", page)
        with self.fx.anon.get("/make-a-lesson?lang=zh-TW") as response:
            self.assertIn("<title>製作教案", response.get_data(as_text=True))
        with self.fx.anon.get("/make-a-game?lang=en") as response:
            self.assertNotIn("data-cartridge-prompts", response.get_data(as_text=True), "only on its own page")

    def test_the_full_curricula_menus_link_to_the_maker(self):
        # Owner, 22 Nov 2026: "Full Curricula ... and then under that, you can have build your own lesson."
        with self.fx.anon.get("/?lang=en") as response:
            page = response.get_data(as_text=True)
        for menu in (page.split('<nav class="top-doors"')[1], page.split('<details class="mobile-menu"')[1]):
            primary = menu.split('</nav>')[0]
            self.assertNotIn("/make-a-lesson", primary.split("Full Curricula")[0])
            curricula = primary.split("Full Curricula")[1].split("ClassBoard Games")[0]
            self.assertEqual(curricula.count('href="/make-a-lesson?lang=en">Build your own lesson</a>'), 1)
        self.assertIn("(lessonsOpen?link('make-lesson','Build your own lesson'):'')", APP_JS)
        self.assertIn("case 'make-lesson':path='/make-a-lesson';break;", APP_JS)
        self.assertIn("const cartUI=window.CBGCartridges?window.CBGCartridges(", APP_JS,
                      "the main site, which never loads cartridges.js, keeps working")

    def test_legacy_addresses_redirect_with_locale_and_query(self):
        for old, new in (
            ("/make-a-cartridge", "/make-a-lesson"),
            ("/dashboard/cartridges", "/dashboard/lessons"),
            ("/dashboard/cartridges/example", "/dashboard/lessons"),
        ):
            query = "?lang=zh-TW&tab=1&tab=2"
            with self.subTest(old=old), self.fx.anon.get(old + query) as response:
                self.assertEqual((response.status_code, response.location), (301, new + query))

    def test_routes_and_playlist_pages_match_the_ground_record(self):
        ground = json.loads((PORTAL / "tests/fixtures/lessons-phase0.json").read_text())
        added = [
            "GET,HEAD,OPTIONS revival.make_lesson /make-a-lesson",
            "GET,HEAD,OPTIONS revival.my_lessons /dashboard/lessons",
            "GET,HEAD,OPTIONS revival.lesson_edit /dashboard/lessons/<cartridge_id>",
            "GET,HEAD,OPTIONS revival.fixed_lesson_edit /dashboard/lessons/edit",
            *[f"OPTIONS,POST lesson_records.{handler} /api/community/lesson-records{suffix}" for handler, suffix in (
                ("create", ""), ("check", "/check"), ("open_record", "/open"), ("save", "/save"),
                ("archive", "/archive"), ("restore", "/restore"), ("delete", "/delete"), ("play", "/play"),
            )],
            *(" ".join(route) for route in PHASE3_ROUTES + PHASE4_ROUTES + PHASE5_ROUTES),
        ]
        routes = sorted(
            f"{','.join(sorted(rule.methods))} {rule.endpoint} {rule.rule}"
            for rule in self.fx.app.url_map.iter_rules()
        )
        self.assertEqual(routes, sorted(ground["routes"] + added + PUBLICATION_ROUTES))
        for role, client in (("anonymous", self.fx.anon), ("signed-in", self.fx.owner)):
            for path, expected in ground["pages"][role].items():
                with self.subTest(role=role, path=path), client.get(path + "?lang=en") as response:
                    page = response.get_data(as_text=True)
                    view = re.search(r'<div id="cbg-config"[^>]*\bdata-view="([^"]+)"', page)
                    title = re.search(r"<title>(.*?)</title>", page)
                    title_now = expected["title"]
                    if title_now:
                        title_now = title_now.replace(" · ClassBoard Games", " · Teachers.games")
                    self.assertEqual({
                        "status": response.status_code, "view": view[1] if view else None,
                        "title": html.unescape(title[1]) if title else None,
                        "location": response.location,
                    }, {**expected, "title": title_now})


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def check(self, client, text, token=True):
        data = {"text": text}
        response = self.fx.post(client, "/api/community/cartridges/check", data) if token else client.post("/api/community/cartridges/check", data=data)
        with response:
            return response.status_code, response.get_json(silent=True)

    def test_a_visitor_is_asked_to_sign_in_and_the_check_needs_the_form_token(self):
        self.assertEqual(self.check(self.fx.anon, PROMPTS["sample"])[0], 401)
        status, _ = self.check(self.fx.owner, PROMPTS["sample"], token=False)
        self.assertIn(status, (400, 403), "the site's CSRF check guards it")

    def test_the_sample_is_read_counted_and_flagged_without_storing_anything(self):
        with self.fx.db() as db:
            before = {table: self.fx.fetchone(db, f"SELECT COUNT(*) AS n FROM {table}")["n"] for table in ("audit_events", "games")}
        status, data = self.check(self.fx.owner, PROMPTS["sample"])
        self.assertEqual(status, 200)
        self.assertEqual((data["cartridge"]["title"], data["count"]), ("My body", 1))
        self.assertEqual(data["summary"]["cards"], 19)
        self.assertEqual(len(data["summary"]["cover"]), len(set(data["summary"]["cover"])), "a cover without repeats")
        self.assertEqual(data["notes"], ["The song in Lesson 4 has only pictures, so it is left out."])
        self.assertTrue(all(problem["level"] in ("red", "amber") for problem in data["problems"]))
        self.assertNotIn("ears", " ".join(p["detail"] for p in data["problems"] if p["kind"] == "new_words"),
                         "a plural of the unit's own word is not new")
        with self.fx.db() as db:
            after = {table: self.fx.fetchone(db, f"SELECT COUNT(*) AS n FROM {table}")["n"] for table in ("audit_events", "games")}
        self.assertEqual(before, after, "a check writes nothing")

    def test_long_empty_and_several_cartridges(self):
        self.assertEqual(self.check(self.fx.owner, "x" * 100_001)[0], 400)
        self.assertEqual(self.check(self.fx.owner, "a\n" * 3000)[0], 400)
        status, data = self.check(self.fx.owner, "Hello, how can I help?")
        self.assertEqual((status, data["cartridge"], data["count"]), (200, None, 0))
        two = "GAME CARTRIDGE\nTitle: One\nWORDS\ncat | 貓\nEND CARTRIDGE\nGAME CARTRIDGE\nTitle: Two\nWORDS\ndog | 狗\nEND CARTRIDGE"
        status, data = self.check(self.fx.owner, two)
        self.assertEqual((data["cartridge"]["title"], data["count"]), ("One", 2), "the first is shown; the page says to save one at a time")
        status, data = self.check(self.fx.owner, "GAME CARTRIDGE\nTitle: Links\nWORDS\ncat | see https://example.com\nEND CARTRIDGE")
        self.assertEqual([p["level"] for p in data["problems"] if p["kind"] == "link_or_contact"], ["red"])


class PhraseTests(unittest.TestCase):
    def test_ls94_maker_introduction_retains_three_steps_and_localized_copy(self):
        start = CART_JS.index("  function starterStrip()")
        end = CART_JS.index("  const editorPath", start)
        strip = CART_JS[start:end]
        self.assertIn('aria-labelledby="cart-how-title"><h2 id="cart-how-title">', strip)
        self.assertEqual(re.findall(r"icon\('([^']+)'\)", strip), ["camera", "chat", "file"])
        self.assertEqual(strip.count("<li>"), 3)
        self.assertEqual(strip.count("<ol>"), 1)
        self.assertIn("${saved ? '' : starterStrip() + guide()}", CART_JS)
        keys = re.findall(r"T\('([^']+)'\)", strip)
        self.assertEqual(len(keys), 4)
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            for key in keys:
                self.assertTrue(catalog[key], (locale, key))
                if locale != "en":
                    self.assertNotEqual(catalog[key], key, locale)
            if locale == "zh-TW":
                self.assertEqual(catalog[keys[0]], "不用自己打字。")

    def test_frozen_format_reader_helper_and_tests_are_unchanged(self):
        ground = json.loads((PORTAL / "tests/fixtures/lessons-phase0.json").read_text())
        for name, digest in ground["frozen"].items():
            self.assertEqual(hashlib.sha256((PORTAL / name).read_bytes()).hexdigest(), digest, name)

    def test_no_retired_lesson_words_in_the_english_catalogues(self):
        retired = re.compile(r"\b(?:cartridges?|chips?)\b", re.IGNORECASE)
        classic = json.loads((PORTAL / "app/static/i18n/en.json").read_text())["messages"]
        classic_matches = sorted(
            key for key, message in classic.items()
            if retired.search(json.dumps(message.get("forms", message.get("value", ""))))
        )
        self.assertEqual(classic_matches, [], "Classic catalogue retired-word exceptions")
        revival = json.loads((REVIVAL / "locales/en.json").read_text())
        revival_matches = sorted(key for key, value in revival.items() if retired.search(key) or retired.search(json.dumps(value)))
        self.assertEqual(revival_matches, [], "Revival catalogue retired-word exceptions")

    def test_every_phrase_of_the_page_exists_in_all_ten_languages(self):
        keys = set(re.findall(r"(?<![\w.])(?:T|text|toast)\('((?:[^'\\]|\\.)+)'", CART_JS))
        block = CART_JS[CART_JS.index("const KIND_TEXT"):CART_JS.index("function flag")]
        keys |= set(re.findall(r"\w+: '((?:[^'\\]|\\.)+)'", block))
        reasons = CART_JS[CART_JS.index("const REASONS"):CART_JS.index("function sayIn")]
        keys |= set(re.findall(r"\w+: '((?:[^'\\]|\\.)+)'", reasons))
        line = APP_JS[APP_JS.index("function cartridgeLine("):APP_JS.index("async function successPage(")]
        keys |= set(re.findall(r"'((?:Needs|Plays|Only|The game’s lesson|The line)[^']*)'", line))
        keys |= {"Own words", "This game couldn’t use “{title}”, so it plays its own words.", "My lessons",
                 "This game can’t take lessons right now.", "This lesson doesn’t fit this game.",
                 "Your lessons’ saved versions have reached the storage limit.",
                 "This lesson changed in another tab or on another device."}
        self.assertIn("Needs {count} sentences with a gap", keys)
        self.assertIn("Only versions uploaded by an admin take lessons for now.", keys)
        keys |= {"Make a lesson", "Turn your course-book pages into a lesson your games can play.",
                 "Sign in to make lessons.", "Too many tries. Please wait a little and try again."}
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(key for key in keys if not catalog.get(key)), [], locale)
        tw = json.loads((REVIVAL / "locales/zh-TW.json").read_text(encoding="utf-8"))
        self.assertEqual((tw["Make a lesson"], tw["Lesson"], tw["Library"]), ("製作[[lesson]]", "教案", "教案庫"))
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            for key in keys:
                value = json.dumps(catalog.get(key, ""), ensure_ascii=False)
                self.assertNotRegex(value, r"套件|題組|字卡|пакет|パッケージ", f"{locale}: {key}")
        retired = re.compile(r"\bAI\b|\bjukebox\b|Class Cup|checked by Teachers\.games")
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            matches = sorted(key for key in keys if retired.search(json.dumps(catalog[key], ensure_ascii=False)))
            self.assertEqual(matches, [], locale)

    def test_meanings_read_as_translations_and_russian_counts_agree(self):
        # Review, 7 Nov 2026: "words with meanings" had read as "interesting" (有意思) or "meaningful" (意味のある) words.
        for locale, word in (("zh-TW", "翻譯"), ("zh-Hans", "翻译"), ("ja", "訳"), ("th", "คำแปล")):
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            for key in ("Needs {count} words with meanings", "No meaning yet.", "Meanings in"):
                self.assertIn(word, catalog[key], f"{locale}: {key}")
                self.assertNotRegex(catalog[key], r"有意思|意味のある|まだ意味が", f"{locale}: {key}")
        ru = json.loads((REVIVAL / "locales/ru.json").read_text(encoding="utf-8"))
        self.assertEqual(ru["Needs {count} words"]["few"], "Нужно {count} слова", "4 слова, not 4 слов")
        self.assertEqual(ru["Needs {count} words"]["many"], "Нужно {count} слов")
        self.assertEqual((ru["From page"], ru["Copy this prompt"]), ("Со страницы", "Копировать запрос"))
        self.assertEqual(ru["Copy prompt"], "Копировать промпт", "Game recipes and Make a game keep their own word")
        en = json.loads((REVIVAL / "locales/en.json").read_text(encoding="utf-8"))
        self.assertEqual(en["Needs {count} words"], {"one": "Needs {count} word", "other": "Needs {count} words"})


if __name__ == "__main__":
    unittest.main()
