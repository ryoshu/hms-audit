#!/usr/bin/env python3
"""Site scraper for hudsonmontessori.net.

The mutable ``pages`` table stores the latest parsed snapshot, including raw
HTML and Markdown for the audit/reporting tools. Version history stores the
small comparison record (status, title, URL, error, and content hash) without
duplicating those large content blobs for every crawl.
"""

import logging
import hashlib
import random
import re
import sqlite3
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib import robotparser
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
RENDER_WAIT_MS = 3000
DELAY_RANGE = (5.0, 10.0)
MAX_RETRIES = 2
SOFT_ERROR_RETRIES = 2
RETRY_BACKOFF = (30.0, 60.0, 120.0)
NETWORK_BACKOFF = (5.0, 15.0)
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
    conn.execute("""
        CREATE TABLE IF NOT EXISTS crawl_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at      TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at    TEXT,
            mode            TEXT NOT NULL,
            pages_attempted INTEGER NOT NULL DEFAULT 0,
            pages_ok        INTEGER NOT NULL DEFAULT 0,
            pages_failed    INTEGER NOT NULL DEFAULT 0,
            links_stored    INTEGER NOT NULL DEFAULT 0,
            notes           TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS page_versions (
            run_id       INTEGER NOT NULL,
            url          TEXT NOT NULL,
            status_code  INTEGER,
            content_type TEXT,
            -- Kept nullable for compatibility with databases created by an
            -- older crawler. New runs intentionally leave these columns NULL.
            raw_html     TEXT,
            markdown     TEXT,
            title        TEXT,
            final_url    TEXT,
            scraped_at   TEXT DEFAULT (datetime('now')),
            error        TEXT,
            content_hash TEXT,
            PRIMARY KEY (run_id, url)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS link_versions (
            run_id      INTEGER NOT NULL,
            source_url  TEXT NOT NULL,
            target_url  TEXT NOT NULL,
            anchor_text TEXT,
            is_internal INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (run_id, source_url, target_url)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_page_versions_url ON page_versions(url)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_link_versions_run ON link_versions(run_id)")
    ensure_legacy_run(conn)
    conn.commit()


def ensure_legacy_run(conn: sqlite3.Connection) -> None:
    """Make the pre-versioning contents comparable as a baseline run once."""
    if conn.execute("SELECT 1 FROM crawl_runs LIMIT 1").fetchone():
        return
    page_count = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
    if not page_count:
        return
    started_at, completed_at = conn.execute(
        "SELECT MIN(scraped_at), MAX(scraped_at) FROM pages"
    ).fetchone()
    ok_count = conn.execute("SELECT COUNT(*) FROM pages WHERE status_code=200").fetchone()[0]
    failed_count = conn.execute(
        "SELECT COUNT(*) FROM pages WHERE status_code IS NULL OR error IS NOT NULL"
    ).fetchone()[0]
    link_count = conn.execute("SELECT COUNT(*) FROM links").fetchone()[0]
    cursor = conn.execute(
        """INSERT INTO crawl_runs
           (started_at, completed_at, mode, pages_attempted, pages_ok,
            pages_failed, links_stored, notes)
           VALUES (?, ?, 'legacy-import', ?, ?, ?, ?, ?)""",
        (
            started_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            completed_at,
            page_count,
            ok_count,
            failed_count,
            link_count,
            "Imported from the pre-versioning pages and links tables",
        ),
    )
    run_id = cursor.lastrowid
    for row in conn.execute(
        """SELECT url, status_code, content_type, raw_html, markdown,
                  title, final_url, scraped_at, error
             FROM pages"""
    ):
        raw_html = row[3]
        content_hash = hashlib.sha256(raw_html.encode("utf-8")).hexdigest() if raw_html else None
        conn.execute(
            """INSERT INTO page_versions
               (run_id, url, status_code, content_type, raw_html, markdown,
                title, final_url, scraped_at, error, content_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            # The original pages table remains the source of the latest
            # snapshot, but the imported historical run follows the same
            # metadata-only retention policy as new runs.
            (run_id, row[0], row[1], row[2], None, None, row[5], row[6], row[7], row[8], content_hash),
        )
    conn.execute(
        """INSERT INTO link_versions
           (run_id, source_url, target_url, anchor_text, is_internal)
           SELECT ?, source_url, target_url, anchor_text, is_internal
             FROM links""",
        (run_id,),
    )


def create_run(conn: sqlite3.Connection, mode: str, notes: str | None = None) -> int:
    cursor = conn.execute(
        "INSERT INTO crawl_runs (mode, notes) VALUES (?, ?)",
        (mode, notes),
    )
    conn.commit()
    return int(cursor.lastrowid)


def finalize_run(conn: sqlite3.Connection, run_id: int) -> None:
    attempted, ok, failed = conn.execute(
        """SELECT COUNT(*),
                  SUM(CASE WHEN status_code=200 AND error IS NULL THEN 1 ELSE 0 END),
                  SUM(CASE WHEN status_code IS NULL OR status_code != 200
                                OR error IS NOT NULL THEN 1 ELSE 0 END)
             FROM page_versions WHERE run_id=?""",
        (run_id,),
    ).fetchone()
    links = conn.execute(
        "SELECT COUNT(*) FROM link_versions WHERE run_id=?", (run_id,)
    ).fetchone()[0]
    conn.execute(
        """UPDATE crawl_runs
              SET completed_at=datetime('now'), pages_attempted=?, pages_ok=?,
                  pages_failed=?, links_stored=?
            WHERE id=?""",
        (attempted or 0, ok or 0, failed or 0, links, run_id),
    )
    conn.commit()


def prune_historical_content(conn: sqlite3.Connection) -> int:
    """Remove raw HTML/Markdown from historical snapshots, preserving latest pages."""
    cursor = conn.execute(
        """UPDATE page_versions
              SET raw_html=NULL, markdown=NULL
            WHERE raw_html IS NOT NULL OR markdown IS NOT NULL"""
    )
    conn.commit()
    return cursor.rowcount


def record_page(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    url: str,
    status_code: int | None,
    content_type: str | None,
    raw_html: str | None,
    markdown: str | None,
    title: str | None,
    final_url: str | None,
    error: str | None,
) -> None:
    scraped_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    content_hash = hashlib.sha256(raw_html.encode("utf-8")).hexdigest() if raw_html else None
    conn.execute(
        """INSERT OR REPLACE INTO page_versions
           (run_id, url, status_code, content_type, raw_html, markdown, title,
            final_url, scraped_at, error, content_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            # Version history is deliberately metadata-only. Keep the full
            # parsed snapshot in the mutable pages table below for the latest
            # audit, while the hash still detects future content changes.
            run_id, url, status_code, content_type, None, None, title,
            final_url, scraped_at, error, content_hash,
        ),
    )
    conn.execute(
        """INSERT INTO pages
           (url, status_code, content_type, raw_html, markdown, title, final_url, error)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(url) DO UPDATE SET
             status_code=excluded.status_code, content_type=excluded.content_type,
             raw_html=excluded.raw_html, markdown=excluded.markdown,
             title=excluded.title, final_url=excluded.final_url,
             scraped_at=datetime('now'), error=excluded.error""",
        (url, status_code, content_type, raw_html, markdown, title, final_url, error),
    )


def record_link(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    source_url: str,
    target_url: str,
    anchor_text: str,
    is_internal_link: bool,
) -> None:
    conn.execute(
        """INSERT OR IGNORE INTO link_versions
           (run_id, source_url, target_url, anchor_text, is_internal)
           VALUES (?, ?, ?, ?, ?)""",
        (run_id, source_url, target_url, anchor_text, int(is_internal_link)),
    )
    conn.execute(
        """INSERT OR IGNORE INTO links
           (source_url, target_url, anchor_text, is_internal)
           VALUES (?, ?, ?, ?)""",
        (source_url, target_url, anchor_text, int(is_internal_link)),
    )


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


def retry_reason(response: requests.Response) -> str | None:
    """Explain why a response should not yet be treated as usable page content."""
    if response.status_code in RETRYABLE_STATUS_CODES:
        return f"retryable HTTP response {response.status_code}"
    body = (response.text or "")[:4096].lower()
    if "503 service temporarily unavailable" in body:
        return "retryable hosting-provider error page"
    content_type = response.headers.get("Content-Type", "").lower()
    if "text/html" in content_type:
        visible_text = BeautifulSoup(response.text or "", "lxml").get_text(" ", strip=True)
        if not visible_text:
            return "retryable HTML response with no visible text"
    return None


def is_retryable_response(response: requests.Response) -> bool:
    """Catch HTTP errors, provider error pages, and empty client-side shells."""
    return retry_reason(response) is not None


def retry_delay(response: requests.Response | None, attempt: int) -> float:
    """Return a bounded delay, preferring a server-provided Retry-After value."""
    retry_after = getattr(response, "headers", {}).get("Retry-After") if response else None
    if retry_after:
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    return RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)]


def load_robots_policy(session: requests.Session) -> robotparser.RobotFileParser | None:
    """Load robots.txt; if unavailable, continue with a warning and no policy."""
    robots_url = urljoin(BASE_URL, "/robots.txt")
    try:
        response = session.get(robots_url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
        if response.status_code >= 400:
            log.warning("Could not read robots.txt (HTTP %s); continuing", response.status_code)
            return None
        policy = robotparser.RobotFileParser()
        policy.set_url(robots_url)
        policy.parse((response.text or "").splitlines())
        return policy
    except requests.RequestException as exc:
        log.warning("Could not read robots.txt (%s); continuing", exc)
        return None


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


def build_frontier(conn: sqlite3.Connection, full: bool) -> tuple[list[str], set[str]]:
    base = normalise_url(BASE_URL, BASE_URL) or BASE_URL
    known = [base]
    known.extend(row[0] for row in conn.execute("SELECT url FROM pages"))
    known.extend(row[0] for row in conn.execute("SELECT DISTINCT target_url FROM links WHERE is_internal=1"))
    if full:
        visited: set[str] = set()
    else:
        visited = {
            row[0] for row in conn.execute(
                "SELECT url FROM pages WHERE status_code IS NOT NULL"
            )
        }
    queue: list[str] = []
    queued: set[str] = set()
    for url in known:
        if url not in visited and url not in queued:
            queue.append(url)
            queued.add(url)
    return queue, visited


def extract_and_store_html(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    requested_url: str,
    final_url: str,
    status_code: int,
    content_type: str,
    raw_html: str,
) -> list[str]:
    soup = BeautifulSoup(raw_html, "lxml")
    md = html_to_markdown(raw_html)
    title = extract_title(soup)
    record_page(
        conn,
        run_id,
        url=requested_url,
        status_code=status_code,
        content_type=content_type,
        raw_html=raw_html,
        markdown=md,
        title=title,
        final_url=final_url,
        error=None,
    )
    discovered: list[str] = []
    for a_tag in soup.find_all("a", href=True):
        target = normalise_url(final_url, a_tag["href"])
        if target is None:
            continue
        record_link(
            conn,
            run_id,
            source_url=requested_url,
            target_url=target,
            anchor_text=a_tag.get_text(strip=True),
            is_internal_link=is_internal(target),
        )
        if is_internal(target):
            discovered.append(target)
    return discovered


def fetch_http_page(session: requests.Session, url: str) -> dict:
    last_error: str | None = None
    for attempt in range(max(MAX_RETRIES, SOFT_ERROR_RETRIES) + 1):
        time.sleep(random.uniform(*DELAY_RANGE))
        try:
            candidate = session.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
            reason = retry_reason(candidate)
            if reason:
                last_error = reason
                if attempt < SOFT_ERROR_RETRIES:
                    delay = retry_delay(candidate, attempt)
                    log.warning("Retryable response for %s; retry %d/%d in %.0fs", url, attempt + 1, SOFT_ERROR_RETRIES, delay)
                    time.sleep(delay)
                    continue
                break
            return {
                "status_code": candidate.status_code,
                "content_type": candidate.headers.get("Content-Type", ""),
                "raw_html": candidate.text,
                "final_url": normalise_url(url, candidate.url) or url,
                "error": None,
            }
        except requests.RequestException as exc:
            last_error = str(exc)
            if attempt < MAX_RETRIES:
                delay = NETWORK_BACKOFF[min(attempt, len(NETWORK_BACKOFF) - 1)]
                log.warning("Network failure for %s; retry %d/%d in %.0fs", url, attempt + 1, MAX_RETRIES, delay)
                time.sleep(delay)
    return {
        "status_code": None,
        "content_type": None,
        "raw_html": None,
        "final_url": None,
        "error": last_error or "request failed",
    }


def rendered_retry_reason(status_code: int, title: str, visible_text: str) -> str | None:
    if status_code in RETRYABLE_STATUS_CODES:
        return f"retryable browser response {status_code}"
    if "503 service temporarily unavailable" in f"{title} {visible_text}".lower():
        return "retryable browser error page"
    if not visible_text.strip():
        return "retryable rendered page with no visible text"
    return None


def fetch_rendered_page(page, url: str) -> dict:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    except ImportError:
        PlaywrightTimeoutError = TimeoutError

    last_error: str | None = None
    for attempt in range(max(MAX_RETRIES, SOFT_ERROR_RETRIES) + 1):
        time.sleep(random.uniform(*DELAY_RANGE))
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=REQUEST_TIMEOUT * 1000)
            page.wait_for_timeout(RENDER_WAIT_MS)
            visible_text = page.locator("body").inner_text(timeout=10_000)
            title = page.title()
            status_code = response.status if response else 200
            reason = rendered_retry_reason(status_code, title, visible_text)
            if reason:
                last_error = reason
                if attempt < SOFT_ERROR_RETRIES:
                    delay = RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)]
                    log.warning("%s for %s; retry %d/%d in %.0fs", reason, url, attempt + 1, SOFT_ERROR_RETRIES, delay)
                    time.sleep(delay)
                    continue
                break
            raw_html = page.content()
            headers = response.headers if response else {}
            return {
                "status_code": status_code,
                "content_type": headers.get("content-type", "text/html; charset=utf-8"),
                "raw_html": raw_html,
                "final_url": normalise_url(url, page.url) or url,
                "error": None,
            }
        except PlaywrightTimeoutError as exc:
            last_error = str(exc)
            if attempt < MAX_RETRIES:
                delay = NETWORK_BACKOFF[min(attempt, len(NETWORK_BACKOFF) - 1)]
                log.warning("Browser timeout for %s; retry %d/%d in %.0fs", url, attempt + 1, MAX_RETRIES, delay)
                time.sleep(delay)
        except Exception as exc:
            last_error = str(exc)
            if attempt < MAX_RETRIES:
                delay = NETWORK_BACKOFF[min(attempt, len(NETWORK_BACKOFF) - 1)]
                log.warning("Browser failure for %s; retry %d/%d in %.0fs", url, attempt + 1, MAX_RETRIES, delay)
                time.sleep(delay)
    return {
        "status_code": None,
        "content_type": None,
        "raw_html": None,
        "final_url": None,
        "error": last_error or "browser request failed",
    }


def scrape_site(
    db_path: str | Path | None = None,
    max_pages: int | None = None,
    *,
    rendered: bool = False,
    full: bool = False,
) -> int:
    db_file = Path(db_path) if db_path is not None else DB_PATH
    conn = sqlite3.connect(db_file)
    init_db(conn)
    mode = "playwright" if rendered else "requests"
    run_id = create_run(conn, mode, "full frontier" if full else "resume frontier")
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    robots = load_robots_policy(session)
    queue, visited = build_frontier(conn, full)
    if visited:
        log.info("Resuming — %d pages already successful", len(visited))

    browser = None
    playwright = None
    page = None
    if rendered:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            conn.execute("UPDATE crawl_runs SET notes=? WHERE id=?", ("Playwright is not installed", run_id))
            conn.commit()
            conn.close()
            raise RuntimeError("Rendered mode requires the Playwright package and browser binaries") from exc
        playwright = sync_playwright().start()
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT)
        page = context.new_page()

    attempted = 0
    try:
        while queue and (max_pages is None or attempted < max_pages):
            url = queue.pop(0)
            if url in visited:
                continue
            visited.add(url)
            if should_skip(url):
                continue
            if robots and not robots.can_fetch(USER_AGENT, url):
                log.info("Skipping disallowed by robots.txt: %s", url)
                continue

            attempted += 1
            log.info("Scraping (%s): %s", mode, url)
            result = fetch_rendered_page(page, url) if rendered else fetch_http_page(session, url)
            if result["error"]:
                log.warning("Request failed: %s — %s", url, result["error"])
                record_page(
                    conn, run_id, url=url, status_code=None, content_type=None,
                    raw_html=None, markdown=None, title=None, final_url=None,
                    error=result["error"],
                )
                conn.commit()
                continue

            content_type = result["content_type"] or ""
            raw_html = result["raw_html"]
            if "text/html" not in content_type.lower() or not raw_html:
                record_page(
                    conn, run_id, url=url, status_code=result["status_code"],
                    content_type=content_type, raw_html=None, markdown=None,
                    title=None, final_url=result["final_url"], error=None,
                )
                conn.commit()
                continue

            discovered = extract_and_store_html(
                conn, run_id, requested_url=url, final_url=result["final_url"],
                status_code=result["status_code"], content_type=content_type,
                raw_html=raw_html,
            )
            queued = set(queue)
            for target in discovered:
                if target not in visited and target not in queued:
                    queue.append(target)
                    queued.add(target)
            conn.commit()
            log.info("  ✓ %d chars rendered HTML", len(raw_html))
    finally:
        if browser:
            browser.close()
        if playwright:
            playwright.stop()
        finalize_run(conn, run_id)
        conn.close()

    log.info("Completed run %d (%s) after %d requests", run_id, mode, attempted)
    return run_id


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Polite crawler for hudsonmontessori.net")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="SQLite database path")
    parser.add_argument("--max-pages", type=int, help="Stop after this many page requests")
    parser.add_argument("--rendered", action="store_true", help="Use Playwright to capture rendered browser content")
    parser.add_argument("--full", action="store_true", help="Crawl all known URLs instead of only unfinished URLs")
    parser.add_argument(
        "--prune-history-html",
        action="store_true",
        help="Remove raw HTML/Markdown from historical page snapshots and keep latest pages intact",
    )
    args = parser.parse_args()
    if args.prune_history_html:
        conn = sqlite3.connect(args.db)
        init_db(conn)
        removed = prune_historical_content(conn)
        conn.execute("VACUUM")
        conn.close()
        log.info("Pruned historical content from %d page snapshots", removed)
    else:
        scrape_site(args.db, max_pages=args.max_pages, rendered=args.rendered, full=args.full)
