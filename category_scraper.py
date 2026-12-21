#!/usr/bin/env python3
"""Scrape public ALLXH category listings from their server-rendered HTML.

No JavaScript execution, login, challenge dismissal, or access-control bypass
is attempted. The output matches scripts/validate_category_exports.py.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup, Tag

LOG = logging.getLogger("category_scraper")
SITE_HOSTS = {"allxh.live", "www.allxh.live"}
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DURATION_RE = re.compile(r"(?<!\d)(?:\d{1,2}:)?\d{1,2}:\d{2}(?!\d)")
URL_RE = re.compile(r"""https?://[^\s"'<>]+""", re.I)
SKIP_FIRST_SEGMENTS = {
    "", "categories", "category", "tags", "tag", "models", "model",
    "users", "user", "channels", "search", "login", "join", "signup",
    "sign-up", "logout", "settings",
}


class AccessGateError(RuntimeError):
    """A login or verification page replaced the public listing."""


def clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def absolute_url(value: str | None, page_url: str) -> str:
    if not value:
        return ""
    value = str(value).strip()
    if not value or value.startswith(("data:", "blob:", "javascript:")):
        return ""
    try:
        resolved = urljoin(page_url, value)
        parsed = urlparse(resolved)
        return urldefrag(resolved)[0] if parsed.scheme in {"http", "https"} else ""
    except (TypeError, ValueError):
        return ""



def is_video_detail_url(value: str, page_url: str) -> bool:
    """Accept only the site's video and short-video detail routes."""
    resolved = absolute_url(value, page_url)
    if not resolved:
        return False
    parsed = urlparse(resolved)
    if parsed.hostname not in SITE_HOSTS:
        return False
    segments = [part.lower() for part in parsed.path.split("/") if part]
    if not segments or segments[0] not in {"videos", "shorts"}:
        return False
    if parsed.path.rstrip("/") == urlparse(page_url).path.rstrip("/"):
        return False
    return True


def srcset_urls(value: str, page_url: str) -> list[str]:
    """Parse srcset while preserving unspaced commas inside CDN image URLs.

    ALLXH image URLs use transformations such as
    s(w:1280,h:720),webp/..., so splitting on every comma truncates URLs.
    Srcset candidates are separated by a comma followed by whitespace.
    """
    ranked: list[tuple[float, str]] = []
    items = re.split(r",\s+(?=(?:https?:)?//|/|[A-Za-z0-9])", value or "")
    for item in items:
        parts = item.strip().split()
        if not parts:
            continue
        score = 1.0
        if len(parts) > 1:
            match = re.fullmatch(r"([\d.]+)(w|x)", parts[-1].lower())
            if match:
                score = float(match.group(1)) * (1000 if match.group(2) == "x" else 1)
        candidate = absolute_url(parts[0].rstrip(","), page_url)
        if candidate:
            ranked.append((score, candidate))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return list(dict.fromkeys(url for _, url in ranked))


def image_width_score(url: str) -> int:
    """Rank CDN image URLs by their explicit transformation width."""
    match = re.search(r"s\(w:(\d+)", url)
    return int(match.group(1)) if match else 0


def is_media_preview_url(url: str) -> bool:
    """Reject internal navigation links masquerading as preview URLs."""
    parsed = urlparse(url)
    if parsed.hostname in SITE_HOSTS:
        return False
    path = parsed.path.lower()
    if Path(path).suffix in {".mp4", ".m4v", ".webm", ".mov", ".m3u8", ".mpd"}:
        return True
    return bool(re.search(r"/(?:preview|previews|trailer|trailers)(?:/|$)", path))

def data_attributes(node: Tag | None) -> dict[str, str]:
    if not isinstance(node, Tag):
        return {}
    return {
        str(name): str(value)
        for name, value in node.attrs.items()
        if str(name).startswith("data-")
    }


def has_duration_marker(node: Tag) -> bool:
    for child in node.find_all(True):
        classes = " ".join(child.get("class", []))
        attrs = " ".join(
            str(child.get(name, ""))
            for name in ("aria-label", "title", "data-duration")
        )
        if "duration" in classes.lower() or child.name == "time" or child.has_attr("data-duration"):
            return True
        if DURATION_RE.search(attrs):
            return True
    return bool(DURATION_RE.search(clean_text(node.get_text(" ", strip=True))))


def choose_card_root(anchor: Tag) -> Tag:
    """Choose a compact ancestor containing the poster and card metadata."""
    best = anchor
    best_score = float("-inf")
    node: Tag | None = anchor
    for _ in range(7):
        if not isinstance(node, Tag):
            break
        media = node.select("img, video")
        if media:
            text = clean_text(node.get_text(" ", strip=True))
            classes = " ".join(node.get("class", []))
            score = 2.0
            if has_duration_marker(node):
                score += 3.0
            if node.select_one("h1, h2, h3, h4, [class*='title'], [data-title]"):
                score += 1.5
            if re.search(r"card|item|thumb|tile|video|poster", classes, re.I):
                score += 1.0
            score += 1.0 if len(text) <= 1500 else -min(5.0, len(text) / 1000)
            score -= max(0, len(media) - 1) * 1.25
            score -= max(0, len(node.select("a[href]")) - 3) * 0.45
            if score > best_score:
                best, best_score = node, score
        node = node.parent if isinstance(node.parent, Tag) else None
    return best


def first_text(root: Tag, selectors: tuple[str, ...]) -> str:
    for selector in selectors:
        element = root.select_one(selector)
        if not element:
            continue
        for attr in ("content", "aria-label", "title", "data-title"):
            value = clean_text(element.get(attr))
            if value:
                return value
        value = clean_text(element.get_text(" ", strip=True))
        if value:
            return value
    return ""


def extract_duration(root: Tag, card_text: str) -> str:
    selectors = (
        "[class*='duration']", "[data-duration]", "time",
        "[aria-label*='duration' i]", "[title*='duration' i]",
    )
    for selector in selectors:
        element = root.select_one(selector)
        if not element:
            continue
        for attr in ("content", "datetime", "data-duration", "aria-label", "title"):
            value = clean_text(element.get(attr))
            if value:
                match = DURATION_RE.search(value)
                if match:
                    return match.group(0)
                if attr == "data-duration":
                    return value
        match = DURATION_RE.search(clean_text(element.get_text(" ", strip=True)))
        if match:
            return match.group(0)
    match = DURATION_RE.search(card_text)
    return match.group(0) if match else ""



def extract_thumbnail_candidates(root: Tag, page_url: str) -> tuple[list[str], Tag | None]:
    image = root.select_one("img")
    full_candidates: list[str] = []
    responsive_candidates: list[str] = []
    fallback_candidates: list[str] = []

    if image:
        for attr in ("data-full", "data-original", "data-large"):
            candidate = absolute_url(image.get(attr), page_url)
            if candidate:
                full_candidates.append(candidate)

        for attr in ("data-srcset", "srcset"):
            responsive_candidates.extend(srcset_urls(str(image.get(attr) or ""), page_url))

        picture = image.find_parent("picture")
        if picture:
            for source in picture.select("source"):
                for attr in ("data-srcset", "srcset"):
                    responsive_candidates.extend(
                        srcset_urls(str(source.get(attr) or ""), page_url)
                    )

        for attr in ("data-lazy-src", "data-src", "data-image", "data-url", "src"):
            candidate = absolute_url(image.get(attr), page_url)
            if candidate:
                fallback_candidates.append(candidate)

    for node in [root, *root.select("[style*='background-image']")]:
        style = str(node.get("style") or "")
        for match in re.finditer(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", style, flags=re.I):
            candidate = absolute_url(match.group(2), page_url)
            if candidate:
                fallback_candidates.append(candidate)

    responsive_candidates = sorted(
        dict.fromkeys(responsive_candidates),
        key=image_width_score,
        reverse=True,
    )
    candidates = list(dict.fromkeys(
        full_candidates + responsive_candidates + fallback_candidates
    ))
    return candidates, image


def extract_preview_urls(root: Tag, page_url: str) -> list[str]:
    found: list[str] = []
    for video in root.select("video"):
        for attr in ("src", "data-src", "data-preview", "data-preview-src"):
            candidate = absolute_url(video.get(attr), page_url)
            if candidate and is_media_preview_url(candidate):
                found.append(candidate)
        for source in video.select("source"):
            candidate = absolute_url(source.get("src") or source.get("data-src"), page_url)
            if candidate and is_media_preview_url(candidate):
                found.append(candidate)

    for node in [root, *root.select("*")]:
        for name, value in node.attrs.items():
            if not str(name).startswith("data-"):
                continue
            if not re.search(r"preview|trailer|video|clip|source", str(name), re.I):
                continue
            values = value if isinstance(value, list) else [value]
            for raw in values:
                raw_text = str(raw)
                candidate = absolute_url(raw_text, page_url)
                if candidate and is_media_preview_url(candidate):
                    found.append(candidate)
                else:
                    for match in URL_RE.findall(raw_text):
                        candidate = absolute_url(match.rstrip("),;"), page_url)
                        if candidate and is_media_preview_url(candidate):
                            found.append(candidate)
    return list(dict.fromkeys(found))

def extract_links(root: Tag, page_url: str, patterns: tuple[str, ...]) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    seen: set[str] = set()
    for link in root.select("a[href]"):
        href = absolute_url(link.get("href"), page_url)
        if not href or not any(pattern in urlparse(href).path.lower() for pattern in patterns):
            continue
        name = clean_text(link.get_text(" ", strip=True) or link.get("title"))
        if name and href not in seen:
            seen.add(href)
            output.append({"name": name, "url": href})
    return output


def extract_video_cards(
    html: str, page_url: str, category: dict[str, Any], page_number: int
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    records: list[dict[str, Any]] = []
    seen: set[str] = set()

    for anchor in soup.select("a[href]"):
        raw_href = str(anchor.get("href") or "")
        if not is_video_detail_url(raw_href, page_url):
            continue
        if not anchor.select_one("img, video, [style*='background-image']"):
            continue

        root = choose_card_root(anchor)
        href = absolute_url(raw_href, page_url)
        if not href or href in seen:
            continue

        card_text = clean_text(root.get_text(" ", strip=True))
        thumbnails, image = extract_thumbnail_candidates(root, page_url)
        preview_urls = extract_preview_urls(root, page_url)
        title = (
            clean_text(anchor.get("title"))
            or clean_text(anchor.get("aria-label"))
            or first_text(root, (
                "h1", "h2", "h3", "h4", "[class*='title']",
                "[class*='header']", "[data-title]",
            ))
            or (clean_text(image.get("alt")) if image else "")
            or card_text[:180]
        )
        card_classes = root.get("class", [])
        card_classes = " ".join(card_classes) if isinstance(card_classes, list) else str(card_classes)
        video = root.select_one("video")
        image_data, video_data = data_attributes(image), data_attributes(video)
        card_data = data_attributes(root)
        tags = extract_links(root, page_url, ("/tags/", "/tag/", "/categories/"))
        creators = extract_links(
            root, page_url,
            ("/models/", "/model/", "/users/", "/user/", "/channels/", "/pornstars/"),
        )
        views = re.search(r"\b[\d,.]+\s*(?:views?|watching)\b", card_text, re.I)
        likes = re.search(r"\b[\d,.]+\s*(?:likes?|votes?)\b", card_text, re.I)
        video_path_parts = [part for part in urlparse(href).path.split("/") if part]
        media_type = "short" if video_path_parts[0].lower() == "shorts" else "video"
        video_id = (
            card_data.get("data-video-id")
            or card_data.get("data-id")
            or data_attributes(anchor).get("data-id")
            or video_path_parts[-1]
        )

        records.append({
            "video_id": str(video_id),
            "media_type": media_type,
            "title": title,
            "video_url": href,
            "thumbnail_url": thumbnails[0] if thumbnails else "",
            "thumbnail_candidates": thumbnails,
            "preview_urls": preview_urls,
            "duration": extract_duration(root, card_text),
            "views": views.group(0) if views else "",
            "likes": likes.group(0) if likes else "",
            "tags": tags,
            "creators": creators,
            "image_alt": str(image.get("alt") or "") if image else "",
            "image_title": str(image.get("title") or "") if image else "",
            "image_srcset": str(image.get("srcset") or "") if image else "",
            "image_data": image_data,
            "video_data": video_data,
            "card_data": card_data,
            "card_class": card_classes,
            "card_text": card_text[:1500],
            "category_slug": str(category.get("slug") or ""),
            "category_name": str(category.get("name") or ""),
            "page_number": page_number,
            "page_url": page_url,
            "extracted_at": datetime.now(timezone.utc).isoformat(),
        })
        seen.add(href)

    diagnostics = {
        "page_title": clean_text(soup.title.get_text(" ", strip=True)) if soup.title else "",
        "anchors_seen": len(soup.select("a[href]")),
        "video_cards_found": len(records),
        "html_bytes": len(html.encode("utf-8", errors="replace")),
    }
    return records, diagnostics


def build_category_page_url(category_url: str, page_number: int) -> str:
    if page_number < 1:
        raise ValueError("page_number must be at least 1")
    parts = urlsplit(category_url.strip())
    path = parts.path.rstrip("/")
    if path.endswith("/best"):
        path = path[:-5].rstrip("/")
    path += "/best"
    if page_number > 1:
        path += f"/{page_number}"
    return urlunsplit((parts.scheme or "https", parts.netloc or "allxh.live", path, "", ""))


def looks_like_access_gate(html: str, card_count: int) -> bool:
    """Detect visible text gates and server-declared blur/age-wall states."""
    if card_count:
        return False

    lowered = html.lower()
    blurred_flag = bool(re.search(r'"?isblurred"?\s*:\s*true', lowered))
    age_wall_asset = "age-verification-wall.css" in lowered
    if blurred_flag and age_wall_asset:
        return True

    text = clean_text(BeautifulSoup(html, "html.parser").get_text(" ", strip=True)).lower()
    return any(phrase in text for phrase in (
        "join xhamster", "sign up to continue", "log in to continue",
        "verification process", "verify your age", "age verification",
    ))


def safe_page_diagnostic(html: str, page_url: str, card_count: int) -> dict[str, Any]:
    """Build a compact diagnostic without storing inline scripts or session telemetry."""
    soup = BeautifulSoup(html, "html.parser")
    body_text = clean_text(soup.body.get_text(" ", strip=True) if soup.body else "")
    blurred_flag = bool(re.search(r'"?isblurred"?\s*:\s*true', html, re.I))
    return {
        "page_url": page_url,
        "page_title": clean_text(soup.title.get_text(" ", strip=True)) if soup.title else "",
        "http_html_bytes": len(html.encode("utf-8", errors="replace")),
        "video_cards_found": card_count,
        "anchors_found": len(soup.select("a[href]")),
        "images_found": len(soup.select("img")),
        "videos_found": len(soup.select("video")),
        "age_verification_wall_asset": "age-verification-wall.css" in html.lower(),
        "server_blurred_flag": blurred_flag,
        "body_text_excerpt": body_text[:500],
    }


def fetch_html(
    session: requests.Session, url: str, timeout: int, request_delay: float
) -> requests.Response:
    for attempt in range(3):
        if request_delay:
            time.sleep(request_delay)
        response = session.get(url, timeout=(10, timeout), allow_redirects=True)
        if response.status_code == 429:
            try:
                wait_seconds = max(1, min(120, int(float(response.headers.get("Retry-After", "")))))
            except (TypeError, ValueError):
                wait_seconds = min(30 * (attempt + 1), 90)
            if attempt == 2:
                response.raise_for_status()
            LOG.warning("HTTP 429 for %s. Waiting %ss as requested.", url, wait_seconds)
            time.sleep(wait_seconds)
            continue
        if response.status_code >= 500 and attempt < 2:
            wait_seconds = 3 * (attempt + 1)
            LOG.warning("HTTP %s for %s. Retrying in %ss.", response.status_code, url, wait_seconds)
            time.sleep(wait_seconds)
            continue
        if response.status_code in (401, 403):
            raise AccessGateError(
                f"Access denied for {url} (HTTP {response.status_code}); no access-control bypass attempted."
            )
        response.raise_for_status()
        if response.url and urlparse(response.url).hostname not in SITE_HOSTS:
            raise AccessGateError(f"{url} redirected to another host; inspect the access prompt manually.")
        return response
    raise RuntimeError(f"Could not fetch {url} after retries")


def load_categories(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    categories = payload.get("categories") if isinstance(payload, dict) else None
    if not isinstance(categories, list):
        raise ValueError(f"{path} must contain a top-level categories array")
    valid = [
        item for item in categories
        if isinstance(item, dict) and item.get("slug") and item.get("category_url")
    ]
    if not valid:
        raise ValueError(f"No valid category objects found in {path}")
    return valid


def scrape_category(
    session: requests.Session,
    category: dict[str, Any],
    max_pages: int,
    timeout: int,
    request_delay: float,
    diagnostics_dir: Path,
) -> dict[str, Any]:
    slug = str(category["slug"])
    best_url = build_category_page_url(str(category["category_url"]), 1)
    all_videos: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    page_diagnostics: list[dict[str, Any]] = []
    pages_scraped = 0
    status = "ok"

    for page_number in range(1, max_pages + 1):
        page_url = build_category_page_url(str(category["category_url"]), page_number)
        LOG.info("[%s] Fetching page %d/%d: %s", slug, page_number, max_pages, page_url)
        try:
            response = fetch_html(session, page_url, timeout, request_delay)
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if page_number > 1 and status_code in (404, 410):
                LOG.info("[%s] Pagination ended with HTTP %s on page %d.", slug, status_code, page_number)
                break
            raise
        content_type = response.headers.get("Content-Type", "").lower()
        if content_type and "html" not in content_type and "xhtml" not in content_type:
            raise RuntimeError(f"Expected HTML from {page_url}; received {content_type}")

        html = response.text
        page_records, diag = extract_video_cards(html, response.url or page_url, category, page_number)
        if looks_like_access_gate(html, len(page_records)):
            diagnostics_dir.mkdir(parents=True, exist_ok=True)
            diagnostic = safe_page_diagnostic(html, response.url or page_url, len(page_records))
            diagnostic["access_gate_detected"] = True
            diagnostic_path = diagnostics_dir / f"{slug}-page-{page_number}-diagnostic.json"
            diagnostic_path.write_text(
                json.dumps(diagnostic, ensure_ascii=False, indent=2) + "\\n",
                encoding="utf-8",
            )
            raise AccessGateError(
                f"{page_url} returned an age-verification/blurred page instead of category cards. "
                f"Safe diagnostic saved to {diagnostic_path}. Complete the site's normal "
                "verification in your own browser or run from a location where the listing is available."
            )

        pages_scraped += 1
        diag["requested_url"] = page_url
        diag["final_url"] = response.url or page_url
        page_diagnostics.append(diag)

        new_count = 0
        for record in page_records:
            if record["video_url"] not in seen_urls:
                seen_urls.add(record["video_url"])
                all_videos.append(record)
                new_count += 1

        LOG.info(
            "[%s] Page %d: %d cards, %d new, %d total",
            slug, page_number, len(page_records), new_count, len(all_videos),
        )

        if page_number == 1 and not page_records:
            status = "no_cards"
            diagnostics_dir.mkdir(parents=True, exist_ok=True)
            diagnostic = safe_page_diagnostic(html, response.url or page_url, len(page_records))
            diagnostic["access_gate_detected"] = False
            diagnostic_path = diagnostics_dir / f"{slug}-page-1-diagnostic.json"
            diagnostic_path.write_text(
                json.dumps(diagnostic, ensure_ascii=False, indent=2) + "\\n",
                encoding="utf-8",
            )
            LOG.warning("[%s] No cards recognized. Saved safe diagnostic to %s", slug, diagnostic_path)
            break
        if not new_count:
            LOG.info("[%s] No new video links on page %d; stopping pagination.", slug, page_number)
            break

    return {
        "site": "https://allxh.live",
        "category": {
            "name": str(category.get("name") or slug),
            "slug": slug,
            "category_url": str(category["category_url"]),
            "best_url": best_url,
            "thumbnail_url": str(category.get("thumbnail_url") or ""),
        },
        "pages_scraped": pages_scraped,
        "total_videos": len(all_videos),
        "scrape_status": status,
        "page_diagnostics": page_diagnostics,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "videos": all_videos,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape public ALLXH category pages from server-rendered HTML."
    )
    parser.add_argument("--categories-file", default="allxh-categories-2026-12-21.json")
    parser.add_argument("--output-dir", default="data/category-videos")
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument(
        "--max-categories", type=int, default=5,
        help="Categories to process; use 0 for all remaining categories",
    )
    parser.add_argument("--start-index", type=int, default=0, help="Zero-based category offset")
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds between page requests")
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    if not 1 <= args.max_pages <= 20:
        parser.error("--max-pages must be between 1 and 20")
    if args.max_categories < 0 or args.start_index < 0:
        parser.error("--max-categories and --start-index must be nonnegative")
    if args.delay < 1:
        parser.error("--delay must be at least 1 second")
    if args.timeout < 5:
        parser.error("--timeout must be at least 5 seconds")
    return args


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    categories = load_categories(Path(args.categories_file))
    if args.start_index >= len(categories):
        raise ValueError(f"start index {args.start_index} is outside {len(categories)} categories")
    selected = categories[args.start_index:]
    if args.max_categories:
        selected = selected[:args.max_categories]

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    diagnostics_dir = output_dir.parent / "diagnostics"
    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.8",
        "Cache-Control": "no-cache",
    })

    failures: list[dict[str, str]] = []
    no_card_exports = 0
    LOG.info(
        "Starting %d categories from index %d of %d; maximum %d pages each.",
        len(selected), args.start_index, len(categories), args.max_pages,
    )

    for offset, category in enumerate(selected, start=args.start_index):
        slug = str(category["slug"])
        try:
            export = scrape_category(
                session, category, args.max_pages, args.timeout, args.delay, diagnostics_dir
            )
            output_path = output_dir / f"allxh-videos-{slug}.json"
            output_path.write_text(
                json.dumps(export, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            if export["scrape_status"] != "ok":
                no_card_exports += 1
            LOG.info(
                "Saved %s: %d videos, %d pages, status=%s",
                output_path, export["total_videos"], export["pages_scraped"],
                export["scrape_status"],
            )
        except Exception as exc:
            LOG.exception("Category %s failed: %s", slug, exc)
            failures.append({"slug": slug, "error": f"{type(exc).__name__}: {exc}"})

    session.close()
    summary = {
        "categories_total": len(categories),
        "start_index": args.start_index,
        "categories_selected": len(selected),
        "category_exports_written": len(selected) - len(failures),
        "empty_or_unrecognized_exports": no_card_exports,
        "failed_categories": failures,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    summary_path = output_dir.parent / "scrape-run-summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    LOG.info("Run summary: %s", json.dumps(summary, ensure_ascii=False))
    return 1 if failures or no_card_exports else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        LOG.error("Interrupted.")
        sys.exit(130)
    except Exception as exc:
        LOG.exception("Scraper stopped: %s", exc)
        sys.exit(1)
