import asyncio
import html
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
from stats import stats_tracker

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


async def _stats_api_handler(request: web.Request) -> web.Response:
    return web.json_response(stats_tracker.snapshot())


async def _stats_html_handler(request: web.Request) -> web.Response:
    s = stats_tracker.snapshot()
    p = s["platforms"]
    rows = ""
    for ev in s["recent_events"]:
        badge_cls = "ok" if ev["status"] == "OK" else "err"
        rows += (
            f"<tr>"
            f"<td>{html.escape(str(ev['time']))}</td>"
            f"<td>{html.escape(str(ev['platform']))}</td>"
            f"<td><span class='badge {badge_cls}'>{html.escape(str(ev['status']))}</span></td>"
            f"<td>{ev['elapsed']}s</td>"
            f"<td>{html.escape(str(ev.get('note', '')))}</td>"
            f"</tr>"
        )
    if not rows:
        rows = "<tr><td colspan='5' style='text-align:center;color:#94a3b8'>Hozircha so'rovlar yo'q</td></tr>"

    page = f"""<!doctype html>
<html lang="uz">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<meta http-equiv="refresh" content="30"/>
<title>@qadimiy_ozbek_bot — Statistika</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background:#0f172a; color:#f1f5f9; margin:0; padding:24px; }}
  .wrap {{ max-width:900px; margin:0 auto; }}
  h1 {{ font-size:22px; margin:0 0 6px; }}
  .sub {{ color:#94a3b8; font-size:14px; margin-bottom:20px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin-bottom:20px; }}
  .card {{ background:#1e293b; border:1px solid #334155; border-radius:12px; padding:16px; }}
  .lbl {{ color:#94a3b8; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
  .val {{ font-size:26px; font-weight:700; margin-top:6px; }}
  .plat {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:10px; margin-bottom:24px; }}
  table {{ width:100%; border-collapse:collapse; background:#1e293b; border-radius:12px; overflow:hidden; border:1px solid #334155; }}
  th, td {{ padding:10px 14px; text-align:left; font-size:13px; border-bottom:1px solid #334155; }}
  th {{ color:#94a3b8; font-weight:600; background:#0f172a; }}
  .badge {{ padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }}
  .ok {{ background:#065f46; color:#6ee7b7; }}
  .err {{ background:#7f1d1d; color:#fca5a5; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>📊 @qadimiy_ozbek_bot Statistikasi</h1>
  <div class="sub">Ishlash vaqti: <b>{html.escape(s['uptime'])}</b> · Har 30 soniyada yangilanadi</div>
  <div class="grid">
    <div class="card"><div class="lbl">Jami so'rovlar</div><div class="val">{s['total_requests']}</div></div>
    <div class="card"><div class="lbl">Muvaffaqiyatli</div><div class="val" style="color:#4ade80">{s['success_count']}</div></div>
    <div class="card"><div class="lbl">Xatolar</div><div class="val" style="color:#f87171">{s['error_count']}</div></div>
    <div class="card"><div class="lbl">Foydalanuvchilar</div><div class="val">{s['unique_users']}</div></div>
    <div class="card"><div class="lbl">Guruh / Chatlar</div><div class="val">{s['unique_chats']}</div></div>
    <div class="card"><div class="lbl">Skriptlar</div><div class="val">{s['scripts_count']}</div></div>
  </div>
  <div class="plat">
    <div class="card"><div class="lbl">Instagram</div><div class="val">{p['instagram']}</div></div>
    <div class="card"><div class="lbl">TikTok</div><div class="val">{p['tiktok']}</div></div>
    <div class="card"><div class="lbl">Facebook</div><div class="val">{p['facebook']}</div></div>
    <div class="card"><div class="lbl">Twitter / X</div><div class="val">{p.get('twitter', 0)}</div></div>
    <div class="card"><div class="lbl">YouTube Video</div><div class="val">{p['youtube_video']}</div></div>
    <div class="card"><div class="lbl">YouTube Audio</div><div class="val">{p['youtube_audio']}</div></div>
  </div>
  <table>
    <thead><tr><th>Vaqt</th><th>Platforma</th><th>Holat</th><th>Tezlik</th><th>Izoh</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>
</body>
</html>"""
    return web.Response(text=page, content_type="text/html")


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
    app.router.add_get("/stats", _stats_html_handler)
    app.router.add_get("/api/stats", _stats_api_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(port))
    await site.start()
    logger.info(f"Health-check va /stats server 0.0.0.0:{port} da ishga tushdi")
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
