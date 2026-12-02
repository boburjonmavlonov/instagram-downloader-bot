import os
import re
import uuid
import shutil
import logging
import urllib.request
from pathlib import Path
from typing import List, Dict, Any, Optional
import parth_dl
import yt_dlp
from config import DOWNLOAD_DIR, COOKIES_FILE, MAX_FILE_SIZE_BYTES

logger = logging.getLogger(__name__)

INSTAGRAM_REGEX = re.compile(
    r'(https?://(?:www\.)?(?:instagram\.com|instagr\.am)/(?:p|reel|reels|tv|share/(?:reel|p))/[A-Za-z0-9_-]+)',
    re.IGNORECASE
)

VIDEO_EXTENSIONS = {'.mp4', '.mov', '.avi', '.mkv', '.webm'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.heic'}


def extract_instagram_url(text: str) -> Optional[str]:
    """Xabar matnidan Instagram havolasini topadi."""
    if not text:
        return None
    match = INSTAGRAM_REGEX.search(text)
    if not match:
        return None
    url = match.group(1)
    return url.split('?')[0].rstrip('/')


def resolve_redirect_if_needed(url: str) -> str:
    """Agar havola instagram.com/share bo'lsa, haqiqiy yo'naltirilgan URL ni oladi."""
    if '/share/' in url:
        try:
            req = urllib.request.Request(
                url,
                headers={'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)'}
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
    def __init__(self, folder_path: Path, files: List[Path], caption: Optional[str] = None):
        self.folder_path = folder_path
        self.files = files
        self.caption = caption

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


def get_direct_media_items(url: str) -> List[Dict[str, Any]]:
    """
    Tezkor usul: faylni diskka yuklamasdan, to'g'ridan-to'g'ri Instagram CDN
    havolalari va o'lchamlarini oladi. Telegram serveri bu URL'larni
    o'zi to'g'ridan-to'g'ri yuklab oladi (1-2 soniyada).
    """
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

        # Video uchun aniq o'lcham bo'lmasa, Telegram buzib ko'rsatmasligi uchun
        # direct URL o'rniga lokal yuklash + ffprobe ishlatamiz
        if kind == 'video' and (not width or not height):
            return []

        items.append({
            'kind': kind,
            'url': fmt['url'],
            'width': int(width) if width else None,
            'height': int(height) if height else None,
        })

    return items


def download_with_parth_dl(url: str, target_dir: Path) -> List[Path]:
    """1-bosqich: parth_dl orqali lokal diskka yuklash."""
    dl = parth_dl.InstagramDownloader(quiet=True, rate_limit=False)
    result = dl.download(url, output_path=str(target_dir), quality='best')
    files = []
    if isinstance(result, (list, tuple)):
        for item in result:
            p = Path(item)
            if p.exists() and p.is_file():
                files.append(p)
    elif result:
        p = Path(result)
        if p.exists() and p.is_file():
            files.append(p)
    return files


def download_with_yt_dlp(url: str, target_dir: Path) -> List[Path]:
    """2-bosqich: yt_dlp orqali zaxira usulida yuklash."""
    out_tmpl = str(target_dir / '%(id)s_%(autonumber)02d.%(ext)s')
    ydl_opts = {
        'outtmpl': out_tmpl,
        'quiet': True,
        'no_warnings': True,
        'noplaylist': False,
        'format': 'best',
        'socket_timeout': 30,
        'retries': 3,
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/125.0.0.0 Safari/537.36'
            ),
        }
    }

    if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
        ydl_opts['cookiefile'] = str(COOKIES_FILE)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    downloaded = []
    for f in sorted(target_dir.iterdir()):
        if f.is_file() and (is_video_file(f) or is_image_file(f)):
            downloaded.append(f)
    return downloaded


def download_instagram_media(url: str) -> DownloadResult:
    """
    Instagram havolasidan video yoki rasmlarni diskka yuklab oladi.
    Ikki bosqichli mexanizm:
    1. parth_dl
    2. yt_dlp
    """
    resolved_url = resolve_redirect_if_needed(url)
    session_id = f"ig_{uuid.uuid4().hex[:10]}"
    target_dir = DOWNLOAD_DIR / session_id
    target_dir.mkdir(parents=True, exist_ok=True)

    files = []
    caption = None

    # 1-urinish: parth_dl
    try:
        logger.info(f"parth_dl bilan yuklanmoqda: {resolved_url}")
        files = download_with_parth_dl(resolved_url, target_dir)
        if files:
            logger.info(f"parth_dl orqali {len(files)} ta fayl yuklandi")
    except Exception as e:
        logger.warning(f"parth_dl xatosi: {e}")

    # Agar 1-urinish bo'sh bo'lsa yoki xato bersa, 2-urinish: yt_dlp
    if not files:
        try:
            logger.info(f"yt_dlp zaxira usuli bilan yuklanmoqda: {resolved_url}")
            files = download_with_yt_dlp(resolved_url, target_dir)
            if files:
                logger.info(f"yt_dlp orqali {len(files)} ta fayl yuklandi")
        except Exception as e:
            logger.error(f"yt_dlp xatosi: {e}")

    if not files and target_dir.exists():
        for f in target_dir.iterdir():
            if f.is_file() and (is_video_file(f) or is_image_file(f)):
                files.append(f)

    if not files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise RuntimeError("Instagram postini yuklab bo'lmadi. Post yopiq (private) bo'lishi yoki havola yaroqsiz.")

    valid_files = []
    for f in files:
        if f.stat().st_size <= MAX_FILE_SIZE_BYTES:
            valid_files.append(f)
        else:
            logger.warning(f"Fayl hajmi 50MB dan katta: {f.name} ({f.stat().st_size} bytes)")

    if not valid_files:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise ValueError("Yuklangan media hajmi Telegram limitidan (50 MB) oshib ketdi.")

    return DownloadResult(folder_path=target_dir, files=valid_files, caption=caption)
