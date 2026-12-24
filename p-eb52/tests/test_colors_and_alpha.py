import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import svg_color_style as scs


class TestColorsAndAlpha(unittest.TestCase):
    def test_148_css_named_colors_complete(self):
        self.assertEqual(len(scs.CSS_NAMED_COLORS), 148)
        self.assertEqual(scs.normalize_hex("rebeccapurple"), "#663399")
        self.assertEqual(scs.normalize_hex("darkslategray"), "#2f4f4f")
        self.assertEqual(scs.normalize_hex("cornflowerblue"), "#6495ed")

    def test_multiplicative_alpha_compositing(self):
        # rgba(0, 0, 0, 0.5) with outer opacity=0.5 => effective alpha 0.25 over white => #bfbfbf
        self.assertEqual(scs.normalize_hex("rgba(0, 0, 0, 0.5)", effective_alpha=0.5), "#bfbfbf")
        self.assertEqual(scs.normalize_hex("#0000ff80"), "#7f7fff")
        self.assertEqual(scs.normalize_hex("hsl(0, 100%, 50%)"), "#ff0000")


if __name__ == "__main__":
    unittest.main()
