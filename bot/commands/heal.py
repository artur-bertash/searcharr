"""
Searcharr (fork)
Admin control of the VPS "healer" agent (compose service healer, HTTP on HEALER_URL):
/heal <text> gives it a task, /healstatus shows what it is doing, /healstop stops it.
The healer sends the task's result to the chat itself, with the bot token.
"""
import asyncio
import os

import requests

from bot.utils.auth import authenticated
from bot.utils.log import set_up_logger
from bot.utils.text import translate
import settings

logger = set_up_logger("commands.heal")
DEFAULT_TASK = "check everything and fix what's wrong"
TIMEOUT = 10  # seconds; the healer answers at once and works in the background


def _url(path):
    return os.environ.get("HEALER_URL", "http://healer:8099").rstrip("/") + path


def _call(method, path, body=None):
    """(status, json) from the healer; raises on network errors."""
    r = requests.request(method, _url(path), json=body, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {}
    return r.status_code, data


async def _admin(update):
    """True for admins; otherwise replies the same way /users does."""
    level = authenticated(update.message.from_user.id)
    if level == 2:
        return True
    key, word = ("admin_auth_required", "admin_password") if level else ("auth_required", "password")
    await update.message.reply_text(translate(key, commands=" OR ".join(
        f"`/{c} <{translate(word)}>`" for c in settings.searcharr_start_command_aliases)))
    return False


async def _request(update, method, path, body=None):
    try:
        return await asyncio.to_thread(_call, method, path, body)
    except requests.RequestException as e:
        logger.warning(f"Healer unreachable at {_url(path)}: {e}")
        await update.message.reply_text("⚠️ The healer is not reachable right now. Is the healer service running?")
        return None, None


async def heal_command(update, context, bot):
    if not await _admin(update):
        return
    text = " ".join(context.args or []).strip() or DEFAULT_TASK
    u = update.message.from_user
    status, data = await _request(update, "POST", "/task", {
        "text": text, "chat_id": update.effective_chat.id,
        "user": u.username or u.first_name or str(u.id)})
    if status is None:
        return
    if status == 202:
        await update.message.reply_text("🛠 On it")
    elif status == 409:
        await update.message.reply_text(f"⏳ Busy: {data.get('busy') or 'another task is running'}")
    else:
        await update.message.reply_text(f"⚠️ The healer answered {status}: {data.get('error') or data or 'no details'}")


def status_text(data):
    lines = []
    if data.get("running"):
        lines.append(f"🛠 Working on: {data.get('current') or 'a task'}")
    else:
        lines.append("💤 Idle")
    incidents = data.get("incidents") or []
    if incidents:
        lines.append(f"\nOpen incidents ({len(incidents)}):")
        for i in incidents:
            lines.append(f"• [{i.get('severity', '?')}] {i.get('title') or i.get('key')}"
                         f" (attempts: {i.get('attempts', 0)})")
    else:
        lines.append("No open incidents.")
    spent = data.get("spent_today_usd")
    if isinstance(spent, (int, float)):
        lines.append(f"\nSpent today: ${spent:.2f}")
    return "\n".join(lines)


async def healstatus_command(update, context, bot):
    if not await _admin(update):
        return
    status, data = await _request(update, "GET", "/status")
    if status is None:
        return
    if status != 200:
        await update.message.reply_text(f"⚠️ The healer answered {status}.")
        return
    await update.message.reply_text(status_text(data))


async def healstop_command(update, context, bot):
    if not await _admin(update):
        return
    status, data = await _request(update, "POST", "/stop")
    if status is None:
        return
    if status == 200 and data.get("stopping"):
        await update.message.reply_text("🛑 Stopping the current task.")
    elif status == 200:
        await update.message.reply_text("Nothing to stop: the healer is idle.")
    else:
        await update.message.reply_text(f"⚠️ The healer answered {status}.")


def term_button(query=""):
    """The button that opens Claude Code's web app (a Mini App at TERM_URL; it signs the user in
    at /open, then `query` picks the session: s=<id> or chat=1), or None if not set."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
    url = os.environ.get("TERM_URL", "").rstrip("/")
    if not url.startswith("https://"):
        return None
    url += "/open" + (f"?{query}" if query else "")
    return InlineKeyboardMarkup([[InlineKeyboardButton("🖥 Open Claude Code", web_app=WebAppInfo(url=url))]])


async def term_command(update, context, bot):
    """Claude Code's web app, for everyone signed in to the bot."""
    if not authenticated(update.message.from_user.id):
        await _admin(update)  # replies how to sign in
        return
    button = term_button()
    if button is None:
        await update.message.reply_text("⚠️ Claude Code's address (TERM_URL) is not set.")
        return
    if update.effective_chat.type != "private":
        await update.message.reply_text("Send /term in a private chat with me.")
        return
    await update.message.reply_text(
        "🖥 Claude Code on the server: your chats with it, and the fixes it made for bug reports. "
        "It keeps working when you close it.", reply_markup=button)
