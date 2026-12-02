import asyncio
import html
import logging
import shutil
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    InputMediaVideo,
    Message,
)

from config import ADMIN_ID, AUTO_SCRIPT, DOWNLOAD_DIR, ERROR_MESSAGE_TTL, TG_GET_FILE_LIMIT
from stats import stats_tracker
from downloader import (
    DownloadResult,
    download_facebook_media,
    download_from_direct_items,
    download_instagram_media_fallback,
    download_tiktok_media,
    download_twitter_media_fallback,
    download_youtube_audio,
    download_youtube_video,
    extract_media_url,
    get_direct_media_items,
    get_twitter_direct_items,
    is_video_file,
)
from transcriber import (
    LANG_LABELS,
    extract_youtube_subtitles,
    has_auto_ai_transcriber,
    transcribe_video_file,
)
from video_utils import generate_thumbnail, get_video_metadata

logger = logging.getLogger(__name__)
router = Router()

CAPTION_TEXT = "@qadimiy_ozbek_bot yordamida yuklab olindi. Bot guruh xabarlarini o'qimaydi"

PLATFORM_NAMES = {
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "youtube": "YouTube",
    "facebook": "Facebook",
    "twitter": "Twitter / X",
}

# So'nggi yuborilgan videolar va YouTube tanlov xabarlari manbasini saqlash
MAX_CACHE_SIZE = 500
VIDEO_SOURCE_CACHE: OrderedDict[str, Dict[str, str]] = OrderedDict()


def _cache_video_source(chat_id: int, message_id: int, platform: str, url: str) -> None:
    key = f"{chat_id}:{message_id}"
    VIDEO_SOURCE_CACHE[key] = {"platform": platform, "url": url}
    VIDEO_SOURCE_CACHE.move_to_end(key)
    while len(VIDEO_SOURCE_CACHE) > MAX_CACHE_SIZE:
        VIDEO_SOURCE_CACHE.popitem(last=False)


def _get_cached_video_source(chat_id: int, message_id: int) -> Optional[Dict[str, str]]:
    return VIDEO_SOURCE_CACHE.get(f"{chat_id}:{message_id}")


def _resolve_youtube_url_from_prompt(prompt_msg: Message) -> Optional[str]:
    """Keshdan yoki reply qilingan asl xabardan YouTube havolasini tiklaydi."""
    cached = _get_cached_video_source(prompt_msg.chat.id, prompt_msg.message_id)
    if cached and cached.get("url"):
        return cached["url"]
    if prompt_msg.reply_to_message:
        orig_text = prompt_msg.reply_to_message.text or prompt_msg.reply_to_message.caption or ""
        extracted = extract_media_url(orig_text)
        if extracted and extracted[0] == "youtube":
            return extracted[1]
    return None


def build_script_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📝 Skript (Matn)", callback_data="script:auto")]
        ]
    )


def build_lang_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="script:uz-UZ"),
                InlineKeyboardButton(text="🇷🇺 Русский", callback_data="script:ru-RU"),
                InlineKeyboardButton(text="🇺🇸 English", callback_data="script:en-US"),
            ]
        ]
    )


def build_youtube_format_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🎬 Video (MP4)", callback_data="yt:video"),
                InlineKeyboardButton(text="🎵 Audio (MP3)", callback_data="yt:audio"),
            ],
            [
                InlineKeyboardButton(text="📝 Skript (Matn)", callback_data="yt:script"),
            ],
        ]
    )


@router.message(CommandStart())
async def cmd_start(message: Message):
    stats_tracker.record_visitor(
        user_id=message.from_user.id if message.from_user else None,
        chat_id=message.chat.id,
    )
    if message.chat.type == ChatType.PRIVATE:
        text = (
            "👋 <b>Assalomu alaykum!</b>\n\n"
            "Men <b>Instagram</b>, <b>TikTok</b>, <b>Facebook</b>, <b>Twitter/X</b> va <b>YouTube</b>'dan video/audio yuklab beruvchi botman.\n\n"
            "🔹 <b>Instagram / TikTok / Facebook / Twitter</b> link tashlansa — darhol video/rasm yuboraman.\n"
            "🔹 <b>YouTube</b> link tashlansa — Video (MP4), Audio (MP3) yoki Skript tanlash imkonini beraman.\n"
            "🔹 Shuningdek, istalgan videoga <code>/script</code> deb reply qilsangiz, undagi nutq matnini chiqarib beraman!\n\n"
            "⚠️ <b>Guruhda ishlashi uchun:</b>\n"
            "Botni guruhga qo'shing va @BotFather -> <code>/setprivacy</code> -> <b>Disable</b> qiling (yoki botni admin qiling)."
        )
    else:
        text = (
            "🤖 <b>Media Downloader Bot guruhda faol!</b>\n\n"
            "Guruhga Instagram, TikTok, Facebook, Twitter/X yoki YouTube havolasi tashlansa, reply qilib yuklab beraman."
        )
    await message.reply(text, parse_mode="HTML")


@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "📖 <b>Yordam va qo'llanma:</b>\n\n"
        "1. <b>Qo'llab-quvvatlanadigan saytlar:</b>\n"
        "• Instagram (Reels, Post, Karusel)\n"
        "• TikTok (watermarksiz video va rasm karusellar)\n"
        "• Facebook (Video, Reels, fb.watch)\n"
        "• Twitter / X (video, GIF va rasmlar)\n"
        "• YouTube va YouTube Shorts (Video MP4, Audio MP3 yoki Skript)\n\n"
        "2. <b>Video skripti (matni):</b>\n"
        "Har bir yuborilgan video ostida <b>📝 Skript (Matn)</b> tugmasi bo'ladi. "
        "Yoki istalgan videoga <code>/script</code> deb reply qiling."
    )
    await message.reply(text, parse_mode="HTML")


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    if ADMIN_ID and message.from_user and message.from_user.id != ADMIN_ID:
        await message.reply("⛔ Bu buyruq faqat bot egasi uchun.")
        return

    s = stats_tracker.snapshot()
    p = s["platforms"]
    recent_lines = []
    for ev in s["recent_events"][:5]:
        recent_lines.append(f"• {ev['time']} | <b>{ev['platform']}</b> — {ev['status']} ({ev['elapsed']}s)")
    recent_block = "\n".join(recent_lines) if recent_lines else "Hozircha so'rovlar yo'q."

    text = (
        "📊 <b>Bot statistikasi</b>\n\n"
        f"⏱ <b>Ishlash vaqti:</b> {s['uptime']}\n"
        f"👥 <b>Foydalanuvchilar:</b> {s['unique_users']} ta\n"
        f"💬 <b>Chat/Guruhlar:</b> {s['unique_chats']} ta\n\n"
        f"📥 <b>Jami so'rovlar:</b> {s['total_requests']} "
        f"(✅ {s['success_count']} | ❌ {s['error_count']})\n"
        f"📝 <b>Skriptlar:</b> {s['scripts_count']} ta\n\n"
        "<b>Platformalar bo'yicha:</b>\n"
        f"• Instagram: {p['instagram']}\n"
        f"• TikTok: {p['tiktok']}\n"
        f"• Facebook: {p['facebook']}\n"
        f"• Twitter / X: {p.get('twitter', 0)}\n"
        f"• YouTube Video: {p['youtube_video']}\n"
        f"• YouTube Audio: {p['youtube_audio']}\n\n"
        f"<b>Oxirgi amallar:</b>\n{recent_block}"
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


async def _send_direct_items(
    message: Message,
    items: List[Dict[str, Any]],
    caption_text: str,
) -> Optional[Message]:
    """To'g'ridan-to'g'ri CDN havola orqali Telegram serveriga jo'natishga urinadi (20s timeout)."""
    if not items or not _all_videos_have_dimensions(items):
        return None

    if len(items) == 1:
        item = items[0]
        if item["kind"] == "video":
            coro = message.reply_video(
                video=item["url"],
                caption=caption_text,
                width=item.get("width"),
                height=item.get("height"),
                supports_streaming=True,
                reply_markup=build_script_keyboard(),
                reply_to_message_id=message.message_id,
            )
        else:
            coro = message.reply_photo(
                photo=item["url"],
                caption=caption_text,
                reply_to_message_id=message.message_id,
            )
        return await asyncio.wait_for(coro, timeout=20)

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

    sent_group = await asyncio.wait_for(
        message.reply_media_group(
            media=media_list,
            reply_to_message_id=message.message_id,
        ),
        timeout=25,
    )
    return sent_group[0] if sent_group else None


def _prepare_video_payload(file_path: Path) -> Dict[str, Any]:
    """Video metadata va thumbnail'ni bloklamaydigan ipda (thread) tayyorlaydi."""
    meta = get_video_metadata(file_path)
    thumb_path = generate_thumbnail(file_path)
    return {"meta": meta, "thumb_path": thumb_path}


async def _send_transcript_reply(target_msg: Message, transcript: str) -> None:
    """Skript matnini chiroyli formatda javob sifatida yuboradi."""
    safe_text = html.escape(transcript.strip())
    if not safe_text:
        await target_msg.reply("🔇 Videoda aniq nutq topilmadi.", parse_mode="HTML")
        return

    max_chunk = 3800
    if len(safe_text) <= max_chunk:
        await target_msg.reply(
            f"📝 <b>Video skripti:</b>\n\n<blockquote expandable>{safe_text}</blockquote>",
            parse_mode="HTML",
        )
        return

    chunks = [safe_text[i:i + max_chunk] for i in range(0, len(safe_text), max_chunk)]
    for idx, chunk in enumerate(chunks, start=1):
        header = f"📝 <b>Video skripti ({idx}/{len(chunks)}):</b>\n\n"
        await target_msg.reply(
            f"{header}<blockquote expandable>{chunk}</blockquote>",
            parse_mode="HTML",
        )


async def _obtain_video_file_for_transcript(
    bot,
    video_msg: Message,
    cached_source: Optional[Dict[str, str]],
) -> tuple[Optional[Path], Optional[DownloadResult], Optional[Path]]:
    """
    Skript chiqarish uchun video faylini oladi:
    1) Agar Telegram'dagi video <= 20 MB bo'lsa, to'g'ridan-to'g'ri file_id orqali yuklaydi.
    2) Aks holda keshdagi manba URL dan qayta yuklaydi.
    """
    if video_msg.video and (not video_msg.video.file_size or video_msg.video.file_size <= TG_GET_FILE_LIMIT):
        temp_dir = DOWNLOAD_DIR / f"tg_{uuid.uuid4().hex[:10]}"
        temp_dir.mkdir(parents=True, exist_ok=True)
        dest = temp_dir / "video.mp4"
        await bot.download(video_msg.video.file_id, destination=dest)
        if dest.exists() and dest.stat().st_size > 0:
            return dest, None, temp_dir
        shutil.rmtree(temp_dir, ignore_errors=True)

    if cached_source:
        platform = cached_source["platform"]
        url = cached_source["url"]
        if platform == "tiktok":
            res = await asyncio.to_thread(download_tiktok_media, url)
        elif platform == "facebook":
            res = await asyncio.to_thread(download_facebook_media, url)
        elif platform == "twitter":
            items = await asyncio.to_thread(get_twitter_direct_items, url)
            if items:
                res = await asyncio.to_thread(download_from_direct_items, items)
            else:
                res = await asyncio.to_thread(download_twitter_media_fallback, url)
        elif platform == "youtube":
            res = await asyncio.to_thread(download_youtube_video, url)
        else:
            items = await asyncio.to_thread(get_direct_media_items, url)
            if items:
                res = await asyncio.to_thread(download_from_direct_items, items)
            else:
                res = await asyncio.to_thread(download_instagram_media_fallback, url)
        video_file = next((f for f in res.files if is_video_file(f)), None)
        return video_file, res, None

    return None, None, None


async def _run_transcription_for_message(
    bot,
    video_msg: Message,
    lang: str = "uz-UZ",
) -> str:
    cached_source = _get_cached_video_source(video_msg.chat.id, video_msg.message_id)

    # 1. YouTube uchun avval tezkor tayyor subtitrni tekshiramiz
    if cached_source and cached_source.get("platform") == "youtube":
        yt_sub = await extract_youtube_subtitles(cached_source["url"])
        if yt_sub:
            return yt_sub

    # 2. Video faylini olib, ovozdan matn chiqaramiz
    video_path, dl_result, temp_dir = await _obtain_video_file_for_transcript(bot, video_msg, cached_source)
    try:
        if not video_path:
            raise ValueError("Video faylini olish imkoni bo'lmadi (hajmi 20 MB dan katta yoki manba topilmadi).")
        return await transcribe_video_file(video_path, lang=lang)
    finally:
        if dl_result:
            dl_result.cleanup()
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)


@router.message(Command("script", "skript"))
async def cmd_script(message: Message):
    """Foydalanuvchi biror videoga /script deb reply qilganda ishlaydi."""
    target = message.reply_to_message
    if not target or not target.video:
        await message.reply("ℹ️ Skript chiqarish uchun biror videoga reply qilib <code>/script</code> yozing.", parse_mode="HTML")
        return

    cached = _get_cached_video_source(target.chat.id, target.message_id)
    is_yt = bool(cached and cached.get("platform") == "youtube")

    if not has_auto_ai_transcriber() and not is_yt:
        await target.reply(
            "🌐 Videoda qaysi tilda gapirilgan? Tanlang:",
            reply_markup=build_lang_keyboard(),
        )
        return

    status = await message.reply("📝 <b>Video skripti tayyorlanmoqda...</b>", parse_mode="HTML")
    try:
        transcript = await _run_transcription_for_message(message.bot, target)
        await _send_transcript_reply(target, transcript)
        try:
            await status.delete()
        except Exception:
            pass
    except Exception as e:
        logger.error(f"/script xatosi: {e}")
        await status.edit_text(f"❌ Skript chiqarib bo'lmadi: {html.escape(str(e))}", parse_mode="HTML")


@router.callback_query(F.data.startswith("yt:"))
async def handle_youtube_format_callback(callback: CallbackQuery):
    """YouTube uchun Video (MP4), Audio (MP3) yoki Skript tanlovini bajaradi."""
    choice = callback.data.split(":", 1)[1]
    prompt_msg = callback.message

    if not prompt_msg:
        await callback.answer("❌ Xabar topilmadi.", show_alert=True)
        return

    url = _resolve_youtube_url_from_prompt(prompt_msg)
    if not url:
        await callback.answer("❌ YouTube havolasi topilmadi.", show_alert=True)
        return

    reply_target = prompt_msg.reply_to_message or prompt_msg

    # Skript tanlanganda
    if choice.startswith("script"):
        lang_parts = choice.split("_", 1)
        if len(lang_parts) == 1:
            await callback.answer("📝 Skript olinmoqda...")
            await prompt_msg.edit_text("📝 <b>YouTube skripti olinmoqda...</b>", parse_mode="HTML")
            yt_sub = await extract_youtube_subtitles(url)
            if yt_sub:
                await _send_transcript_reply(reply_target, yt_sub)
                try:
                    await prompt_msg.delete()
                except Exception:
                    pass
                return

            if not has_auto_ai_transcriber():
                await prompt_msg.edit_text(
                    "🌐 Subtitr topilmadi. Videoda qaysi tilda gapirilgan? Tanlang:",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[[
                            InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="yt:script_uz-UZ"),
                            InlineKeyboardButton(text="🇷🇺 Русский", callback_data="yt:script_ru-RU"),
                            InlineKeyboardButton(text="🇺🇸 English", callback_data="yt:script_en-US"),
                        ]]
                    ),
                )
                return
            lang = "uz-UZ"
        else:
            lang = lang_parts[1]
            await callback.answer("📝 Skript tayyorlanmoqda...")
            await prompt_msg.edit_text(
                f"📝 <b>Skript tayyorlanmoqda...</b> {LANG_LABELS.get(lang, '')}".strip(),
                parse_mode="HTML",
            )

        res: DownloadResult = None
        try:
            res = await asyncio.to_thread(download_youtube_audio, url)
            transcript = await transcribe_video_file(res.files[0], lang=lang)
            await _send_transcript_reply(reply_target, transcript)
            try:
                await prompt_msg.delete()
            except Exception:
                pass
        except Exception as e:
            logger.error(f"YouTube skript xatosi ({url}): {e}")
            await prompt_msg.edit_text(
                f"❌ <b>Skript chiqarib bo'lmadi:</b> {html.escape(str(e))}",
                parse_mode="HTML",
            )
            if prompt_msg.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                asyncio.create_task(auto_delete_message(prompt_msg, delay=ERROR_MESSAGE_TTL))
        finally:
            if res:
                res.cleanup()
        return

    # Video yoki Audio tanlanganda
    t_start = time.monotonic()
    await callback.answer("⏳ Yuklanmoqda...")
    label = "Audio (MP3)" if choice == "audio" else "Video (MP4)"
    await prompt_msg.edit_text(f"⏳ <b>YouTube {label} yuklanmoqda...</b>", parse_mode="HTML")
    asyncio.create_task(
        callback.bot.send_chat_action(
            chat_id=prompt_msg.chat.id,
            action="upload_audio" if choice == "audio" else "upload_video",
        )
    )

    result: DownloadResult = None
    try:
        if choice == "audio":
            result = await asyncio.to_thread(download_youtube_audio, url)
            audio_path = result.files[0]
            await callback.bot.send_audio(
                chat_id=prompt_msg.chat.id,
                audio=FSInputFile(audio_path),
                caption=CAPTION_TEXT,
                title=result.title,
                performer=result.performer,
                duration=result.duration,
                reply_to_message_id=reply_target.message_id,
            )
        else:
            result = await asyncio.to_thread(download_youtube_video, url)
            video_path = result.files[0]
            payload = await asyncio.to_thread(_prepare_video_payload, video_path)
            meta = payload["meta"]
            thumb_path = payload["thumb_path"]
            thumb_input = FSInputFile(thumb_path) if thumb_path else None

            sent_video_msg = await callback.bot.send_video(
                chat_id=prompt_msg.chat.id,
                video=FSInputFile(video_path),
                caption=CAPTION_TEXT,
                width=meta.get("width"),
                height=meta.get("height"),
                duration=meta.get("duration"),
                thumbnail=thumb_input,
                supports_streaming=True,
                reply_markup=build_script_keyboard(),
                reply_to_message_id=reply_target.message_id,
            )
            _cache_video_source(sent_video_msg.chat.id, sent_video_msg.message_id, "youtube", url)

        logger.info(f"YouTube {choice} {time.monotonic() - t_start:.2f}s da yuborildi: {url}")
        stats_tracker.record_media(
            platform_key="youtube_audio" if choice == "audio" else "youtube_video",
            user_id=callback.from_user.id if callback.from_user else None,
            chat_id=prompt_msg.chat.id,
            success=True,
            elapsed_sec=time.monotonic() - t_start,
        )
        try:
            await prompt_msg.delete()
        except Exception:
            pass

    except Exception as e:
        logger.error(f"YouTube {choice} xatosi ({url}): {e}")
        stats_tracker.record_media(
            platform_key="youtube_audio" if choice == "audio" else "youtube_video",
            user_id=callback.from_user.id if callback.from_user else None,
            chat_id=prompt_msg.chat.id,
            success=False,
            elapsed_sec=time.monotonic() - t_start,
            error_msg=str(e),
        )
        try:
            await prompt_msg.edit_text(
                f"❌ <b>YouTube {label} yuklab bo'lmadi!</b>\n\nSabab: {html.escape(str(e))}",
                parse_mode="HTML",
            )
            if prompt_msg.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                asyncio.create_task(auto_delete_message(prompt_msg, delay=ERROR_MESSAGE_TTL))
        except Exception:
            pass
    finally:
        if result:
            result.cleanup()


@router.callback_query(F.data.startswith("script:"))
async def handle_script_callback(callback: CallbackQuery):
    action = callback.data.split(":", 1)[1]
    video_msg = callback.message

    if not video_msg or not video_msg.video:
        await callback.answer("❌ Video topilmadi.", show_alert=True)
        return

    cached = _get_cached_video_source(video_msg.chat.id, video_msg.message_id)
    is_yt = bool(cached and cached.get("platform") == "youtube")

    if action == "auto":
        if not has_auto_ai_transcriber() and not is_yt:
            await callback.message.edit_reply_markup(reply_markup=build_lang_keyboard())
            await callback.answer("Videodagi tilni tanlang 👇")
            return
        lang = "uz-UZ"
    else:
        lang = action

    lang_label = LANG_LABELS.get(lang, "")
    await callback.answer("📝 Skript tayyorlanmoqda...")
    status = await video_msg.reply(
        f"📝 <b>Skript chiqarilmoqda...</b> {lang_label}".strip(),
        parse_mode="HTML",
    )

    t_script = time.monotonic()
    try:
        transcript = await _run_transcription_for_message(callback.bot, video_msg, lang=lang)
        await _send_transcript_reply(video_msg, transcript)
        stats_tracker.record_script(
            user_id=callback.from_user.id if callback.from_user else None,
            chat_id=video_msg.chat.id,
            success=True,
            elapsed_sec=time.monotonic() - t_script,
        )
        try:
            await status.delete()
        except Exception:
            pass
        try:
            await video_msg.edit_reply_markup(reply_markup=build_script_keyboard())
        except Exception:
            pass
    except Exception as e:
        logger.error(f"Callback script xatosi: {e}")
        try:
            await status.edit_text(
                f"❌ <b>Skript chiqarib bo'lmadi:</b> {html.escape(str(e))}",
                parse_mode="HTML",
            )
            if video_msg.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
                asyncio.create_task(auto_delete_message(status, delay=ERROR_MESSAGE_TTL))
        except Exception:
            pass


@router.message(F.text | F.caption)
async def handle_media_message(message: Message):
    content = message.text or message.caption or ""
    extracted = extract_media_url(content)

    if not extracted:
        return

    platform, url = extracted

    # YouTube havolalari uchun foydalanuvchidan Video yoki Audio format tanlashni so'raymiz
    if platform == "youtube":
        prompt_msg = await message.reply(
            "🎬 <b>YouTube link aniqlandi!</b>\nQaysi formatda yuklab beray?",
            reply_markup=build_youtube_format_keyboard(),
            parse_mode="HTML",
        )
        _cache_video_source(prompt_msg.chat.id, prompt_msg.message_id, "youtube", url)
        return

    platform_name = PLATFORM_NAMES.get(platform, "Media")
    t_start = time.monotonic()

    status_msg = await message.reply(
        f"⏳ <b>{platform_name} media yuklanmoqda...</b>",
        parse_mode="HTML",
    )
    asyncio.create_task(message.bot.send_chat_action(chat_id=message.chat.id, action="upload_video"))

    direct_items: List[Dict[str, Any]] = []
    if platform in ("instagram", "twitter"):
        extract_fn = get_direct_media_items if platform == "instagram" else get_twitter_direct_items
        try:
            direct_items = await asyncio.wait_for(
                asyncio.to_thread(extract_fn, url),
                timeout=25,
            )
        except Exception as e:
            logger.warning(f"Direct extract failed ({url}) in {time.monotonic() - t_start:.2f}s: {e}")

        if direct_items:
            try:
                sent_msg = await _send_direct_items(message, direct_items, CAPTION_TEXT)
                if sent_msg:
                    if sent_msg.video:
                        _cache_video_source(sent_msg.chat.id, sent_msg.message_id, platform, url)
                    logger.info(f"Tezkor URL orqali {time.monotonic() - t_start:.2f}s da yuborildi: {url}")
                    stats_tracker.record_media(
                        platform_key=platform,
                        user_id=message.from_user.id if message.from_user else None,
                        chat_id=message.chat.id,
                        success=True,
                        elapsed_sec=time.monotonic() - t_start,
                    )
                    try:
                        await status_msg.delete()
                    except Exception:
                        pass
                    if AUTO_SCRIPT and sent_msg.video and has_auto_ai_transcriber():
                        asyncio.create_task(_auto_send_script(message.bot, sent_msg))
                    return
            except Exception as e:
                logger.info(f"Direct URL orqali yuborish o'xshamadi ({time.monotonic() - t_start:.2f}s): {e}")

    # Lokal yuklash (Instagram zaxira, Twitter zaxira, TikTok, Facebook)
    result: DownloadResult = None
    try:
        if platform == "tiktok":
            result = await asyncio.to_thread(download_tiktok_media, url)
        elif platform == "facebook":
            result = await asyncio.to_thread(download_facebook_media, url)
        elif direct_items:
            result = await asyncio.to_thread(download_from_direct_items, direct_items)
        elif platform == "twitter":
            result = await asyncio.to_thread(download_twitter_media_fallback, url)
        else:
            result = await asyncio.to_thread(download_instagram_media_fallback, url)

        files = result.files
        if not files:
            raise ValueError("Fayllar topilmadi.")

        sent_video_msg: Optional[Message] = None

        if len(files) == 1:
            file_path = files[0]
            if is_video_file(file_path):
                payload = await asyncio.to_thread(_prepare_video_payload, file_path)
                meta = payload["meta"]
                thumb_path = payload["thumb_path"]
                thumb_input = FSInputFile(thumb_path) if thumb_path else None

                sent_video_msg = await message.reply_video(
                    video=FSInputFile(file_path),
                    caption=CAPTION_TEXT,
                    width=meta.get("width"),
                    height=meta.get("height"),
                    duration=meta.get("duration"),
                    thumbnail=thumb_input,
                    supports_streaming=True,
                    reply_markup=build_script_keyboard(),
                    reply_to_message_id=message.message_id,
                )
                _cache_video_source(sent_video_msg.chat.id, sent_video_msg.message_id, platform, url)
            else:
                await message.reply_photo(
                    photo=FSInputFile(file_path),
                    caption=CAPTION_TEXT,
                    reply_to_message_id=message.message_id,
                )
        else:
            video_indices = [i for i, f in enumerate(files[:10]) if is_video_file(f)]
            prep_tasks = [asyncio.to_thread(_prepare_video_payload, files[i]) for i in video_indices]
            prep_results = await asyncio.gather(*prep_tasks) if prep_tasks else []
            prep_map = dict(zip(video_indices, prep_results))

            media_list = []
            for i, f in enumerate(files[:10]):
                cap = CAPTION_TEXT if i == 0 else None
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

        logger.info(f"{platform_name} {time.monotonic() - t_start:.2f}s da yuborildi: {url}")
        stats_tracker.record_media(
            platform_key=platform,
            user_id=message.from_user.id if message.from_user else None,
            chat_id=message.chat.id,
            success=True,
            elapsed_sec=time.monotonic() - t_start,
        )
        try:
            await status_msg.delete()
        except Exception:
            pass

        if AUTO_SCRIPT and sent_video_msg and has_auto_ai_transcriber():
            asyncio.create_task(_auto_send_script(message.bot, sent_video_msg))

    except Exception as e:
        logger.error(f"Xatolik yuz berdi ({platform}: {url}) [{time.monotonic() - t_start:.2f}s]: {e}")
        stats_tracker.record_media(
            platform_key=platform,
            user_id=message.from_user.id if message.from_user else None,
            chat_id=message.chat.id,
            success=False,
            elapsed_sec=time.monotonic() - t_start,
            error_msg=str(e),
        )
        error_text = (
            f"❌ <b>{platform_name} mediasini yuklab bo'lmadi!</b>\n\n"
            "Sabab: Post yopiq (private) bo'lishi, hajmi 50 MB dan katta bo'lishi yoki cheklov qo'yilgan."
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


async def _auto_send_script(bot, video_msg: Message) -> None:
    try:
        transcript = await _run_transcription_for_message(bot, video_msg)
        if transcript:
            await _send_transcript_reply(video_msg, transcript)
    except Exception as e:
        logger.warning(f"Auto script failed: {e}")
