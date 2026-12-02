import json
import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set

from config import BASE_DIR

logger = logging.getLogger(__name__)

STATS_FILE = BASE_DIR / "stats.json"


class BotStats:
    """Bot statistikalarini (so'rovlar, platformalar, foydalanuvchilar, xatolar) kuzatadi."""

    def __init__(self, stats_path: Path = STATS_FILE):
        self._lock = threading.Lock()
        self._path = stats_path
        self.started_at = time.time()
        self.total_requests = 0
        self.success_count = 0
        self.error_count = 0
        self.scripts_count = 0
        self.platforms: Dict[str, int] = {
            "instagram": 0,
            "tiktok": 0,
            "facebook": 0,
            "twitter": 0,
            "youtube_video": 0,
            "youtube_audio": 0,
        }
        self.unique_users: Set[int] = set()
        self.unique_chats: Set[int] = set()
        self.recent_events: Deque[Dict[str, Any]] = deque(maxlen=15)
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.total_requests = int(data.get("total_requests", 0))
            self.success_count = int(data.get("success_count", 0))
            self.error_count = int(data.get("error_count", 0))
            self.scripts_count = int(data.get("scripts_count", 0))
            for k, v in (data.get("platforms") or {}).items():
                if k in self.platforms:
                    self.platforms[k] = int(v)
            self.unique_users = set(data.get("unique_users") or [])
            self.unique_chats = set(data.get("unique_chats") or [])
            for ev in (data.get("recent_events") or []):
                self.recent_events.append(ev)
        except Exception as e:
            logger.warning(f"Statistikani yuklashda xatolik: {e}")

    def _save(self) -> None:
        try:
            payload = {
                "total_requests": self.total_requests,
                "success_count": self.success_count,
                "error_count": self.error_count,
                "scripts_count": self.scripts_count,
                "platforms": self.platforms,
                "unique_users": list(self.unique_users),
                "unique_chats": list(self.unique_chats),
                "recent_events": list(self.recent_events),
            }
            self._path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.warning(f"Statistikani saqlashda xatolik: {e}")

    def record_visitor(self, user_id: Optional[int], chat_id: Optional[int]) -> None:
        with self._lock:
            changed = False
            if user_id is not None and int(user_id) not in self.unique_users:
                self.unique_users.add(int(user_id))
                changed = True
            if chat_id is not None and int(chat_id) not in self.unique_chats:
                self.unique_chats.add(int(chat_id))
                changed = True
            if changed:
                self._save()

    def record_media(
        self,
        platform_key: str,
        user_id: Optional[int],
        chat_id: Optional[int],
        success: bool,
        elapsed_sec: float,
        error_msg: Optional[str] = None,
    ) -> None:
        with self._lock:
            self.total_requests += 1
            if success:
                self.success_count += 1
            else:
                self.error_count += 1

            if platform_key in self.platforms:
                self.platforms[platform_key] += 1

            if user_id is not None:
                self.unique_users.add(int(user_id))
            if chat_id is not None:
                self.unique_chats.add(int(chat_id))

            now_str = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            self.recent_events.appendleft({
                "time": now_str,
                "platform": platform_key,
                "status": "OK" if success else "XATO",
                "elapsed": round(elapsed_sec, 2),
                "note": (error_msg[:60] if error_msg else ""),
            })
            self._save()

    def record_script(self, user_id: Optional[int], chat_id: Optional[int], success: bool, elapsed_sec: float) -> None:
        with self._lock:
            if success:
                self.scripts_count += 1
            if user_id is not None:
                self.unique_users.add(int(user_id))
            if chat_id is not None:
                self.unique_chats.add(int(chat_id))
            now_str = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            self.recent_events.appendleft({
                "time": now_str,
                "platform": "script",
                "status": "OK" if success else "XATO",
                "elapsed": round(elapsed_sec, 2),
                "note": "",
            })
            self._save()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            uptime_sec = int(time.time() - self.started_at)
            hours, rem = divmod(uptime_sec, 3600)
            minutes, secs = divmod(rem, 60)
            return {
                "uptime": f"{hours}s {minutes}d {secs}sn",
                "uptime_seconds": uptime_sec,
                "total_requests": self.total_requests,
                "success_count": self.success_count,
                "error_count": self.error_count,
                "scripts_count": self.scripts_count,
                "unique_users": len(self.unique_users),
                "unique_chats": len(self.unique_chats),
                "platforms": dict(self.platforms),
                "recent_events": list(self.recent_events),
            }


stats_tracker = BotStats()
