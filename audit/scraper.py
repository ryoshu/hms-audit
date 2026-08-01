#!/usr/bin/env python3
"""Site scraper for hudsonmontessori.net — stores raw HTML and Markdown in SQLite."""

import logging
import random
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag, urlunparse

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

BASE_URL = "https://www.hudsonmontessori.net/"
DOMAIN = urlparse(BASE_URL).netloc
DB_PATH = Path(__file__).resolve().parent / "site.db"
REQUEST_TIMEOUT = 30
DELAY_RANGE = (1.0, 2.0)
MAX_RETRIES = 1
SOFT_ERROR_RETRIES = 0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
USER_AGENT = (
    "Mozilla/5.0 (compatible; HMSAuditBot/1.0; +mailto:rbacon@ryoshu.com)"
)
ALLOWED_HOSTS = {DOMAIN, DOMAIN.removeprefix("www.")}


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            url         TEXT UNIQUE NOT NULL,
            status_code INTEGER,
            content_type TEXT,
            raw_html    TEXT,
            markdown    TEXT,
            title       TEXT,
            final_url   TEXT,
            scraped_at  TEXT DEFAULT (datetime('now')),
            error       TEXT
        )
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(pages)")}
    if "final_url" not in columns:
        conn.execute("ALTER TABLE pages ADD COLUMN final_url TEXT")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS links (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            source_url  TEXT NOT NULL,
            target_url  TEXT NOT NULL,
            anchor_text TEXT,
            is_internal INTEGER NOT NULL DEFAULT 1,
            UNIQUE(source_url, target_url)
        )
    """)
    conn.commit()


def is_internal(url: str) -> bool:
    parsed = urlparse(url)
    return (parsed.hostname or "").lower() in ALLOWED_HOSTS


def normalise_url(base: str, href: str) -> str | None:
    absolute = urljoin(base, href)
    defragged, _ = urldefrag(absolute)
    parsed = urlparse(defragged)
    if parsed.scheme not in ("http", "https"):
        return None
    try:
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None

    if not hostname:
        return None
    if port is None or port == (443 if parsed.scheme == "https" else 80):
        netloc = hostname
    else:
        netloc = f"{hostname}:{port}"

    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), netloc, path, "", parsed.query, ""))


SKIP_EXTENSIONS = {
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp",
    ".mp4", ".mp3", ".wav", ".zip", ".doc", ".docx", ".xls",
    ".xlsx", ".ppt", ".pptx", ".ico", ".css", ".js",
}


def should_skip(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(path.endswith(ext) for ext in SKIP_EXTENSIONS)


def is_retryable_response(response: requests.Response) -> bool:
    """Catch HTTP errors and hosting-provider error pages returned with status 200."""
    if response.status_code in RETRYABLE_STATUS_CODES:
        return True
    body = (response.text or "")[:4096].lower()
    return "503 service temporarily unavailable" in body


def html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()
    return markdownify(str(soup), heading_style="ATX", strip=["img"]).strip()


def extract_title(soup: BeautifulSoup) -> str:
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    if h1:
        return h1.get_text(strip=True)
    return ""


def scrape_site(db_path: str | Path | None = None) -> None:
    db_file = Path(db_path) if db_path is not None else DB_PATH
    conn = sqlite3.connect(db_file)
    init_db(conn)

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    queue: list[str] = [normalise_url(BASE_URL, BASE_URL) or BASE_URL]
    visited: set[str] = set()

    # Resume successful/non-error URLs, and reconstruct the frontier from links.
    existing = {
        row[0]
        for row in conn.execute(
            "SELECT url FROM pages WHERE status_code IS NOT NULL"
        ).fetchall()
    }
    visited.update(existing)
    queue.extend(
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT target_url FROM links WHERE is_internal=1"
        ).fetchall()
        if row[0] not in visited
    )
    if existing:
        log.info("Resuming — %d pages already in DB", len(existing))

    while queue:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)

        if should_skip(url):
            log.debug("Skipping non-HTML: %s", url)
            continue

        log.info("Scraping: %s", url)
        resp = None
        last_error = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                candidate = session.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
                if is_retryable_response(candidate):
                    last_error = RuntimeError(
                        f"retryable HTTP response {candidate.status_code}"
                    )
                    if attempt < SOFT_ERROR_RETRIES:
                        log.warning("Retryable response for %s; retry %d/%d", url, attempt + 1, SOFT_ERROR_RETRIES)
                        time.sleep(5)
                        continue
                    break
                resp = candidate
                break
            except requests.RequestException as exc:
                last_error = exc
                if attempt < MAX_RETRIES:
                    time.sleep(2 ** attempt)

        if resp is None:
            log.warning("Request failed: %s — %s", url, last_error)
            conn.execute(
                """INSERT INTO pages (url, error) VALUES (?, ?)
                   ON CONFLICT(url) DO UPDATE SET
                     status_code=NULL, content_type=NULL, raw_html=NULL,
                     markdown=NULL, title=NULL, final_url=NULL,
                     scraped_at=datetime('now'), error=excluded.error""",
                (url, str(last_error)),
            )
            conn.commit()
            continue

        content_type = resp.headers.get("Content-Type", "")
        final_url = normalise_url(url, resp.url) or url
        if "text/html" not in content_type.lower():
            log.debug("Skipping non-HTML content-type: %s", url)
            conn.execute(
                """INSERT INTO pages (url, final_url, status_code, content_type)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(url) DO UPDATE SET
                     final_url=excluded.final_url, status_code=excluded.status_code,
                     content_type=excluded.content_type, raw_html=NULL,
                     markdown=NULL, title=NULL, scraped_at=datetime('now'), error=NULL""",
                (url, final_url, resp.status_code, content_type),
            )
            conn.commit()
            continue

        raw_html = resp.text
        soup = BeautifulSoup(raw_html, "lxml")
        md = html_to_markdown(raw_html)
        title = extract_title(soup)

        conn.execute(
            """INSERT INTO pages
               (url, final_url, status_code, content_type, raw_html, markdown, title, error)
               VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
               ON CONFLICT(url) DO UPDATE SET
                 final_url=excluded.final_url, status_code=excluded.status_code,
                 content_type=excluded.content_type, raw_html=excluded.raw_html,
                 markdown=excluded.markdown, title=excluded.title,
                 scraped_at=datetime('now'), error=NULL""",
            (url, final_url, resp.status_code, content_type, raw_html, md, title),
        )

        for a_tag in soup.find_all("a", href=True):
            href = a_tag["href"]
            target = normalise_url(final_url, href)
            if target is None:
                continue
            anchor = a_tag.get_text(strip=True)
            internal = is_internal(target)

            conn.execute(
                """INSERT OR IGNORE INTO links
                   (source_url, target_url, anchor_text, is_internal)
                   VALUES (?, ?, ?, ?)""",
                (url, target, anchor, int(internal)),
            )

            if internal and target not in visited:
                queue.append(target)

        conn.commit()
        log.info("  ✓ %d chars HTML, %d chars MD, title=%r", len(raw_html), len(md), title[:60])

        delay = random.uniform(*DELAY_RANGE)
        time.sleep(delay)

    total = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
    link_count = conn.execute("SELECT COUNT(*) FROM links").fetchone()[0]
    log.info("Done — %d pages, %d links stored in %s", total, link_count, db_file)
    conn.close()


if __name__ == "__main__":
    scrape_site()
