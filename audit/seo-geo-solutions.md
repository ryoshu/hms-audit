# SEO, AEO, and GEO Solution Plan

This document turns the audit findings into an implementation plan for Hudson Montessori School.

- **SEO** makes the site crawlable, indexable, technically sound, and discoverable.
- **AEO** (Answer Engine Optimization) makes pages easy to use in featured snippets, voice answers, and direct-answer results.
- **GEO** (Generative Engine Optimization) makes the school easy for AI systems to understand, verify, and cite.

The three areas overlap, but they should be implemented in that order: establish a reliable technical foundation, package answers clearly, then strengthen the evidence and authority behind those answers.

## Audit context

The full URL set contained 610 attempted pages. Only 87 returned usable `200` responses; 523 requests were recorded as soft `503` responses or network failures. The findings below are therefore directional until the site can be crawled successfully and consistently.

The most important existing asset is the FAQ page:

- `/frequently-asked-questions` contains approximately 3,456 words and many question-and-answer sections.
- It already covers ages, hours, extended care, tuition, ratios, admissions, Montessori education, and student life.
- The audit found no `FAQPage` schema, so the immediate fix is structured data and answer formatting—not creating a duplicate FAQ page.

## Phase 0: Make the audit trustworthy

Before measuring improvement, resolve the crawl reliability issue.

1. Ask the site owner or platform administrator whether the crawler can be allowlisted.
2. Confirm that the site permits a slow, respectful crawl of the public pages.
3. Run a complete crawl with stable `200`, `3xx`, `404`, and `5xx` observations.
4. Keep failed URLs in the database, but exclude them from content-quality scoring until they return usable HTML.

Without this step, improvements may be hidden by the current 523 failed requests.

## Phase 1: SEO foundation

### Canonicals, redirects, and indexability

- Enforce one canonical HTTPS host, preferably `https://www.hudsonmontessori.net/`.
- Redirect HTTP, naked-host, duplicate-slash, and obsolete URL variants to the final HTTPS URL.
- Review the six 404s found in the archived crawl and map each to the closest current page before redirecting. Do not redirect every old article to the homepage.
- Redirect or remove obsolete seasonal and campaign URLs when they no longer have a useful destination.
- Add `noindex,follow` to internal search and other low-value filtered pages if they are accessible to crawlers.
- Confirm the XML sitemap contains only preferred, indexable URLs that return `200`.

### Page-level metadata

For each core page:

- Add one descriptive H1.
- Add a unique title of approximately 30–60 characters.
- Add a unique meta description of approximately 120–155 characters.
- Add a self-referencing canonical URL.
- Add `og:title`, `og:description`, and an appropriate social image.
- Add descriptive image alt text where the image conveys information.

The homepage is especially important: it currently has no detected H1, despite having a strong title and meta description.

### Site entity schema

Add one consistent school entity with a stable `@id` across the site. Use only facts that are visible on the site or supported by authoritative documentation. Confirm official social URLs before adding `sameAs` values.

The entity should include, where verified:

- School name and canonical URL
- Address: 10 Regent Street, Jersey City, NJ 07302
- Telephone: 201-516-0700
- Admissions email
- Age and grade range
- Founder and relevant staff information
- School hours and extended-day details
- Official logo and image URLs

Use [faq-schema-example.json](./faq-schema-example.json) as the formatting model for JSON-LD. The school entity itself belongs on the homepage or in the site's global SEO/custom-code area, depending on the CMS.

## Phase 2: AEO implementation

### 1. Add FAQPage schema to the existing FAQ page

Place `FAQPage` JSON-LD on `/frequently-asked-questions` only. Each `Question` and `Answer` must match visible page content exactly. Do not put invisible, keyword-stuffed, or substantially different answers in the schema.

The repository includes a small starting example at [faq-schema-example.json](./faq-schema-example.json). Expand it only after the corresponding questions and answers are confirmed on the live page.

### Other schema examples for Wix

The repository also includes Wix-oriented templates in [schema-examples](./schema-examples/README.md):

- `school-entity-homepage.json` for the school/location entity and official profiles
- `breadcrumb-page.json` for the visible page hierarchy
- `event-open-house.json` for open houses and other scheduled events
- `course-program.json` for distinct program pages
- `article-blog-posting.json` and `author-profile.json` for named authors, credentials, and publication dates
- `review-testimonial.json` for attributable testimonials, without an invented aggregate rating

Use only the template appropriate to the page. Replace bracketed values from Wix content, keep the stable school `@id` consistent, and remove properties that cannot be verified. The templates and placement guidance are in [schema-examples/README.md](./schema-examples/README.md).

### 2. Turn important pages into direct-answer resources

Add a concise factual answer near the beginning of each page, followed by supporting details:

| Page | Direct-answer content |
| --- | --- |
| Homepage | What the school is, where it is, and the age/grade range served |
| Admissions | Who can apply, admissions steps, tour process, and contact path |
| Tuition & Fees | Current tuition table, fees, payment timing, and financial-aid explanation |
| What Makes Us Unique | Montessori model, STEAM program, class-size/ratio facts, and evidence |
| School Tour | What families see, how to schedule, and what happens next |
| FAQ | One clear answer per high-intent question, with links to deeper pages |

Use question-style H2/H3 headings, short first paragraphs, bullet lists, and semantic HTML tables. This gives both users and answer engines an unambiguous answer before the longer explanation.

### 3. Cover high-intent questions explicitly

Ensure the FAQ or a linked supporting page directly answers:

- What ages does Hudson Montessori accept?
- How much is tuition for each program?
- Is financial aid or tuition assistance available?
- What are the school hours and extended-care options?
- What are the student-to-teacher ratios?
- Is the school an AMS member or accredited, and what exactly does that claim mean?
- How does the admissions process work?
- What is a typical school day?

For time-sensitive information such as tuition, admissions windows, and summer programs, include the applicable school year and a visible “last updated” date.

## Phase 3: GEO implementation

GEO is primarily an evidence and content-architecture project. The site already has useful facts in the FAQ, staff, contact, awards, and high-school-admissions pages; the goal is to make those facts easier to find, attribute, and verify.

### Create a factual school profile

Add or strengthen a “Why Hudson Montessori” or “About Hudson Montessori” page containing a compact fact set:

- Location and service area
- Ages 18 months through Grade 8, if still current
- Programs and grade bands
- Student-to-teacher ratios
- School-day, early-drop-off, and extended-day hours
- Montessori Society membership and teacher training
- STEM certification claim, including year and source
- Founder and leadership credentials
- High-school placement or graduate outcomes, with dates and methodology
- Contact and admissions details

Do not publish unsupported numbers. A smaller set of sourced facts is more valuable than a larger set of vague claims.

### Add authority signals

- Give staff and administration pages named authorship and credentials where appropriate.
- Attribute expert statements to a named administrator or teacher.
- Link accreditation, professional membership, certification, and award claims to the issuing organization.
- Add reputable outbound references where they genuinely support the explanation.
- Add publication and review dates to evergreen educational content.
- Keep testimonials clearly labeled as testimonials rather than presenting them as objective evidence.

### Build useful supporting content

Prioritize pages that answer real parent questions:

1. “Montessori vs. Traditional Education” comparison page
2. Detailed tuition and financial-aid page
3. Student-teacher ratios and class-size explanation
4. Accreditation and credentials page
5. Daily schedule / typical day page
6. Graduate outcomes and high-school placements page

Comparison content should explain differences accurately and avoid unsupported promises of superiority. Tables, definitions, examples, and cited sources are more useful than generic marketing language.

## Recommended rollout

### Week 1

- Fix canonical host and redirect rules.
- Add homepage H1 and school entity schema.
- Add `FAQPage` schema to the existing FAQ page.
- Correct the highest-value title, meta-description, and image-alt issues.

### Weeks 2–3

- Rewrite the admissions and tuition pages around direct answers.
- Add current financial-aid information or clearly state that no aid is offered.
- Add ratios, schedules, and program facts in accessible HTML tables.
- Strengthen the staff, administration, and school-profile pages with named credentials and dates.

### Weeks 4–6

- Publish the Montessori comparison page.
- Publish accreditation/credentials and graduate-outcomes content.
- Add `BreadcrumbList` schema to the page hierarchy.
- Add `Article`/`BlogPosting` metadata to new educational content with author and date information.

## Validation checklist

After deployment:

- Validate JSON-LD syntax and entity relationships.
- Confirm every FAQ schema answer is visible on the page.
- Check canonical URLs, redirects, sitemap URLs, robots directives, and indexability.
- Re-crawl the full URL set after the 503 problem is resolved.
- Compare successful-page coverage, missing H1s, metadata, schema types, and internal links against this baseline.
- Check that high-intent answers are understandable without relying on navigation, images, or JavaScript interactions.

Structured data and GEO improvements can improve machine understanding and eligibility for enhanced results, but they do not guarantee rankings or inclusion in any particular AI answer.

## Versioned rendered crawls

The crawler supports both the original HTTP mode and a Playwright-rendered mode. The rendered mode is recommended for this Wix site because important page content is populated client-side.

From the `audit` directory:

```bash
# Render all known URLs and create a new historical run
.venv/bin/python scraper.py --db site.db --rendered --full

# List completed runs
.venv/bin/python compare_runs.py site.db --list

# Compare two specific runs
.venv/bin/python compare_runs.py site.db --from-run 1 --to-run 3
```

Each run is stored in `crawl_runs`, with per-page snapshots in `page_versions` and per-run link sets in `link_versions`. The legacy contents of the original `pages` table are imported as the first baseline run automatically. The mutable `pages` and `links` tables continue to represent the latest crawl so existing report commands remain compatible.

Historical page versions intentionally retain metadata and a SHA-256 content hash, not duplicate raw HTML or Markdown. This keeps run-to-run comparisons useful without making the SQLite database grow by the size of every crawl. The latest parsed HTML and Markdown remain in `pages` for report generation. To clean databases created before this policy was enabled, run:

```bash
.venv/bin/python scraper.py --db site.db --prune-history-html
```

That command clears only `page_versions.raw_html` and `page_versions.markdown`; it leaves the latest `pages` snapshot, hashes, statuses, titles, links, and crawl metrics intact.
