"""Offline unit tests for the existing metadata enrichment helpers."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def module(name, **attributes):
    result = ModuleType(name)
    result.__dict__.update(attributes)
    return result


def load_scraper():
    """Load the real scraper with only its external dependencies replaced."""
    connector = module("snowflake.connector", connect=Mock())
    webdriver = module("selenium.webdriver", Chrome=Mock())

    class NoSuchElementException(Exception):
        pass

    dependencies = {
        "config": module(
            "config",
            ENRICHED_TABLE="TEST_ENRICHED_TITLES",
            FAILURE_TABLE="TEST_FAILURES",
        ),
        "logger": module("logger", logger=Mock(), log_to_snowflake=Mock()),
        "snowflake": module("snowflake", connector=connector),
        "snowflake.connector": connector,
        "selenium": module("selenium", webdriver=webdriver),
        "selenium.webdriver": webdriver,
        "selenium.webdriver.chrome.service": module(
            "selenium.webdriver.chrome.service", Service=Mock()
        ),
        "selenium.webdriver.chrome.options": module(
            "selenium.webdriver.chrome.options", Options=Mock()
        ),
        "selenium.webdriver.common.by": module(
            "selenium.webdriver.common.by", By=Mock()
        ),
        "selenium.webdriver.common.action_chains": module(
            "selenium.webdriver.common.action_chains", ActionChains=Mock()
        ),
        "selenium.common.exceptions": module(
            "selenium.common.exceptions", NoSuchElementException=NoSuchElementException
        ),
        "webdriver_manager.chrome": module(
            "webdriver_manager.chrome", ChromeDriverManager=Mock()
        ),
    }
    spec = importlib.util.spec_from_file_location(
        "scraper_under_test", ROOT / "scraper.py"
    )
    scraper = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, dependencies):
        spec.loader.exec_module(scraper)
    return scraper


def movie_record():
    return {
        "URL": "https://example.invalid/title/movie-001",
        "NAME_OF_SHOW": "Example Film",
        "RUN_TIME": "90m",
        "GENRE": "Drama",
        "CAST": "Alex Example",
        "AGE_RATING": "PG",
        "YEAR_RELEASED": 2024,
        "TYPE": "Movie",
    }


def episode_record():
    return {
        **movie_record(),
        "URL": "https://example.invalid/title/episode-001",
        "NAME_OF_SHOW": "Example Series",
        "SEASON": "Season 2",
        "EPISODE": "3",
        "EPISODE_NAME": "An Example Episode",
        "RUN_TIME": "44m",
        "TYPE": "Show",
    }


class ScraperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scraper = load_scraper()

    def test_safe_text_strips_whitespace(self):
        element = Mock(text="  Example title  ")
        self.assertEqual(self.scraper.safe_text(element), "Example title")

    def test_safe_text_handles_missing_element(self):
        self.assertIsNone(self.scraper.safe_text(None))

    def test_extract_season_number_parses_numeric_label(self):
        self.assertEqual(
            self.scraper.extract_season_number("  Season 12  "),
            (12, "Season 12"),
        )

    def test_extract_season_number_preserves_non_numeric_label(self):
        self.assertEqual(
            self.scraper.extract_season_number("  Specials  "),
            ("Specials", "Specials"),
        )

    def test_extract_season_number_handles_empty_input(self):
        for value in (None, ""):
            with self.subTest(value=value):
                self.assertEqual(self.scraper.extract_season_number(value), (None, None))

    def test_movie_does_not_require_episode_metadata(self):
        self.assertTrue(self.scraper.is_valid_record(movie_record()))

    def test_movie_rejects_missing_required_metadata(self):
        record = movie_record()
        del record["RUN_TIME"]
        self.assertFalse(self.scraper.is_valid_record(record))

    def test_complete_episode_is_valid(self):
        self.assertTrue(self.scraper.is_valid_record(episode_record()))

    def test_episode_rejects_missing_required_metadata(self):
        for field in ("SEASON", "EPISODE", "EPISODE_NAME", "RUN_TIME", "URL"):
            with self.subTest(field=field):
                record = episode_record()
                record[field] = None
                self.assertFalse(self.scraper.is_valid_record(record))

    def test_episode_insert_binds_values_and_duplicate_guard(self):
        cursor = Mock()
        record = episode_record()
        self.scraper.insert_episode(cursor, record)
        cursor.execute.assert_called_once()
        sql, params = cursor.execute.call_args.args
        query = " ".join(sql.split())
        self.assertIn("INSERT INTO TEST_ENRICHED_TITLES", query)
        self.assertIn("WHERE NOT EXISTS", query)
        self.assertIn("WHERE URL = %s", query)
        self.assertNotIn(record["URL"], sql)
        self.assertEqual(sql.count("%s"), len(params))
        self.assertEqual(params, (
            record["URL"], record["NAME_OF_SHOW"], record["SEASON"],
            record["EPISODE"], record["EPISODE_NAME"], record["RUN_TIME"],
            record["GENRE"], record["CAST"], record["AGE_RATING"],
            record["YEAR_RELEASED"], record["TYPE"], "TRUE", record["URL"],
        ))

    def test_unavailable_insert_marks_record_unavailable(self):
        cursor = Mock()
        record = movie_record()
        self.scraper.insert_unavailable_episode(cursor, record)
        cursor.execute.assert_called_once()
        sql, params = cursor.execute.call_args.args
        self.assertIn("WHERE NOT EXISTS", sql)
        self.assertEqual(sql.count("%s"), len(params))
        self.assertEqual(params, (
            record["URL"], record["NAME_OF_SHOW"], record["GENRE"],
            record["CAST"], record["TYPE"], "FALSE", record["URL"],
        ))

    def test_failure_insert_preserves_record_and_reason(self):
        cursor = Mock()
        record = episode_record()
        record["EPISODE_NAME"] = None
        reason = "Missing required fields"
        self.scraper.insert_failure(cursor, record, reason)
        self.assertEqual(cursor.execute.call_count, 2)
        create_sql = cursor.execute.call_args_list[0].args[0]
        insert_sql, params = cursor.execute.call_args_list[1].args
        self.assertIn("CREATE TABLE IF NOT EXISTS TEST_FAILURES", create_sql)
        self.assertIn("INSERT INTO TEST_FAILURES", insert_sql)
        self.assertIn("PARSE_JSON(%s)", insert_sql)
        self.assertEqual(insert_sql.count("%s"), len(params))
        self.assertEqual(params[:2], (record["URL"], reason))
        self.assertEqual(json.loads(params[2]), record)


if __name__ == "__main__":
    unittest.main()
