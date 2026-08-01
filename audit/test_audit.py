import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import generate_report
import generate_spreadsheet
import scraper
from audit_utils import fix_path_slashes, jsonld_types
from bs4 import BeautifulSoup


class FakeResponse:
    status_code = 200
    headers = {"Content-Type": "text/html; charset=UTF-8"}

    def __init__(self, url, text):
        self.url = url
        self.text = text


class FakeSession:
    def __init__(self):
        self.headers = {}
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        return FakeResponse(url, "<html><title>Child</title><h1>Child</h1></html>")


class AuditTests(unittest.TestCase):
    def test_url_helpers_preserve_scheme_and_normalize_hosts(self):
        self.assertEqual(
            scraper.normalise_url(
                "https://www.hudsonmontessori.net/", 
                "//www.hudsonmontessori.net//programs/",
            ),
            "https://www.hudsonmontessori.net/programs",
        )
        self.assertTrue(scraper.is_internal("https://HUDSONMONTESSORI.NET/programs"))
        self.assertTrue(scraper.is_internal("https://hudsonmontessori.net/programs"))
        self.assertFalse(scraper.is_internal("https://example.com/programs"))
        self.assertEqual(
            fix_path_slashes("https://www.hudsonmontessori.net//programs"),
            "https://www.hudsonmontessori.net/programs",
        )

    def test_soft_error_pages_are_retryable(self):
        self.assertTrue(
            scraper.is_retryable_response(
                FakeResponse("https://example.com", "<title>503 Service Temporarily Unavailable</title>")
            )
        )

    def test_jsonld_graph_types_are_counted(self):
        soup = BeautifulSoup(
            '<script type="application/ld+json">'
            '{"@context":"https://schema.org","@graph":['
            '{"@type":"School"}, {"@type":["LocalBusiness", "Organization"]}'
            ']} </script>',
            "lxml",
        )
        self.assertEqual(jsonld_types(soup), ["School", "LocalBusiness", "Organization"])

    def test_crawler_rebuilds_frontier_after_restart(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "resume-test.sqlite"
            conn = sqlite3.connect(db_path)
            scraper.init_db(conn)
            base = scraper.normalise_url(scraper.BASE_URL, scraper.BASE_URL)
            child = scraper.normalise_url(scraper.BASE_URL, "/child")
            conn.execute(
                "INSERT INTO pages (url, status_code, raw_html) VALUES (?, 200, ?)",
                (base, "<html><a href='/child'>Child</a></html>"),
            )
            conn.execute(
                "INSERT INTO links (source_url, target_url, is_internal) VALUES (?, ?, 1)",
                (base, child),
            )
            conn.commit()
            conn.close()

            fake_session = FakeSession()
            with patch.object(scraper.requests, "Session", return_value=fake_session), \
                 patch.object(scraper.time, "sleep", return_value=None):
                scraper.scrape_site(db_path)

            self.assertEqual(fake_session.requested, [child])
            sqlite = sqlite3.connect(db_path)
            self.assertEqual(sqlite.execute("SELECT COUNT(*) FROM pages WHERE status_code=200").fetchone()[0], 2)
            sqlite.close()

    def test_empty_report_is_supported(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(
            "CREATE TABLE pages (url TEXT, status_code INTEGER, title TEXT, "
            "raw_html TEXT, markdown TEXT, error TEXT);"
            "CREATE TABLE links (source_url TEXT, target_url TEXT, is_internal INTEGER);"
        )
        data = generate_report.analyze(conn)
        markdown = generate_report.build_markdown(data)
        self.assertIn("Pages analyzed:** 0", markdown)
        conn.close()

    def test_spreadsheet_redirect_suggestion_is_valid(self):
        result = generate_spreadsheet.analyze_page(
            "https://www.hudsonmontessori.net//programs",
            200,
            "Programs",
            "<html><h1>Programs</h1></html>",
            "Programs",
        )
        self.assertIn("https://www.hudsonmontessori.net/programs", result["suggestions"])
        self.assertNotIn("https:/www", result["suggestions"])


if __name__ == "__main__":
    unittest.main()
