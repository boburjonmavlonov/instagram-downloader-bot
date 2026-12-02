import json
import logging
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import parth_dl
import yt_dlp
from pytubefix import YouTube

from config import COOKIES_FILE, DOWNLOAD_DIR, MAX_FILE_SIZE_BYTES, YOUTUBE_COOKIES_FILE

logger = logging.getLogger(__name__)

INSTAGRAM_REGEX = re.compile(
    r'(https?://(?:www\.)?(?:instagram\.com|instagr\.am)/(?:p|reel|reels|tv|share/(?:reel|p))/[A-Za-z0-9_-]+)',
    re.IGNORECASE,
)

TIKTOK_REGEX = re.compile(
    r'(https?://(?:(?:www|vm|vt|m)\.)?tiktok\.com/(?:@[^/\s?]+/(?:video|photo)/\d+|t/[A-Za-z0-9_-]+|[A-Za-z0-9_-]+))',
    re.IGNORECASE,
)

YOUTUBE_URL_REGEX = re.compile(
    r'(https?://(?:(?:www|m|music)\.)?(?:youtube\.com/(?:shorts/[A-Za-z0-9_-]+|live/[A-Za-z0-9_-]+|watch\?[^\s]+)|youtu\.be/[A-Za-z0-9_-]+))',
    re.IGNORECASE,
)

FACEBOOK_URL_REGEX = re.compile(
    r'(https?://(?:(?:www|m|web|l)\.)?(?:facebook\.com/(?:reel/[^\s/?#]+|watch(?:/live)?/?\?[^\s]+|share/(?:r|v|p)/[^\s/?#]+|[^/\s]+/videos/[^\s?#]+|video\.php\?[^\s]+|permalink\.php\?[^\s]+)|fb\.watch/[^\s/?#]+))',
    re.IGNORECASE,
)

TWITTER_URL_REGEX = re.compile(
    r'(https?://(?:(?:www|mobile|m)\.)?(?:twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com|fixupx\.com|fixvx\.com)/[^\s/?#]+/status/\d+)',
    re.IGNORECASE,
)

VIDEO_EXTENSIONS = {'.mp4', '.mov', '.avi', '.mkv', '.webm'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.heic'}
AUDIO_EXTENSIONS = {'.mp3', '.m4a', '.ogg', '.opus', '.wav'}
DEFAULT_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': '*/*',
    'Referer': 'https://www.instagram.com/',
}

# YouTube uchun bir nechta client ketma-ket sinab ko'riladi (cloud/lokal farqini yengish uchun)
YOUTUBE_CLIENT_CANDIDATES: List[Optional[List[str]]] = [
    ["mweb"],
    ["tv"],
    ["web_safari"],
    ["android"],
    ["android_vr"],
    None,  # yt-dlp default (Render'da deno + yt-dlp-ejs bilan ishlaydi)
    ["ios"],
]


def _normalize_youtube_url(raw_url: str) -> Optional[str]:
    """YouTube URL'dan playlist/tracking parametrlarni tozalab, canonical URL qaytaradi."""
    parsed = urllib.parse.urlparse(raw_url)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip('/')

    if 'youtu.be' in host:
        vid = path.lstrip('/').split('/')[0]
        return f"https://www.youtube.com/watch?v={vid}" if vid else None

    if path.startswith('/shorts/'):
        vid = path.split('/')[2] if len(path.split('/')) > 2 else ''
        return f"https://www.youtube.com/shorts/{vid}" if vid else None

    if path.startswith('/live/'):
        vid = path.split('/')[2] if len(path.split('/')) > 2 else ''
        return f"https://www.youtube.com/watch?v={vid}" if vid else None

    if path == '/watch':
        qs = urllib.parse.parse_qs(parsed.query)
        vid = (qs.get('v') or [''])[0]
        return f"https://www.youtube.com/watch?v={vid}" if vid else None

    return None


def extract_media_url(text: str) -> Optional[Tuple[str, str]]:
    """
    Xabar matnidan Instagram, TikTok yoki YouTube havolasini aniqlaydi.
    Qaytaradi: (platform, clean_url) yoki None.
    """
    if not text:
        return None

    ig_match = INSTAGRAM_REGEX.search(text)
    if ig_match:
        return "instagram", ig_match.group(1).split('?')[0].rstrip('/')

    tt_match = TIKTOK_REGEX.search(text)
    if tt_match:
        return "tiktok", tt_match.group(1).split('?')[0].rstrip('/')

    yt_match = YOUTUBE_URL_REGEX.search(text)
    if yt_match:
        clean_yt = _normalize_youtube_url(yt_match.group(1))
        if clean_yt:
            return "youtube", clean_yt

    fb_match = FACEBOOK_URL_REGEX.search(text)
    if fb_match:
        return "facebook", fb_match.group(1).rstrip('/')

    tw_match = TWITTER_URL_REGEX.search(text)
    if tw_match:
        return "twitter", tw_match.group(1).split('?')[0].rstrip('/')

    return None


def extract_instagram_url(text: str) -> Optional[str]:
    """Moslik (backward-compatibility) uchun Instagram havolasini ajratadi."""
    res = extract_media_url(text)
    if res and res[0] == "instagram":
        return res[1]
    return None


def resolve_redirect_if_needed(url: str) -> str:
    """Agar havola instagram.com/share bo'lsa, haqiqiy yo'naltirilgan URL ni oladi."""
    if '/share/' in url:
        try:
            req = urllib.request.Request(
                url,
                headers={'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)'},
            )
            with urllib.request.urlopen(req, timeout=8) as response:
                final_url = response.geturl()
                clean = extract_instagram_url(final_url)
                if clean:
                    return clean
        except Exception as e:
            logger.warning(f"Share link redirect resolving failed for {url}: {e}")
    return url


class DownloadResult:
    def __init__(
        self,
        folder_path: Path,
        files: List[Path],
        caption: Optional[str] = None,
        title: Optional[str] = None,
        performer: Optional[str] = None,
        duration: Optional[int] = None,
    ):
        self.folder_path = folder_path
        self.files = files
        self.caption = caption
        self.title = title
        self.performer = performer
        self.duration = duration

    def cleanup(self):
        """Vaqtinchalik yuklangan fayllar va papkani o'chiradi."""
        if self.folder_path and self.folder_path.exists():
            try:
                shutil.rmtree(self.folder_path, ignore_errors=True)
            except Exception as e:
                logger.error(f"Fayllarni tozalashda xatolik: {e}")


def is_video_file(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTENSIONS


def is_image_file(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTENSIONS


def is_audio_file(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_EXTENSIONS


def get_direct_media_items(url: str) -> List[Dict[str, Any]]:
    """
    Instagram uchun tezkor usul: bir marta get_info chaqirib, CDN havolalari
    va media o'lchamlarini oladi.
    """
    t0 = time.monotonic()
    resolved_url = resolve_redirect_if_needed(url)
    dl = parth_dl.InstagramDownloader(quiet=True, rate_limit=False)
    info = dl.get_info(resolved_url)
    entries = info.get('entries') or []
    items: List[Dict[str, Any]] = []

    for entry in entries:
        kind = entry.get('kind')
        formats = entry.get('formats') or []
        if not formats:
            continue
        fmt = dl._select_best_format(formats, 'best')
        if not fmt or not fmt.get('url'):
            continue

        width = fmt.get('width')
        height = fmt.get('height')

        items.append({
            'kind': kind,
            'url': fmt['url'],
            'width': int(width) if width else None,
            'height': int(height) if height else None,
        })

    logger.info(f"get_direct_media_items ({len(items)} ta) {time.monotonic() - t0:.2f}s da tugadi")
    return items


def _download_url_to_file(url: str, out_path: Path, headers: Optional[Dict[str, str]] = None) -> Path:
    req = urllib.request.Request(url, headers=headers or DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        with open(out_path, "wb") as f:
            shutil.copyfileobj(resp, f, length=65536)
    return out_path


def download_from_direct_items(items: List[Dict[str, Any]]) -> DownloadResult:
    """
    Allaqachon olingan CDN URL'larni get_info ni qayta chaqirmasdan
    to'g'ridan-to'g'ri diskka yuklaydi.
    """
    t0 = time.monotonic()
    session_id = f"ig_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    files: List[Path] = []
    try:
        for idx, item in enumerate(items[:10], start=1):
            ext = ".mp4" if item["kind"] == "video" else ".jpg"
            out_path = target_dir / f"media_{idx:02d}{ext}"
            _download_url_to_file(item["url"], out_path)

            if out_path.exists() and out_path.stat().st_size > 0:
                if out_path.stat().st_size <= MAX_FILE_SIZE_BYTES:
                    files.append(out_path)
                else:
                    logger.warning(f"Fayl hajmi 50MB dan katta: {out_path.name}")
    except Exception as e:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise e

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan media hajmi limitdan oshdi yoki bo'sh.")

    logger.info(f"download_from_direct_items ({len(files)} ta) {time.monotonic() - t0:.2f}s da yuklandi")
    return DownloadResult(folder_path=target_dir, files=files)


def _select_youtube_format(info: Dict[str, Any], max_bytes: int = 47 * 1024 * 1024) -> str:
    """
    Telegram 50 MB limitiga sig'adigan eng sifatli YouTube MP4 formatini tanlaydi
    (avval H.264/avc1 va 1080p/720p/480p/360p bo'yicha saralaydi).
    """
    formats = info.get("formats") or []
    audios = [
        f for f in formats
        if f.get("ext") == "m4a" and f.get("vcodec") == "none" and f.get("acodec") != "none"
    ]
    audios.sort(key=lambda f: f.get("abr") or 0, reverse=True)

    videos = [
        f for f in formats
        if f.get("ext") == "mp4"
        and f.get("vcodec") not in (None, "none")
        and (f.get("height") or 0) <= 1080
    ]
    videos.sort(
        key=lambda f: (
            f.get("height") or 0,
            1 if str(f.get("vcodec", "")).startswith("avc1") else 0,
            f.get("tbr") or 0,
        ),
        reverse=True,
    )

    for v in videos:
        v_size = v.get("filesize") or v.get("filesize_approx") or 0
        has_audio = v.get("acodec") not in (None, "none")
        if has_audio:
            if not v_size or v_size <= max_bytes:
                return str(v["format_id"])
        else:
            for a in audios:
                a_size = a.get("filesize") or a.get("filesize_approx") or 0
                if (not v_size and not a_size) or (v_size + a_size <= max_bytes):
                    return f"{v['format_id']}+{a['format_id']}"

    return "best[ext=mp4]/best"


def _get_youtube_cookiefile() -> Optional[str]:
    if YOUTUBE_COOKIES_FILE.exists() and YOUTUBE_COOKIES_FILE.stat().st_size > 0:
        return str(YOUTUBE_COOKIES_FILE)
    if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
        return str(COOKIES_FILE)
    return None


def _clean_yt_error(err: Exception) -> str:
    msg = str(err).replace("ERROR: ", "").strip()
    if "Sign in to confirm you" in msg or "bot" in msg.lower():
        return "YouTube server IP'ni chekladi (bot tekshiruvi). YOUTUBE_COOKIES qo'shish talab etiladi."
    if len(msg) > 180:
        msg = msg[:180] + "..."
    return msg


def download_with_yt_dlp(url: str, target_dir: Path, platform: str = "instagram") -> List[Path]:
    """yt_dlp orqali Instagram yoki TikTok mediasini yuklaydi."""
    out_tmpl = str(target_dir / '%(id)s_%(autonumber)02d.%(ext)s')
    ydl_opts: Dict[str, Any] = {
        'outtmpl': out_tmpl,
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'noplaylist': True,
        'format': 'best[ext=mp4]/best',
        'socket_timeout': 15,
        'retries': 1,
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/125.0.0.0 Safari/537.36'
            ),
        },
    }

    if platform == "instagram" and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
        ydl_opts['cookiefile'] = str(COOKIES_FILE)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    downloaded = []
    for f in sorted(target_dir.iterdir()):
        if f.is_file() and (is_video_file(f) or is_image_file(f)):
            downloaded.append(f)
    return downloaded


def _download_tiktok_via_tikwm(url: str, target_dir: Path) -> List[Path]:
    """Tezkor TikTok yuklash (watermarksiz HD video yoki rasmlar karuseli)."""
    api_url = "https://www.tikwm.com/api/?" + urllib.parse.urlencode({"url": url, "hd": 1})
    req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    if payload.get("code") != 0 or not payload.get("data"):
        raise RuntimeError(f"tikwm xatosi: {payload.get('msg')}")

    data = payload["data"]
    files: List[Path] = []

    images = data.get("images") or []
    if images:
        for idx, img_url in enumerate(images[:10], start=1):
            out_path = target_dir / f"tiktok_{idx:02d}.jpg"
            _download_url_to_file(img_url, out_path, headers={"User-Agent": "Mozilla/5.0"})
            if out_path.exists() and out_path.stat().st_size > 0:
                files.append(out_path)
        return files

    hd_url = data.get("hdplay")
    hd_size = data.get("hd_size") or 0
    play_url = data.get("play")

    video_url = hd_url if (hd_url and (not hd_size or hd_size <= MAX_FILE_SIZE_BYTES)) else play_url
    if not video_url:
        video_url = hd_url or play_url
    if not video_url:
        raise RuntimeError("TikTok video havolasi topilmadi")

    out_path = target_dir / "tiktok_video.mp4"
    _download_url_to_file(video_url, out_path, headers={"User-Agent": "Mozilla/5.0"})
    if out_path.exists() and out_path.stat().st_size > 0:
        files.append(out_path)
    return files


def download_tiktok_media(url: str) -> DownloadResult:
    """TikTok video yoki rasm karuselini watermarksiz yuklaydi (tikwm + yt-dlp zaxira)."""
    t0 = time.monotonic()
    session_id = f"tt_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    files: List[Path] = []
    try:
        files = _download_tiktok_via_tikwm(url, target_dir)
    except Exception as e:
        logger.warning(f"tikwm xatosi, yt-dlp ga o'tilmoqda: {e}")

    if not files:
        try:
            files = download_with_yt_dlp(url, target_dir, platform="tiktok")
        except Exception as e:
            logger.error(f"TikTok yt-dlp xatosi: {e}")

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise RuntimeError("TikTok mediasini yuklab bo'lmadi.")

    valid_files = [f for f in files if f.stat().st_size <= MAX_FILE_SIZE_BYTES]
    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan TikTok media hajmi 50 MB dan oshib ketdi.")

    logger.info(f"TikTok ({len(valid_files)} ta) {time.monotonic() - t0:.2f}s da yuklandi")
    return DownloadResult(folder_path=target_dir, files=valid_files)


def _download_youtube_video_pytubefix(url: str, target_dir: Path) -> List[Path]:
    """pytubefix orqali zaxira YouTube video yuklash."""
    for client in ("ANDROID", "ANDROID_VR", "IOS"):
        try:
            yt = YouTube(url, client=client)
            # Avval 50 MB ichidagi progressive stream qidiramiz
            prog_streams = [
                s for s in yt.streams.filter(progressive=True, file_extension="mp4").order_by("resolution").desc()
                if not s.filesize or s.filesize <= MAX_FILE_SIZE_BYTES
            ]
            if prog_streams:
                out = prog_streams[0].download(output_path=str(target_dir), filename="yt_video.mp4")
                p = Path(out)
                if p.exists() and p.stat().st_size > 0:
                    return [p]

            # Adaptive video + audio
            v_streams = [
                s for s in yt.streams.filter(adaptive=True, only_video=True, file_extension="mp4").order_by("resolution").desc()
                if (int(str(s.resolution or "0").rstrip("p") or 0) <= 1080)
                and (not s.filesize or s.filesize <= 42 * 1024 * 1024)
            ]
            a_stream = yt.streams.get_audio_only()
            if v_streams and a_stream:
                v_file = Path(v_streams[0].download(output_path=str(target_dir), filename="v_only.mp4"))
                a_file = Path(a_stream.download(output_path=str(target_dir), filename="a_only.m4a"))
                merged = target_dir / "yt_merged.mp4"
                cmd = ["ffmpeg", "-y", "-i", str(v_file), "-i", str(a_file), "-c", "copy", str(merged)]
                res = subprocess.run(cmd, capture_output=True, timeout=45)
                if res.returncode == 0 and merged.exists() and merged.stat().st_size > 0:
                    return [merged]
        except Exception as e:
            logger.warning(f"pytubefix video ({client}) failed: {e}")
    return []


def _download_youtube_audio_pytubefix(url: str, target_dir: Path) -> Tuple[List[Path], Optional[str], Optional[str], Optional[int]]:
    """pytubefix orqali zaxira YouTube audio (MP3) yuklash."""
    for client in ("ANDROID", "ANDROID_VR", "IOS"):
        try:
            yt = YouTube(url, client=client)
            a_stream = yt.streams.get_audio_only()
            if not a_stream:
                continue
            raw_path = Path(a_stream.download(output_path=str(target_dir), filename="raw_audio.m4a"))
            mp3_path = target_dir / "yt_audio.mp3"
            cmd = ["ffmpeg", "-y", "-i", str(raw_path), "-vn", "-ab", "192k", str(mp3_path)]
            res = subprocess.run(cmd, capture_output=True, timeout=45)
            if res.returncode == 0 and mp3_path.exists() and mp3_path.stat().st_size > 0:
                return [mp3_path], yt.title, yt.author, int(yt.length) if yt.length else None
        except Exception as e:
            logger.warning(f"pytubefix audio ({client}) failed: {e}")
    return [], None, None, None


PIPED_INSTANCES = [
    "https://api.piped.private.coffee",
]


def extract_youtube_video_id(url: str) -> Optional[str]:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.rstrip("/")
    if "youtu.be" in parsed.netloc.lower():
        return path.lstrip("/").split("/")[0] or None
    if path.startswith("/shorts/") or path.startswith("/live/"):
        parts = path.split("/")
        return parts[2] if len(parts) > 2 else None
    if path == "/watch":
        qs = urllib.parse.parse_qs(parsed.query)
        return (qs.get("v") or [""])[0] or None
    return None


def _download_youtube_via_piped(
    url: str,
    target_dir: Path,
    audio_only: bool = False,
) -> Tuple[List[Path], Optional[str], Optional[str], Optional[int]]:
    """
    Render IP'si YouTube tomonidan bloklanganda ochiq Piped proxy serverlari orqali
    video yoki MP3 audio yuklaydi.
    """
    vid = extract_youtube_video_id(url)
    if not vid:
        return [], None, None, None

    for base in PIPED_INSTANCES:
        try:
            req = urllib.request.Request(f"{base}/streams/{vid}", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as r:
                data = json.loads(r.read().decode("utf-8"))

            title = data.get("title")
            uploader = data.get("uploader")
            duration = int(data["duration"]) if data.get("duration") else None

            if audio_only:
                audio_streams = [
                    a for a in (data.get("audioStreams") or [])
                    if a.get("url") and (not a.get("contentLength") or int(a["contentLength"]) <= MAX_FILE_SIZE_BYTES)
                ]
                audio_streams.sort(key=lambda a: a.get("bitrate") or 0, reverse=True)
                if audio_streams:
                    raw_path = target_dir / "piped_audio.m4a"
                    _download_url_to_file(audio_streams[0]["url"], raw_path, headers={"User-Agent": "Mozilla/5.0"})
                    mp3_path = target_dir / "piped_audio.mp3"
                    res = subprocess.run(
                        ["ffmpeg", "-y", "-i", str(raw_path), "-vn", "-ab", "192k", str(mp3_path)],
                        capture_output=True,
                        timeout=45,
                    )
                    if res.returncode == 0 and mp3_path.exists() and mp3_path.stat().st_size > 0:
                        return [mp3_path], title, uploader, duration

            # Video (yoki audioStreams bo'lmagan holatda combined MP4 dan MP3 ajratish)
            video_streams = [
                v for v in (data.get("videoStreams") or [])
                if v.get("url")
                and not v.get("videoOnly")
                and v.get("format") in ("MPEG_4", "MP4")
                and "LBRY" not in (v.get("quality") or "").upper()
                and "HLS" not in (v.get("quality") or "").upper()
                and (not v.get("contentLength") or int(v["contentLength"]) <= MAX_FILE_SIZE_BYTES)
            ]
            # Sifat bo'yicha saralash (720p > 480p > 360p)
            video_streams.sort(
                key=lambda v: int(re.sub(r"\D", "", v.get("quality") or "0") or 0),
                reverse=True,
            )

            if video_streams:
                mp4_path = target_dir / "piped_video.mp4"
                _download_url_to_file(video_streams[0]["url"], mp4_path, headers={"User-Agent": "Mozilla/5.0"})
                if mp4_path.exists() and mp4_path.stat().st_size > 0:
                    if not audio_only:
                        return [mp4_path], title, uploader, duration
                    mp3_path = target_dir / "piped_audio.mp3"
                    res = subprocess.run(
                        ["ffmpeg", "-y", "-i", str(mp4_path), "-vn", "-ab", "192k", str(mp3_path)],
                        capture_output=True,
                        timeout=45,
                    )
                    if res.returncode == 0 and mp3_path.exists() and mp3_path.stat().st_size > 0:
                        return [mp3_path], title, uploader, duration
        except Exception as e:
            logger.warning(f"Piped fallback ({base}) failed for {vid}: {e}")

    return [], None, None, None


def download_youtube_video(url: str) -> DownloadResult:
    """YouTube video / Shorts ni MP4 formatda yuklaydi (ko'p clientli yt-dlp + pytubefix)."""
    t0 = time.monotonic()
    session_id = f"yt_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    cookiefile = _get_youtube_cookiefile()
    last_err: Optional[Exception] = None
    files: List[Path] = []

    for client in YOUTUBE_CLIENT_CANDIDATES:
        try:
            base_opts: Dict[str, Any] = {
                'outtmpl': str(target_dir / '%(id)s_%(autonumber)02d.%(ext)s'),
                'quiet': True,
                'no_warnings': True,
                'noprogress': True,
                'noplaylist': True,
                'merge_output_format': 'mp4',
                'socket_timeout': 15,
                'retries': 1,
            }
            if client is not None:
                base_opts['extractor_args'] = {'youtube': {'player_client': client}}
            if cookiefile:
                base_opts['cookiefile'] = cookiefile

            with yt_dlp.YoutubeDL({**base_opts, 'skip_download': True}) as ydl_probe:
                info = ydl_probe.extract_info(url, download=False)
                base_opts['format'] = _select_youtube_format(info) if info else 'best[ext=mp4]/best'

            with yt_dlp.YoutubeDL(base_opts) as ydl:
                ydl.download([url])

            files = [f for f in sorted(target_dir.iterdir()) if f.is_file() and is_video_file(f)]
            if files:
                logger.info(f"YouTube video yt-dlp ({client}) bilan {time.monotonic() - t0:.2f}s da yuklandi")
                break
        except Exception as e:
            last_err = e
            logger.warning(f"YouTube video yt-dlp ({client}) xatosi: {e}")
            # Eski yarim fayllarni tozalaymiz
            for f in target_dir.iterdir():
                if f.is_file():
                    f.unlink(missing_ok=True)

    if not files:
        files = _download_youtube_video_pytubefix(url, target_dir)

    if not files:
        files, _, _, _ = _download_youtube_via_piped(url, target_dir, audio_only=False)

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        reason = _clean_yt_error(last_err) if last_err else "YouTube videosini yuklab bo'lmadi."
        raise RuntimeError(reason)

    valid_files = [f for f in files if f.stat().st_size <= MAX_FILE_SIZE_BYTES]
    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("YouTube video hajmi 50 MB dan oshib ketdi.")

    return DownloadResult(folder_path=target_dir, files=valid_files)


def download_youtube_audio(url: str) -> DownloadResult:
    """YouTube video / Shorts dan MP3 audio yuklaydi (ko'p clientli yt-dlp + pytubefix)."""
    t0 = time.monotonic()
    session_id = f"yta_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    cookiefile = _get_youtube_cookiefile()
    last_err: Optional[Exception] = None
    audio_files: List[Path] = []
    title: Optional[str] = None
    performer: Optional[str] = None
    duration: Optional[int] = None

    for client in YOUTUBE_CLIENT_CANDIDATES:
        try:
            ydl_opts: Dict[str, Any] = {
                'outtmpl': str(target_dir / '%(id)s.%(ext)s'),
                'quiet': True,
                'no_warnings': True,
                'noprogress': True,
                'noplaylist': True,
                'format': 'bestaudio[ext=m4a]/bestaudio/best',
                'socket_timeout': 15,
                'retries': 1,
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192',
                }],
            }
            if client is not None:
                ydl_opts['extractor_args'] = {'youtube': {'player_client': client}}
            if cookiefile:
                ydl_opts['cookiefile'] = cookiefile

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if info:
                    title = info.get("title")
                    performer = info.get("uploader") or info.get("channel")
                    dur = info.get("duration")
                    duration = int(dur) if dur else None

            audio_files = [f for f in sorted(target_dir.iterdir()) if f.is_file() and is_audio_file(f)]
            if audio_files:
                logger.info(f"YouTube audio yt-dlp ({client}) bilan {time.monotonic() - t0:.2f}s da yuklandi")
                break
        except Exception as e:
            last_err = e
            logger.warning(f"YouTube audio yt-dlp ({client}) xatosi: {e}")
            for f in target_dir.iterdir():
                if f.is_file():
                    f.unlink(missing_ok=True)

    if not audio_files:
        audio_files, title, performer, duration = _download_youtube_audio_pytubefix(url, target_dir)

    if not audio_files:
        audio_files, title, performer, duration = _download_youtube_via_piped(url, target_dir, audio_only=True)

    if not audio_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        reason = _clean_yt_error(last_err) if last_err else "YouTube audiosini yuklab bo'lmadi."
        raise RuntimeError(reason)

    valid_files = [f for f in audio_files if f.stat().st_size <= MAX_FILE_SIZE_BYTES]
    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan audio hajmi 50 MB dan oshib ketdi.")

    return DownloadResult(
        folder_path=target_dir,
        files=valid_files,
        title=title,
        performer=performer,
        duration=duration,
    )


def download_instagram_media_fallback(url: str) -> DownloadResult:
    """Faqat direct extract ishlamagan holatlarda yt_dlp zaxira usulini ishga tushiradi."""
    t0 = time.monotonic()
    resolved_url = resolve_redirect_if_needed(url)
    session_id = f"ig_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    files: List[Path] = []
    try:
        logger.info(f"yt_dlp zaxira usuli bilan yuklanmoqda: {resolved_url}")
        files = download_with_yt_dlp(resolved_url, target_dir, platform="instagram")
    except Exception as e:
        logger.error(f"yt_dlp xatosi ({time.monotonic() - t0:.2f}s): {e}")

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise RuntimeError("Instagram postini yuklab bo'lmadi. Post yopiq (private) bo'lishi yoki cheklov qo'yilgan.")

    valid_files = [f for f in files if f.stat().st_size <= MAX_FILE_SIZE_BYTES]
    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan media hajmi Telegram limitidan (50 MB) oshib ketdi.")

    logger.info(f"yt_dlp orqali {len(valid_files)} ta fayl {time.monotonic() - t0:.2f}s da yuklandi")
    return DownloadResult(folder_path=target_dir, files=valid_files)


def _resolve_facebook_url(url: str) -> str:
    """fb.watch yoki facebook.com/share/... havolalarini haqiqiy video URL ga yo'naltiradi."""
    if 'fb.watch' in url.lower() or '/share/' in url.lower():
        try:
            req = urllib.request.Request(
                url,
                headers={
                    'User-Agent': (
                        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/125.0.0.0 Safari/537.36'
                    ),
                    'Accept': 'text/html,application/xhtml+xml',
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                final_url = resp.geturl()
                if final_url and 'facebook.com' in final_url and '/login' not in final_url:
                    return final_url
        except Exception as e:
            logger.warning(f"Facebook redirect resolving failed for {url}: {e}")
    return url


def download_facebook_media(url: str) -> DownloadResult:
    """Facebook video va Reels larni yuklaydi."""
    t0 = time.monotonic()
    resolved_url = _resolve_facebook_url(url)
    session_id = f"fb_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    ydl_opts: Dict[str, Any] = {
        'outtmpl': str(target_dir / '%(id)s_%(autonumber)02d.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'noplaylist': True,
        'merge_output_format': 'mp4',
        'socket_timeout': 15,
        'retries': 1,
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/125.0.0.0 Safari/537.36'
            ),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
        },
    }

    files: List[Path] = []
    last_err: Optional[Exception] = None
    try:
        with yt_dlp.YoutubeDL({**ydl_opts, 'skip_download': True}) as ydl_probe:
            info = ydl_probe.extract_info(resolved_url, download=False)
            ydl_opts['format'] = _select_youtube_format(info) if info else 'best[ext=mp4]/best'
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([resolved_url])
        files = [f for f in sorted(target_dir.iterdir()) if f.is_file() and (is_video_file(f) or is_image_file(f))]
    except Exception as e:
        last_err = e
        logger.error(f"Facebook yt-dlp xatosi ({time.monotonic() - t0:.2f}s): {e}")

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        msg = str(last_err).replace("ERROR: ", "").strip()[:180] if last_err else "Facebook videosini yuklab bo'lmadi."
        raise RuntimeError(msg)

    valid_files = [f for f in files if f.stat().st_size <= MAX_FILE_SIZE_BYTES]
    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan Facebook video hajmi 50 MB dan oshib ketdi.")

    logger.info(f"Facebook ({len(valid_files)} ta) {time.monotonic() - t0:.2f}s da yuklandi")
    return DownloadResult(folder_path=target_dir, files=valid_files)


def _extract_twitter_path(url: str) -> Optional[str]:
    m = re.search(r'/([^/?#]+/status/\d+)', url)
    return m.group(1) if m else None


def get_twitter_direct_items(url: str) -> List[Dict[str, Any]]:
    """
    Twitter / X uchun tezkor API (fxtwitter / vxtwitter) orqali to'g'ridan-to'g'ri
    video va rasm havolalarini oladi.
    """
    t0 = time.monotonic()
    tw_path = _extract_twitter_path(url)
    if not tw_path:
        return []

    items: List[Dict[str, Any]] = []

    # 1-urinish: api.fxtwitter.com
    try:
        req = urllib.request.Request(
            f"https://api.fxtwitter.com/{tw_path}",
            headers={"User-Agent": "TwitterBot/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        media_all = ((data.get("tweet") or {}).get("media") or {}).get("all") or []
        for m in media_all:
            m_type = m.get("type")
            m_url = m.get("url")
            if not m_url:
                continue
            if m_type in ("video", "gif"):
                items.append({
                    "kind": "video",
                    "url": m_url,
                    "width": int(m["width"]) if m.get("width") else None,
                    "height": int(m["height"]) if m.get("height") else None,
                })
            elif m_type == "photo":
                items.append({
                    "kind": "image",
                    "url": m_url,
                    "width": int(m["width"]) if m.get("width") else None,
                    "height": int(m["height"]) if m.get("height") else None,
                })
        if items:
            logger.info(f"fxtwitter ({len(items)} ta) {time.monotonic() - t0:.2f}s da olindi")
            return items
    except Exception as e:
        logger.warning(f"fxtwitter xatosi ({tw_path}): {e}")

    # 2-urinish: api.vxtwitter.com
    try:
        req = urllib.request.Request(
            f"https://api.vxtwitter.com/{tw_path}",
            headers={"User-Agent": "TwitterBot/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for m in (data.get("media_extended") or []):
            m_type = m.get("type")
            m_url = m.get("url")
            if not m_url:
                continue
            sz = m.get("size") or {}
            if m_type in ("video", "gif"):
                items.append({
                    "kind": "video",
                    "url": m_url,
                    "width": int(sz["width"]) if sz.get("width") else None,
                    "height": int(sz["height"]) if sz.get("height") else None,
                })
            elif m_type == "image":
                items.append({
                    "kind": "image",
                    "url": m_url,
                    "width": int(sz["width"]) if sz.get("width") else None,
                    "height": int(sz["height"]) if sz.get("height") else None,
                })
        if items:
            logger.info(f"vxtwitter ({len(items)} ta) {time.monotonic() - t0:.2f}s da olindi")
            return items
    except Exception as e:
        logger.warning(f"vxtwitter xatosi ({tw_path}): {e}")

    return items


def download_twitter_media_fallback(url: str) -> DownloadResult:
    """Twitter / X uchun yt-dlp zaxira usuli."""
    t0 = time.monotonic()
    tw_path = _extract_twitter_path(url)
    canonical = f"https://x.com/{tw_path}" if tw_path else url
    session_id = f"tw_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    files: List[Path] = []
    last_err: Optional[Exception] = None
    try:
        files = download_with_yt_dlp(canonical, target_dir, platform="twitter")
    except Exception as e:
        last_err = e
        logger.error(f"Twitter yt-dlp xatosi ({time.monotonic() - t0:.2f}s): {e}")

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        msg = str(last_err).replace("ERROR: ", "").strip()[:180] if last_err else "Twitter/X postida media topilmadi."
        raise RuntimeError(msg)

    valid_files = [f for f in files if f.stat().st_size <= MAX_FILE_SIZE_BYTES]
    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan Twitter/X media hajmi 50 MB dan oshib ketdi.")

    logger.info(f"Twitter yt-dlp ({len(valid_files)} ta) {time.monotonic() - t0:.2f}s da yuklandi")
    return DownloadResult(folder_path=target_dir, files=valid_files)
