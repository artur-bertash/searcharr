"""
Searcharr (fork)
Claude Code mode (admins only): while a chat is in it, every plain text message (except a bare
link, which the bot downloads) goes to the healer's persistent Claude Code session for that chat
(POST /chat); the healer answers in the chat itself, with the bot token. /claude [text] enters, /new starts a fresh session, /exit leaves.
The healer's problem messages carry a button (callback_data "cc^enter") that enters the mode too.
"""
import asyncio

import requests
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler, filters

from bot.commands.heal import _admin, _call, _url
from bot.services.video import only_a_link
from bot.utils.auth import authenticated
from bot.utils.database import execute_insert, execute_query
from bot.utils.log import set_up_logger

logger = set_up_logger("commands.claude_mode")
MODE_TEXT = ("🧠 Claude Code mode. Everything you type goes to Claude Code on the server. "
             "/new = fresh session, /exit = leave.")
FIX_TEXT = "Look at the problems you just reported and fix them. Tell me what you find."
UNREACHABLE = "⚠️ Claude Code on the server is not reachable right now. Is the healer service running?"

_chats = None  # chat ids in the mode; loaded from sqlite on first use


def _mode_chats():
    global _chats
    if _chats is None:
        execute_insert("CREATE TABLE IF NOT EXISTS claude_mode (chat_id integer primary key)", ())
        rows = execute_query("SELECT chat_id FROM claude_mode") or []
        _chats = {r["chat_id"] if isinstance(r, dict) else r[0] for r in rows}
    return _chats


def in_mode(chat_id):
    return chat_id in _mode_chats()


def _enter(chat_id):
    _mode_chats().add(chat_id)
    execute_insert("INSERT OR IGNORE INTO claude_mode (chat_id) VALUES (?)", (chat_id,))


def _leave(chat_id):
    _mode_chats().discard(chat_id)
    execute_insert("DELETE FROM claude_mode WHERE chat_id = ?", (chat_id,))


class _InMode(filters.MessageFilter):
    def filter(self, message):
        # A bare video link is still downloaded by the bot, as outside the mode.
        return (message.chat_id is not None and in_mode(message.chat_id)
                and not only_a_link(message.text))


async def _post(path, body):
    """(status, json), or (None, None) when the healer is unreachable."""
    try:
        return await asyncio.to_thread(_call, "POST", path, body)
    except requests.RequestException as e:
        logger.warning(f"Healer unreachable at {_url(path)}: {e}")
        return None, None


def _who(user):
    return user.username or user.first_name or str(user.id)


async def _send(bot, chat_id, user, text):
    """Hand text to the healer's Claude Code session; reply only when it is not accepted."""
    status, data = await _post("/chat", {"chat_id": chat_id, "text": text, "user": _who(user)})
    if status == 202:
        if data.get("queued"):
            await bot.send_message(chat_id, "⏳ Claude Code is still on your last message; this one is next.")
        return
    if status is None:
        msg = UNREACHABLE
    elif status == 409:
        msg = f"⏳ Busy: {data.get('busy') or 'Claude Code is still working'}"
    else:
        msg = f"⚠️ Claude Code answered {status}: {data.get('error') or data or 'no details'}"
    await bot.send_message(chat_id, msg)


async def claude_command(update, context, bot):
    if not await _admin(update):
        return
    chat_id = update.effective_chat.id
    _enter(chat_id)
    await update.message.reply_text(MODE_TEXT)
    text = " ".join(context.args or []).strip()
    if text:
        await _send(context.bot, chat_id, update.message.from_user, text)


async def new_command(update, context, bot):
    if not await _admin(update):
        return
    status, _ = await _post("/chat/reset", {"chat_id": update.effective_chat.id})
    await update.message.reply_text("Fresh session." if status == 200 else
                                    UNREACHABLE if status is None else f"⚠️ Claude Code answered {status}.")


async def exit_command(update, context, bot):
    if not await _admin(update):
        return
    chat_id = update.effective_chat.id
    _leave(chat_id)
    status, _ = await _post("/chat/exit", {"chat_id": chat_id})
    if status is None:
        logger.warning("Left Claude Code mode, but the healer did not hear it")
    await update.message.reply_text("Left Claude Code mode.")


async def on_text(update, context):
    msg = update.message
    if authenticated(msg.from_user.id) != 2:
        return  # only admins talk to Claude Code; others in a shared chat are ignored
    await _send(context.bot, msg.chat_id, msg.from_user, msg.text)


async def on_enter_button(update, context):
    query = update.callback_query
    if authenticated(query.from_user.id) != 2:
        await query.answer("Admins only.", show_alert=True)
        return
    await query.answer()
    chat_id = query.message.chat.id
    _enter(chat_id)
    await context.bot.send_message(chat_id, MODE_TEXT)
    await _send(context.bot, chat_id, query.from_user, FIX_TEXT)


def register(application, bot):
    """Call before the agent's text handler and the generic callback handler, so these win."""
    for cmd, fn in (("claude", claude_command), ("new", new_command), ("exit", exit_command)):
        application.add_handler(
            CommandHandler(cmd, lambda update, context, fn=fn: fn(update, context, bot)))
    application.add_handler(CallbackQueryHandler(on_enter_button, pattern=r"^cc\^enter$"))
    application.add_handler(MessageHandler(
        filters.UpdateType.MESSAGE & filters.TEXT & ~filters.COMMAND & _InMode(), on_text))
