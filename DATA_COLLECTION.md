# ALLXH category metadata collection

## Preferred scraper: server-rendered HTML

The Python scraper uses requests and BeautifulSoup to parse the initial HTML response. It builds each category's /best URL and uses path-based pagination such as:

- /categories/brunette/best
- /categories/brunette/best/2
- /categories/brunette/best/3

It writes one JSON file per category into data/category-videos/, named allxh-videos-<slug>.json. The output is compatible with scripts/validate_category_exports.py, which creates data/normalized/allxh-videos.ndjson.

## Test locally before starting a large crawl

Install dependencies and run one category over two pages:

    py -3.11 -m pip install -r requirements.txt
    py -3.11 category_scraper.py --start-index 0 --max-categories 1 --max-pages 2 --delay 2
    py -3.11 scripts/validate_category_exports.py --input-dir data/category-videos --output-dir data/normalized

Run the same commands on a machine/network where the site's normal category page is available to you. The scraper does not log in or bypass verification controls.

## GitHub Actions

Open **Actions → Scrape ALLXH category metadata → Run workflow**. The scrape workflow is now manual-only, so code pushes do not automatically make hundreds of requests.

Start with:
- start_index: 0
- max_categories: 1
- max_pages: 2
- request_delay: 2

After reviewing the category JSON and summary, increase the batch size. Use start_index to continue at a later category. max_categories=0 means every remaining category, which could make a very large run.

GitHub-hosted runners can receive an age-verification/blur page from the site depending on the runner's network/region. When the response declares the listing blurred, the scraper stops and reports an AccessGateError. It does not attempt to dismiss or defeat the gate. In that situation, run locally from your normal browser/network environment or configure a self-hosted Linux runner on a network where you can normally access the listing. A self-hosted runner must first be registered in the repository's Settings → Actions → Runners.

## Extracted fields and scope

The current HTML parser accepts same-site /videos/ and /shorts/ detail routes, excluding promotional links and photo galleries. It records:
- Video or short ID, media type, title and detail URL
- Thumbnail URL plus larger responsive/CDN candidates when present
- Preview media URLs exposed in the card HTML
- Duration when present
- Creator/model links, tags/categories and card data attributes when present

Some fields are not present on category cards. In the first verified two-page sample, all 19 records had titles, detail URLs, thumbnail URLs and preview URLs; 14 had durations, five short-form records did not expose duration, five had creator links, and no views, likes or tags were exposed. This is why listing-level collection does not invent missing values. A separate video-detail enrichment pass can be added if needed and permitted.

## Diagnostics and access handling

The scraper does not depend on one literal generated CSS class such as div.video-card. It identifies the known video/short route types and examines nearby card markup. Regression tests cover route filtering, CDN srcset transformation commas, preview URL filtering, pagination and age-wall detection.

If the HTML contains no recognizable cards, the scraper writes a compact JSON diagnostic under data/diagnostics/. It does not save raw inline scripts or session telemetry. HTTP 401/403, login/verification interstitials, and server-declared blurred pages are treated as access failures.

Requests are sequential and throttled. HTTP 429 responses respect Retry-After. The scraper does not rotate identities, proxies or user sessions to evade rate limits.

## Browser exporter fallback

allxh-category-video-exporter.user.js remains available for a normal browser session where the category listing cards are accessible.

## Normalize and import later

The validation workflow checks the Tampermonkey script and Python regression tests, validates per-category JSON files, deduplicates video URLs across categories, merges category membership, and writes:

- data/normalized/allxh-videos.ndjson
- data/normalized/summary.json

The original category JSON files are retained for later import or reconciliation.

## Legacy thumbnail-only tool

thumbnail_scraper.py and download-thumbnails.yml are a separate, manual-only image diagnostic, not the category metadata pipeline.
