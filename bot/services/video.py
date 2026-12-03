"""
Searcharr (fork)
Short videos from a link (YouTube, TikTok, Instagram, X, Reddit, Facebook, Vimeo... anything
yt-dlp supports), downloaded with yt-dlp and sent back into the chat as a video.

Telegram bots may upload at most 50 MB, so it asks for 720p first and, if that is too big,
tries again at 360p. Longer videos than that are refused with a message.
"""
import asyncio
import os
import re
import tempfile

import yt_dlp
from telegram.error import TelegramError

from bot.utils.log import set_up_logger
from bot.utils.text import translate
import settings

logger = set_up_logger("video")
TELEGRAM_LIMIT = 50 * 1024 * 1024
URL_RE = re.compile(r"https?://\S+")


def find_url(text):
    """The first http(s) link in the text, or None."""
    m = URL_RE.search(text or "")
    return m.group(0).rstrip(").,!?>]") if m else None


def only_a_link(text):
    """The link when the message is nothing but one link (so it needs no AI)."""
    url = find_url(text)
    return url if url and text.strip() == url else None


class TooBig(Exception):
    pass


def _fetch(url, folder, height):
    opts = {
        "outtmpl": os.path.join(folder, f"{height}-%(id).50s.%(ext)s"),
        "format": "bv*+ba/b",
        "format_sort": [f"res:{height}", "ext:mp4:m4a", "vcodec:h264"],  # h264 mp4 plays everywhere in Telegram
        "merge_output_format": "mp4",
        "noplaylist": True,
        "playlist_items": "1",  # a playlist link: only its first video
        "max_filesize": 4 * TELEGRAM_LIMIT,  # don't fetch an hour-long video only to refuse it
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "socket_timeout": 30,
    }
    if cookies := getattr(settings, "video_cookies_file", ""):
        if os.path.exists(cookies):
            opts["cookiefile"] = cookies  # e.g. Instagram, which often wants a logged-in session
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)
        path = info.get("requested_downloads", [{}])[0].get("filepath") or ydl.prepare_filename(info)
    if not os.path.exists(path):
        raise TooBig()  # max_filesize skipped it
    return path, info


def download(url, folder):
    """(path, info) of a video under Telegram's limit; TooBig if even 360p is too large."""
    for height in (720, 360):
        path, info = _fetch(url, folder, height)
        if os.path.getsize(path) <= TELEGRAM_LIMIT:
            return path, info
        os.remove(path)
    raise TooBig()


async def send_video(tg, chat_id, url):
    """Download the link and send it to the chat. Returns a short result for the agent."""
    status = await tg.send_message(chat_id, translate("video_downloading"))
    await tg.send_chat_action(chat_id, "upload_video")
    try:
        with tempfile.TemporaryDirectory(prefix="video-") as folder:
            path, info = await asyncio.to_thread(download, url, folder)
            title = (info.get("title") or "").strip()
            caption = f"{title[:900]}\n{url}" if title else url
            with open(path, "rb") as f:
                await tg.send_video(chat_id, f, caption=caption, supports_streaming=True,
                                    width=info.get("width"), height=info.get("height"),
                                    duration=int(info["duration"]) if info.get("duration") else None,
                                    read_timeout=300, write_timeout=300)
        await _drop(status)
        return f"Done: sent the video ({title or 'untitled'}) to the chat."
    except TooBig:
        await status.edit_text(translate("video_too_big"))
        return "Failed: the video is too big for Telegram (over 50 MB even at 360p)."
    except yt_dlp.utils.DownloadError as e:
        logger.warning(f"yt-dlp could not get {url}: {e}")
        await status.edit_text(translate("video_failed"))
        return f"Failed: couldn't download it ({str(e)[:200]})."
    except (TelegramError, OSError) as e:
        logger.error(f"Sending the video from {url} failed: {e}")
        await status.edit_text(translate("video_failed"))
        return f"Failed: {e}"


async def _drop(message):
    try:
        await message.delete()
    except TelegramError:
        pass
