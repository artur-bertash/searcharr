"""
Searcharr (fork)
/language: pick the language your searches and downloads go to (its own Sonarr/Radarr).
"""
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot.utils import languages
from bot.utils.auth import authenticated
from bot.utils.conversation import create_conversation, delete_conversation, generate_cid
from bot.utils.text import translate
import settings


async def send_language_picker(message, user_id, text):
    """A message with one button per language; the choice is saved for this user."""
    codes = list(languages.configured())
    cid = generate_cid()
    if not cid:
        await message.reply_text(translate("unexpected_error"))
        return
    create_conversation(id=cid, username=str(user_id), kind="language", results=codes)
    current = languages.get_user_language(user_id)
    keyboard = [[InlineKeyboardButton(
        ("✓ " if code == current else "") + languages.name_of(code),
        callback_data=f"{cid}^^^{i}^^^setlang")] for i, code in enumerate(codes)]
    await message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))


async def language_command(update, context, bot):
    user = update.message.from_user
    if not authenticated(user.id):
        await update.message.reply_text(translate(
            "auth_required",
            commands=" OR ".join(f"`/{c} <{translate('password')}>`"
                                 for c in settings.searcharr_start_command_aliases)))
        return
    if len(languages.configured()) < 2:
        await update.message.reply_text(translate("language_single"))
        return
    current = languages.get_user_language(user.id)
    text = translate("language_prompt")
    if current:
        text += "\n" + translate("language_current", language=languages.name_of(current))
    await send_language_picker(update.message, user.id, text)


async def handle_language_callback(update, context, bot, convo, cid, i, op, op_flags):
    query = update.callback_query
    if op == "setlang" and 0 <= i < len(convo["results"]):
        code = convo["results"][i]
        languages.set_user_language(query.from_user.id, code)
        delete_conversation(cid)
        await query.message.edit_text(translate("language_set", language=languages.name_of(code)))
    await query.answer()
