# ALLXH category and thumbnail data collector

This repository contains tools for collecting public card metadata and thumbnails from ALLXH pages.

## Category seeds

The exported category list is stored in [allxh-categories-2026-12-21.json](allxh-categories-2026-12-21.json). It currently contains 391 category records.

## Collect videos from each category

Install the [ALLXH Category Video Exporter Tampermonkey script](allxh-category-video-exporter.user.js) in a browser where you have normal, authorized access to the site's category listings.

The exporter:
- Builds each category's `/best` URL.
- Visits up to 20 pages per category.
- Extracts title, detail URL, thumbnail URL candidates, preview URLs/data attributes, duration, views/likes text, tags, creator links, and selected card data attributes.
- Saves progress in Tampermonkey storage and supports pause/resume.
- Downloads one JSON file per category, plus a summary JSON.

Read [DATA_COLLECTION.md](DATA_COLLECTION.md) for setup and export instructions.

**Access note:** the GitHub-hosted headless browser encountered a site's login/signup prompt with the listing blurred behind it. This repository does not attempt to bypass login or age-verification controls. Use the browser exporter after completing the site's normal access steps.

## Add exports and normalize them

Put the downloaded `allxh-videos-<slug>.json` files into [data/category-videos](data/category-videos/), then commit them to `main`.

The **Validate ALLXH category video exports** workflow automatically:
1. Checks the Tampermonkey script's JavaScript syntax.
2. Validates the uploaded category JSON files.
3. Deduplicates video detail URLs across categories while merging category membership.
4. Creates and commits:
   - `data/normalized/allxh-videos.ndjson`
   - `data/normalized/summary.json`
5. Uploads the normalized files as a 30-day Actions artifact.

The NDJSON output is intended for the later database import step. Original per-category JSON files are kept unchanged.

## Standalone thumbnail tool

The older `thumbnail_scraper.py` and manual **Download card thumbnails (legacy standalone run)** workflow remain available for pages that are accessible to the GitHub runner without an interactive access prompt. That workflow is manual-only and is not the category video collector.
