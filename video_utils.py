import os
import json
import logging
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


def get_video_metadata(video_path: Path) -> Dict[str, Any]:
    """
    ffprobe yordamida videoning eni (width), bo'yi (height), davomiyligi (duration)
    va burilish burchagini (rotation) aniqlaydi.
    Bu Telegram video o'lchamlarini buzib yubormasligi uchun juda muhim.
    """
    default_meta = {
        'width': None,
        'height': None,
        'duration': None,
        'rotation': 0
    }
    if not video_path.exists():
        return default_meta

    try:
        cmd = [
            'ffprobe',
            '-v', 'quiet',
            '-print_format', 'json',
            '-show_streams',
            '-show_format',
            str(video_path)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            return default_meta

        data = json.loads(res.stdout)
        width = 0
        height = 0
        duration = 0
        rotation = 0

        for stream in data.get('streams', []):
            if stream.get('codec_type') == 'video':
                width = int(stream.get('width', 0))
                height = int(stream.get('height', 0))

                # Burilish (rotation) metadata tekshirish
                tags = stream.get('tags', {})
                if 'rotate' in tags:
                    try:
                        rotation = int(tags['rotate'])
                    except (ValueError, TypeError):
                        pass
                for side in stream.get('side_data_list', []):
                    if 'rotation' in side:
                        try:
                            rotation = int(side['rotation'])
                        except (ValueError, TypeError):
                            pass
                break

        # Agar video 90 yoki 270 gradusga burilgan bo'lsa, eni va bo'yini almashtirish
        if abs(rotation) in (90, 270):
            width, height = height, width

        format_data = data.get('format', {})
        try:
            duration = int(float(format_data.get('duration', 0)))
        except (ValueError, TypeError):
            duration = 0

        return {
            'width': width if width > 0 else None,
            'height': height if height > 0 else None,
            'duration': duration if duration > 0 else None,
            'rotation': rotation
        }
    except Exception as e:
        logger.warning(f"ffprobe metadata extraction failed for {video_path}: {e}")
        return default_meta


def generate_thumbnail(video_path: Path) -> Optional[Path]:
    """
    Videodan 1-soniyadagi kadrni JPEG thumbnail sifatida oladi.
    Telegram mijozlari videoni to'g'ri proporsiyada (aspect ratio)
    darhol ko'rsatishi uchun yordam beradi.
    """
    if not video_path.exists():
        return None

    thumb_path = video_path.with_suffix('.thumb.jpg')
    try:
        cmd = [
            'ffmpeg', '-y',
            '-ss', '1',
            '-i', str(video_path),
            '-vframes', '1',
            '-vf', 'scale=320:-2',
            '-q:v', '2',
            str(thumb_path)
        ]
        res = subprocess.run(cmd, capture_output=True, timeout=10)
        if res.returncode == 0 and thumb_path.exists() and thumb_path.stat().st_size > 0:
            return thumb_path
    except Exception as e:
        logger.warning(f"Thumbnail generation failed for {video_path}: {e}")

    return None
