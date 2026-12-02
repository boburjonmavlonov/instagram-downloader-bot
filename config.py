import base64
import os
import shutil
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Telegram Bot Token (from @BotFather)
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Ixtiyoriy bepul AI API kalitlari (video skript/matnini yuqori aniqlikda chiqarish uchun)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

# Agar "true" bo'lsa, har bir video bilan skriptni ham avtomatik yuboradi (aks holda tugma orqali)
AUTO_SCRIPT = os.getenv("AUTO_SCRIPT", "false").strip().lower() in ("1", "true", "yes")

# Ixtiyoriy: /stats buyrug'ini faqat siz ko'rishingiz uchun Telegram ID ingiz
_admin_id_raw = os.getenv("ADMIN_ID", "").strip()
ADMIN_ID = int(_admin_id_raw) if _admin_id_raw.isdigit() else None

# Base directory
BASE_DIR = Path(__file__).resolve().parent

# Directory for temporary downloads
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Cookies files
COOKIES_FILE = BASE_DIR / "cookies.txt"
YOUTUBE_COOKIES_FILE = BASE_DIR / "youtube_cookies.txt"

# Render Docker Secret Files (/etc/secrets/...) dan yoziladigan faylga nusxalash
for _secret_name in ("youtube_cookies.txt", "youtube.com_cookies.txt"):
    _secret_path = Path("/etc/secrets") / _secret_name
    if _secret_path.exists() and _secret_path.stat().st_size > 0:
        try:
            shutil.copyfile(_secret_path, YOUTUBE_COOKIES_FILE)
            break
        except Exception:
            pass

_ig_secret = Path("/etc/secrets/cookies.txt")
if _ig_secret.exists() and _ig_secret.stat().st_size > 0:
    try:
        shutil.copyfile(_ig_secret, COOKIES_FILE)
    except Exception:
        pass

# Ixtiyoriy: Render Environment Variable orqali YouTube cookies berilsa, faylga yozamiz
_yt_cookies_env = os.getenv("YOUTUBE_COOKIES", "").strip()
if _yt_cookies_env:
    try:
        if "# Netscape HTTP Cookie File" not in _yt_cookies_env and "\t" not in _yt_cookies_env and "\\n" not in _yt_cookies_env:
            _decoded = base64.b64decode(_yt_cookies_env).decode("utf-8", errors="ignore")
            if _decoded:
                _yt_cookies_env = _decoded
        _yt_cookies_env = _yt_cookies_env.replace("\\n", "\n")
        YOUTUBE_COOKIES_FILE.write_text(_yt_cookies_env, encoding="utf-8")
    except Exception:
        pass

# Maximum file size to send via Telegram Bot API (50 MB limit for standard bot)
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB

# Telegram Bot API getFile download limit (20 MB)
TG_GET_FILE_LIMIT = 20 * 1024 * 1024

# Time in seconds before deleting temporary error messages in groups
ERROR_MESSAGE_TTL = 15
