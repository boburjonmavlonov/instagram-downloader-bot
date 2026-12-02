import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from downloader import (
    extract_instagram_url,
    get_direct_media_items,
    is_video_file,
    is_image_file,
    resolve_redirect_if_needed,
    DownloadResult,
)
from handlers import _all_videos_have_dimensions
from video_utils import get_video_metadata, generate_thumbnail


class TestInstagramBot(unittest.TestCase):

    def test_extract_reel(self):
        text = "Salom! Mana bu videoni ko'ring: https://www.instagram.com/reel/C89abcdef/?igsh=xyz123 juda qiziq ekan!"
        url = extract_instagram_url(text)
        self.assertEqual(url, "https://www.instagram.com/reel/C89abcdef")

    def test_extract_post(self):
        text = "https://instagram.com/p/DF123456789/?utm_source=ig_web"
        url = extract_instagram_url(text)
        self.assertEqual(url, "https://instagram.com/p/DF123456789")

    def test_extract_share_reel(self):
        text = "Ko'ring: https://www.instagram.com/share/reel/ABCxyz123/"
        url = extract_instagram_url(text)
        self.assertEqual(url, "https://www.instagram.com/share/reel/ABCxyz123")

    def test_no_instagram_url(self):
        text = "Bu yerda instagram link yo'q, faqat https://google.com bor"
        url = extract_instagram_url(text)
        self.assertIsNone(url)

    def test_file_type_detection(self):
        self.assertTrue(is_video_file(Path("video.mp4")))
        self.assertTrue(is_video_file(Path("video.MOV")))
        self.assertFalse(is_video_file(Path("image.jpg")))

        self.assertTrue(is_image_file(Path("photo.jpg")))
        self.assertTrue(is_image_file(Path("photo.PNG")))
        self.assertTrue(is_image_file(Path("photo.webp")))
        self.assertFalse(is_image_file(Path("video.mp4")))

    def test_download_result_cleanup(self):
        temp_dir = Path("./downloads/test_clean_dir")
        temp_dir.mkdir(parents=True, exist_ok=True)
        sample_file = temp_dir / "sample.mp4"
        sample_file.write_text("dummy")

        res = DownloadResult(folder_path=temp_dir, files=[sample_file])
        self.assertTrue(temp_dir.exists())
        self.assertTrue(sample_file.exists())

        res.cleanup()
        self.assertFalse(temp_dir.exists())

    def test_video_metadata_nonexistent(self):
        meta = get_video_metadata(Path("nonexistent.mp4"))
        self.assertIsNone(meta.get("width"))
        self.assertIsNone(meta.get("height"))

    def test_thumbnail_nonexistent(self):
        thumb = generate_thumbnail(Path("nonexistent.mp4"))
        self.assertIsNone(thumb)

    @patch("downloader.parth_dl.InstagramDownloader")
    def test_get_direct_media_items_video_with_dims(self, mock_dl_cls):
        mock_dl = MagicMock()
        mock_dl.get_info.return_value = {
            "entries": [
                {
                    "kind": "video",
                    "formats": [{"url": "https://cdn.example.com/v.mp4", "width": 720, "height": 1280, "has_audio": True}],
                }
            ]
        }
        mock_dl._select_best_format.return_value = {
            "url": "https://cdn.example.com/v.mp4",
            "width": 720,
            "height": 1280,
        }
        mock_dl_cls.return_value = mock_dl

        items = get_direct_media_items("https://www.instagram.com/reel/ABC123/")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["width"], 720)
        self.assertEqual(items[0]["height"], 1280)

    @patch("downloader.parth_dl.InstagramDownloader")
    def test_get_direct_media_items_video_missing_dims_skips_direct_send(self, mock_dl_cls):
        mock_dl = MagicMock()
        mock_dl.get_info.return_value = {
            "entries": [
                {
                    "kind": "video",
                    "formats": [{"url": "https://cdn.example.com/v.mp4", "has_audio": True}],
                }
            ]
        }
        mock_dl._select_best_format.return_value = {"url": "https://cdn.example.com/v.mp4"}
        mock_dl_cls.return_value = mock_dl

        items = get_direct_media_items("https://www.instagram.com/reel/ABC123/")
        self.assertEqual(len(items), 1)
        self.assertFalse(_all_videos_have_dimensions(items))


if __name__ == "__main__":
    unittest.main()
