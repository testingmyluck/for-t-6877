#!/usr/bin/env python3
"""Validate browser-exported ALLXH per-category JSON files and build an NDJSON import set."""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

LOG = logging.getLogger("validate_category_exports")


def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def load_export(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError("top-level JSON must be an object")

    category = payload.get("category")
    if not isinstance(category, dict):
        raise ValueError("missing category object")

    videos = payload.get("videos")
    if not isinstance(videos, list):
        raise ValueError("missing videos array")

    slug = str(category.get("slug") or path.stem).strip()
    if not slug:
        raise ValueError("category slug is empty")

    valid_videos: list[dict[str, Any]] = []
    for index, row in enumerate(videos):
        if not isinstance(row, dict):
            LOG.warning("%s: videos[%d] is not an object; skipping", path.name, index)
            continue

        video_url = str(row.get("video_url") or "").strip()
        if not video_url.startswith(("https://", "http://")):
            LOG.warning("%s: videos[%d] has no valid video_url; skipping", path.name, index)
            continue

        normalized = dict(row)
        normalized["category_slug"] = str(row.get("category_slug") or slug)
        normalized["category_name"] = str(
            row.get("category_name") or category.get("name") or slug
        )
        normalized["video_url"] = video_url
        normalized["thumbnail_url"] = str(row.get("thumbnail_url") or "")
        normalized["title"] = str(row.get("title") or "")
        normalized["duration"] = str(row.get("duration") or "")
        normalized["preview_urls"] = row.get("preview_urls") or []
        normalized["tags"] = row.get("tags") or []
        normalized["_source_file"] = path.name
        valid_videos.append(normalized)

    metadata = {
        "file": path.name,
        "category_slug": slug,
        "category_name": str(category.get("name") or slug),
        "pages_scraped": int(payload.get("pages_scraped") or 0),
        "total_videos_reported": int(payload.get("total_videos") or len(videos)),
        "videos_valid": len(valid_videos),
        "extracted_at": payload.get("extracted_at"),
        "best_url": category.get("best_url") or "",
    }
    return metadata, valid_videos


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="data/category-videos")
    parser.add_argument("--output-dir", default="data/normalized")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)

    files = sorted(input_dir.glob("*.json"))
    files = [path for path in files if path.name.lower() not in {"summary.json"}]
    if not files:
        raise RuntimeError(
            f"No per-category JSON exports found in {input_dir}. "
            "Upload files named allxh-videos-<slug>.json first."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    categories: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for path in files:
        try:
            metadata, rows = load_export(path)
            categories.append(metadata)
            all_rows.extend(rows)
            LOG.info(
                "%s: %d videos across %d pages",
                metadata["category_slug"],
                metadata["videos_valid"],
                metadata["pages_scraped"],
            )
        except Exception as exc:
            LOG.error("%s: %s", path.name, exc)
            errors.append({"file": path.name, "error": str(exc)})

    # Deduplicate the combined import set by canonical video URL.
    by_url: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    for row in all_rows:
        key = row["video_url"]
        if key in by_url:
            duplicate_count += 1
            # Merge category membership while retaining the first complete card.
            existing = by_url[key]
            slugs = set(existing.get("category_slugs") or [existing["category_slug"]])
            slugs.add(row["category_slug"])
            existing["category_slugs"] = sorted(slugs)

            if not existing.get("thumbnail_url") and row.get("thumbnail_url"):
                existing["thumbnail_url"] = row["thumbnail_url"]
            if not existing.get("title") and row.get("title"):
                existing["title"] = row["title"]
            if not existing.get("duration") and row.get("duration"):
                existing["duration"] = row["duration"]
            existing["preview_urls"] = sorted(set(
                existing.get("preview_urls", []) + row.get("preview_urls", [])
            ))
            existing["tags"] = existing.get("tags", []) + [
                tag for tag in row.get("tags", [])
                if tag not in existing.get("tags", [])
            ]
        else:
            first = dict(row)
            first["category_slugs"] = [row["category_slug"]]
            by_url[key] = first

    ndjson_path = output_dir / "allxh-videos.ndjson"
    with ndjson_path.open("w", encoding="utf-8") as handle:
        for row in by_url.values():
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

    categories.sort(key=lambda item: item["category_slug"])
    summary = {
        "site": "https://allxh.live",
        "source_directory": str(input_dir),
        "category_files_found": len(files),
        "category_files_valid": len(categories),
        "category_files_invalid": len(errors),
        "videos_before_deduplication": len(all_rows),
        "unique_videos": len(by_url),
        "duplicate_video_urls_merged": duplicate_count,
        "categories": categories,
        "errors": errors,
    }

    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    LOG.info(
        "Built %s with %d unique videos from %d valid category files.",
        ndjson_path,
        len(by_url),
        len(categories),
    )

    if not categories or not by_url:
        return 1
    if errors:
        LOG.warning("%d category file(s) need attention.", len(errors))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        sys.exit(main())
    except Exception as exc:
        LOG.exception("Validation failed: %s", exc)
        sys.exit(1)
