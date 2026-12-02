import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
# Put the repo root on sys.path so __init__.py's fallback `import weebcentral`
# resolves when the package is loaded standalone (not mounted as `finder/`).
sys.path.insert(0, str(ROOT))

wc_spec = importlib.util.spec_from_file_location("weebcentral", ROOT / "weebcentral.py")
weebcentral = importlib.util.module_from_spec(wc_spec)
wc_spec.loader.exec_module(weebcentral)

init_spec = importlib.util.spec_from_file_location("galib_finder", ROOT / "__init__.py")
galib_finder = importlib.util.module_from_spec(init_spec)
init_spec.loader.exec_module(galib_finder)


class ParseSeriesUrlTests(unittest.TestCase):
    def test_extracts_id_and_name(self):
        self.assertEqual(
            weebcentral.parse_series_url("https://weebcentral.com/series/ABC123/Some-Title"),
            ("ABC123", "Some-Title"),
        )

    def test_name_falls_back_to_id(self):
        self.assertEqual(
            weebcentral.parse_series_url("https://weebcentral.com/series/ABC123"),
            ("ABC123", "ABC123"),
        )

    def test_rejects_non_series_url(self):
        with self.assertRaises(ValueError):
            weebcentral.parse_series_url("https://weebcentral.com/chapters/XYZ")


class ParseRangeTests(unittest.TestCase):
    def setUp(self):
        self.chapters = [(1.0, "a"), (2.0, "b"), (2.5, "c"), (3.0, "d")]

    def test_empty_spec_returns_all(self):
        self.assertEqual(weebcentral.parse_range("", self.chapters), self.chapters)

    def test_range_and_singletons(self):
        self.assertEqual(
            weebcentral.parse_range("1-2,3", self.chapters),
            [(1.0, "a"), (2.0, "b"), (3.0, "d")],
        )

    def test_fractional_bounds(self):
        self.assertEqual(
            weebcentral.parse_range("2-2.5", self.chapters),
            [(2.0, "b"), (2.5, "c")],
        )


class ChapterNumberTests(unittest.TestCase):
    def test_accepts_chapter_for_current_series(self):
        self.assertEqual(
            weebcentral.chapter_number("Dragon Ball 194 2024-09-07", "Dragon Ball"),
            194.0,
        )

    def test_rejects_longer_series_name_with_restarted_numbering(self):
        self.assertIsNone(
            weebcentral.chapter_number("Dragon Ball Z 325 2024-09-07", "Dragon Ball")
        )

    def test_accepts_generic_chapter_label(self):
        self.assertEqual(
            weebcentral.chapter_number("Chapter 7.5", "Some Series"),
            7.5,
        )


class FetchChaptersTests(unittest.TestCase):
    def test_excludes_differently_named_release_with_duplicate_numbers(self):
        soup = weebcentral.BeautifulSoup(
            """
            <meta property="og:title" content="Dragon Ball | Weeb Central">
            <a href="/chapters/DRAGONBALLZ001">Dragon Ball Z 1 2024-09-07</a>
            <a href="/chapters/DRAGONBALL001">Dragon Ball 1 2024-09-07</a>
            """,
            "html.parser",
        )

        self.assertEqual(
            weebcentral.fetch_chapters("SERIES", soup),
            [(1.0, "DRAGONBALL001")],
        )


class ChapterPartsTests(unittest.TestCase):
    def test_whole_number(self):
        self.assertEqual(
            weebcentral.chapter_parts(7),
            ("Chapter 007.cbz", "Chapter 007", "7"),
        )

    def test_fractional(self):
        self.assertEqual(
            weebcentral.chapter_parts(7.5),
            ("Chapter 007.5.cbz", "Chapter 007.5", "7.5"),
        )


class MatchesTests(unittest.TestCase):
    def setUp(self):
        self.client = galib_finder.client

    def test_matches_series_url(self):
        self.assertTrue(self.client.matches("https://weebcentral.com/series/ABC/Title"))

    def test_rejects_non_series_url(self):
        self.assertFalse(self.client.matches("https://weebcentral.com/chapters/ABC"))

    def test_rejects_other_host(self):
        self.assertFalse(self.client.matches("https://example.com/series/ABC"))


if __name__ == "__main__":
    unittest.main()
