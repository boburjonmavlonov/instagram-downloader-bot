import asyncio
import base64
import json
import logging
import shutil
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Optional, List

import aiohttp
import speech_recognition as sr
import yt_dlp

from config import DOWNLOAD_DIR, GROQ_API_KEY, GEMINI_API_KEY, YOUTUBE_COOKIES_FILE

logger = logging.getLogger(__name__)

LANG_LABELS = {
    "uz-UZ": "🇺🇿 O'zbekcha",
    "ru-RU": "🇷🇺 Русский",
    "en-US": "🇺🇸 English",
}


def has_auto_ai_transcriber() -> bool:
    """Bepul Groq yoki Gemini API kaliti sozlanganligini tekshiradi."""
    return bool(GROQ_API_KEY or GEMINI_API_KEY)


def _fetch_youtube_subtitles_sync(url: str) -> Optional[str]:
    """YouTube videolaridan tayyor subtitr/avto-subtitrlarni oladi."""
    t0 = time.monotonic()
    info = None
    for client in (["android"], ["android_vr"], None):
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "socket_timeout": 15,
        }
        if client is not None:
            ydl_opts["extractor_args"] = {"youtube": {"player_client": client}}
        if YOUTUBE_COOKIES_FILE.exists() and YOUTUBE_COOKIES_FILE.stat().st_size > 0:
            ydl_opts["cookiefile"] = str(YOUTUBE_COOKIES_FILE)
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if info and (info.get("subtitles") or info.get("automatic_captions")):
                break
        except Exception as e:
            logger.warning(f"YouTube subtitle extract ({client}) failed: {e}")

    if not info:
        return None

    manual_subs = info.get("subtitles") or {}
    auto_subs = info.get("automatic_captions") or {}

    # Avval qo'lda qo'shilgan subtitrlar, keyin video asl tili (yoki uz/ru/en)
    lang_code = info.get("language")
    candidate_keys: List[str] = []
    for k in (lang_code, "uz", "ru", "en", "en-US", "en-GB"):
        if k and k not in candidate_keys:
            candidate_keys.append(k)

    selected_tracks = None
    for source in (manual_subs, auto_subs):
        if not source:
            continue
        for key in candidate_keys:
            if key in source:
                selected_tracks = source[key]
                break
        if not selected_tracks:
            # Agar asl til topilmasa, -orig bilan tugaydigan yoki birinchi mavjud tilni olamiz
            orig_key = next((k for k in source if k.endswith("-orig")), None)
            first_key = orig_key or next(iter(source.keys()), None)
            if first_key:
                selected_tracks = source[first_key]
        if selected_tracks:
            break

    if not selected_tracks:
        return None

    json3_url = next((t.get("url") for t in selected_tracks if t.get("ext") == "json3"), None)
    if not json3_url:
        return None

    try:
        with urllib.request.urlopen(json3_url, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        words: List[str] = []
        for ev in data.get("events", []):
            for seg in ev.get("segs", []):
                txt = seg.get("utf8", "").replace("\n", " ").strip()
                if txt and txt not in ("[♪♪♪]", "♪"):
                    words.append(txt)
        transcript = " ".join(words).strip()
        # Ortiqcha bo'shliqlarni tozalash
        transcript = " ".join(transcript.split())
        if transcript:
            logger.info(f"YouTube subtitr {time.monotonic() - t0:.2f}s da olindi ({len(transcript)} belgi)")
            return transcript
    except Exception as e:
        logger.warning(f"json3 parsing failed: {e}")

    return None


async def extract_youtube_subtitles(url: str) -> Optional[str]:
    return await asyncio.to_thread(_fetch_youtube_subtitles_sync, url)


def _extract_audio_mp3_sync(video_path: Path, out_mp3: Path) -> bool:
    """Videodan ixcham mono MP3 audio ajratib oladi."""
    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-b:a", "32k",
        str(out_mp3),
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=30)
    return res.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 0


def _extract_wav_chunks_sync(video_path: Path, chunk_dir: Path) -> List[Path]:
    """Videodan 40 soniyalik 16kHz mono WAV bo'laklar ajratib oladi."""
    chunk_pattern = str(chunk_dir / "chunk_%03d.wav")
    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-f", "segment",
        "-segment_time", "40",
        "-c:a", "pcm_s16le",
        chunk_pattern,
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=45)
    if res.returncode != 0:
        return []
    return sorted(p for p in chunk_dir.iterdir() if p.suffix == ".wav" and p.stat().st_size > 44)


def _recognize_wav_chunks_sync(chunks: List[Path], lang: str) -> str:
    recognizer = sr.Recognizer()
    parts: List[str] = []
    for chunk in chunks:
        with sr.AudioFile(str(chunk)) as source:
            audio = recognizer.record(source)
        try:
            text = recognizer.recognize_google(audio, language=lang)
            if text:
                parts.append(text.strip())
        except sr.UnknownValueError:
            continue
        except sr.RequestError as e:
            raise RuntimeError(f"Google Speech xatosi: {e}")
    return " ".join(parts).strip()


async def _transcribe_with_groq(mp3_path: Path) -> str:
    """Groq Whisper (whisper-large-v3-turbo) orqali barcha tillarda yuqori aniqlikda matn oladi."""
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    data = aiohttp.FormData()
    data.add_field("model", "whisper-large-v3-turbo")
    data.add_field("response_format", "text")
    data.add_field("file", mp3_path.read_bytes(), filename=mp3_path.name, content_type="audio/mpeg")

    async with aiohttp.ClientSession() as session:
        async with session.post(url, headers=headers, data=data, timeout=60) as resp:
            text = await resp.text()
            if resp.status != 200:
                raise RuntimeError(f"Groq API {resp.status}: {text[:200]}")
            return text.strip()


async def _transcribe_with_gemini(mp3_path: Path) -> str:
    """Gemini 2.5 Flash orqali audio matnini aniqlaydi."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    audio_b64 = base64.b64encode(mp3_path.read_bytes()).decode("ascii")
    payload = {
        "contents": [{
            "parts": [
                {
                    "text": (
                        "Transcribe all spoken words in this audio verbatim in its original language "
                        "(e.g. Uzbek, Russian, English). Output ONLY the clean transcript text without "
                        "timestamps or commentary. If there is only music or no speech, output NO_SPEECH."
                    )
                },
                {
                    "inline_data": {
                        "mime_type": "audio/mp3",
                        "data": audio_b64,
                    }
                },
            ]
        }]
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, timeout=60) as resp:
            raw = await resp.text()
            if resp.status != 200:
                raise RuntimeError(f"Gemini API {resp.status}: {raw[:200]}")
            data = json.loads(raw)
            candidates = data.get("candidates") or []
            if not candidates:
                return ""
            parts = candidates[0].get("content", {}).get("parts", [])
            text = " ".join(p.get("text", "") for p in parts).strip()
            return "" if text == "NO_SPEECH" else text


async def transcribe_video_file(video_path: Path, lang: str = "uz-UZ") -> str:
    """
    Video fayldan audio ajratib, matn (skript) chiqaradi:
    1. GROQ_API_KEY (Whisper large-v3-turbo)
    2. GEMINI_API_KEY (Gemini Flash)
    3. Bepul Google Speech Recognition (kalit shart emas)
    """
    t0 = time.monotonic()
    work_dir = DOWNLOAD_DIR / f"tr_{uuid.uuid4().hex[:10]}"
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        # 1 & 2: AI API kalitlari bor bo'lsa (avtomatik til aniqlash)
        if GROQ_API_KEY or GEMINI_API_KEY:
            mp3_path = work_dir / "audio.mp3"
            ok = await asyncio.to_thread(_extract_audio_mp3_sync, video_path, mp3_path)
            if not ok:
                raise ValueError("Videodan ovoz oqimi topilmadi.")

            if GROQ_API_KEY:
                try:
                    text = await _transcribe_with_groq(mp3_path)
                    if text:
                        logger.info(f"Groq Whisper {time.monotonic() - t0:.2f}s da tugadi")
                        return text
                except Exception as e:
                    logger.warning(f"Groq transcription failed, trying fallback: {e}")

            if GEMINI_API_KEY:
                try:
                    text = await _transcribe_with_gemini(mp3_path)
                    if text:
                        logger.info(f"Gemini {time.monotonic() - t0:.2f}s da tugadi")
                        return text
                except Exception as e:
                    logger.warning(f"Gemini transcription failed, trying fallback: {e}")

        # 3: Kalitsiz bepul usul (SpeechRecognition + Google Web Speech)
        chunks = await asyncio.to_thread(_extract_wav_chunks_sync, video_path, work_dir)
        if not chunks:
            raise ValueError("Videodan ovoz oqimi topilmadi.")

        text = await asyncio.to_thread(_recognize_wav_chunks_sync, chunks, lang)
        logger.info(f"Google Speech ({lang}) {time.monotonic() - t0:.2f}s da tugadi")
        return text
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
