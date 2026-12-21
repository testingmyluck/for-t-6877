import unittest

from thumbnail_scraper import image_extension, parse_srcset, same_host


class ThumbnailScraperTests(unittest.TestCase):
    def test_parse_srcset_selects_largest_width(self):
        value = "small.jpg 320w, medium.jpg 800w, large.jpg 1600w"
        self.assertEqual(parse_srcset(value), "large.jpg")

    def test_parse_srcset_selects_largest_density(self):
        value = "one.jpg 1x, two.jpg 2x, three.jpg 3x"
        self.assertEqual(parse_srcset(value), "three.jpg")

    def test_parse_srcset_without_descriptor(self):
        self.assertEqual(parse_srcset("plain.jpg"), "plain.jpg")

    def test_same_host(self):
        self.assertTrue(same_host("https://cdn.example.test/a.jpg", "https://cdn.example.test/"))
        self.assertFalse(same_host("https://other.example.test/a.jpg", "https://cdn.example.test/"))

    def test_detect_png_by_signature(self):
        png_header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
        self.assertEqual(image_extension("", png_header, "https://x.test/no-extension"), ".png")

    def test_detect_webp_by_signature(self):
        webp_header = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 20
        self.assertEqual(image_extension("", webp_header, "https://x.test/image"), ".webp")


if __name__ == "__main__":
    unittest.main()
