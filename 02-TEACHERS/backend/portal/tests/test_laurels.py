"""Laurels follow the portrait's circle (owner, 24 Nov 2026).

He was "not very happy with how those laurels" stood round the portraits. The branch used to be a strip drawn for
one box, 174 by 130, and squeezed into every other place. It is now drawn round a circle and placed from the
portrait's own size, so one drawing fits a portfolio portrait, the picture cropper, Today's game, a game card and
the "How laurels grow" chart.

These tests read the drawing's own numbers: where every leaf lies, that the page and the cropper hold the same
drawing, and that the style sheet places it from the same numbers. The real browser measures the result on the
page (scripts/verify_look_browser.mjs: laurels_follow_the_portrait).
"""
import math
import re
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
CROPPER = (REVIVAL / "picture-cropper.js").read_text(encoding="utf-8")
LOOK = (REVIVAL / "teachers-look.css").read_text(encoding="utf-8")
STYLES = (REVIVAL / "styles.css").read_text(encoding="utf-8")
LEVELS = (PORTAL / "app/services/recognition.py").read_text(encoding="utf-8")

PORTRAIT = 50.0     # the drawing is made for a portrait of this radius about the point 0,0
STEM = 57.0         # the stem's arc, just outside the portrait
NUMBER = r"-?\d+(?:\.\d+)?"


def drawing(source, start, end):
    """The leaves, the stems and the box of one copy of the drawing."""
    body = source[source.index(start):]
    body = body[:body.index(end)]
    lists = re.findall(r"(?:const|var) (leaves|stems) ?= ?\[([^\]]*)\]", body)
    found = {name: re.findall(r"""['"]([^'"]*)['"]""", items) for name, items in lists}
    (box,) = re.findall(r'viewBox="([^"]+)"', body)
    return found["leaves"], found["stems"], box


def angle(point):
    """Degrees round the portrait from its foot (6 o'clock), going up the left side."""
    return math.degrees(math.atan2(-point[0], point[1]))


def radius(point):
    return math.hypot(point[0], point[1])


def leaf_points(path):
    """A leaf is an almond: from its base out round one side to the tip, and back along the other."""
    shape = re.fullmatch(rf"M({NUMBER}) ({NUMBER})Q({NUMBER}) ({NUMBER}) ({NUMBER}) ({NUMBER})"
                         rf"Q({NUMBER}) ({NUMBER}) ({NUMBER}) ({NUMBER})Z", path)
    assert shape, path
    v = [float(value) for value in shape.groups()]
    base, outer, tip, inner, back = (v[0], v[1]), (v[2], v[3]), (v[4], v[5]), (v[6], v[7]), (v[8], v[9])
    assert base == back, path

    def curve(a, control, b):
        return [((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * control[0] + t * t * b[0],
                 (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * control[1] + t * t * b[1]) for t in (i / 40 for i in range(41))]
    return base, tip, curve(base, outer, tip) + curve(tip, inner, base)


class LaurelDrawing(unittest.TestCase):
    def setUp(self):
        self.leaves, self.stems, self.box = drawing(APP_JS, "function laurelBranch(pairs,side){", "\n}")

    def test_the_page_and_the_picture_cropper_hold_the_same_drawing(self):
        self.assertEqual(drawing(CROPPER, "function laurel(side, pairs) {", "\n  }"), (self.leaves, self.stems, self.box))
        self.assertEqual((len(self.leaves), len(self.stems), self.stems[0]), (5, 6, ""))
        self.assertEqual(self.box, "-76 -66 76 132")

    def test_one_leaf_a_side_for_each_level(self):
        laurels = [int(count) for count in re.findall(r'"laurels": (\d+)', LEVELS)]
        self.assertEqual(laurels, [2, 4, 6, 8, 10])
        self.assertEqual([count // 2 for count in laurels], list(range(1, len(self.leaves) + 1)))
        self.assertIn("leaves.slice(0,pairs).map(d=>`<path class=\"laurel-leaf\" d=\"${d}\"/>`)", APP_JS)
        self.assertIn("leaves.slice(0, pairs).map(function (path) { return '<path class=\"laurel-leaf\" d=\"' + path + '\"/>'; })", CROPPER)

    def test_every_leaf_lies_just_outside_the_portrait(self):
        left, top, width, height = (float(value) for value in self.box.split())
        for number, path in enumerate(self.leaves, 1):
            with self.subTest(leaf=number):
                base, tip, points = leaf_points(path)
                self.assertAlmostEqual(radius(base), STEM, delta=.2, msg="the leaf grows from the stem")
                self.assertAlmostEqual(radius(tip), STEM + 8, delta=.2, msg="its tip leans a little outwards")
                reach = [radius(point) for point in points]
                # Clear of the portrait's edge by at least a tenth of its radius, and never far from it.
                self.assertGreaterEqual(min(reach), PORTRAIT + 5)
                self.assertLessEqual(max(reach), PORTRAIT + 17)
                # Whole inside the drawing's box, with room for the outline, and on its own side of the portrait.
                self.assertGreaterEqual(min(x for x, _ in points), left + 2)
                self.assertLessEqual(max(x for x, _ in points), -10)
                self.assertGreaterEqual(min(y for _, y in points), top + 2)
                self.assertLessEqual(max(y for _, y in points), top + height - 2)

    def test_the_leaves_climb_from_the_foot_of_the_portrait_and_stop_short_of_its_top(self):
        spans = [(angle(base), angle(tip)) for base, tip, _ in map(leaf_points, self.leaves)]
        self.assertLess(spans[0][0], 25, "the first leaf sits at the foot")
        for (_, tip_before), (base, tip) in zip(spans, spans[1:]):
            self.assertGreater(base, tip_before, "a leaf starts where the one below it ends")
        for base, tip in spans:
            self.assertAlmostEqual(tip - base, 24.5, delta=.6, msg="every leaf is the same length")
        # Ten laurels reach about two thirds of the way up each side: the top of the portrait stays open.
        self.assertLess(spans[-1][1], 150)
        self.assertGreater(spans[-1][1], 135)

    def test_the_stem_is_one_arc_round_the_portrait_as_long_as_its_leaves(self):
        bases = [angle(base) for base, _, _ in map(leaf_points, self.leaves)]
        for pairs in range(1, 6):
            with self.subTest(pairs=pairs):
                arc = re.fullmatch(rf"M({NUMBER}) ({NUMBER})A({NUMBER}) ({NUMBER}) 0 0 1 ({NUMBER}) ({NUMBER})", self.stems[pairs])
                self.assertTrue(arc, self.stems[pairs])
                v = [float(value) for value in arc.groups()]
                start, end = (v[0], v[1]), (v[4], v[5])
                self.assertEqual((v[2], v[3]), (STEM, STEM))
                self.assertAlmostEqual(radius(start), STEM, delta=.2)
                self.assertAlmostEqual(radius(end), STEM, delta=.2)
                # It starts just left of the foot, so the two branches leave a small gap between them...
                self.assertAlmostEqual(angle(start), 4, delta=.5)
                # ...and ends just inside the base of the last leaf of that level.
                self.assertGreater(angle(end), bases[pairs - 1])
                self.assertLess(angle(end), bases[pairs - 1] + 3)


class LaurelPlacement(unittest.TestCase):
    def test_the_sheet_places_the_drawing_from_the_portraits_own_size(self):
        left, top, width, height = (int(value) for value in "-76 -66 76 132".split())
        # In hundredths of the portrait's width (the portrait is 100 wide in the drawing, from -50 to 50):
        self.assertEqual((width, height, top + 50, left + 50), (76, 132, -16, -26))
        self.assertEqual(left + width, 0, "the box ends on the portrait's centre line")
        self.assertEqual(top + height / 2, 0, "and is centred on it")
        for rule in (
            # A portfolio and the cropper: the portrait stands centred at the top of its slot.
            ".laurel-portrait .laurel-branch { top: calc(var(--portrait) * -.16); width: calc(var(--portrait) * .76); "
            "height: calc(var(--portrait) * 1.32); }",
            ".laurel-portrait .laurel-left { left: calc(50% - var(--portrait) * .76); }",
            ".laurel-portrait .laurel-right { right: calc(50% - var(--portrait) * .76); }",
            # Cards, Today's game and the chart: the wrapper is the portrait (or the number) itself.
            ":is(.card-laurels, .laurel-level-art) .laurel-branch { top: -16%; width: 76%; height: 132%; filter: none; }",
            ":is(.card-laurels, .laurel-level-art) .laurel-left { left: -26%; }",
            ":is(.card-laurels, .laurel-level-art) .laurel-right { right: -26%; }",
            ".card-laurels { position: relative; display: inline-grid; flex: none; margin-inline: 7px 8px; }",
            # The lines keep their weight however small the portrait is.
            ".laurel-stem { stroke-width: 1.3px; vector-effect: non-scaling-stroke; }",
            ".laurel-leaf { stroke-width: .6px; vector-effect: non-scaling-stroke; }",
        ):
            self.assertEqual(LOOK.count(rule), 1, rule)
        # The right branch is the left one mirrored; that rule is still the v2.2.2.0 sheet's own.
        self.assertIn(".laurel-left{left:-1px}.laurel-right{right:-1px;transform:scaleX(-1)}", STYLES)

    def test_one_number_sizes_a_portfolio_portrait_and_its_laurels(self):
        # 24 Nov 2026: on a phone the portrait is 98 px, and laurels placed for 120 px stood off it. The portrait
        # now takes its size from the same number that places the laurels, at every width.
        self.assertEqual(LOOK.count(".laurel-portrait { --portrait: 120px; }\n"
                                    "@media (max-width: 720px) { .laurel-portrait { --portrait: 98px; } }\n"
                                    ".laurel-portrait .corner-avatar { width: var(--portrait); height: var(--portrait); }"), 1)
        self.assertEqual(LOOK.count("--portrait:") , 2)
        # Those are the sizes the v2.2.2.0 sheet gives the portrait, so nothing else on the page moves.
        self.assertIn(".corner-avatar{display:grid;place-items:center;width:120px;height:120px;", STYLES)
        phone = STYLES[STYLES.index("@media(max-width:720px){.corner-page"):].split("\n", 1)[0]
        self.assertIn(".corner-avatar{width:98px;height:98px;border-width:4px}", phone)
        self.assertEqual(len(re.findall(r"\.corner-avatar\{[^}]*width:", STYLES)), 2, "no third size to follow")


if __name__ == "__main__":
    unittest.main()
