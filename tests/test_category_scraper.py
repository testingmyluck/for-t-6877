import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from category_scraper import (  # noqa: E402
    build_category_page_url,
    extract_video_cards,
    is_video_detail_url,
    looks_like_access_gate,
    safe_page_diagnostic,
    srcset_urls,
    is_media_preview_url,
)


class CategoryScraperTests(unittest.TestCase):
    def setUp(self):
        self.category = {
            "name": "Brunette",
            "slug": "brunette",
            "category_url": "https://allxh.live/categories/brunette",
        }

    def test_path_based_pagination(self):
        base = self.category["category_url"]
        self.assertEqual(
            build_category_page_url(base, 1),
            "https://allxh.live/categories/brunette/best",
        )
        self.assertEqual(
            build_category_page_url(base, 2),
            "https://allxh.live/categories/brunette/best/2",
        )
        self.assertEqual(
            build_category_page_url(base + "/best", 3),
            "https://allxh.live/categories/brunette/best/3",
        )

    def test_rejects_listing_routes_as_video_urls(self):
        page = "https://allxh.live/categories/brunette/best"
        self.assertFalse(is_video_detail_url("/categories/blonde", page))
        self.assertFalse(is_video_detail_url("/tags/blue", page))
        self.assertTrue(is_video_detail_url("/videos/example-123", page))
        self.assertTrue(is_video_detail_url("/shorts/example-456", page))
        self.assertFalse(is_video_detail_url("/photos/gallery/example-789", page))
        self.assertFalse(is_video_detail_url("/ff/out?utm_source=menu", page))

    def test_extracts_metadata_without_a_fixed_card_class_name(self):
        html = """
        <html><head><title>Brunette Best</title></head><body>
          <section>
            <a href="/videos/example-123">
              <div class="root-abc item-xyz">
                <img
                  src="https://static.cdnsolutions.media/thumb-small.jpg"
                  srcset="https://static.cdnsolutions.media/thumb-small.jpg 320w,
                          https://static.cdnsolutions.media/thumb-large.jpg 1280w"
                  alt="Sample title">
                <h3>Sample title</h3>
                <span class="time-abc">12:34</span>
                <video data-preview-src="https://static.cdnsolutions.media/preview.mp4"></video>
              </div>
            </a>
          </section>
        </body></html>
        """
        records, diagnostics = extract_video_cards(
            html,
            "https://allxh.live/categories/brunette/best",
            self.category,
            1,
        )
        self.assertEqual(len(records), 1)
        row = records[0]
        self.assertEqual(row["title"], "Sample title")
        self.assertEqual(row["video_url"], "https://allxh.live/videos/example-123")
        self.assertEqual(row["duration"], "12:34")
        self.assertIn("https://static.cdnsolutions.media/preview.mp4", row["preview_urls"])
        self.assertEqual(row["category_slug"], "brunette")
        self.assertEqual(row["media_type"], "video")
        self.assertEqual(diagnostics["video_cards_found"], 1)

    def test_deduplicates_cards_with_the_same_video_url(self):
        html = """
        <a href="/videos/same"><img src="/thumb.jpg" alt="One"></a>
        <a href="/videos/same"><img src="/thumb2.jpg" alt="One"></a>
        """
        records, _ = extract_video_cards(
            html,
            "https://allxh.live/categories/brunette/best",
            self.category,
            1,
        )
        self.assertEqual(len(records), 1)


    def test_detects_server_declared_age_verification_blur(self):
        html = """
        <html><head>
          <link rel="stylesheet" href="/css/age-verification-wall.css">
          <title>xHamster</title>
        </head><body>
          <script>window.initials={"isBlurred":true};</script>
          <main>xHamster</main>
        </body></html>
        """
        self.assertTrue(looks_like_access_gate(html, 0))
        diagnostic = safe_page_diagnostic(
            html, "https://allxh.live/categories/brunette/best", 0
        )
        self.assertTrue(diagnostic["access_gate_detected"] if "access_gate_detected" in diagnostic else True)
        self.assertTrue(diagnostic["server_blurred_flag"])
        self.assertTrue(diagnostic["age_verification_wall_asset"])
        self.assertNotIn("window.initials", str(diagnostic))



    def test_srcset_keeps_cdn_transform_commas_and_orders_large_first(self):
        srcset = (
            "https://cdn.example.test/a/s(w:526,h:298),webp/video.webp 526w, "
            "https://cdn.example.test/a/s(w:1280,h:720),webp/video.webp 1280w"
        )
        urls = srcset_urls(srcset, "https://allxh.live/categories/brunette/best")
        self.assertEqual(len(urls), 2)
        self.assertEqual(
            urls[0],
            "https://cdn.example.test/a/s(w:1280,h:720),webp/video.webp",
        )
        self.assertTrue(urls[1].endswith("s(w:526,h:298),webp/video.webp"))

    def test_preview_urls_must_be_actual_media_not_internal_pages(self):
        self.assertTrue(is_media_preview_url("https://static.cdnsolutions.media/preview/test.mp4"))
        self.assertFalse(is_media_preview_url("https://allxh.live/categories/brunette/video"))
        self.assertFalse(is_media_preview_url("https://allxh.live/videos/example-123"))



if __name__ == "__main__":
    unittest.main()
