import asyncio
import logging
from pathlib import Path
from typing import List, Dict, Any
from aiogram import Router, F
from aiogram.types import Message, FSInputFile, InputMediaPhoto, InputMediaVideo
from aiogram.filters import CommandStart, Command
from aiogram.enums import ChatType

from downloader import (
    extract_instagram_url,
    get_direct_media_items,
    download_instagram_media,
    is_video_file,
    is_image_file,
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


async def _send_direct_items(message: Message, items: List[Dict[str, Any]], caption_text: str) -> bool:
    """To'g'ridan-to'g'ri CDN havola orqali Telegram serveriga jo'natishga urinadi."""
    if not items:
        return False

    if len(items) == 1:
        item = items[0]
        if item["kind"] == "video":
            await message.reply_video(
                video=item["url"],
                caption=caption_text,
                width=item.get("width"),
                height=item.get("height"),
                supports_streaming=True,
                reply_to_message_id=message.message_id,
            )
        else:
            await message.reply_photo(
                photo=item["url"],
                caption=caption_text,
                reply_to_message_id=message.message_id,
            )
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

    await message.reply_media_group(
        media=media_list,
        reply_to_message_id=message.message_id,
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

    caption_text = "@qadimiy_ozbek_bot yordamida yuklab olindi. Bot guruh xabarlarini o'qimaydi"

    # Status xabari va tezkor direct-URL qidiruvini parallel boshlaymiz
    async def _safe_direct_extract():
        try:
            return await asyncio.to_thread(get_direct_media_items, url)
        except Exception as e:
            logger.warning(f"Direct extract failed ({url}): {e}")
            return []

    status_msg, direct_items, _ = await asyncio.gather(
        message.reply("⏳ <b>Instagram media yuklanmoqda...</b>", parse_mode="HTML"),
        _safe_direct_extract(),
        message.bot.send_chat_action(chat_id=message.chat.id, action="upload_video"),
    )

    sent_directly = False
    if direct_items:
        try:
            sent_directly = await _send_direct_items(message, direct_items, caption_text)
            if sent_directly:
                logger.info(f"Tezkor URL orqali yuborildi ({len(direct_items)} ta): {url}")
        except Exception as e:
            logger.info(f"Direct URL orqali yuborish o'xshamadi, lokal yuklashga o'tilmoqda: {e}")

    if sent_directly:
        try:
            await status_msg.delete()
        except Exception:
            pass
        return

    # Zaxira usul: faylni diskka yuklab, ffprobe + thumbnail bilan jo'natish
    result: DownloadResult = None
    try:
        result = await asyncio.to_thread(download_instagram_media, url)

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
            # Karusel (bir nechta fayl)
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

        try:
            await status_msg.delete()
        except Exception:
            pass

    except Exception as e:
        logger.error(f"Xatolik yuz berdi ({url}): {e}")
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
