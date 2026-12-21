# Card thumbnail downloader

This repository downloads the largest publicly exposed image candidate used by image cards on a target page. It uses a real Chromium browser so lazy-loaded images and JavaScript-rendered cards can be discovered.

## Run it

Open the repository's Actions tab, choose **Download card thumbnails**, then choose **Run workflow**. The defaults target https://allxh.live/ and scan up to 3 pages. After the run finishes, download the `card-thumbnails-...` artifact. It contains an `output/thumbnails/` folder and JSON/CSV manifests.

The workflow also runs after changes to the scraper or workflow files are pushed to `main`. Output images are kept as Actions artifacts rather than committed into Git, so the repository does not grow with every run.

## Scope and behavior

- Downloads original image bytes without resizing or recompressing them.
- Prefers full/original/lazy image attributes and the largest `srcset` candidate.
- Scrolls pages to trigger lazy loading, follows obvious same-domain Next links, and deduplicates URLs.
- Records the source page, original image URL, dimensions when available, and download status in manifests.
- Saves a screenshot in `output/debug/` when no usable images are found, to help diagnose site markup or access restrictions.

Only use this against pages and images you are allowed to access. The scraper does not log in, bypass access controls, or evade anti-bot protections. If the site blocks GitHub Actions or changes its markup, the run will fail with diagnostics instead of silently claiming success.