"""E9 candidate sources, exclusions and ranking inputs."""
import unittest


class PublicationTermTests(unittest.TestCase):
    def test_e9_collects_only_candidate_text_and_excludes_release_code_names(self):
        from app.services.publication_terms import ContentTerms

        terms = ContentTerms()
        terms.visit("""<!DOCTYPE html><html><head><style>.orchard { color: blue; }</style>
        <script type="application/json">{"ignore":"asteroid"}</script></head>
        <body><h1>Fractions forecast</h1><p>Fractional orchard arcade nebula</p>
        <div id="arcade" class="accent">https://hiddenhost.example.test/path</div>
        <img alt="Numerator" title="Denominator" src="/address/filename.png">
        <input aria-label="Answer" placeholder="Prediction" value="password">
        <!-- snowflake --><script>
        const forecast = "Precipitation";
        const labels = ["Seahorse"];
        const names = {"nebula": "Barometer"};
        const pattern = /"regexpword"/;
        const comment = 0; /* "commentsentence" */
        </script></body></html>""", ".html", entry=True)
        terms.visit("""const footage = 'Fractional'; const dictionary = {};
        dictionary["fractional"] = "Weather";
        let summary = `Sunshine ${flag ? `nested ${count}` : "hailstorm"} thunder`;
        const route = "./addresses/secret.json"; let hex = '#abcdef';
        """, ".js")
        terms.visit("<p>auxiliary</p><i class='accent'></i>", ".html")
        terms.visit(".accent { background: yellow; }", ".css")
        self.assertEqual(set(terms.result()), {"fractions", "numerator", "denominator", "answer", "prediction",
            "precipitation", "seahorse", "barometer", "weather", "sunshine", "nested", "hailstorm", "thunder"})

    def test_e9_normalizes_visible_words_and_counts_repetitions(self):
        from app.services.publication_terms import ContentTerms

        terms = ContentTerms()
        terms.visit('<p>天氣 Ｃａｆé cafe a4bc ＡＢ 1f319 0px ab xyz 𝟚</p>', ".html", entry=True)
        self.assertEqual(terms.result(), {"天气": 1, "cafe": 2, "xyz": 1})
