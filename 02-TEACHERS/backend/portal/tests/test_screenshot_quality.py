"""Automatic cover quality: blank/gradient rejection and plain-margin framing.

Synthetic images only. The measured production case was a 1280 x 720 capture
of a dark radial gradient (the game had not drawn), which the earlier
standard-deviation check accepted and which then became the game's cover.
"""
import io
import unittest

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from tests import test_security_remediation as fixtures

FRAME = (1280, 720)


def png(image):
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def font(size):
    return ImageFont.load_default(size=size)


def radial_gradient(inner=(31, 42, 68), outer=(14, 20, 38)):
    """Like an undrawn game page: a soft vignette and nothing else."""
    image = Image.new("RGB", (320, 180))
    pixels = image.load()
    for y in range(180):
        for x in range(320):
            distance = min(1.0, (((x - 160) / 225) ** 2 + ((y - 28) / 175) ** 2) ** 0.5)
            pixels[x, y] = tuple(round(a + (b - a) * distance) for a, b in zip(inner, outer))
    return image.resize(FRAME, Image.BICUBIC)


def share(image, colour, tolerance=30):
    """Fraction of pixels within tolerance of colour on every channel."""
    channels = []
    for band, value in zip(image.split(), colour):
        channels.append(band.point(lambda level, value=value: 255 if abs(level - value) < tolerance else 0))
    mask = ImageChops.multiply(ImageChops.multiply(channels[0], channels[1]), channels[2])
    return mask.histogram()[255] / (image.size[0] * image.size[1])


def centred_game(width=560, height=350, page="#0d1b2a"):
    """A fixed-size game canvas in the middle of a plain page."""
    image = Image.new("RGB", FRAME, page)
    left, top = (FRAME[0] - width) // 2, (FRAME[1] - height) // 2
    draw = ImageDraw.Draw(image)
    draw.rectangle((left, top, left + width - 1, top + height - 1), fill="#1b998b")
    for index in range(6):
        draw.ellipse((left + 30 + index * 85, top + 220, left + 74 + index * 85, top + 264), fill="#f4d35e")
    draw.text((left + 140, top + 40), "Fraction Frogs", fill="white", font=font(40))
    return image, (left, top, left + width, top + height)


class ScreenshotQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = fixtures.SecurityRemediationTests()
        cls.fixture.setUp()
        from app.services import automatic_screenshots
        cls.s = automatic_screenshots

    @classmethod
    def tearDownClass(cls):
        cls.fixture.doCleanups()

    def decode(self, data):
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.format, "WEBP")
            self.assertEqual(image.size, FRAME)
            return image.convert("RGB")

    def test_gradient_and_solid_pages_are_rejected_like_blank_pages(self):
        gradient = radial_gradient()
        # The old check alone accepted this capture (deviation above 2).
        self.assertGreater(max(ImageStat.Stat(gradient.resize((160, 90))).stddev), 2)
        for image in (gradient, Image.new("RGB", FRAME, "white"), Image.new("RGB", FRAME, "#0f172a")):
            with self.subTest(colours=image.getcolors(4)), self.assertRaisesRegex(
                    ValueError, "^The game has not rendered a usable image\\.$"):
                self.s.normalise_image(png(image))

    def test_sparse_but_real_start_screens_are_kept(self):
        title = Image.new("RGB", FRAME, "#0f172a")
        ImageDraw.Draw(title).text((500, 345), "Press SPACE to start", fill="#e2e8f0", font=font(28))
        button = Image.new("RGB", FRAME, "#3a1c71")
        ImageDraw.Draw(button).rounded_rectangle((520, 330, 760, 400), 30, fill="#ffd23f")
        shape = Image.new("RGB", FRAME, "#1b4f80")
        ImageDraw.Draw(shape).polygon(((640, 100), (400, 560), (880, 560)), fill="#ffcc33")
        for image in (title, button, shape):
            with self.subTest():
                self.assertGreaterEqual(self.s.edge_fraction(image), self.s.MIN_EDGE_FRACTION)
                self.decode(self.s.normalise_image(png(image)))

    def test_small_centred_game_is_framed_without_losing_any_of_it(self):
        image, (left, top, right, bottom) = centred_game()
        framed = self.decode(self.s.normalise_image(png(image)))
        page = framed.getpixel((5, 5))
        # The game now covers far more of the card, and none of it was cut off:
        # the card edge is still page colour on every side.
        self.assertGreater(share(framed, (27, 153, 139)), 1.8 * share(image, (27, 153, 139)))
        for x, y in ((5, 360), (1274, 360), (640, 5), (640, 714)):
            self.assertLess(max(abs(a - b) for a, b in zip(framed.getpixel((x, y)), page)), 12)

    def test_zoom_is_capped_for_tiny_content(self):
        image = Image.new("RGB", FRAME, "#101820")
        ImageDraw.Draw(image).rectangle((620, 340, 660, 380), fill="#4caf50")
        framed = self.s.frame_game(image)
        self.assertEqual(framed.size, FRAME)
        box = framed.convert("L").point(lambda value: 255 if value > 60 else 0).getbbox()
        # 41 px at most doubles to about 82 px.
        self.assertLessEqual(box[2] - box[0], 84)
        self.assertGreaterEqual(box[2] - box[0], 78)

    def test_full_bleed_edge_touching_and_large_games_are_untouched(self):
        full = radial_gradient((120, 30, 160), (250, 170, 120))
        ImageDraw.Draw(full).text((520, 330), "Word Rocket", fill="white", font=font(48))
        touching, _ = centred_game()
        ImageDraw.Draw(touching).rectangle((0, 0, 1279, 40), fill="#e63946")
        large, _ = centred_game(1100, 600)
        for image in (full, touching, large):
            with self.subTest():
                self.assertIs(self.s.frame_game(image), image)

    def test_preflight_style_page_and_existing_fixture_image_still_pass(self):
        page = Image.new("RGB", FRAME, (0, 0, 128))
        ImageDraw.Draw(page).text((8, 20), "Classboard screenshot check", fill="white", font=font(48))
        fixture = Image.new("RGB", FRAME, "#133c61")
        ImageDraw.Draw(fixture).rectangle((200, 150, 800, 500), fill="#37bb9a")
        for image in (page, fixture):
            with self.subTest():
                self.decode(self.s.normalise_image(png(image)))

    def test_renderer_output_shape_is_still_enforced(self):
        for image in (Image.new("RGB", (800, 600), "white"), Image.new("RGB", (1920, 1080), "white")):
            with self.subTest(size=image.size), self.assertRaisesRegex(ValueError, "dimensions"):
                self.s.normalise_image(png(image))


if __name__ == "__main__":
    unittest.main()
