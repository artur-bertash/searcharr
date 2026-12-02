"""
Searcharr (fork)
/downloads: what you got through the bot and how far each one is.
"""
import asyncio

from bot.services.progress import downloads_text
from bot.utils.auth import authenticated
from bot.utils.text import translate
import settings


async def downloads_command(update, context, bot):
    if not authenticated(update.message.from_user.id):
        await update.message.reply_text(translate(
            "auth_required",
            commands=" OR ".join(f"`/{c} <{translate('password')}>`"
                                 for c in settings.searcharr_start_command_aliases)))
        return
    text = await asyncio.to_thread(downloads_text, bot, update.message.from_user.id)
    await update.message.reply_text(text)
