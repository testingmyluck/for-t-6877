# ALLXH category and thumbnail data collector

This repository contains a Python scraper and a browser fallback for collecting category-card metadata exposed by ALLXH listings.

## Category seeds

The 391 category seeds are stored in allxh-categories-2026-12-21.json.

## Recommended: Python server-rendered HTML scraper

Install dependencies and test one category across two pages:

    py -3.11 -m pip install -r requirements.txt
    py -3.11 category_scraper.py --start-index 0 --max-categories 1 --max-pages 2 --delay 2
    py -3.11 scripts/validate_category_exports.py --input-dir data/category-videos --output-dir data/normalized

The scraper appends /best, follows path-based pagination such as /best/2, extracts video and short-video cards, and writes one JSON file per category in data/category-videos/. It excludes promotional links and photo-gallery cards, preserves full responsive thumbnail URLs, and filters preview links to actual media URLs.

The first verified two-page sample yielded 19 records (14 standard videos and five shorts). Titles, detail URLs, thumbnails and preview URLs were available for all 19. Durations were available on 14; category cards did not expose views, likes or tags in that sample. Missing fields remain empty rather than being guessed.

## GitHub Actions

Open **Actions → Scrape ALLXH category metadata → Run workflow**. The workflow is manual-only. Start with one category and two pages, inspect the JSON, then increase the batch size or use start_index to continue.

Important: GitHub-hosted runners sometimes receive an age-verification/blur response instead of the listing. The scraper recognizes this and stops without bypassing the site's gate. Run locally on a network where you normally have access, or configure a self-hosted Linux runner on such a network. Register the runner under repository Settings → Actions → Runners before selecting it.

See DATA_COLLECTION.md for the full instructions and limitations.

## Browser exporter fallback

allxh-category-video-exporter.user.js remains available for a normal browser session where the listing is accessible. It supports pause/resume and exports one JSON file per category.

## Validate and normalize

The Validate ALLXH category video exports workflow checks the JavaScript and Python regression tests, validates uploaded per-category JSON files, deduplicates video detail URLs across categories, merges category membership, and produces:

- data/normalized/allxh-videos.ndjson
- data/normalized/summary.json

The NDJSON output is intended for a later PostgreSQL import. Original per-category files remain intact.

## Legacy thumbnail tool

thumbnail_scraper.py and Download card thumbnails remain separate, manual-only image diagnostics.
