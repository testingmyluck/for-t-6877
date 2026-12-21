# ALLXH category and thumbnail data collector

This repository collects category video metadata and exposed thumbnail/preview URLs from ALLXH listings.

## Category seeds

The 391 category seeds are stored in allxh-categories-2026-12-21.json.

## Recommended: Python scraper for server-rendered pages

The category pages are reported to include their card metadata in the initial HTML response. The primary approach is therefore the Python requests + BeautifulSoup scraper:

    pip install -r requirements.txt
    python category_scraper.py --start-index 0 --max-categories 1 --max-pages 2 --delay 2

It appends /best to each category URL, follows path-based pages such as /best/2, and writes one JSON export per category into data/category-videos/. The output is compatible with the existing validator and NDJSON database-import pipeline.

To run it in GitHub Actions, open **Actions → Scrape ALLXH category metadata → Run workflow**. Start with one category and two pages, inspect the artifact, and then process the 391 categories in batches. A delay of at least two seconds is the default.

See DATA_COLLECTION.md for the exact options, export format, diagnostics, and access-handling behavior.

## Browser exporter fallback

The ALLXH Category Video Exporter Tampermonkey script remains available for a normal browser session where the site's listing cards are accessible. It can collect title, detail URL, thumbnail and preview candidates, duration, views/likes text, and any tags or creator links exposed by the card. It supports pause/resume and downloads one JSON file per category.

The earlier GitHub-hosted headless-browser thumbnail test encountered a login/signup prompt with the listing blurred behind it. The new HTML scraper will test the reported public SSR endpoint directly. If it receives a login or verification interstitial, it records the failure and does not attempt to bypass it.

## Add exports and normalize them

The Validate ALLXH category video exports workflow can validate category JSON files in data/category-videos, deduplicate video detail URLs across categories, merge category membership, and build:

- data/normalized/allxh-videos.ndjson
- data/normalized/summary.json

The NDJSON output is intended for the later database import step. Original per-category JSON files are kept intact.

## Standalone thumbnail tool

The older thumbnail_scraper.py and Download card thumbnails workflow remain as a separate, manual-only image diagnostic. They are not the category metadata pipeline.
