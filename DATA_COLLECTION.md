# ALLXH category metadata collection

## Preferred scraper: server-rendered HTML

The category pages are reported to include video-card metadata in their initial HTML response. The Python scraper therefore uses requests and BeautifulSoup first. It does not need Chromium or JavaScript for a normal listing page.

Test one category locally:

    pip install -r requirements.txt
    python category_scraper.py --start-index 0 --max-categories 1 --max-pages 2 --delay 2

The scraper reads allxh-categories-2026-12-21.json, appends /best to each category URL, then follows the reported path-based pagination:

- /categories/brunette/best
- /categories/brunette/best/2
- /categories/brunette/best/3

It saves one file per category in data/category-videos/, named allxh-videos-<slug>.json. The output is compatible with scripts/validate_category_exports.py, which creates the deduplicated data/normalized/allxh-videos.ndjson import file.

## GitHub Actions

Open **Actions → Scrape ALLXH category metadata → Run workflow**.

Recommended first-run settings:
- start_index: 0
- max_categories: 1
- max_pages: 2
- request_delay: 2

After inspecting the first export and run summary, process the categories in batches by changing start_index. max_categories=0 means all remaining categories, but a full run can be long because every category may request up to 20 pages.

## Extracted fields

Each record attempts to preserve the video detail URL, title, thumbnail URL and responsive image candidates, preview URLs exposed in the HTML, duration, views/likes text, card data attributes, card text, and any tag/creator links present in the listing card.

Tags or other metadata that only exist on an individual video detail page are not fabricated. They can be added in a separate, optional detail-page enrichment pass after the listing parser is validated.

## Selector diagnostics and access handling

The scraper does not depend on a literal div.video-card selector. It identifies same-site links containing an image or video, then examines nearby ancestors for title, duration, and card metadata. This accommodates generated CSS-module class names.

If the first page contains no recognizable cards, the scraper saves the returned HTML under data/diagnostics/ and marks the export no_cards. Inspect that HTML before importing the category. HTTP 401/403, login or verification interstitials, and redirects to another host are treated as access failures. The scraper does not dismiss or bypass those controls.

Requests are sequential and throttled. HTTP 429 responses respect Retry-After; the scraper does not rotate identities, proxies, or user sessions to evade rate limits.

## Browser exporter fallback

allxh-category-video-exporter.user.js remains available for a normal browser session where the site's listing cards are accessible. It can help if the server-rendered HTML is incomplete or the site starts requiring browser-side rendering.

## Legacy thumbnail-only tool

thumbnail_scraper.py and download-thumbnails.yml remain as a separate, manual-only image diagnostic. They are not the category metadata pipeline.
