import asyncio
import logging
import os
import shutil
import subprocess
import sys
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode

from config import BOT_TOKEN
from handlers import router

# Logging sozlamalari
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


def start_pot_server():
    """Agar bgutil-pot o'rnatilgan bo'lsa, YouTube PO-token serverini fonda ishga tushiradi."""
    pot_bin = shutil.which("bgutil-pot")
    if not pot_bin:
        return None
    try:
        proc = subprocess.Popen(
            [pot_bin, "server", "--host", "127.0.0.1", "--port", "4416"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("bgutil-pot PO-token serveri 127.0.0.1:4416 da ishga tushdi")
        return proc
    except Exception as e:
        logger.warning(f"bgutil-pot ishga tushirishda xatolik: {e}")
        return None


async def _health_handler(request: web.Request) -> web.Response:
    return web.Response(text="OK - Instagram Downloader Bot ishlamoqda!")


async def start_health_server() -> web.AppRunner:
    """
    Bulutli tekin hostinglar (Render, Koyeb, HF Spaces) $PORT orqali
    HTTP tekshiruv kutadi. PORT berilgan bo'lsa, kichik web-server ko'taramiz.
    """
    port = os.getenv("PORT")
    if not port:
        return None

    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(port))
    await site.start()
    logger.info(f"Health-check server 0.0.0.0:{port} da ishga tushdi")
    return runner


async def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        logger.error("DIQQAT: Bot tokeni topilmadi! Iltimos, .env faylini ochib, @BotFather dan olingan BOT_TOKEN ni kiriting.")
        sys.exit(1)

    pot_proc = start_pot_server()
    health_runner = await start_health_server()

    session = AiohttpSession(timeout=90)
    bot = Bot(
        token=BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = Dispatcher()

    # Routerlarni ulash
    dp.include_router(router)

    # Eski xabarlarni o'tkazib yuborish (drop pending updates)
    await bot.delete_webhook(drop_pending_updates=True)

    bot_info = await bot.get_me()
    logger.info(f"Bot muvaffaqiyatli ishga tushdi: @{bot_info.username} ({bot_info.full_name})")
    logger.info("Media havolalari kutilmoqda...")

    try:
        await dp.start_polling(bot, polling_timeout=25)
    finally:
        await bot.session.close()
        if health_runner:
            await health_runner.cleanup()
        if pot_proc and pot_proc.poll() is None:
            pot_proc.terminate()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot to'xtatildi.")
