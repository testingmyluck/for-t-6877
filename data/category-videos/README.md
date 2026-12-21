# Category video exports

Upload the JSON files downloaded by `allxh-category-video-exporter.user.js` into this folder.

Expected filename pattern:

- `allxh-videos-<category-slug>.json`

Each file contains one category, its `/best` URL, page count, and a `videos` array with card metadata (video URL, title, thumbnail candidates, preview URLs, duration, tags, creator links, and card data attributes).

Pushing JSON files into this folder automatically triggers **Validate ALLXH category video exports**. That workflow validates the files and commits a deduplicated NDJSON import file plus a summary under `data/normalized/`.
