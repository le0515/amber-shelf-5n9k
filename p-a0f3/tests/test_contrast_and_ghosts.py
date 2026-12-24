import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import template_migrate as tm


class TestContrastAndGhosts(unittest.TestCase):
    def test_wcag_contrast_math(self):
        self.assertGreater(tm._contrast_ratio((24, 36, 48), (255, 255, 255)), 12.0)
        self.assertLess(tm._contrast_ratio((240, 240, 240), (255, 255, 255)), 1.3)
        self.assertGreater(tm._contrast_ratio((244, 247, 250), (18, 24, 36)), 12.0)


if __name__ == "__main__":
    unittest.main()
