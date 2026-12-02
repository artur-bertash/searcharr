"""
Searcharr (fork)
/language: one message to pick the bot's interface language (💬) and the language movies and
series are downloaded in (🎬, its own Sonarr/Radarr). Each tap updates the same message.
"""
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot.utils import languages
from bot.utils.auth import authenticated
from bot.utils.conversation import create_conversation, delete_conversation, generate_cid
from bot.utils.text import translate
from config.language import label_of
import settings


def _picker(cid, user_id, intro_key):
    ui_codes, movie_codes = languages.interface_languages(), list(languages.configured())
    ui, movie = languages.get_user_ui(user_id), languages.get_user_language(user_id)
    tick = lambda on: "✓ " if on else ""
    rows = [[InlineKeyboardButton(f"{tick(c == ui)}💬 {label_of(c)}", callback_data=f"{cid}^^^{i}^^^setui")
             for i, c in enumerate(ui_codes)]]
    if len(movie_codes) > 1:
        rows.append([InlineKeyboardButton(f"{tick(c == movie)}🎬 {languages.name_of(c)}",
                                          callback_data=f"{cid}^^^{i}^^^setlang")
                     for i, c in enumerate(movie_codes)])
    rows.append([InlineKeyboardButton(translate("done"), callback_data=f"{cid}^^^0^^^langdone")])
    text = "\n".join([
        translate(intro_key),
        "",
        translate("language_ui_line", language=label_of(ui) if ui else "—"),
        translate("language_movie_line", language=languages.name_of(movie) if movie else "—"),
    ])
    return text, InlineKeyboardMarkup(rows)


async def send_language_picker(message, user_id, intro_key="language_prompt"):
    """The language message; intro_key says why it is shown."""
    cid = generate_cid()
    if not cid:
        await message.reply_text(translate("unexpected_error"))
        return
    create_conversation(id=cid, username=str(user_id), kind="language", results=[intro_key])
    text, markup = _picker(cid, user_id, intro_key)
    await message.reply_text(text, reply_markup=markup)


async def language_command(update, context, bot):
    user = update.message.from_user
    if not authenticated(user.id):
        await update.message.reply_text(translate(
            "auth_required",
            commands=" OR ".join(f"`/{c} <{translate('password')}>`"
                                 for c in settings.searcharr_start_command_aliases)))
        return
    await send_language_picker(update.message, user.id)


async def handle_language_callback(update, context, bot, convo, cid, i, op, op_flags):
    query = update.callback_query
    user_id = query.from_user.id
    if op == "setui" and 0 <= i < len(languages.interface_languages()):
        languages.set_user_ui(user_id, languages.interface_languages()[i])
        languages.use_ui_of(user_id)  # answer in the new language at once
    elif op == "setlang" and 0 <= i < len(languages.configured()):
        languages.set_user_language(user_id, list(languages.configured())[i])
    elif op == "langdone":
        delete_conversation(cid)
        movie = languages.get_user_language(user_id)
        if movie or len(languages.configured()) < 2:
            await query.message.edit_text(translate("language_set", language=languages.name_of(movie or "")))
        else:
            await query.message.edit_text(translate("choose_language_first"))
        await query.answer()
        return
    text, markup = _picker(cid, user_id, convo["results"][0] if convo["results"] else "language_prompt")
    try:
        await query.message.edit_text(text, reply_markup=markup)
    except Exception:
        pass  # unchanged (the same button pressed twice)
    await query.answer()
