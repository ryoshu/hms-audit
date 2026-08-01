#!/usr/bin/env python3
"""Generate a per-URL audit spreadsheet from site.db."""

import sqlite3
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from audit_utils import fix_path_slashes, jsonld_types

DB_PATH = Path(__file__).parent / "site.db"
OUTPUT = Path(__file__).parent / "audit-fixes.xlsx"
DOMAIN = "www.hudsonmontessori.net"

# Style constants
HEADER_FILL = PatternFill("solid", fgColor="0B3D2E")
HEADER_FONT = Font(bold=True, color="FFFFFF", size=10, name="Arial")
CRITICAL_FILL = PatternFill("solid", fgColor="F8D7DA")
WARNING_FILL = PatternFill("solid", fgColor="FFF3CD")
GOOD_FILL = PatternFill("solid", fgColor="D4EDDA")
BODY_FONT = Font(size=9.5, name="Arial")
BOLD_FONT = Font(size=9.5, name="Arial", bold=True)
LINK_FONT = Font(size=9.5, name="Arial", color="0563C1", underline="single")
THIN_BORDER = Border(
    left=Side(style="thin", color="CCCCCC"),
    right=Side(style="thin", color="CCCCCC"),
    top=Side(style="thin", color="CCCCCC"),
    bottom=Side(style="thin", color="CCCCCC"),
)
WRAP = Alignment(wrap_text=True, vertical="top")
NO_WRAP = Alignment(vertical="top")


def style_header(ws, col_count):
    for col in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        cell.border = THIN_BORDER
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def style_body(ws, max_row, col_count):
    for row in range(2, max_row + 1):
        for col in range(1, col_count + 1):
            cell = ws.cell(row=row, column=col)
            cell.font = BODY_FONT
            cell.border = THIN_BORDER
            cell.alignment = WRAP


def set_col_widths(ws, widths: dict):
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = w


def analyze_page(url, status, title, html, md):
    """Return a dict of issues and suggestions for a single page."""
    issues = []
    suggestions = []
    priority = "Low"
    category = "Blog" if "/post/" in url else ("Search" if "search" in url else "Core")

    soup = BeautifulSoup(html, "lxml")

    # --- Meta description ---
    desc_tag = soup.find("meta", attrs={"name": "description"})
    desc = desc_tag["content"].strip() if desc_tag and desc_tag.get("content") else ""
    desc_len = len(desc)
    if not desc:
        issues.append("Missing meta description")
        suggestions.append("Add a unique meta description (120-155 chars) summarizing the page content and including primary keywords")
        priority = "Critical" if category == "Core" else "High"
    elif desc_len < 70:
        issues.append(f"Meta description too short ({desc_len} chars)")
        suggestions.append("Expand meta description to 120-155 chars with relevant keywords")
    elif desc_len > 160:
        issues.append(f"Meta description too long ({desc_len} chars)")
        suggestions.append("Trim meta description to under 155 chars so it doesn't get truncated in SERPs")

    # --- Title ---
    t_len = len(title) if title else 0
    if t_len == 0:
        issues.append("Missing page title")
        suggestions.append("Add a descriptive title tag with primary keyword, 30-60 chars")
        priority = "Critical"
    elif t_len < 30:
        issues.append(f"Title too short ({t_len} chars)")
        suggestions.append("Expand title to 30-60 chars; include primary keyword and location")
    elif t_len > 60:
        issues.append(f"Title too long ({t_len} chars)")
        suggestions.append("Trim title to under 60 chars; front-load keywords before brand suffix")

    # --- H1 ---
    h1s = soup.find_all("h1")
    if len(h1s) == 0:
        issues.append("Missing H1 tag")
        suggestions.append("Add a single H1 containing the page's primary keyword")
        if category == "Core" and priority not in ("Critical",):
            priority = "High"
    elif len(h1s) > 1:
        issues.append(f"Multiple H1 tags ({len(h1s)})")
        suggestions.append("Consolidate to a single H1; demote extras to H2")

    # --- Canonical ---
    canon = soup.find("link", rel="canonical")
    if not canon:
        issues.append("Missing canonical tag")
        suggestions.append("Add rel=canonical pointing to the preferred URL version")

    # --- OG tags ---
    if not soup.find("meta", property="og:title"):
        issues.append("Missing og:title")
        suggestions.append("Add Open Graph title meta tag for social sharing")

    if not soup.find("meta", property="og:description"):
        issues.append("Missing og:description")
        suggestions.append("Add Open Graph description meta tag for social sharing")

    # --- Schema / structured data ---
    schemas = soup.find_all("script", type="application/ld+json")
    schema_types = jsonld_types(soup)

    if not schemas:
        issues.append("No structured data (JSON-LD)")
        if category == "Core":
            suggestions.append("Add EducationalOrganization or relevant schema markup")
        elif "/post/" in url:
            suggestions.append("Add BlogPosting schema with author, date, and description")
    else:
        if category == "Core" and not any(
            t in schema_types
            for t in ("EducationalOrganization", "School", "LocalBusiness", "FAQPage")
        ):
            issues.append("No entity-level schema (only generic WebSite)")
            suggestions.append(
                "Add EducationalOrganization, LocalBusiness, or FAQPage schema as appropriate"
            )

    # --- Image alt text ---
    imgs = soup.find_all("img")
    missing_alt = sum(1 for img in imgs if not (img.get("alt") or "").strip())
    if missing_alt > 0:
        issues.append(f"{missing_alt} image(s) missing alt text")
        suggestions.append("Add descriptive alt text to all images for accessibility and image SEO")

    # --- Thin content ---
    word_count = len(md.split()) if md else 0
    if word_count < 50 and category == "Core":
        issues.append(f"Very thin content ({word_count} words)")
        suggestions.append("Expand page content to 300+ words with relevant, useful information")
        priority = "High"
    elif word_count < 150 and category == "Core":
        issues.append(f"Thin content ({word_count} words)")
        suggestions.append("Add more substantive content targeting relevant search queries")

    # --- URL issues ---
    parsed = urlparse(url)
    clean_path = parsed.path.replace("https://", "").replace("http://", "")
    if "//" in clean_path:
        issues.append("Double-slash in URL path")
        suggestions.append(f"301 redirect to {fix_path_slashes(url)}")
        priority = "High"

    if url.startswith("http://"):
        issues.append("HTTP (not HTTPS)")
        suggestions.append("Redirect HTTP to HTTPS")
        priority = "High"

    if "tutition" in url:
        issues.append("Typo in URL: 'tutition' should be 'tuition'")
        suggestions.append("Create /tuition-and-fees and 301 redirect from /tutition-and-fees")
        priority = "High"

    # --- Search/pagination pages ---
    if "search" in url:
        issues.append("Search/pagination page is indexable")
        suggestions.append("Add <meta name='robots' content='noindex,follow'> to prevent index bloat")
        priority = "Medium"

    # --- 404 ---
    if status == 404:
        issues.append("Page returns 404")
        suggestions.append("Set up 301 redirect to the closest current equivalent page")
        priority = "High"

    if not issues:
        issues.append("No issues found")
        priority = "None"

    return {
        "issues": "\n".join(issues),
        "suggestions": "\n".join(suggestions),
        "priority": priority,
        "category": category,
        "title": title or "",
        "meta_desc": desc,
        "meta_desc_len": desc_len,
        "title_len": t_len,
        "h1_count": len(h1s),
        "has_canonical": "Yes" if canon else "No",
        "schema_types": ", ".join(schema_types) if schema_types else "None",
        "word_count": word_count,
        "img_count": len(imgs),
        "img_missing_alt": missing_alt,
        "issue_count": len(issues) if issues != ["No issues found"] else 0,
    }


def build_spreadsheet(db_path: Path, output_path: Path):
    conn = sqlite3.connect(str(db_path))

    pages = conn.execute(
        "SELECT url, status_code, title, raw_html, markdown FROM pages ORDER BY url"
    ).fetchall()

    print(f"Analyzing {len(pages)} pages...")
    results = []
    for url, status, title, html, md in pages:
        if not html:
            continue
        info = analyze_page(url, status, title or "", html, md or "")
        info["url"] = url
        info["status"] = status
        results.append(info)

    # Sort: Critical first, then High, Medium, Low, None
    priority_order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "None": 4}
    results.sort(key=lambda r: (priority_order.get(r["priority"], 5), r["url"]))

    wb = Workbook()

    # ── Sheet 1: All Pages ──
    ws = wb.active
    ws.title = "All Pages"

    headers = [
        "Priority", "Category", "URL", "Page Title", "Issues Found",
        "Suggested Fixes", "Status", "Title Length", "Meta Description",
        "Meta Desc Length", "H1 Count", "Has Canonical", "Schema Types",
        "Word Count", "Images", "Images Missing Alt",
    ]
    for col, h in enumerate(headers, 1):
        ws.cell(row=1, column=col, value=h)

    priority_fills = {
        "Critical": CRITICAL_FILL,
        "High": PatternFill("solid", fgColor="FCE4EC"),
        "Medium": WARNING_FILL,
        "Low": PatternFill("solid", fgColor="E3F2FD"),
        "None": GOOD_FILL,
    }

    for row_idx, r in enumerate(results, 2):
        ws.cell(row=row_idx, column=1, value=r["priority"])
        ws.cell(row=row_idx, column=2, value=r["category"])
        cell = ws.cell(row=row_idx, column=3, value=r["url"])
        cell.font = LINK_FONT
        cell.hyperlink = r["url"]
        ws.cell(row=row_idx, column=4, value=r["title"])
        ws.cell(row=row_idx, column=5, value=r["issues"])
        ws.cell(row=row_idx, column=6, value=r["suggestions"])
        ws.cell(row=row_idx, column=7, value=r["status"])
        ws.cell(row=row_idx, column=8, value=r["title_len"])
        ws.cell(row=row_idx, column=9, value=r["meta_desc"])
        ws.cell(row=row_idx, column=10, value=r["meta_desc_len"])
        ws.cell(row=row_idx, column=11, value=r["h1_count"])
        ws.cell(row=row_idx, column=12, value=r["has_canonical"])
        ws.cell(row=row_idx, column=13, value=r["schema_types"])
        ws.cell(row=row_idx, column=14, value=r["word_count"])
        ws.cell(row=row_idx, column=15, value=r["img_count"])
        ws.cell(row=row_idx, column=16, value=r["img_missing_alt"])

        fill = priority_fills.get(r["priority"])
        if fill:
            ws.cell(row=row_idx, column=1).fill = fill

    style_header(ws, len(headers))
    style_body(ws, len(results) + 1, len(headers))
    set_col_widths(ws, {
        1: 12, 2: 10, 3: 55, 4: 40, 5: 45, 6: 55, 7: 8,
        8: 10, 9: 45, 10: 12, 11: 8, 12: 12, 13: 25,
        14: 10, 15: 8, 16: 14,
    })

    # ── Sheet 2: Critical & High Only ──
    ws2 = wb.create_sheet("Priority Fixes")
    headers2 = ["Priority", "Category", "URL", "Page Title", "Issues Found", "Suggested Fixes"]
    for col, h in enumerate(headers2, 1):
        ws2.cell(row=1, column=col, value=h)

    row_idx = 2
    for r in results:
        if r["priority"] not in ("Critical", "High"):
            continue
        ws2.cell(row=row_idx, column=1, value=r["priority"])
        ws2.cell(row=row_idx, column=2, value=r["category"])
        cell = ws2.cell(row=row_idx, column=3, value=r["url"])
        cell.font = LINK_FONT
        cell.hyperlink = r["url"]
        ws2.cell(row=row_idx, column=4, value=r["title"])
        ws2.cell(row=row_idx, column=5, value=r["issues"])
        ws2.cell(row=row_idx, column=6, value=r["suggestions"])

        fill = priority_fills.get(r["priority"])
        if fill:
            ws2.cell(row=row_idx, column=1).fill = fill
        row_idx += 1

    style_header(ws2, len(headers2))
    style_body(ws2, row_idx - 1, len(headers2))
    set_col_widths(ws2, {1: 12, 2: 10, 3: 55, 4: 40, 5: 45, 6: 55})

    # ── Sheet 3: Missing Content ──
    ws3 = wb.create_sheet("Missing Content")
    headers3 = ["Content Type", "Priority", "Target Keywords", "Suggested URL", "Notes"]
    for col, h in enumerate(headers3, 1):
        ws3.cell(row=1, column=col, value=h)

    missing_content = [
        [
            "Montessori vs Traditional Education",
            "High",
            "montessori vs traditional, montessori method, montessori benefits",
            "/montessori-vs-traditional",
            "Comparison page targeting top-of-funnel queries. Include table comparing methods, daily routines, and outcomes.",
        ],
        [
            "Why Choose Private School",
            "High",
            "private school jersey city, private school benefits, private vs public school NJ",
            "/why-private-school",
            "'Private school' has ZERO mentions on the site. Critical gap for parents comparing options.",
        ],
        [
            "Financial Aid & Scholarships",
            "High",
            "financial aid montessori, scholarship jersey city school, tuition assistance",
            "/financial-aid",
            "Currently only 1 page mentions financial aid. Parents need clarity on affordability.",
        ],
        [
            "FAQ Page",
            "High",
            "hudson montessori faq, montessori school questions, jersey city school faq",
            "/faq",
            "Create with FAQPage schema. Cover: ages, tuition, hours, admissions process, student-teacher ratio, accreditation.",
        ],
        [
            "Accreditation & Credentials",
            "Medium",
            "montessori accreditation nj, accredited montessori school jersey city",
            "/accreditation",
            "Only 3 pages mention accreditation. Dedicated page with badges/logos builds trust.",
        ],
        [
            "Student-Teacher Ratio & Class Sizes",
            "Medium",
            "class size montessori, student teacher ratio private school nj",
            "(add to /programs or /what-makes-us-unique)",
            "Key decision factor for parents. Add structured data table.",
        ],
        [
            "Alumni Outcomes & High School Placements",
            "Medium",
            "montessori alumni, montessori high school outcomes, montessori graduates",
            "/alumni-outcomes",
            "Proof of results. List high schools graduates attend, any notable outcomes.",
        ],
        [
            "Daily Schedule / A Typical Day",
            "Medium",
            "montessori daily schedule, typical day montessori school",
            "/typical-day",
            "Parents want to visualize what their child's day looks like. Include by age group.",
        ],
        [
            "Safety & Security",
            "Medium",
            "school safety jersey city, private school security",
            "/safety",
            "Post-pandemic, parents prioritize this. Cover protocols, building security, health policies.",
        ],
        [
            "Diversity & Inclusion Statement",
            "Medium",
            "diversity private school, inclusive education jersey city",
            "/diversity-inclusion",
            "Only 13 pages mention diversity. Values-driven parents actively look for this.",
        ],
        [
            "Early Childhood Education Guide",
            "Low",
            "early childhood education jersey city, preschool vs montessori",
            "/early-childhood-education",
            "Only 4 pages mention 'early childhood'. Educational content for top-of-funnel discovery.",
        ],
        [
            "Child Development Resources",
            "Low",
            "child development montessori, toddler milestones, kindergarten readiness",
            "/child-development",
            "Only 1 page mentions this. Thought-leadership content builds authority.",
        ],
    ]

    for row_idx, row_data in enumerate(missing_content, 2):
        for col, val in enumerate(row_data, 1):
            ws3.cell(row=row_idx, column=col, value=val)
        p = row_data[1]
        fill = priority_fills.get(p)
        if fill:
            ws3.cell(row=row_idx, column=2).fill = fill

    style_header(ws3, len(headers3))
    style_body(ws3, len(missing_content) + 1, len(headers3))
    set_col_widths(ws3, {1: 35, 2: 12, 3: 50, 4: 35, 5: 65})

    # ── Sheet 4: Schema Recommendations ──
    ws4 = wb.create_sheet("Schema Recommendations")
    headers4 = ["Page / Scope", "Schema Type", "Priority", "Fields to Include", "Notes"]
    for col, h in enumerate(headers4, 1):
        ws4.cell(row=1, column=col, value=h)

    schema_recs = [
        [
            "Homepage",
            "EducationalOrganization",
            "Critical",
            "name, url, logo, description, address, telephone, email, foundingDate, numberOfStudents, areaServed",
            "This is the #1 AEO gap. Tells Google/AI this is a school.",
        ],
        [
            "Homepage",
            "LocalBusiness (or School)",
            "Critical",
            "name, address, geo, telephone, openingHours, priceRange, image, aggregateRating",
            "Enables local pack/map results for 'montessori school near me' queries.",
        ],
        [
            "/faq (new page)",
            "FAQPage",
            "High",
            "mainEntity: array of Question + acceptedAnswer pairs",
            "Enables FAQ rich results in SERPs. Cover top 8-10 parent questions.",
        ],
        [
            "All pages",
            "BreadcrumbList",
            "Medium",
            "itemListElement with position, name, item (URL)",
            "Improves sitelinks display and helps search engines understand site hierarchy.",
        ],
        [
            "/open-house, /maker-faire, /year-end-celebration",
            "Event",
            "Medium",
            "name, startDate, endDate, location, description, organizer, eventStatus",
            "Enables event rich results. Especially valuable for open houses.",
        ],
        [
            "Program pages (/toddler, /primary, etc.)",
            "Course",
            "Low",
            "name, description, provider, educationalLevel, occupationalCategory",
            "Describes each program level with structured data for AI extraction.",
        ],
        [
            "/parent-testimonials",
            "Review + AggregateRating",
            "Low",
            "author, reviewBody, reviewRating, aggregateRating (ratingValue, reviewCount)",
            "Star ratings in search results increase click-through rate.",
        ],
    ]

    for row_idx, row_data in enumerate(schema_recs, 2):
        for col, val in enumerate(row_data, 1):
            ws4.cell(row=row_idx, column=col, value=val)
        p = row_data[2]
        fill = priority_fills.get(p)
        if fill:
            ws4.cell(row=row_idx, column=3).fill = fill

    style_header(ws4, len(headers4))
    style_body(ws4, len(schema_recs) + 1, len(headers4))
    set_col_widths(ws4, {1: 40, 2: 25, 3: 12, 4: 60, 5: 55})

    # ── Sheet 5: Summary Stats ──
    ws5 = wb.create_sheet("Summary")
    headers5 = ["Metric", "Value"]
    for col, h in enumerate(headers5, 1):
        ws5.cell(row=1, column=col, value=h)

    priority_counts = Counter(r["priority"] for r in results)
    category_counts = Counter(r["category"] for r in results)
    total_issues = sum(r["issue_count"] for r in results)

    stats = [
        ["Total pages analyzed", len(results)],
        ["Total issues found", total_issues],
        ["", ""],
        ["Priority Breakdown", ""],
        ["  Critical", priority_counts.get("Critical", 0)],
        ["  High", priority_counts.get("High", 0)],
        ["  Medium", priority_counts.get("Medium", 0)],
        ["  Low", priority_counts.get("Low", 0)],
        ["  No issues", priority_counts.get("None", 0)],
        ["", ""],
        ["Page Categories", ""],
        ["  Core pages", category_counts.get("Core", 0)],
        ["  Blog posts", category_counts.get("Blog", 0)],
        ["  Search/pagination", category_counts.get("Search", 0)],
        ["", ""],
        ["Common Issues", ""],
        ["  Pages missing meta description", sum(1 for r in results if "Missing meta description" in r["issues"])],
        ["  Pages missing H1", sum(1 for r in results if "Missing H1" in r["issues"])],
        ["  Pages with no structured data", sum(1 for r in results if "No structured data" in r["issues"])],
        ["  Pages with missing image alt text", sum(1 for r in results if "missing alt text" in r["issues"])],
        ["  Pages with thin content", sum(1 for r in results if "thin content" in r["issues"].lower())],
        ["  Pages returning 404", sum(1 for r in results if r["status"] == 404)],
    ]

    for row_idx, (metric, value) in enumerate(stats, 2):
        ws5.cell(row=row_idx, column=1, value=metric)
        ws5.cell(row=row_idx, column=2, value=value)
        if metric and not metric.startswith("  "):
            ws5.cell(row=row_idx, column=1).font = BOLD_FONT

    style_header(ws5, 2)
    style_body(ws5, len(stats) + 1, 2)
    set_col_widths(ws5, {1: 40, 2: 15})

    # ── Save ──
    wb.save(str(output_path))
    conn.close()

    print(f"Spreadsheet written to {output_path}")
    print(f"  {len(results)} pages analyzed")
    print(f"  {total_issues} total issues found")
    print(f"  Critical: {priority_counts.get('Critical', 0)}, "
          f"High: {priority_counts.get('High', 0)}, "
          f"Medium: {priority_counts.get('Medium', 0)}, "
          f"Low: {priority_counts.get('Low', 0)}, "
          f"Clean: {priority_counts.get('None', 0)}")


if __name__ == "__main__":
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DB_PATH
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else OUTPUT

    if not db.exists():
        print(f"Database not found: {db}")
        sys.exit(1)

    build_spreadsheet(db, out)
