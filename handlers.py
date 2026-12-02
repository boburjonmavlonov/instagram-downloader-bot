import asyncio
import logging
import time
from pathlib import Path
from typing import List, Dict, Any
from aiogram import Router, F
from aiogram.types import Message, FSInputFile, InputMediaPhoto, InputMediaVideo
from aiogram.filters import CommandStart, Command
from aiogram.enums import ChatType

from downloader import (
    extract_instagram_url,
    get_direct_media_items,
    download_from_direct_items,
    download_instagram_media_fallback,
    is_video_file,
    DownloadResult,
)
from video_utils import get_video_metadata, generate_thumbnail
from config import ERROR_MESSAGE_TTL

logger = logging.getLogger(__name__)
router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message):
    if message.chat.type == ChatType.PRIVATE:
        text = (
            "👋 <b>Assalomu alaykum!</b>\n\n"
            "Men Instagram'dan video va rasmlarni yuklab beruvchi botman.\n\n"
            "🔹 Menga istalgan Instagram post yoki Reels havolasini yuboring.\n"
            "🔹 Meni <b>Telegram guruhga</b> qo'shishingiz ham mumkin!\n\n"
            "⚠️ <b>Guruhda ishlashi uchun muhim qoida:</b>\n"
            "1. Botni guruhga qo'shing.\n"
            "2. @BotFather ga kirib <code>/setprivacy</code> -> botingizni tanlang -> <b>Disable</b> qiling (yoki botni guruhga admin qiling).\n"
            "Shunda guruhdagi har qanday Instagram havolasiga bot avtomatik reply qilib videoni tashlab beradi! 🚀"
        )
    else:
        text = (
            "🤖 <b>Instagram Downloader Bot guruhda faol!</b>\n\n"
            "Guruhga Instagram post yoki Reels havolasi tashlansa, unga reply qilib video/rasmni tashlab beraman."
        )
    await message.reply(text, parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "📖 <b>Yordam va qo'llanma:</b>\n\n"
        "1. <b>Qanday ishlatiladi?</b>\n"
        "Instagram'dagi post yoki Reels linkini guruhga yoki shaxsiy chatga yuboring.\n\n"
        "2. <b>Qanday postlar yuklanadi?</b>\n"
        "Faqat ochiq (public) profillardagi Reels, video, rasm va karusel (bir nechta rasm/video) postlar.\n\n"
        "3. <b>Guruhda bot xabarlarni ko'rmasa nima qilish kerak?</b>\n"
        "Telegram xavfsizlik sozlamalari tufayli botlar guruhdagi hamma xabarlarni o'qiy olmasligi mumkin.\n"
        "Yechim: @BotFather -> <code>/setprivacy</code> -> Disable qiling yoki botni guruh administratori qiling."
    )
    await message.reply(text, parse_mode="HTML")


async def auto_delete_message(msg: Message, delay: int = ERROR_MESSAGE_TTL):
    """Xabarni ma'lum vaqtdan so'ng avtomatik o'chiradi."""
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except Exception:
        pass


def _all_videos_have_dimensions(items: List[Dict[str, Any]]) -> bool:
    for item in items:
        if item["kind"] == "video" and (not item.get("width") or not item.get("height")):
            return False
    return True


async def _send_direct_items(message: Message, items: List[Dict[str, Any]], caption_text: str) -> bool:
    """To'g'ridan-to'g'ri CDN havola orqali Telegram serveriga jo'natishga urinadi (20s timeout)."""
    if not items or not _all_videos_have_dimensions(items):
        return False

    if len(items) == 1:
        item = items[0]
        if item["kind"] == "video":
            coro = message.reply_video(
                video=item["url"],
                caption=caption_text,
                width=item.get("width"),
                height=item.get("height"),
                supports_streaming=True,
                reply_to_message_id=message.message_id,
            )
        else:
            coro = message.reply_photo(
                photo=item["url"],
                caption=caption_text,
                reply_to_message_id=message.message_id,
            )
        await asyncio.wait_for(coro, timeout=20)
        return True

    media_list = []
    for i, item in enumerate(items[:10]):
        cap = caption_text if i == 0 else None
        if item["kind"] == "video":
            media_list.append(
                InputMediaVideo(
                    media=item["url"],
                    caption=cap,
                    width=item.get("width"),
                    height=item.get("height"),
                    supports_streaming=True,
                )
            )
        else:
            media_list.append(InputMediaPhoto(media=item["url"], caption=cap))

    await asyncio.wait_for(
        message.reply_media_group(
            media=media_list,
            reply_to_message_id=message.message_id,
        ),
        timeout=25,
    )
    return True


def _prepare_video_payload(file_path: Path) -> Dict[str, Any]:
    """Video metadata va thumbnail'ni bloklamaydigan ipda (thread) tayyorlaydi."""
    meta = get_video_metadata(file_path)
    thumb_path = generate_thumbnail(file_path)
    return {"meta": meta, "thumb_path": thumb_path}


@router.message(F.text | F.caption)
async def handle_instagram_message(message: Message):
    content = message.text or message.caption or ""
    url = extract_instagram_url(content)

    if not url:
        return

    t_start = time.monotonic()
    caption_text = "@qadimiy_ozbek_bot yordamida yuklab olindi. Bot guruh xabarlarini o'qimaydi"

    # Darhol foydalanuvchiga javob qaytaramiz
    status_msg = await message.reply("⏳ <b>Instagram media yuklanmoqda...</b>", parse_mode="HTML")
    asyncio.create_task(message.bot.send_chat_action(chat_id=message.chat.id, action="upload_video"))

    direct_items: List[Dict[str, Any]] = []
    try:
        direct_items = await asyncio.wait_for(
            asyncio.to_thread(get_direct_media_items, url),
            timeout=25,
        )
    except Exception as e:
        logger.warning(f"Direct extract failed ({url}) in {time.monotonic() - t_start:.2f}s: {e}")

    # 1-urinish: To'g'ridan-to'g'ri CDN URL orqali yuborish (eng tezkor)
    if direct_items:
        try:
            if await _send_direct_items(message, direct_items, caption_text):
                logger.info(f"Tezkor URL orqali {time.monotonic() - t_start:.2f}s da yuborildi: {url}")
                try:
                    await status_msg.delete()
                except Exception:
                    pass
                return
        except Exception as e:
            logger.info(f"Direct URL orqali yuborish o'xshamadi ({time.monotonic() - t_start:.2f}s): {e}")

    # 2-urinish: Lokal diskka yuklab yuborish (get_info qayta chaqirilmaydi!)
    result: DownloadResult = None
    try:
        if direct_items:
            result = await asyncio.to_thread(download_from_direct_items, direct_items)
        else:
            result = await asyncio.to_thread(download_instagram_media_fallback, url)

        files = result.files
        if not files:
            raise ValueError("Fayllar topilmadi.")

        if len(files) == 1:
            file_path = files[0]
            if is_video_file(file_path):
                payload = await asyncio.to_thread(_prepare_video_payload, file_path)
                meta = payload["meta"]
                thumb_path = payload["thumb_path"]
                thumb_input = FSInputFile(thumb_path) if thumb_path else None

                await message.reply_video(
                    video=FSInputFile(file_path),
                    caption=caption_text,
                    width=meta.get("width"),
                    height=meta.get("height"),
                    duration=meta.get("duration"),
                    thumbnail=thumb_input,
                    supports_streaming=True,
                    reply_to_message_id=message.message_id,
                )
            else:
                await message.reply_photo(
                    photo=FSInputFile(file_path),
                    caption=caption_text,
                    reply_to_message_id=message.message_id,
                )
        else:
            video_indices = [i for i, f in enumerate(files[:10]) if is_video_file(f)]
            prep_tasks = [asyncio.to_thread(_prepare_video_payload, files[i]) for i in video_indices]
            prep_results = await asyncio.gather(*prep_tasks) if prep_tasks else []
            prep_map = dict(zip(video_indices, prep_results))

            media_list = []
            for i, f in enumerate(files[:10]):
                cap = caption_text if i == 0 else None
                if is_video_file(f):
                    payload = prep_map[i]
                    meta = payload["meta"]
                    thumb_path = payload["thumb_path"]
                    thumb_input = FSInputFile(thumb_path) if thumb_path else None
                    media_list.append(
                        InputMediaVideo(
                            media=FSInputFile(f),
                            caption=cap,
                            width=meta.get("width"),
                            height=meta.get("height"),
                            duration=meta.get("duration"),
                            thumbnail=thumb_input,
                            supports_streaming=True,
                        )
                    )
                else:
                    media_list.append(InputMediaPhoto(media=FSInputFile(f), caption=cap))

            await message.reply_media_group(
                media=media_list,
                reply_to_message_id=message.message_id,
            )

        logger.info(f"Lokal yuklash orqali {time.monotonic() - t_start:.2f}s da yuborildi: {url}")
        try:
            await status_msg.delete()
        except Exception:
            pass

    except Exception as e:
        logger.error(f"Xatolik yuz berdi ({url}) [{time.monotonic() - t_start:.2f}s]: {e}")
        error_text = (
            "❌ <b>Yuklab bo'lmadi!</b>\n\n"
            "Sabab: Post yopiq (private) profil bo'lishi yoki Instagram tomonidan cheklov qo'yilgan bo'lishi mumkin."
        )
        try:
            await status_msg.edit_text(error_text, parse_mode="HTML")
            if message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                asyncio.create_task(auto_delete_message(status_msg, delay=ERROR_MESSAGE_TTL))
        except Exception:
            pass

    finally:
        if result:
            result.cleanup()
