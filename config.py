import os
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

# Base directory
BASE_DIR = Path(__file__).resolve().parent

# Directory for temporary downloads
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Cookies file for yt-dlp / instagram if user provides one
COOKIES_FILE = BASE_DIR / "cookies.txt"

# Maximum file size to send via Telegram Bot API (50 MB limit for standard bot)
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB

# Telegram Bot API getFile download limit (20 MB)
TG_GET_FILE_LIMIT = 20 * 1024 * 1024

# Time in seconds before deleting temporary error messages in groups
ERROR_MESSAGE_TTL = 15
