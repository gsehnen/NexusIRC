import unittest

from nexusirc.formatting import PALETTE, contrast, readable_color, render


class ContrastTests(unittest.TestCase):
    def test_relative_luminance_and_original_hue(self):
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21)
        self.assertAlmostEqual(contrast("#ff0000", "#ffffff"), 3.998, places=3)
        self.assertEqual(contrast("#00007f", "#00007f"), 1)
        blue = readable_color("#00007f", "#101520")
        r, g, b = bytes.fromhex(blue[1:])
        self.assertEqual(r, g)
        self.assertGreater(b, r)
        self.assertGreaterEqual(contrast(blue, "#101520"), 4.5)
        self.assertEqual(readable_color("#00007f", "#ffffff"), "#00007f")

    def test_all_palette_combinations_and_theme_surfaces(self):
        backgrounds = PALETTE + ("#101520", "#181f2d", "#e8edf5", "#453822", "#fff0c2")
        for background in backgrounds:
            for color in PALETTE:
                displayed = readable_color(color, background)
                self.assertGreaterEqual(contrast(displayed, background), 4.5, (color, background))
                if contrast(color, background) >= 4.5:
                    self.assertEqual(displayed, color)

    def test_explicit_background_reverse_default_and_hex(self):
        dark = "#101520"
        adapted = readable_color("#00007f", dark)
        self.assertEqual(render("\x0302azul\x0f normal"), f'<span style="color:{adapted}">azul</span> normal')
        self.assertIn("color:#00007f;background-color:#ffffff", render("\x0302,00claro"))
        reverse = render("\x0302,04\x16invertido")
        self.assertIn("background-color:#00007f", reverse)
        self.assertIn("color:" + readable_color("#ff0000", "#00007f"), reverse)
        hex_text = render("\x04abcdef,abcdef<b>\x0f")
        self.assertIn("background-color:#abcdef", hex_text)
        self.assertIn("color:" + readable_color("#abcdef", "#abcdef"), hex_text)
        self.assertIn("&lt;b&gt;", hex_text)
        default = render("\x0399,00preto", foreground="#ffffff")
        self.assertIn("color:" + readable_color("#ffffff", "#ffffff"), default)
        self.assertIn("background-color:#ffffff", default)
        self.assertEqual(render("texto sem cor"), "texto sem cor")
