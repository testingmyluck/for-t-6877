# ALLXH category video collection

## Why the collection runs in the browser

The first GitHub-hosted browser test reached an ALLXH/xHamster sign-up/login overlay. The listing behind it was blurred and the automation had no usable video-card DOM. The runner itself was healthy: Python dependencies, Chromium installation, and the scraper unit tests passed. The old generic thumbnail job is therefore not a suitable way to collect category videos from an unauthenticated hosted runner. This project does not attempt to dismiss or bypass login, age-verification, or other access controls.

Use the Tampermonkey exporter in a normal browser session where you already have legitimate access to the site's category listings.

## Export the categories

1. Install `allxh-category-video-exporter.user.js` from this repository in Tampermonkey.
2. Open `https://allxh.live/categories` and make sure the site's normal access prompts have been completed.
3. Click **Start / Resume** in the exporter panel.
4. The script reads the 391 category seeds from this repository's `allxh-categories-2026-12-21.json`.
5. For each category it opens `/best`, collects up to 20 pages, and downloads one JSON file named `allxh-videos-<slug>.json`.
6. Allow multiple downloads in your browser when prompted. The script stores progress in Tampermonkey storage, so you can pause or resume. It does not close or bypass site access prompts.

Each video record attempts to preserve:
- Video ID and detail URL
- Title and card text
- Thumbnail URL and responsive/lazy image candidates
- Preview video URLs and preview-related data attributes
- Duration, views and likes text where exposed in the card
- Tags and creator/model links
- Card, image and video `data-*` attributes
- Category, source page and page number

Some fields can be empty when the listing does not expose them until a preview is loaded or when the site's markup changes. The exporter records what the page exposes; it does not invent missing values or download video streams.

## Add exports to the repository

Upload all `allxh-videos-<slug>.json` files into `data/category-videos/` and commit them to `main`.

That push triggers **Validate ALLXH category video exports**. It checks the per-category files, deduplicates video detail URLs across categories, merges category membership, and writes:
- `data/normalized/allxh-videos.ndjson`
- `data/normalized/summary.json`

The validator workflow commits those normalized files back to the repository and also uploads them as a 30-day Actions artifact. NDJSON is suitable for a later streaming database import, while the original per-category JSON files remain intact.

## Limits

- The exporter visits at most 20 pages per category.
- Pagination follows a visible next/numbered link. When none is exposed, it probes the common `?page=N` pattern and stops when the page yields no new video URLs.
- A category with no visible cards can produce a JSON file with zero videos. Review the summary and failed/empty categories before the database import.
- The browser must be allowed to download multiple files from `allxh.live`.
