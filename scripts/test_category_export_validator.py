import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("validate_category_exports.py")


class CategoryExportValidatorTests(unittest.TestCase):
    def write_export(self, folder, slug, videos):
        path = folder / ("allxh-videos-" + slug + ".json")
        payload = {
            "category": {
                "name": slug.title(),
                "slug": slug,
                "category_url": "https://allxh.live/categories/" + slug,
                "best_url": "https://allxh.live/categories/" + slug + "/best",
            },
            "pages_scraped": 2,
            "total_videos": len(videos),
            "videos": videos,
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_combines_and_deduplicates_across_category_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input"
            output = root / "output"
            source.mkdir()

            shared_video = {
                "video_id": "video-1",
                "title": "Example title",
                "video_url": "https://allxh.live/video/video-1",
                "thumbnail_url": "https://cdn.example.test/thumb.webp",
                "duration": "12:34",
                "preview_urls": ["https://cdn.example.test/preview.mp4"],
                "tags": [{"name": "tag1", "url": "https://allxh.live/tags/tag1"}],
            }

            self.write_export(source, "brunette", [shared_video])
            self.write_export(source, "blonde", [shared_video])

            result = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--input-dir", str(source),
                    "--output-dir", str(output),
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            rows = [
                json.loads(line)
                for line in (output / "allxh-videos.ndjson").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["category_slugs"], ["blonde", "brunette"])
            self.assertEqual(rows[0]["thumbnail_url"], shared_video["thumbnail_url"])
            self.assertEqual(rows[0]["duration"], "12:34")

            summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["category_files_valid"], 2)
            self.assertEqual(summary["unique_videos"], 1)
            self.assertEqual(summary["duplicate_video_urls_merged"], 1)

    def test_rejects_missing_video_array(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input"
            output = root / "output"
            source.mkdir()
            (source / "broken.json").write_text(
                json.dumps({"category": {"slug": "broken"}}),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable, str(SCRIPT),
                    "--input-dir", str(source),
                    "--output-dir", str(output),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("videos array", result.stderr)

if __name__ == "__main__":
    unittest.main()
