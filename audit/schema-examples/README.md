# Wix JSON-LD examples

These examples cover the AEO/GEO schema gaps identified in the audit. They are templates, not copy-paste production markup: replace every bracketed value with a fact that is visible on the corresponding Wix page and currently accurate.

## Files and placement

| Example | Wix placement | Purpose |
| --- | --- | --- |
| `school-entity-homepage.json` | Homepage or global site custom code | Identifies the school, location, contact details, and official profiles |
| `breadcrumb-page.json` | Each eligible interior page | Describes the page's position in the site hierarchy |
| `event-open-house.json` | Each public event page | Makes an open house or similar event understandable to search and answer engines |
| `course-program.json` | One program page at a time | Describes a distinct educational program when the page contains real program details |
| `article-blog-posting.json` | Each educational article or post | Adds author, publication, update, and publisher context for GEO |
| `author-profile.json` | Each staff/author profile page | Connects named expertise and credentials to published content |
| `review-testimonial.json` | A visible testimonial/review page only | Describes one attributable review; it deliberately omits an aggregate rating |

Add JSON-LD through the relevant Wix page's custom code/SEO settings. Use one page-specific block per page, and use the stable school `@id` from the homepage example when referring to the school from other schemas. Do not add every example to every page.

## Validation rules

- Every name, answer, date, address, credential, rating, and URL must match visible Wix content or a cited authoritative source.
- Keep event dates, tuition, hours, and program availability current; remove expired event markup after the event ends.
- `BreadcrumbList` must match the visible breadcrumb navigation and canonical URLs.
- Use `Course` only for a distinct program/course page, not as a generic label for the whole school.
- Use `Review` only for a genuine, attributable review shown on the page. Do not manufacture ratings or use `AggregateRating` for first-party testimonials without confirming eligibility.
- Test the final rendered page source after Wix publishes it; validating a local template alone is not enough.
