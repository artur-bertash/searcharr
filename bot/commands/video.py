"""
Searcharr (fork)
/video <link>: download a YouTube, TikTok, Instagram... video and get it in the chat.
"""
from bot.services.video import find_url, send_video
from bot.utils.auth import authenticated
from bot.utils.text import translate
import settings


async def video_command(update, context, bot):
    msg = update.message
    if not authenticated(msg.from_user.id):
        await msg.reply_text(translate("auth_required", commands=" OR ".join(
            f"`/{c} <{translate('password')}>`" for c in settings.searcharr_start_command_aliases)))
        return
    url = find_url(msg.text)
    if not url:
        await msg.reply_text(translate("video_usage"))
        return
    await send_video(context.bot, msg.chat.id, url)
