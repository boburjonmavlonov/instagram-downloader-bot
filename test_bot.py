import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from downloader import (
    DownloadResult,
    _select_youtube_format,
    extract_instagram_url,
    extract_media_url,
    extract_youtube_video_id,
    get_direct_media_items,
    is_audio_file,
    is_image_file,
    is_video_file,
)
from handlers import (
    _all_videos_have_dimensions,
    _cache_video_source,
    _get_cached_video_source,
)
from stats import BotStats


class TestMediaDownloaderBot(unittest.TestCase):

    def test_extract_reel(self):
        text = "Salom! Mana bu videoni ko'ring: https://www.instagram.com/reel/C89abcdef/?igsh=xyz123 juda qiziq ekan!"
        self.assertEqual(extract_instagram_url(text), "https://www.instagram.com/reel/C89abcdef")
        self.assertEqual(extract_media_url(text), ("instagram", "https://www.instagram.com/reel/C89abcdef"))

    def test_extract_post(self):
        text = "https://instagram.com/p/DF123456789/?utm_source=ig_web"
        self.assertEqual(extract_instagram_url(text), "https://instagram.com/p/DF123456789")

    def test_extract_share_reel(self):
        text = "Ko'ring: https://www.instagram.com/share/reel/ABCxyz123/"
        self.assertEqual(extract_instagram_url(text), "https://www.instagram.com/share/reel/ABCxyz123")

    def test_extract_tiktok(self):
        self.assertEqual(
            extract_media_url("Qara: https://www.tiktok.com/@user.name/video/7106594312292453675?is_from_webapp=1"),
            ("tiktok", "https://www.tiktok.com/@user.name/video/7106594312292453675"),
        )
        self.assertEqual(
            extract_media_url("https://vm.tiktok.com/ZM6abc123/"),
            ("tiktok", "https://vm.tiktok.com/ZM6abc123"),
        )
        self.assertEqual(
            extract_media_url("https://vt.tiktok.com/ZS2xyz789/"),
            ("tiktok", "https://vt.tiktok.com/ZS2xyz789"),
        )

    def test_extract_youtube_variants(self):
        self.assertEqual(
            extract_media_url("https://www.youtube.com/shorts/dQw4w9WgXcQ?feature=share"),
            ("youtube", "https://www.youtube.com/shorts/dQw4w9WgXcQ"),
        )
        self.assertEqual(
            extract_media_url("https://m.youtube.com/shorts/abc_123-XYZ"),
            ("youtube", "https://www.youtube.com/shorts/abc_123-XYZ"),
        )
        self.assertEqual(
            extract_media_url("https://www.youtube.com/watch?v=jNQXAC9IVRw&list=PL123&t=5s"),
            ("youtube", "https://www.youtube.com/watch?v=jNQXAC9IVRw"),
        )
        self.assertEqual(
            extract_media_url("https://youtu.be/jNQXAC9IVRw?si=abcdef"),
            ("youtube", "https://www.youtube.com/watch?v=jNQXAC9IVRw"),
        )
        self.assertEqual(
            extract_media_url("https://music.youtube.com/watch?v=jNQXAC9IVRw"),
            ("youtube", "https://www.youtube.com/watch?v=jNQXAC9IVRw"),
        )

    def test_extract_facebook_variants(self):
        self.assertEqual(
            extract_media_url("Qarang: https://www.facebook.com/reel/1195289147628387"),
            ("facebook", "https://www.facebook.com/reel/1195289147628387"),
        )
        self.assertEqual(
            extract_media_url("https://www.facebook.com/watch?v=1234567890"),
            ("facebook", "https://www.facebook.com/watch?v=1234567890"),
        )
        self.assertEqual(
            extract_media_url("https://www.facebook.com/share/r/1A2b3C4d5E/"),
            ("facebook", "https://www.facebook.com/share/r/1A2b3C4d5E"),
        )
        self.assertEqual(
            extract_media_url("https://fb.watch/abcdef123/"),
            ("facebook", "https://fb.watch/abcdef123"),
        )

    def test_extract_twitter_variants(self):
        self.assertEqual(
            extract_media_url("Qara: https://x.com/SpaceX/status/1845442658397049011?s=20"),
            ("twitter", "https://x.com/SpaceX/status/1845442658397049011"),
        )
        self.assertEqual(
            extract_media_url("https://twitter.com/user_1/status/1234567890"),
            ("twitter", "https://twitter.com/user_1/status/1234567890"),
        )
        self.assertEqual(
            extract_media_url("https://mobile.x.com/i/status/999888777"),
            ("twitter", "https://mobile.x.com/i/status/999888777"),
        )

    def test_select_youtube_format_respects_50mb_limit(self):
        fake_info = {
            "formats": [
                {"format_id": "137", "ext": "mp4", "height": 1080, "vcodec": "avc1", "acodec": "none", "filesize": 75 * 1024 * 1024, "tbr": 3000},
                {"format_id": "136", "ext": "mp4", "height": 720, "vcodec": "avc1", "acodec": "none", "filesize": 25 * 1024 * 1024, "tbr": 1500},
                {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a", "filesize": 3 * 1024 * 1024, "abr": 128},
            ]
        }
        self.assertEqual(_select_youtube_format(fake_info), "136+140")

    def test_no_supported_url(self):
        text = "Bu yerda link yo'q, faqat https://google.com bor"
        self.assertIsNone(extract_instagram_url(text))
        self.assertIsNone(extract_media_url(text))

    def test_file_type_detection(self):
        self.assertTrue(is_video_file(Path("video.mp4")))
        self.assertTrue(is_video_file(Path("video.MOV")))
        self.assertFalse(is_video_file(Path("image.jpg")))

        self.assertTrue(is_image_file(Path("photo.jpg")))
        self.assertTrue(is_image_file(Path("photo.PNG")))
        self.assertTrue(is_image_file(Path("photo.webp")))
        self.assertFalse(is_image_file(Path("video.mp4")))

        self.assertTrue(is_audio_file(Path("track.mp3")))
        self.assertTrue(is_audio_file(Path("track.M4A")))
        self.assertFalse(is_audio_file(Path("video.mp4")))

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
        self.assertTrue(_all_videos_have_dimensions(items))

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

    def test_video_source_cache(self):
        _cache_video_source(1001, 55, "tiktok", "https://vm.tiktok.com/ZM6abc123")
        cached = _get_cached_video_source(1001, 55)
        self.assertEqual(cached, {"platform": "tiktok", "url": "https://vm.tiktok.com/ZM6abc123"})

    def test_extract_youtube_video_id(self):
        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_youtube_video_id("https://www.youtube.com/shorts/abc_123-XYZ"), "abc_123-XYZ")
        self.assertEqual(extract_youtube_video_id("https://youtu.be/jNQXAC9IVRw"), "jNQXAC9IVRw")

    def test_stats_tracker(self):
        tmp_stats = Path("./downloads/test_stats.json")
        if tmp_stats.exists():
            tmp_stats.unlink()
        st = BotStats(stats_path=tmp_stats)
        st.record_media("instagram", user_id=10, chat_id=-100, success=True, elapsed_sec=1.5)
        st.record_media("tiktok", user_id=10, chat_id=-200, success=False, elapsed_sec=3.0, error_msg="private")
        st.record_script(user_id=20, chat_id=-100, success=True, elapsed_sec=2.1)

        snap = st.snapshot()
        self.assertEqual(snap["total_requests"], 2)
        self.assertEqual(snap["success_count"], 1)
        self.assertEqual(snap["error_count"], 1)
        self.assertEqual(snap["scripts_count"], 1)
        self.assertEqual(snap["unique_users"], 2)
        self.assertEqual(snap["unique_chats"], 2)
        self.assertEqual(snap["platforms"]["instagram"], 1)
        self.assertEqual(snap["platforms"]["tiktok"], 1)
        if tmp_stats.exists():
            tmp_stats.unlink()


if __name__ == "__main__":
    unittest.main()
