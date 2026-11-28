"""Admin page buttons (owner, 6 Nov 2026: "less balloony and more functional").

Every admin page uses small, square-cornered buttons side by side instead of round pills, coloured
by what they do: green to approve, restore or reactivate; blue to update or add; neutral to hide
a comment; red to delete, suspend, hide a rating or hide visitors' merits.
"""
import re
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
ADMIN = PORTAL / "app/templates/admin"
CSS = PORTAL / "app/static/revival/styles.css"


class AdminButtonTests(unittest.TestCase):
    def test_no_admin_page_uses_the_round_pill_buttons(self):
        for page in sorted(ADMIN.glob("*.html")):
            text = page.read_text()
            self.assertNotRegex(text, r'class="btn[ "]', f"{page.name} still has a round pill button")
            self.assertNotIn("pill-row", text, page.name)
            for button in re.findall(r"<button[^>]*>", text):
                self.assertIn("mod-btn", button, f"{page.name}: {button}")

    def test_each_action_is_coloured_by_what_it_does(self):
        def button_for(page, label_key):
            text = (ADMIN / page).read_text()
            match = re.search(r'<button class="([^"]+)"[^>]*>\{\{ t\(\'' + re.escape(label_key) + r"'\)", text)
            self.assertIsNotNone(match, (page, label_key))
            return match.group(1)

        self.assertEqual(button_for("feedback.html", "admin.feedback.approve"), "mod-btn mod-approve")
        self.assertEqual(button_for("feedback.html", "admin.feedback.hide"), "mod-btn")
        self.assertEqual(button_for("feedback.html", "admin.feedback.delete"), "mod-btn mod-delete")
        self.assertEqual(button_for("feedback.html", "admin.feedback.hideVisitors"), "mod-btn mod-delete")
        self.assertEqual(button_for("feedback.html", "admin.feedback.restoreVotes"), "mod-btn mod-approve")
        self.assertEqual(button_for("ratings.html", "admin.ratings.approve"), "mod-btn mod-approve")
        self.assertEqual(button_for("ratings.html", "admin.ratings.hideComment"), "mod-btn")
        self.assertEqual(button_for("ratings.html", "admin.ratings.hideRating"), "mod-btn mod-delete")
        self.assertEqual(button_for("ratings.html", "admin.ratings.restore"), "mod-btn mod-approve")
        self.assertEqual(button_for("games.html", "admin.update"), "mod-btn mod-primary")
        self.assertEqual(button_for("reports.html", "admin.update"), "mod-btn mod-primary")
        self.assertEqual(button_for("categories.html", "admin.add"), "mod-btn mod-primary")
        users = (ADMIN / "users.html").read_text()
        self.assertIn("""<button class="mod-btn {{ 'mod-delete' if u.status!='suspended' else 'mod-approve' }}" type="submit">""", users,
                      "suspending is red, reactivating is green")
        home = (ADMIN / "home.html").read_text()
        menu = re.findall(r"<a class=\"mod-btn\" href=\"\{\{ url_for\('([^']+)'", home)
        self.assertCountEqual(menu, [
            "admin.users", "admin.games", "admin.categories", "admin.reports", "admin.ratings",
            "admin.feedback", "admin.audit_log", "lesson_library_moderation.editor_queue", "admin.listing_queue",
            "admin.copyright",
        ])
        # D94: letting a flagged game through and lifting a ban are green; banning is red.
        copyright = (ADMIN / "copyright.html").read_text()
        self.assertIn("""<button class="mod-btn mod-approve" type="submit">{{ rt('Let it through') }}</button>""", copyright)
        self.assertIn("""<button class="mod-btn mod-delete" type="submit">{{ rt('Ban') }}</button>""", copyright)
        games = (ADMIN / "games.html").read_text()
        self.assertIn("""<button class="mod-btn mod-approve" type="submit">{{ rt('Lift the ban') }}</button>""", games)
        self.assertIn("""<button class="mod-btn mod-delete" type="submit">{{ rt('Ban') }}</button>""", games)

        listing = (ADMIN / "listing_review.html").read_text()
        retention = (ADMIN / "listing_retention.html").read_text()
        for action in ("approve", "reopen"):
            self.assertIn(f'class="mod-btn mod-approve" name="action" value="{action}"', listing)
        for action in ("block", "revoke_card"):
            self.assertIn(f'class="mod-btn mod-delete" name="action" value="{action}"', listing)
        self.assertIn('class="mod-btn mod-approve" name="action" value="release_hold"', retention)
        self.assertIn('class="mod-btn mod-delete" name="action" value="purge"', retention)

    def test_admin_fields_have_labels_and_the_styles_exist(self):
        games = (ADMIN / "games.html").read_text()
        self.assertIn('<select name="status" aria-label="', games)
        self.assertIn('<select name="featured" aria-label="', games)
        categories = (ADMIN / "categories.html").read_text()
        for field in ("name", "slug", "description", "order"):
            self.assertIn(f'<label for="category-{field}">', categories)
            self.assertIn(f'id="category-{field}"', categories)
        css = CSS.read_text()
        self.assertRegex(css, r"\.mod-btn\{[^}]*min-height:32px[^}]*border-radius:8px")
        for variant in (".mod-approve{", ".mod-delete{", ".mod-primary{", ":root[data-theme=dark] .mod-primary{"):
            self.assertIn(variant, css)
        self.assertRegex(css, r"\.mod-actions select\{width:auto;min-height:32px")


if __name__ == "__main__":
    unittest.main()
