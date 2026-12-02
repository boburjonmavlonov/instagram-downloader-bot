import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Telegram Bot Token (from @BotFather)
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Base directory
BASE_DIR = Path(__file__).resolve().parent

# Directory for temporary downloads
DOWNLOAD_DIR = BASE_DIR / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Cookies file for yt-dlp / instagram if user provides one
COOKIES_FILE = BASE_DIR / "cookies.txt"

# Maximum file size to send via Telegram Bot API (50 MB limit for standard bot)
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB

# Time in seconds before deleting temporary error messages in groups
ERROR_MESSAGE_TTL = 15
