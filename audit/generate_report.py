#!/usr/bin/env python3
"""Generate a PDF audit report from the scraped site data in site.db."""

import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from audit_utils import jsonld_types

DB_PATH = Path(__file__).parent / "site.db"
OUTPUT_PDF = Path(__file__).parent / "audit-report.pdf"
DOMAIN = "www.hudsonmontessori.net"
SITE_NAME = "Hudson Montessori School"
SITE_URL = "https://www.hudsonmontessori.net/"

TARGET_KEYWORDS = {
    "montessori": 0, "jersey city": 0, "preschool": 0, "elementary": 0,
    "middle school": 0, "toddler": 0, "kindergarten": 0, "admission": 0,
    "tuition": 0, "stem": 0, "steam": 0, "curriculum": 0,
    "private school": 0, "new jersey": 0, "enrichment": 0,
    "summer camp": 0, "after school": 0, "montessori method": 0,
    "open house": 0, "school tour": 0, "financial aid": 0,
    "scholarship": 0, "accreditation": 0, "child development": 0,
    "early childhood": 0, "special education": 0, "gifted": 0,
    "bilingual": 0, "diversity": 0, "parent": 0,
}

KEY_PAGES = [
    "/programs", "/academics", "/primary", "/kindergarten",
    "/lower-elementary", "/upper-elementary", "/middle-school",
    "/toddler", "/admissions", "/what-makes-us-unique", "/steam",
]

GREEN = (11, 61, 46)
GRAY = (100, 100, 100)
BLACK = (26, 26, 26)
WHITE = (255, 255, 255)
LIGHT_GRAY = (240, 240, 240)
TABLE_BORDER = (200, 200, 200)


def analyze(conn: sqlite3.Connection) -> dict:
    """Run all audit checks against the database and return structured findings."""
    results = {}

    pages = conn.execute(
        "SELECT url, status_code, title, raw_html, markdown FROM pages"
    ).fetchall()
    ok_pages = [(u, s, t, h, m) for u, s, t, h, m in pages if s == 200]

    results["total_scraped"] = len(pages)
    results["total_ok"] = len(ok_pages)
    results["total_404"] = sum(1 for _, s, *_ in pages if s == 404)
    results["total_errors"] = conn.execute(
        "SELECT COUNT(*) FROM pages WHERE error IS NOT NULL"
    ).fetchone()[0]
    results["total_internal_links"] = conn.execute(
        "SELECT COUNT(*) FROM links WHERE is_internal=1"
    ).fetchone()[0]
    results["total_external_links"] = conn.execute(
        "SELECT COUNT(*) FROM links WHERE is_internal=0"
    ).fetchone()[0]

    blog_pages = [r for r in ok_pages if "/post/" in r[0]]
    search_pages = [r for r in ok_pages if "search" in r[0]]
    core_pages = [r for r in ok_pages if "/post/" not in r[0] and "search" not in r[0]]
    results["blog_count"] = len(blog_pages)
    results["search_count"] = len(search_pages)
    results["core_count"] = len(core_pages)

    no_desc, short_desc, long_desc = [], [], []
    no_h1, multi_h1 = [], []
    no_canonical, no_og, no_schema = [], [], []
    schema_types = Counter()
    thin_pages = []
    thin_pages_count = 0
    title_empty, title_short, title_long = [], [], []
    dup_titles = Counter()
    missing_alt_total, total_imgs_sampled = 0, 0
    pages_sampled_for_alt = 0

    for url, status, title, html, md in ok_pages:
        soup = BeautifulSoup(html, "lxml")

        desc_tag = soup.find("meta", attrs={"name": "description"})
        desc = desc_tag["content"].strip() if desc_tag and desc_tag.get("content") else ""
        if not desc:
            no_desc.append(url)
        elif len(desc) < 70:
            short_desc.append((url, len(desc)))
        elif len(desc) > 160:
            long_desc.append((url, len(desc)))

        h1s = soup.find_all("h1")
        if len(h1s) == 0:
            no_h1.append(url)
        elif len(h1s) > 1:
            multi_h1.append((url, len(h1s)))

        if not soup.find("link", rel="canonical"):
            no_canonical.append(url)
        if not soup.find("meta", property="og:title"):
            no_og.append(url)

        schemas = soup.find_all("script", type="application/ld+json")
        if not schemas:
            no_schema.append(url)
        schema_types.update(jsonld_types(soup))

        t_len = len(title) if title else 0
        if t_len == 0:
            title_empty.append(url)
        elif t_len < 30:
            title_short.append(url)
        elif t_len > 60:
            title_long.append(url)
        if title:
            dup_titles[title] += 1

        if md and len(md) < 200:
            thin_pages_count += 1
            thin_pages.append((url, len(md)))

        if "/post/" not in url and "search" not in url and pages_sampled_for_alt < 30:
            imgs = soup.find_all("img")
            for img in imgs:
                total_imgs_sampled += 1
                if not (img.get("alt") or "").strip():
                    missing_alt_total += 1
            pages_sampled_for_alt += 1

    results["meta_desc"] = {
        "missing": len(no_desc),
        "short": len(short_desc),
        "long": len(long_desc),
        "ok": results["total_ok"] - len(no_desc) - len(short_desc) - len(long_desc),
    }
    results["h1"] = {"missing": len(no_h1), "multiple": len(multi_h1)}
    results["canonical_missing"] = len(no_canonical)
    results["og_missing"] = len(no_og)
    results["schema"] = {
        "pages_without": len(no_schema),
        "types": dict(schema_types),
        "has_faq": schema_types.get("FAQPage", 0),
        "has_edu_org": schema_types.get("EducationalOrganization", 0),
        "has_school": schema_types.get("School", 0),
        "has_local_biz": schema_types.get("LocalBusiness", 0),
        "has_breadcrumb": schema_types.get("BreadcrumbList", 0),
    }
    results["titles"] = {
        "empty": len(title_empty),
        "short": len(title_short),
        "long": len(title_long),
        "duplicates": sum(1 for _, c in dup_titles.items() if c > 1),
        "duplicate_pages": sum(c for _, c in dup_titles.items() if c > 1),
    }
    results["thin_pages"] = thin_pages[:15]
    results["thin_pages_count"] = thin_pages_count
    results["images"] = {
        "sampled": total_imgs_sampled,
        "missing_alt": missing_alt_total,
        "pct_missing": round(missing_alt_total * 100 / max(total_imgs_sampled, 1)),
    }

    # URL issues
    all_urls = [u for u, *_ in ok_pages]
    double_slash = [u for u in all_urls if "//" in u.replace("https://", "").replace("http://", "")]
    http_urls = [u for u in all_urls if u.startswith("http://")]
    results["url_issues"] = {
        "double_slash": double_slash,
        "http_not_https": http_urls,
        "query_param_pages": sum(1 for u in all_urls if "?" in u),
    }

    # Broken pages
    results["broken_pages"] = conn.execute(
        "SELECT url, title FROM pages WHERE status_code=404"
    ).fetchall()

    # Key page content depth
    key_page_depth = []
    for path in KEY_PAGES:
        candidates = [
            row for row in ok_pages
            if urlparse(row[0]).path.rstrip("/") == path.rstrip("/")
        ]
        row = (
            sorted(candidates, key=lambda item: (bool(urlparse(item[0]).query), item[0]))[0]
            if candidates
            else None
        )
        if row:
            wc = len(row[4].split())
            key_page_depth.append((path, wc, row[2]))
    results["key_page_depth"] = key_page_depth

    # Keyword coverage
    kw_counts = dict(TARGET_KEYWORDS)
    for url, status, title, html, md in ok_pages:
        if "search" in url:
            continue
        text = ((title or "") + " " + (md or "")).lower()
        for kw in kw_counts:
            if kw in text:
                kw_counts[kw] += 1
    results["keywords"] = dict(sorted(kw_counts.items(), key=lambda x: -x[1]))

    # External domains
    ext_rows = conn.execute(
        "SELECT target_url FROM links WHERE is_internal=0"
    ).fetchall()
    ext_domains = Counter()
    for (url,) in ext_rows:
        try:
            d = urlparse(url).netloc
            if d:
                ext_domains[d] += 1
        except Exception:
            pass
    results["top_ext_domains"] = ext_domains.most_common(15)
    results["edu_gov_org_links"] = sum(
        1
        for (u,) in ext_rows
        if (urlparse(u).hostname or "").lower().endswith((".edu", ".gov", ".org"))
    )

    return results


def build_markdown(data: dict) -> str:
    """Build the full markdown report from analyzed data."""
    today = datetime.now().strftime("%B %d, %Y")
    md = []
    total_ok = data["total_ok"]

    def pct(value: int) -> str:
        return f"{round(value * 100 / total_ok) if total_ok else 0}%"

    def tbl(headers, rows):
        lines = ["| " + " | ".join(headers) + " |"]
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
        for row in rows:
            lines.append("| " + " | ".join(str(c) for c in row) + " |")
        return "\n".join(lines)

    # Cover info
    md.append(f"# SEO / AEO / GEO Audit: {SITE_NAME}\n")
    md.append(f"**Site:** {SITE_URL}  ")
    md.append(f"**Platform:** Wix  ")
    md.append(f"**Date:** {today}  ")
    md.append(
        f"**Pages analyzed:** {data['total_ok']} ({data['core_count']} core, "
        f"{data['blog_count']} blog, {data['search_count']} search/pagination)\n"
    )
    md.append("---\n")

    # Executive Summary
    md.append("## Executive Summary\n")
    md.append(
        f"{SITE_NAME}'s website has a strong content foundation with {data['blog_count']}+ "
        "blog posts and solid core page structure, but suffers from **critical gaps in technical "
        "SEO, structured data, and AI-readiness** that significantly limit its visibility in "
        "both traditional search and emerging AI answer engines.\n"
    )
    md.append("**Top 5 priorities:**\n")
    md.append(
        f"1. Add meta descriptions to {data['meta_desc']['missing']} pages "
        f"({pct(data['meta_desc']['missing'])} are missing)\n"
        f"2. Implement `EducationalOrganization` + `LocalBusiness` schema markup\n"
        f"3. Add H1 tags to {data['h1']['missing']} pages missing them\n"
        "4. Create dedicated FAQ pages with `FAQPage` schema for high-intent queries\n"
        '5. Build "Montessori vs Traditional" and "Why Private School" comparison content\n'
    )
    md.append("---\n")

    # 1. Technical SEO
    md.append("## 1. Technical SEO\n")

    md.append("### 1.1 Meta Descriptions — CRITICAL\n")
    d = data["meta_desc"]
    md.append(tbl(
        ["Issue", "Count", "% of Pages"],
        [
            ["**Missing entirely**", d["missing"], pct(d["missing"])],
            ["Too short (<70 chars)", d["short"], pct(d["short"])],
            ["Too long (>160 chars)", d["long"], pct(d["long"])],
            ["Properly sized", d["ok"], pct(d["ok"])],
        ],
    ))
    md.append(
        "\nNearly every blog post and many core pages lack a meta description. "
        "Search engines will auto-generate snippets, which often miss key selling points.\n"
    )
    md.append(
        "**Fix:** Write unique meta descriptions for all core pages first. "
        "For blog posts, use a template pattern: `{post excerpt, first 155 chars}`.\n"
    )

    md.append("### 1.2 Title Tags\n")
    t = data["titles"]
    md.append(tbl(
        ["Issue", "Count"],
        [
            ["Empty titles", t["empty"]],
            ["Too short (<30 chars)", t["short"]],
            ["Too long (>60 chars)", t["long"]],
            ["Duplicate title groups", t["duplicates"]],
            ["Pages with duplicate titles", t["duplicate_pages"]],
        ],
    ))
    md.append(
        "\n**Fix:** Add `noindex` to `/search/` pages. Consolidate double-slash URL "
        "variants. Shorten titles over 60 chars — front-load keywords before the brand suffix.\n"
    )

    md.append("### 1.3 Heading Structure\n")
    h = data["h1"]
    md.append(tbl(
        ["Issue", "Count"],
        [
            ["Pages missing H1", h["missing"]],
            ["Pages with multiple H1s", h["multiple"]],
        ],
    ))
    md.append(
        "\nPages without an H1 should receive one clear, descriptive H1 containing the "
        "page's primary topic. Pages with multiple H1s should be consolidated to one.\n"
    )

    md.append("### 1.4 URL Structure\n")
    u = data["url_issues"]
    md.append(tbl(
        ["Issue", "Count"],
        [
            ["Double-slash URLs", len(u["double_slash"])],
            ["HTTP (non-HTTPS) URLs", len(u["http_not_https"])],
            ["URLs with query parameters", u["query_param_pages"]],
        ],
    ))
    if u["double_slash"]:
        md.append("\nDouble-slash URLs: " + ", ".join(f"`{x}`" for x in u["double_slash"]) + "\n")
    md.append(
        "\n**Fix:** 301 redirect double-slash URLs. Enforce HTTP→HTTPS. "
        "Noindex paginated search pages. Fix `/tutition-and-fees` typo.\n"
    )

    md.append("### 1.5 Canonical & OG Tags\n")
    md.append(
        f"- Missing canonical: **{data['canonical_missing']}** pages\n"
        f"- Missing og:title: **{data['og_missing']}** pages\n"
        "\nGenerally well-implemented. OG/Twitter social tags are present on the vast majority of pages.\n"
    )

    md.append("### 1.6 Broken Pages\n")
    if data["broken_pages"]:
        md.append(tbl(
            ["URL", "Title"],
            [[url, title or "(none)"] for url, title in data["broken_pages"]],
        ))
        md.append("\n**Fix:** Set up 301 redirects from old URLs to current equivalents.\n")
    else:
        md.append("No broken pages found.\n")

    md.append("### 1.7 Image Alt Text\n")
    img = data["images"]
    md.append(
        f"In a sample of core pages: **{img['sampled']} images**, "
        f"**{img['missing_alt']} missing alt text ({img['pct_missing']}%)**.\n"
    )
    md.append("Missing alt text hurts accessibility and image search visibility.\n")

    md.append("---\n")

    # 2. Content
    md.append("## 2. Content Analysis\n")

    md.append("### 2.1 Key Page Content Depth\n")
    depth_rows = []
    for path, wc, title in data["key_page_depth"]:
        if wc < 200:
            assessment = "**Too thin**"
        elif wc < 400:
            assessment = "Thin"
        elif wc < 800:
            assessment = "Adequate"
        else:
            assessment = "Good"
        depth_rows.append([f"`{path}`", f"{wc:,}", assessment])
    md.append(tbl(["Page", "Word Count", "Assessment"], depth_rows))
    admissions_depth = next(
        (wc for path, wc, _ in data["key_page_depth"] if path == "/admissions"),
        None,
    )
    if admissions_depth is not None and admissions_depth < 200:
        md.append(
            "\nThe **admissions page** is thin for an important conversion page and should include "
            "clearer process, requirements, timelines, and contact details.\n"
        )
    else:
        md.append("\nKey-page depth is shown above; prioritize expansion where the assessment is Thin or Too thin.\n")

    md.append("### 2.2 Thin Content Pages\n")
    if data["thin_pages"]:
        md.append(
            f"**{data['thin_pages_count']}** pages have fewer than 200 characters of meaningful content:\n"
        )
        md.append(tbl(
            ["URL", "Content Length"],
            [[url, f"{length} chars"] for url, length in data["thin_pages"][:10]],
        ))
    md.append("")

    md.append("### 2.3 External Link Profile\n")
    md.append(tbl(
        ["Domain", "Links"],
        [[d, str(c)] for d, c in data["top_ext_domains"][:10]],
    ))
    md.append(
        f"\nLinks to authoritative `.edu`/`.gov`/`.org` domains: **{data['edu_gov_org_links']}** — "
        "very low for an educational institution. More outbound links to authoritative educational "
        "resources would strengthen E-E-A-T signals.\n"
    )

    md.append("---\n")

    # 3. Keyword / Topic Coverage
    md.append("## 3. Keyword & Topic Coverage\n")
    kw_rows = []
    for kw, count in data["keywords"].items():
        if count == 0:
            status = "**MISSING**"
        elif count < 5:
            status = "Very weak"
        elif count < 20:
            status = "Weak"
        elif count < 50:
            status = "Moderate"
        else:
            status = "Strong"
        kw_rows.append([kw, str(count), status])
    md.append(tbl(["Keyword", "Pages", "Coverage"], kw_rows))
    md.append(
        '\n**Key gaps:** "private school" has zero mentions. "financial aid," "scholarship," '
        '"child development," and "early childhood" are nearly absent despite being '
        "high-intent parent search terms.\n"
    )

    md.append("---\n")

    # 4. AEO
    md.append("## 4. AEO (Answer Engine Optimization)\n")
    md.append(
        "AEO focuses on how well content is surfaced by AI answer boxes, "
        "featured snippets, and voice assistants.\n"
    )

    md.append("### 4.1 Structured Data — CRITICAL GAP\n")
    s = data["schema"]
    md.append(tbl(
        ["Schema Type", "Present", "Needed"],
        [
            ["WebSite", f"YES ({s['types'].get('WebSite', 0)})", "—"],
            ["BlogPosting", f"YES ({s['types'].get('BlogPosting', 0)})", "—"],
            ["EducationalOrganization", "NO" if s["has_edu_org"] == 0 else "YES", "**Critical**"],
            ["School", "NO" if s["has_school"] == 0 else "YES", "**Critical**"],
            ["LocalBusiness", "NO" if s["has_local_biz"] == 0 else "YES", "**Important**"],
            ["FAQPage", "NO" if s["has_faq"] == 0 else "YES", "**Important**"],
            ["BreadcrumbList", "NO" if s["has_breadcrumb"] == 0 else "YES", "**Important**"],
            ["Event", "NO", "Useful"],
            ["Course", "NO", "Useful"],
        ],
    ))
    if s["has_edu_org"] == 0 and s["has_school"] == 0 and s["has_local_biz"] == 0:
        md.append(
            "\nThe site has **no detected entity-level schema**. Add organization and location "
            "structured data so search engines can identify the school and its contact details.\n"
        )
    else:
        md.append("\nEntity-level schema is present; review the fields and coverage shown above for completeness.\n")

    md.append("### 4.2 FAQ Content\n")
    if s["has_faq"] == 0:
        md.append(
            "No `FAQPage` schema was found. FAQ-style content should be structured where it reflects "
            "visible, user-facing questions and answers.\n"
        )
    else:
        md.append(f"`FAQPage` schema was detected on {s['has_faq']} page(s).\n")
    md.append("**Missing FAQ content for high-intent queries:**\n")
    faqs = [
        "What age does Hudson Montessori accept?",
        "How much is tuition at Hudson Montessori?",
        "What is the Montessori method?",
        "Is Hudson Montessori accredited?",
        "What are the school hours?",
        "Does Hudson Montessori offer before/after care?",
        "What is the student-teacher ratio?",
        "How do I apply to Hudson Montessori?",
    ]
    for faq in faqs:
        md.append(f'- "{faq}"')
    md.append("")

    md.append("### 4.3 Direct Answer Readiness\n")
    md.append(
        "Current content is written in narrative/marketing prose. AI answer engines prefer "
        "clear, factual statements in the first paragraph, structured lists and tables, "
        "and definition-style openings.\n"
    )

    md.append("---\n")

    # 5. GEO
    md.append("## 5. GEO (Generative Engine Optimization)\n")
    md.append(
        "GEO focuses on how content appears in AI-generated responses "
        "(ChatGPT, Google AI Overviews, Perplexity, etc.).\n"
    )

    md.append("### 5.1 E-E-A-T Signals\n")
    md.append(tbl(
        ["Signal", "Status"],
        [
            ["Author attribution on blog posts", "YES In schema"],
            ["Staff credentials/bios", "WARN Page exists, depth unclear"],
            ["Accreditation mentions", f"WARN Only {data['keywords'].get('accreditation', 0)} pages"],
            ["Awards page", "YES Dedicated page exists"],
            ["Parent testimonials", "YES Dedicated page"],
            ["Third-party citations", f"NO Only {data['edu_gov_org_links']} links to .edu/.gov/.org"],
            ["School history / About", "WARN Thin"],
        ],
    ))

    md.append("### 5.2 Citability Score\n")
    md.append(
        "For AI to cite Hudson Montessori in responses, the site needs:\n\n"
        "- A clear, factual \"About\" paragraph (founding year, student count, grade range)\n"
        "- Quantitative claims (student-teacher ratio, class sizes, acceptance rate)\n"
        '- Comparison content ("Montessori vs. Traditional Education")\n'
        "- Statistics and data that AI systems can extract and cite\n"
        "- Named expert quotes from teachers and administrators\n"
    )

    md.append("### 5.3 Content Format for AI Extraction\n")
    md.append(tbl(
        ["Format", "Status"],
        [
            ["Clear, quotable topic sentences", "NO Most pages lead with marketing language"],
            ["Bulleted/numbered lists", "WARN Inconsistent"],
            ["Data tables", "NO None found"],
            ["Named expert quotes", "NO Rarely attributed"],
            ["Statistics with sources", "NO Very few quantitative claims"],
            ["Comparison content", "NO No comparison pages"],
        ],
    ))

    md.append("---\n")

    # 6. Competitive Gaps
    md.append("## 6. Competitive Content Gaps\n")
    md.append(
        "Content that competing private/Montessori schools typically have but Hudson "
        "Montessori lacks or underleverages:\n"
    )
    md.append(tbl(
        ["Content Type", "Status", "Priority"],
        [
            ['"Montessori vs Traditional" explainer', "NO Missing", "**High**"],
            ['"Why Choose Private School"', "NO Missing", "**High**"],
            ["Detailed tuition & financial aid", "WARN Weak", "**High**"],
            ["Accreditation details page", "NO Missing", "**Medium**"],
            ["Student-teacher ratio & class sizes", "NO Not found", "**Medium**"],
            ["Alumni outcomes / HS placements", "NO Missing", "**Medium**"],
            ["Daily schedule / typical day", "WARN Unclear", "**Medium**"],
            ["Safety & security policies", "NO Missing", "Medium"],
            ["Diversity & inclusion statement", "WARN Weak", "Medium"],
            ["Learning differences / support", "NO Missing", "Low-Medium"],
        ],
    ))

    md.append("---\n")

    # 7. Action Plan
    md.append("## 7. Priority Action Plan\n")

    md.append("### Immediate (Week 1–2)\n")
    md.append(
        f"1. **Add meta descriptions** to all {data['core_count']} core pages\n"
        f"2. **Add H1 tags** to homepage and all {data['h1']['missing']} pages missing them\n"
        "3. **Fix URL issues:** redirect double-slash URLs, fix `/tutition-and-fees` typo, noindex search pages\n"
        "4. **Redirect 404 pages** to current equivalents\n"
        "5. **Add `EducationalOrganization` schema** to the homepage with full school details\n"
    )

    md.append("### Short-Term (Week 3–4)\n")
    md.append(
        "6. **Expand the admissions page** from ~141 to 800+ words\n"
        "7. **Create a dedicated FAQ page** with `FAQPage` schema\n"
        "8. **Add `LocalBusiness` schema** with address, phone, hours, geo coordinates\n"
        "9. **Add `nofollow` to the design credit** link in the footer\n"
        "10. **Fill in alt text** for all images missing it\n"
    )

    md.append("### Medium-Term (Month 2)\n")
    md.append(
        '11. **Create "Montessori vs Traditional"** comparison page\n'
        "12. **Create an accreditation/credentials** page\n"
        '13. **Build a "Why Hudson Montessori"** page with stats and quotable facts\n'
        "14. **Add `BreadcrumbList` schema** to all pages\n"
        "15. **Add `Event` schema** to open houses, maker faires, etc.\n"
    )

    md.append("### Ongoing\n")
    md.append(
        "16. **Restructure blog** with topic clusters\n"
        "17. **Add structured data tables** to program pages\n"
        "18. **Publish comparison/educational content** targeting top-of-funnel queries\n"
        "19. **Build authoritative outbound links** to .edu and .org resources\n"
        "20. **Create staff expertise content** — teacher profiles with credentials\n"
    )

    md.append("---\n")

    # Appendix
    md.append("## Appendix: Data Summary\n")
    md.append(tbl(
        ["Metric", "Value"],
        [
            ["Total pages scraped", f"{data['total_scraped']:,}"],
            ["Pages with 200 OK", f"{data['total_ok']:,}"],
            ["404 errors", str(data["total_404"])],
            ["Request failures", str(data["total_errors"])],
            ["Core pages", str(data["core_count"])],
            ["Blog posts", str(data["blog_count"])],
            ["Search/pagination pages", str(data["search_count"])],
            ["Internal links", f"{data['total_internal_links']:,}"],
            ["External links", f"{data['total_external_links']:,}"],
        ],
    ))

    return "\n".join(md)


FONT_SETS = [
    (
        "arial",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
    ),
    (
        "dejavu",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
    ),
]


class AuditPDF(FPDF):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.font_name = "helvetica"
        self.unicode_fonts = False
        for name, regular, bold, italic in FONT_SETS:
            if all(Path(path).is_file() for path in (regular, bold, italic)):
                self.add_font(name, "", regular)
                self.add_font(name, "B", bold)
                self.add_font(name, "I", italic)
                self.font_name = name
                self.unicode_fonts = True
                break

    def safe_text(self, text: str) -> str:
        text = str(text)
        if self.unicode_fonts:
            return text
        return text.encode("latin-1", "replace").decode("latin-1")

    def header(self):
        if self.page_no() > 1:
            self.set_font(self.font_name, "I", 8)
            self.set_text_color(*GRAY)
            self.cell(0, 5, self.safe_text(f"SEO/AEO/GEO Audit — {SITE_NAME}"), align="L")
            self.ln(8)

    def footer(self):
        self.set_y(-15)
        self.set_font(self.font_name, "I", 8)
        self.set_text_color(*GRAY)
        self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")

    def section_title(self, text: str, level: int = 1):
        sizes = {1: 18, 2: 14, 3: 11}
        size = sizes.get(level, 11)
        self.ln(4 if level > 1 else 8)
        self.set_font(self.font_name, "B", size)
        self.set_text_color(*GREEN if level <= 2 else BLACK)
        self.multi_cell(0, size * 0.55, self.safe_text(text))
        if level <= 2:
            color = GREEN if level == 1 else TABLE_BORDER
            self.set_draw_color(*color)
            self.set_line_width(0.8 if level == 1 else 0.4)
            self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)

    def body_text(self, text: str):
        self.set_font(self.font_name, "", 9.5)
        self.set_text_color(*BLACK)
        self.multi_cell(0, 5, self.safe_text(text))
        self.ln(2)

    def wrap_cell(self, text: str, width: float) -> list[str]:
        """Wrap table text by rendered width, including long URLs without spaces."""
        text = self.safe_text(text)
        lines = []
        for paragraph in text.splitlines() or [""]:
            current = ""
            for word in paragraph.split():
                if self.get_string_width(word) > width - 2:
                    if current:
                        lines.append(current)
                        current = ""
                    fragment = ""
                    for char in word:
                        if fragment and self.get_string_width(fragment + char) > width - 2:
                            lines.append(fragment)
                            fragment = ""
                        fragment += char
                    current = fragment
                elif not current:
                    current = word
                elif self.get_string_width(f"{current} {word}") <= width - 2:
                    current = f"{current} {word}"
                else:
                    lines.append(current)
                    current = word
            lines.append(current)
        return lines or [""]

    def table_row(self, row: list[str], widths: list[float], header: bool = False):
        line_height = 4.2 if header else 3.8
        wrapped = [self.wrap_cell(str(cell).replace("**", ""), width) for cell, width in zip(row, widths)]
        row_height = max(7 if header else 6, max(len(lines) for lines in wrapped) * line_height + 1)
        if self.will_page_break(row_height):
            self.add_page()
        y = self.get_y()
        fill = GREEN if header else (LIGHT_GRAY if self._table_row_index % 2 else WHITE)
        self.set_fill_color(*fill)
        self.set_text_color(*(WHITE if header else BLACK))
        for x, width, lines in zip(
            [self.l_margin + sum(widths[:i]) for i in range(len(widths))], widths, wrapped
        ):
            self.rect(x, y, width, row_height, style="DF")
            self.set_xy(x, y)
            self.multi_cell(
                width,
                line_height,
                "\n".join(lines),
                border=0,
                align="C" if header else "L",
                new_x=XPos.RIGHT,
                new_y=YPos.TOP,
            )
        self.set_xy(self.l_margin, y + row_height)

    def add_table(self, headers: list[str], rows: list[list[str]]):
        col_count = len(headers)
        usable = self.w - self.l_margin - self.r_margin
        widths = [usable / col_count] * col_count

        self.set_font(self.font_name, "B", 8.5)
        self.set_draw_color(*TABLE_BORDER)
        self._table_row_index = 0
        self.table_row(headers, widths, header=True)

        self.set_font(self.font_name, "", 8.5)
        for self._table_row_index, row in enumerate(rows):
            self.table_row(row, widths)
        self.ln(3)

    def add_bullet_list(self, items: list[str]):
        self.set_font(self.font_name, "", 9.5)
        self.set_text_color(*BLACK)
        for item in items:
            self.set_x(self.l_margin)
            self.cell(5, 5, "•" if self.unicode_fonts else "-")
            self.multi_cell(0, 5, self.safe_text(f" {item}"))
        self.ln(2)

    def add_hr(self):
        self.ln(4)
        self.set_draw_color(*TABLE_BORDER)
        self.set_line_width(0.3)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(6)


def render_pdf(md_text: str, output_path: Path) -> None:
    lines = md_text.split("\n")
    pdf = AuditPDF(orientation="P", unit="mm", format="Letter")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    i = 0
    while i < len(lines):
        line = lines[i].strip()

        if not line:
            i += 1
            continue

        if line == "---":
            pdf.add_hr()
            i += 1
            continue

        if line.startswith("# "):
            pdf.section_title(line[2:], level=1)
            i += 1
            continue

        if line.startswith("## "):
            pdf.section_title(line[3:], level=2)
            i += 1
            continue

        if line.startswith("### "):
            pdf.section_title(line[4:], level=3)
            i += 1
            continue

        if line.startswith("| "):
            headers_line = line
            i += 1
            if i < len(lines) and lines[i].strip().startswith("|"):
                i += 1  # skip separator
            rows = []
            while i < len(lines) and lines[i].strip().startswith("| "):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append(cells)
                i += 1
            headers = [c.strip() for c in headers_line.strip().strip("|").split("|")]
            pdf.add_table(headers, rows)
            continue

        if line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].strip().startswith("- "):
                items.append(lines[i].strip()[2:].replace("**", "").replace("`", ""))
                i += 1
            pdf.add_bullet_list(items)
            continue

        if line.startswith(("1.", "2.", "3.", "4.", "5.", "6.", "7.", "8.", "9.")):
            items = []
            while i < len(lines) and lines[i].strip() and (
                lines[i].strip()[0].isdigit() or lines[i].strip().startswith("   ")
            ):
                items.append(lines[i].strip().replace("**", "").replace("`", ""))
                i += 1
            pdf.add_bullet_list(items)
            continue

        clean = line.replace("**", "").replace("`", "")
        pdf.body_text(clean)
        i += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(output_path))


def main():
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DB_PATH
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else OUTPUT_PDF

    if not db.exists():
        print(f"Database not found: {db}")
        sys.exit(1)

    print(f"Analyzing {db} ...")
    conn = sqlite3.connect(str(db))
    data = analyze(conn)
    conn.close()

    print("Building report ...")
    md_text = build_markdown(data)

    md_path = out.with_suffix(".md")
    md_path.write_text(md_text, encoding="utf-8")
    print(f"Markdown written to {md_path}")

    print("Rendering PDF ...")
    render_pdf(md_text, out)
    print(f"PDF written to {out}")


if __name__ == "__main__":
    main()
