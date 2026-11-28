"""Text search for the published catalogue. Synthetic titles only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


def search_module():
    from app.services import search_text
    return search_text


class SearchTextTests(unittest.TestCase):
    def test_accents_case_and_punctuation_are_ignored(self):
        search = search_module()
        self.assertEqual(search.normalize("Café, RHYTHM!"), "cafe rhythm")
        self.assertEqual(search.normalize("từ vựng"), "tu vung")
        self.assertFalse(search.has_terms("%_"))

    def test_traditional_and_simplified_chinese_match(self):
        search = search_module()
        self.assertEqual(search.normalize("數學"), search.normalize("数学"))
        doc = self._doc(search, title="數學小路")
        self.assertGreater(search.score_query(doc, "数学"), 0)
        self.assertEqual(search.score_query(doc, "文法"), 0)

    def test_words_match_in_any_order_and_stop_words_are_optional(self):
        search = search_module()
        doc = self._doc(search, title="Mega Bubble Phonics")
        self.assertGreater(search.score_query(doc, "bubble mega"), 0)
        self.assertGreater(search.score_query(doc, "the phonics game"), 0)
        self.assertEqual(search.score_query(doc, "the weather game"), 0)

    def test_typos_word_forms_and_synonyms(self):
        search = search_module()
        phonics = self._doc(search, title="Phonics Parade")
        clothes = self._doc(search, description="Sort the clothing cards")
        coins = self._doc(search, title="小小錢幣")
        self.assertGreater(search.score_query(phonics, "phonix"), 0)
        self.assertGreater(search.score_query(clothes, "clothes"), 0)
        for query in ("coins", "money", "錢幣"):
            self.assertGreater(search.score_query(coins, query), 0, query)

    def test_translated_category_names_and_subject_chips(self):
        search = search_module()
        labels = search.labels_for("grammar", "Grammar")
        self.assertIn("文法", labels)
        grammar = self._doc(search, title="Pattern Game", categories=["grammar"], labels=labels)
        self.assertGreater(search.score_query(grammar, "文法"), 0)
        self.assertEqual(search.chip_facet("English / ESL"), "english")
        self.assertEqual(search.chip_facet("Mathematics"), "maths")
        self.assertIsNone(search.chip_facet("Math"))
        english = self._doc(search, language_focus="English", categories=["esl-efl"])
        self.assertIn("english", english.facets)
        maths = self._doc(search, language_focus="數學", categories=["kindergarten"])
        self.assertIn("maths", maths.facets)
        self.assertNotIn("english", maths.facets)

    def test_a_title_match_scores_above_a_description_mention(self):
        search = search_module()
        titled = self._doc(search, title="Lattice Drill")
        mentioned = self._doc(search, title="Older Notes", description="Students practise lattice patterns")
        self.assertGreater(search.score_query(titled, "lattice"), search.score_query(mentioned, "lattice"))

    def _doc(self, search, title="", description="", categories=(), labels=(), language_focus=""):
        return search.Doc({
            "id": 1, "title": title, "description": description,
            "categories": list(categories), "language_focus": language_focus,
        }, labels)


class SearchCatalogueTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        with self.fx.db() as db:
            self.categories = {row["slug"]: row["id"] for row in db.execute("SELECT id, slug FROM categories")}
        self.ids = {}
        samples = (
            ("cafe", "Café Rhythm", {"summary": "Count the beats", "categories": ["grammar"],
                                     "language_focus": "English", "published_at": "2026-01-01T00:00:00Z"}),
            ("lattice", "Lattice Drill", {"description": "A short drill", "published_at": "2026-02-01T00:00:00Z"}),
            ("notes", "Older Notes", {"description": "Students practise lattice patterns",
                                      "published_at": "2026-06-01T00:00:00Z"}),
            ("phonics", "Phonics Parade", {"categories": ["phonics", "esl-efl"],
                                           "published_at": "2026-01-03T00:00:00Z"}),
            ("coins", "Coin Market", {"description": "Children trade 錢幣", "language_focus": "數學",
                                      "categories": ["maths"], "published_at": "2026-01-04T00:00:00Z"}),
            ("grove", "數學小路", {"summary": "Counting practice", "language_focus": "math",
                                 "categories": ["kindergarten"], "published_at": "2026-01-05T00:00:00Z"}),
            ("outfit", "Outfit Relay", {"description": "Match the clothing cards",
                                        "categories": ["vocabulary"], "published_at": "2026-01-06T00:00:00Z"}),
            ("quiet", "Quiet Boards", {"summary": "A calm opener", "language_focus": "English",
                                       "categories": ["esl-efl"], "published_at": "2026-01-07T00:00:00Z"}),
        )
        for slug, title, fields in samples:
            self.ids[slug] = self.insert(slug, title, **fields)

    def insert(self, slug, title, categories=(), **fields):
        with self.fx.db() as db:
            cursor = db.execute("""INSERT INTO games(public_id,owner_id,slug,title,summary,description,status,
                licence_id,ingest_path,age_band,classroom_mode,language_focus,learning_objective,
                created_at,updated_at,published_at,creation_type)
                VALUES(?,?,?,?,?,?,'published',?,'paste','6–8','Teams',?,?,?,?,?,'game')""",
                (f"search-{slug}", self.fx.ids["creator"], slug, title,
                 fields.get("summary", ""), fields.get("description", ""), self.fx.licence,
                 fields.get("language_focus", ""), fields.get("learning_objective", ""),
                 "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", fields["published_at"]))
            for name in categories:
                db.execute("INSERT INTO game_categories(game_id,category_id) VALUES(?,?)",
                           (cursor.lastrowid, self.categories[name]))
            return cursor.lastrowid

    def catalogue(self, query):
        response = self.fx.anon.get("/api/library/catalogue?" + query)
        self.assertEqual(response.status_code, 200, response.data[:300])
        body = response.get_json()
        self.assertNotIn("_sort_chosen", body["filters"])
        return body

    def titles(self, query):
        body = self.catalogue(query)
        for game in body["games"]:
            self.assertNotIn("description", game)
        return [game["title"] for game in body["games"]]

    def test_queries_ranks_chips_and_the_response_shape(self):
        plain = self.catalogue("sort=discover&seed=00000000")
        found = self.catalogue("q=lattice&sort=newest")
        self.assertEqual(set(plain["games"][0]), set(found["games"][0]))
        self.assertEqual(self.titles("q=cafe"), ["Café Rhythm"])
        # "math" is a synonym of 数学, and a 3-letter prefix also matches "match".
        self.assertEqual(self.titles("q=数学")[:2], ["數學小路", "Coin Market"])
        self.assertEqual(self.titles("q=rhythm+cafe"), ["Café Rhythm"])
        self.assertEqual(self.titles("q=the+rhythm+game"), ["Café Rhythm"])
        self.assertEqual(self.titles("q=phonix"), ["Phonics Parade"])
        self.assertEqual(self.titles("q=clothes"), ["Outfit Relay"])
        # "coin" is one edit from the first four letters of "count", so counting
        # games also match. The coin game still ranks first.
        self.assertEqual(self.titles("q=money")[0], "Coin Market")
        self.assertEqual(self.titles("q=文法"), ["Café Rhythm"])
        self.assertEqual(self.titles("q=lattice"), ["Lattice Drill", "Older Notes"])
        # Owner-requested priority: title matches stay first; sorting applies
        # inside each relevance group.
        self.assertEqual(self.titles("q=lattice&sort=newest"), ["Lattice Drill", "Older Notes"])
        self.assertEqual(self.titles("q=%_"), [])
        english = set(self.titles("subject=English+%2F+ESL"))
        self.assertEqual(english, {"Café Rhythm", "Phonics Parade", "Quiet Boards"})
        self.assertEqual(set(self.titles("subject=Mathematics")), {"Coin Market", "數學小路"})
        self.assertEqual(self.titles("subject=Math"), ["數學小路"])

    def test_browsing_with_no_query_keeps_discovery_order_for_a_fixed_seed(self):
        from app.services.catalogue import discover_order
        with self.fx.db() as db:
            ids = [row[0] for row in db.execute("SELECT id FROM games WHERE status='published'")]
        for seed in ("00000000", "00000001"):
            body = self.catalogue(f"sort=discover&seed={seed}")
            self.assertEqual([game["id"] for game in body["games"]], discover_order(ids, seed))
