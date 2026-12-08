import unittest
import requests
from scraper.meow_scraper import scrape_meow_cats
from scraper.chs_scraper import scrape_chs_cats
from scraper.cochrane_scraper import scrape_cochrane_cats
from scraper.calgary_scraper import scrape_calgary_cats
from scraper.pawsitive_scraper import scrape_pawsitive_cats
from scraper.arf_scraper import scrape_arf_cats
from scraper.frfa_scraper import scrape_frfa_cats
from scraper.aarcs_scraper import scrape_aarcs_cats
from scraper.furball_scraper import scrape_furball_cats
from scraper.cars_scraper import scrape_cars_cats
from scraper.tailstotell_scraper import scrape_tailstotell_cats
from scraper.wildrose_scraper import scrape_wildrose_cats
from scraper.bowvalley_scraper import scrape_bowvalley_cats
from scraper.heavencanwait_scraper import scrape_heavencanwait_cats
from scraper.happycat_scraper import scrape_happycat_cats

REQUIRED_SCHEMA_KEYS = [
    "id",
    "name",
    "shelter",
    "shelter_location",
    "shelter_phone",
    "sex",
    "age_str",
    "breed",
    "personality",
    "image_url",
    "images",
    "photos_count",
    "bio",
    "adoption_url",
    "source_type",
]

LEAKED_TEMP_KEYS = {
    "raw_id",
    "_animal_id",
    "_skip",
    "detail_url",
    "base_img",
    "animal_id",
    "slug",
}


class TestScrapers(unittest.TestCase):
    def _assert_valid_cat_schema(self, cat, expected_prefix=None):
        for key in REQUIRED_SCHEMA_KEYS:
            self.assertIn(key, cat, f"Missing key '{key}' in cat record: {cat.get('id', cat.get('name'))}")
        for temp_key in LEAKED_TEMP_KEYS:
            self.assertNotIn(temp_key, cat, f"Leaked temporary key '{temp_key}' in cat record: {cat.get('id')}")
        self.assertEqual(
            set(cat.keys()),
            set(REQUIRED_SCHEMA_KEYS),
            f"Unexpected keys in cat record {cat.get('id')}: {set(cat.keys()) - set(REQUIRED_SCHEMA_KEYS)}",
        )
        self.assertIsInstance(cat["id"], str)
        self.assertEqual(cat["id"], cat["id"].lower(), f"Cat id '{cat['id']}' must be lowercase")
        if expected_prefix:
            self.assertTrue(
                cat["id"].startswith(expected_prefix),
                f"Cat id '{cat['id']}' must start with '{expected_prefix}'",
            )
        self.assertIsInstance(cat["name"], str)
        self.assertTrue(len(cat["name"].strip()) > 0, "Cat name must not be empty")
        self.assertIsInstance(cat["shelter"], str)
        self.assertTrue(len(cat["shelter"].strip()) > 0, "Shelter name must not be empty")
        self.assertIsInstance(cat["images"], list)
        self.assertIsInstance(cat["photos_count"], int)
        self.assertEqual(len(cat["images"]), cat["photos_count"])
        if cat["images"]:
            self.assertEqual(cat["image_url"], cat["images"][0])
        else:
            self.assertEqual(cat["image_url"], "")
        self.assertIn(cat["sex"], ["Female", "Male", "Unknown"])

    def test_meow_scraper_returns_data(self):
        cats = scrape_meow_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "MEOW scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="meow_")

    def test_chs_scraper_returns_data(self):
        cats = scrape_chs_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Calgary Humane scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="chs_")

    def test_cochrane_scraper_returns_data(self):
        cats = scrape_cochrane_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Cochrane scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="cochrane_")

    def test_calgary_scraper_returns_data(self):
        cats = scrape_calgary_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "City of Calgary scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="clgr_")

    def test_pawsitive_scraper_returns_data(self):
        cats = scrape_pawsitive_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Pawsitive Match scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="pmrf-")

    def test_arf_scraper_returns_data(self):
        cats = scrape_arf_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "ARF Alberta scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="arf-")

    def test_frfa_scraper_returns_data(self):
        cats = scrape_frfa_cats()
        self.assertIsInstance(cats, list)
        if not cats:
            # frfa.ca currently serves an OpenResty JS anti-bot gate ("One moment, please...")
            # to non-browser HTTP requests; do not bypass anti-bot challenges.
            anti_bot_detected = False
            try:
                resp = requests.get(
                    "https://frfa.ca/adopt-a-cat/individuals/",
                    headers={
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                        )
                    },
                    timeout=15,
                )
                body_low = resp.text.lower()
                if (
                    "one moment, please" in body_low
                    or "just a moment" in body_low
                    or resp.status_code in (403, 429, 503)
                ):
                    anti_bot_detected = True
            except requests.RequestException:
                pass
            if anti_bot_detected:
                self.skipTest("frfa.ca is serving an OpenResty JS anti-bot gate to non-browser HTTP requests")
        self.assertGreater(len(cats), 0, "FRFA scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="frfa-")

    def test_aarcs_scraper_returns_data(self):
        cats = scrape_aarcs_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "AARCS scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="aarcs_")

    def test_furball_scraper_returns_data(self):
        cats = scrape_furball_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Furball Force scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="furball_")

    def test_cars_scraper_returns_data(self):
        cats = scrape_cars_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "CARS scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="cars_")

    def test_tailstotell_scraper_returns_data(self):
        cats = scrape_tailstotell_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Tails to Tell scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="ttt_")

    def test_wildrose_scraper_returns_data(self):
        cats = scrape_wildrose_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Wild Rose scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="wildrose_")

    def test_bowvalley_scraper_returns_data(self):
        cats = scrape_bowvalley_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Bow Valley SPCA scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="bvspca_")

    def test_heavencanwait_scraper_returns_data(self):
        cats = scrape_heavencanwait_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Heaven Can Wait scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="hcw_")

    def test_happycat_scraper_returns_data(self):
        cats = scrape_happycat_cats()
        self.assertIsInstance(cats, list)
        self.assertGreater(len(cats), 0, "Happy Cat Sanctuary scraper should return at least one cat")
        for cat in cats:
            self._assert_valid_cat_schema(cat, expected_prefix="happycat_")


if __name__ == "__main__":
    unittest.main()
