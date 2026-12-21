#!/usr/bin/env python3
"""Download full-size image candidates used by cards on a public website."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import logging
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from PIL import Image, UnidentifiedImageError
from playwright.async_api import async_playwright

LOG = logging.getLogger("thumbnail_scraper")
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_IMAGE_BYTES = 25 * 1024 * 1024

# Collect candidates from lazy-loading attributes and responsive image sets.
# The browser expands relative URLs against the current page URL.
EXTRACT_JS = r"""
() => {
  const absolute = (value) => {
    if (!value) return null;
    const v = String(value).trim();
    if (!v || v.startsWith('data:') || v.startsWith('blob:')) return null;
    try {
      const u = new URL(v, document.baseURI);
      return (u.protocol === 'http:' || u.protocol === 'https:') ? u.href : null;
    } catch (_) { return null; }
  };

  const largestSrcset = (value) => {
    if (!value) return null;
    const items = String(value).split(',').map(s => s.trim()).filter(Boolean);
    let best = null;
    for (const item of items) {
      const m = item.match(/^(\S+)(?:\s+([\d.]+)(w|x))?$/);
      if (!m) continue;
      const score = m[2] ? Number(m[2]) * (m[3] === 'x' ? 1000 : 1) : 1;
      if (!best || score > best.score) best = {url: m[1], score};
    }
    return best ? absolute(best.url) : null;
  };

  const result = [];
  const seen = new Set();
  const add = (entry) => {
    const urls = [...new Set((entry.sources || []).map(absolute).filter(Boolean))];
    if (!urls.length) return;
    const key = urls[0];
    if (seen.has(key)) return;
    seen.add(key);
    result.push({...entry, sources: urls});
  };

  for (const img of Array.from(document.images)) {
    const rect = img.getBoundingClientRect();
    const cls = String(img.className || '');
    const parent = img.closest('a[href]');
    const card = img.closest('article, [class*="card"], [class*="thumb"], [class*="poster"], [class*="video"], [class*="item"]');
    const cardLike = Boolean(parent || card || /thumb|poster|cover|video|card/i.test(cls));
    if (!cardLike && (rect.width < 120 || rect.height < 70)) continue;
    if (rect.width < 60 || rect.height < 40) continue;

    const sources = [];
    for (const name of ['data-full', 'data-original', 'data-large', 'data-lazy-src', 'data-src', 'data-image', 'data-url']) {
      sources.push(img.getAttribute(name));
    }
    sources.push(largestSrcset(img.getAttribute('data-srcset')));
    sources.push(largestSrcset(img.getAttribute('srcset')));
    const picture = img.closest('picture');
    if (picture) {
      for (const source of Array.from(picture.querySelectorAll('source'))) {
        sources.push(largestSrcset(source.getAttribute('data-srcset')));
        sources.push(largestSrcset(source.getAttribute('srcset')));
      }
    }
    sources.push(img.currentSrc, img.getAttribute('src'));

    add({
      sources,
      alt: img.getAttribute('alt') || '',
      page_link: parent ? absolute(parent.getAttribute('href')) : '',
      width: Math.round(Math.max(rect.width, img.naturalWidth || 0)),
      height: Math.round(Math.max(rect.height, img.naturalHeight || 0)),
      kind: 'img'
    });
  }

  // Some card layouts use a CSS background image rather than an img element.
  const bgNodes = document.querySelectorAll(
    '[style*="background-image"], [class*="thumb"], [class*="poster"], [class*="card"]'
  );
  for (const node of Array.from(bgNodes)) {
    const rect = node.getBoundingClientRect();
    if (rect.width < 120 || rect.height < 70) continue;
    const css = getComputedStyle(node).backgroundImage || '';
    const match = css.match(/url\((?:"([^"]+)"|'([^']+)'|(.+))\)/i);
    if (!match) continue;
    const bgUrl = (match[1] || match[2] || match[3] || '').trim();
    if (!bgUrl) continue;
    const parent = node.closest('a[href]');
    add({
      sources: [bgUrl],
      alt: node.getAttribute('aria-label') || node.getAttribute('title') || '',
      page_link: parent ? absolute(parent.getAttribute('href')) : '',
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      kind: 'background'
    });
  }

  const links = Array.from(document.querySelectorAll('a[href]'));
  let next = null;
  for (const a of links) {
    const rel = (a.getAttribute('rel') || '').toLowerCase();
    const label = [
      a.innerText || '',
      a.getAttribute('aria-label') || '',
      a.getAttribute('title') || ''
    ].join(' ').trim().toLowerCase();
    if (rel.split(/\s+/).includes('next') || /\b(next|older)\b/.test(label) || /^(›|»|→)$/.test(label)) {
      next = absolute(a.getAttribute('href'));
      if (next) break;
    }
  }

  return {
    title: document.title || '',
    images: result,
    next
  };
}
"""


def parse_srcset(value: str) -> str | None:
    """Return the URL with the highest width/density descriptor in a srcset."""
    if not value:
        return None
    best_url = None
    best_score = -1.0
    for item in value.split(","):
        parts = item.strip().split()
        if not parts:
            continue
        score = 1.0
        if len(parts) > 1:
            descriptor = parts[-1].lower()
            match = re.fullmatch(r"([\d.]+)(w|x)", descriptor)
            if match:
                score = float(match.group(1)) * (1000 if match.group(2) == "x" else 1)
        if score > best_score:
            best_score = score
            best_url = parts[0]
    return best_url


def clean_url(url: str) -> str:
    return urldefrag(url.strip())[0]


def same_host(url: str, start_url: str) -> bool:
    try:
        return urlparse(url).hostname == urlparse(start_url).hostname
    except ValueError:
        return False


def image_extension(content_type: str, data: bytes, url: str) -> str | None:
    """Identify common image formats from response headers or file signatures."""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    by_type = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
        "image/bmp": ".bmp",
        "image/tiff": ".tiff",
        "image/svg+xml": ".svg",
    }
    if ctype in by_type:
        return by_type[ctype]
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if len(data) > 12 and data[4:12].find(b"ftypavif") >= 0:
        return ".avif"
    path_ext = Path(urlparse(url).path).suffix.lower()
    if path_ext in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff"}:
        return ".jpg" if path_ext == ".jpeg" else path_ext
    return None


def save_download(urls: list[str], session_headers: dict[str, str], cookies: list[dict[str, Any]],
                  output_dir: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Try the best candidate URLs in order and save the first valid image."""
    errors: list[str] = []
    for url in urls:
        try:
            session = requests.Session()
            session.headers.update(session_headers)
            for cookie in cookies:
                try:
                    session.cookies.set(
                        cookie.get("name", ""),
                        cookie.get("value", ""),
                        domain=cookie.get("domain") or None,
                        path=cookie.get("path") or "/",
                    )
                except Exception:
                    continue

            response = session.get(
                url,
                headers={"Referer": meta.get("source_page", "")},
                timeout=(15, 45),
                allow_redirects=True,
            )
            response.raise_for_status()
            data = response.content
            if not data:
                raise ValueError("empty response")
            if len(data) > MAX_IMAGE_BYTES:
                raise ValueError(f"image exceeds {MAX_IMAGE_BYTES // (1024 * 1024)} MB limit")

            ctype = response.headers.get("Content-Type", "")
            ext = image_extension(ctype, data, response.url or url)
            if not ext or (not ctype.lower().startswith("image/") and ext == ".svg"):
                raise ValueError(f"response is not a recognized image (Content-Type: {ctype or 'missing'})")

            width = height = None
            if ext != ".svg":
                try:
                    with Image.open(BytesIO(data)) as im:
                        width, height = im.size
                        im.verify()
                except (UnidentifiedImageError, OSError, ValueError):
                    if not ctype.lower().startswith("image/"):
                        raise ValueError("image payload could not be validated")

            digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]
            file_path = output_dir / f"{digest}{ext}"
            file_path.write_bytes(data)

            return {
                **meta,
                "image_url": url,
                "final_url": response.url,
                "file": file_path.as_posix(),
                "bytes": len(data),
                "width_px": width,
                "height_px": height,
                "status": "downloaded",
                "error": "",
            }
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")

    return {
        **meta,
        "image_url": urls[0] if urls else "",
        "final_url": "",
        "file": "",
        "bytes": 0,
        "width_px": None,
        "height_px": None,
        "status": "failed",
        "error": " | ".join(errors),
    }


async def collect_site(start_url: str, max_pages: int, output_dir: Path):
    start = clean_url(start_url)
    parsed = urlparse(start)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Please provide a valid http or https URL.")

    browser_headers = {"User-Agent": USER_AGENT}
    discovered: dict[str, dict[str, Any]] = {}
    visited: set[str] = set()
    page_diagnostics: list[dict[str, Any]] = []
    cookie_list: list[dict[str, Any]] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1440, "height": 1000},
            locale="en-US",
            ignore_https_errors=False,
        )
        page = await context.new_page()
        queue = [start]

        try:
            while queue and len(visited) < max_pages:
                current = queue.pop(0)
                current = clean_url(current)
                if current in visited or not same_host(current, start):
                    continue
                visited.add(current)
                LOG.info("Opening page %d/%d: %s", len(visited), max_pages, current)

                response = await page.goto(
                    current, wait_until="domcontentloaded", timeout=60000
                )
                if response and response.status >= 400:
                    raise RuntimeError(
                        f"Site returned HTTP {response.status} for {current}. "
                        "The host may block automated requests or require normal browser access."
                    )

                try:
                    await page.wait_for_load_state("networkidle", timeout=12000)
                except Exception:
                    pass
                await page.wait_for_timeout(1600)

                # Trigger lazy loading by scrolling in measured increments.
                previous_height = 0
                stable_rounds = 0
                for _ in range(12):
                    height = await page.evaluate("document.documentElement.scrollHeight")
                    await page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                    await page.wait_for_timeout(550)
                    new_height = await page.evaluate("document.documentElement.scrollHeight")
                    if new_height == previous_height or new_height == height:
                        stable_rounds += 1
                    else:
                        stable_rounds = 0
                    previous_height = new_height
                    if stable_rounds >= 2:
                        break
                await page.evaluate("window.scrollTo(0, 0)")
                await page.wait_for_timeout(250)

                data = await page.evaluate(EXTRACT_JS)
                page_diagnostics.append({
                    "url": current,
                    "title": data.get("title", ""),
                    "images_found": len(data.get("images", [])),
                })

                for item in data.get("images", []):
                    sources = [clean_url(u) for u in item.get("sources", []) if u]
                    sources = list(dict.fromkeys(sources))
                    if not sources:
                        continue
                    key = sources[0]
                    if key not in discovered:
                        discovered[key] = {
                            "sources": sources,
                            "source_page": current,
                            "alt": item.get("alt", ""),
                            "page_link": item.get("page_link", ""),
                            "element_kind": item.get("kind", "img"),
                            "display_width_px": item.get("width"),
                            "display_height_px": item.get("height"),
                        }
                    else:
                        for candidate in sources:
                            if candidate not in discovered[key]["sources"]:
                                discovered[key]["sources"].append(candidate)

                next_url = data.get("next")
                if next_url:
                    next_url = clean_url(next_url)
                    if same_host(next_url, start) and next_url not in visited and next_url not in queue:
                        queue.append(next_url)

                # Keep a visual diagnostic from the first page.
                if len(visited) == 1:
                    debug_dir = output_dir / "debug"
                    debug_dir.mkdir(parents=True, exist_ok=True)
                    try:
                        await page.screenshot(
                            path=str(debug_dir / "page-1.png"),
                            full_page=True,
                            animations="disabled",
                        )
                    except Exception as exc:
                        LOG.warning("Could not save diagnostic screenshot: %s", exc)

            cookie_list = await context.cookies()
        finally:
            await browser.close()

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "debug").mkdir(parents=True, exist_ok=True)
    (output_dir / "pages.json").write_text(
        json.dumps(page_diagnostics, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return discovered, cookie_list, browser_headers, page_diagnostics


def write_manifests(records: list[dict[str, Any]], output_dir: Path) -> None:
    json_path = output_dir / "manifest.json"
    json_path.write_text(
        json.dumps(records, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    csv_path = output_dir / "manifest.csv"
    fields = [
        "status", "file", "image_url", "final_url", "source_page", "page_link",
        "alt", "element_kind", "display_width_px", "display_height_px",
        "width_px", "height_px", "bytes", "error",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


async def async_main(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "thumbnails").mkdir(parents=True, exist_ok=True)

    discovered, cookies, headers, page_diagnostics = await collect_site(
        args.url, args.max_pages, output_dir
    )
    LOG.info(
        "Collected %d unique image candidates across %d page(s).",
        len(discovered), len(page_diagnostics)
    )

    if not discovered:
        raise RuntimeError(
            "No card images were detected. The site may have changed its markup, "
            "rendered cards differently, or blocked the browser. Check output/debug/page-1.png "
            "and output/pages.json from the workflow artifact."
        )

    records: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = []
        for item in discovered.values():
            futures.append(pool.submit(
                save_download,
                item["sources"],
                headers,
                cookies,
                output_dir / "thumbnails",
                {k: v for k, v in item.items() if k != "sources"},
            ))
        for future in as_completed(futures):
            record = future.result()
            records.append(record)
            if record["status"] == "downloaded":
                LOG.info("Saved %s (%s bytes)", record["file"], record["bytes"])
            else:
                LOG.warning("Could not download candidate: %s", record["error"])

    records.sort(key=lambda x: (x["status"] != "downloaded", x["source_page"], x["image_url"]))
    write_manifests(records, output_dir)

    successful = sum(r["status"] == "downloaded" for r in records)
    failed = len(records) - successful
    total_bytes = sum(r["bytes"] for r in records)
    LOG.info(
        "Finished: %d downloaded, %d failed, %.2f MiB saved.",
        successful, failed, total_bytes / (1024 * 1024)
    )

    if successful == 0:
        raise RuntimeError(
            "Image candidates were found, but none could be downloaded. "
            "Check the per-image errors in output/manifest.csv."
        )
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download the largest exposed card-thumbnail image candidates."
    )
    parser.add_argument("--url", default="https://allxh.live/", help="Starting page URL")
    parser.add_argument("--max-pages", type=int, default=3, help="Maximum same-host pages to scan")
    parser.add_argument("--workers", type=int, default=5, help="Concurrent image downloads")
    parser.add_argument("--output-dir", default="output", help="Output folder")
    args = parser.parse_args()
    if not 1 <= args.max_pages <= 50:
        parser.error("--max-pages must be between 1 and 50")
    if not 1 <= args.workers <= 12:
        parser.error("--workers must be between 1 and 12")
    return args


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    try:
        return asyncio.run(async_main(args))
    except KeyboardInterrupt:
        LOG.error("Interrupted.")
        return 130
    except Exception as exc:
        LOG.exception("Scraper failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
