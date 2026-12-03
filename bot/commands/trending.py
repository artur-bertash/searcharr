"""
Searcharr (fork)
/trending: this week's popular movies (TMDB), titles and overviews in the user's interface
language, only those already out digitally or on disc. With the Mini App set up (webapp_url) it
replies with a button that opens it; otherwise they're shown like a /movie search: ◀ ▶, Add.
"""
from datetime import datetime, timezone

import requests
from telegram.error import BadRequest

from bot.utils import languages
from bot.utils.auth import authenticated
from bot.utils.conversation import create_conversation, generate_cid, update_add_data
from bot.utils.formatting import prepare_response
from bot.utils.log import set_up_logger
from bot.utils.text import translate
import settings

logger = set_up_logger("trending")
WANT = 10
TMDB_LANG = {"uk-ua": "uk-UA", "fr-fr": "fr-FR", "en-us": "en-US"}


def _out_yet(r):
    now = datetime.now(timezone.utc)
    for key in ("digitalRelease", "physicalRelease"):
        if r.get(key) and datetime.fromisoformat(r[key].replace("Z", "+00:00")) <= now:
            return True
    return False


def trending(bot, lang, user_id):
    """Up to WANT trending movies Radarr can get now, in the user's words."""
    key = getattr(settings, "tmdb_api_key", "")
    if not key:
        return []
    ui = languages.get_user_ui(user_id) or getattr(settings, "searcharr_language", "en-us")
    radarr = bot.service("radarr", lang)
    out = []
    for page in (1, 2):
        r = requests.get("https://api.themoviedb.org/3/trending/movie/week",
                         params={"api_key": key, "language": TMDB_LANG.get(ui, "en-US"), "page": page}, timeout=15)
        r.raise_for_status()
        for m in r.json().get("results", []):
            found = radarr.lookup_movie(tmdb_id=m["id"])
            if not found or not _out_yet(found[0]):
                continue
            x = found[0]
            x["localTitle"] = m.get("title")  # the title in the user's language (for the agent)
            if m.get("title") and m.get("title") != x.get("title"):
                x["overview"] = f"{m['title']}\n\n{m.get('overview') or x.get('overview') or ''}"
            elif m.get("overview"):
                x["overview"] = m["overview"]
            if lang != languages.DEFAULT:
                x["langName"] = languages.name_of(lang)
            out.append(x)
            if len(out) >= WANT:
                return out
    return out


async def trending_command(update, context, bot):
    import asyncio
    msg = update.message
    uid = msg.from_user.id
    if not authenticated(uid):
        await msg.reply_text(translate("auth_required", commands=" OR ".join(
            f"`/{c} <{translate('password')}>`" for c in settings.searcharr_start_command_aliases)))
        return
    lang = languages.language_for(uid)
    if lang is None:
        from bot.commands.language import send_language_picker
        await send_language_picker(msg, uid, "choose_language_first")
        return
    if getattr(settings, "webapp_url", ""):  # Fork: the Mini App shows them far better than ◀ ▶ in the chat
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
        await msg.reply_text(translate("webapp_popular_here"), reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(translate("webapp_open"), web_app=WebAppInfo(
                url=f"{settings.webapp_url.rstrip('/')}/?tab=trending"))]]))
        return
    await context.bot.send_chat_action(msg.chat.id, "upload_photo")
    try:
        results = await asyncio.to_thread(trending, bot, lang, uid)
    except Exception as e:
        logger.error(f"Trending failed: {e}")
        results = []
    if not results:
        await msg.reply_text(translate("trending_none"))
        return
    cid = generate_cid()
    create_conversation(id=cid, username=str(msg.from_user.username), kind="movie", results=results)
    if lang != languages.DEFAULT:
        update_add_data(cid, "lang", lang)
    r = results[0]
    text, markup = prepare_response("movie", r, cid, 0, len(results))
    try:
        await context.bot.sendPhoto(chat_id=msg.chat.id, photo=r["remotePoster"], caption=text, reply_markup=markup)
    except BadRequest:
        await context.bot.sendPhoto(chat_id=msg.chat.id, caption=text, reply_markup=markup,
                                    photo="https://artworks.thetvdb.com/banners/images/missing/movie.jpg")
