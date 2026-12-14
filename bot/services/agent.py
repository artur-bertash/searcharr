"""
Searcharr (fork)
The AI agent: users write freely ("install Amélie and Lupin season 1"), in any language.
An OpenAI-compatible model (Groq by default) picks from a few actions: search, propose (a poster
the user confirms with ✅/❌ or by writing yes/no), progress and delete. Nothing is added or
deleted without the user's yes. After a yes, the poster becomes the usual live progress card.

A proposal suspends the model's turn; the user's answer resumes it. Sessions live in memory
(a restart forgets an unanswered proposal).
"""
import asyncio
import json
import secrets
import time

import requests
from bot.utils.tmdb import localize
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest

from bot.services.progress import downloads_text, start_card_for
from bot.utils import languages, tracking
from bot.utils.auth import authenticated, get_users, remove_user, update_admin_access
from bot.utils.log import set_up_logger
from bot.utils.text import translate
from config.language import label_of, current_ui
import settings

logger = set_up_logger("agent")
MAX_STEPS = 8          # model calls per user message (or per answer)
KEEP_MESSAGES = 24     # history kept between messages
YES = {"yes", "y", "yep", "ok", "okay", "sure", "так", "ага", "да", "oui", "ouais", "+", "👍", "✅"}
NO = {"no", "n", "nope", "ні", "нi", "нет", "non", "-", "👎", "❌"}
FALLBACK_POSTER = "https://artworks.thetvdb.com/banners/images/missing/movie.jpg"

TOOLS = [
    {"type": "function", "function": {
        "name": "search",
        "description": "Search the library's catalogue for a movie or a series. Returns candidates with a ref.",
        "parameters": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["movie", "series"]},
            "query": {"type": "string", "description": "Title, best in its original language"},
            "year": {"type": "integer"}},
            "required": ["kind", "query"]}}},
    {"type": "function", "function": {
        "name": "propose",
        "description": ("Show the user one candidate's poster and ask 'is this it?'. If they say yes it is "
                        "downloaded and its progress is shown automatically; the result says what they "
                        "answered. One title per call."),
        "parameters": {"type": "object", "properties": {
            "ref": {"type": "string", "description": "A ref from search"},
            "scope": {"type": "string", "description": (
                "Series only: 'all' (whole series), 'season:N', or 'episode:S:E' (one episode, e.g. "
                "'season 3 episode 5' is 'episode:3:5'). Movies: omit.")}},
            "required": ["ref"]}}},
    {"type": "function", "function": {
        "name": "trending",
        "description": "Open the movie browser for the user. Use it whenever they ask for popular or trending "
                       "movies, recommendations, ideas, or what to watch (any genre or mood): top = best rated.",
        "parameters": {"type": "object", "properties": {
            "tab": {"type": "string", "enum": ["trending", "popular", "top"]}}}}},
    {"type": "function", "function": {
        "name": "progress",
        "description": "What this user got through the bot and how far each download is.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "set_language",
        "description": ("Change the user's languages. movie_language: the library movies and series are "
                        "downloaded into. interface_language: the language the bot talks in. Give either or both."),
        "parameters": {"type": "object", "properties": {
            "movie_language": {"type": "string", "description": "One of the codes listed in the system message"},
            "interface_language": {"type": "string", "description": "One of the codes listed in the system message"}}}}},
    {"type": "function", "function": {
        "name": "users",
        "description": ("Admins only. List the bot's users, or change one: remove (takes their access away), "
                        "make_admin, remove_admin. Identify the user by id or username from the list."),
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["list", "remove", "make_admin", "remove_admin"]},
            "user": {"type": "string"}},
            "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "download_video",
        "description": ("Download a video from a link (YouTube, TikTok, Instagram, X/Twitter, Reddit, Facebook, "
                        "Vimeo and most other sites) and send it into this chat. Not for movies or series."),
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string", "description": "The full link the user gave"}},
            "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "fix_with_claude",
        "description": ("Hand a bug report, something not working (a title that won't download, an error, the "
                        "app or site misbehaving) or a technical question about the server to Claude Code on "
                        "the server. It opens a fresh session, investigates, fixes it and answers in this chat "
                        "by itself."),
        "parameters": {"type": "object", "properties": {
            "issue": {"type": "string", "description": "The user's report in full, with every title, "
                                                        "language and detail they gave"}},
            "required": ["issue"]}}},
    {"type": "function", "function": {
        "name": "delete",
        "description": "Ask the user to confirm deleting a movie already in the library (ref from search), files included.",
        "parameters": {"type": "object", "properties": {"ref": {"type": "string"}}, "required": ["ref"]}}},
]


def enabled():
    return bool(getattr(settings, "agent_enabled", False) and _endpoints())


class Session:
    def __init__(self):
        self.messages = []
        self.results = {}      # ref -> (kind, result)
        self.queue = []        # tool calls of the last model message still to run
        self.pending = None    # the proposal waiting for yes/no
        self.lock = asyncio.Lock()
        self.day, self.count = "", 0


SESSIONS = {}


def _session(user_id):
    return SESSIONS.setdefault(user_id, Session())


def _system(user_id):
    movie = languages.language_for(user_id)
    ui = languages.get_user_ui(user_id) or getattr(settings, "searcharr_language", "en-us")
    return (
        "You are a Telegram bot that downloads movies and series for the user into their "
        f"{languages.name_of(movie)} library (Radarr/Sonarr).\n"
        "What you can do (when asked what you can do, or for help, list all of these briefly, with an example "
        "each):\n"
        "- download movies and series (a whole series, a season or one episode), with live progress\n"
        "- show trending, popular and top rated movies, and recommendations or ideas of what to watch\n"
        "- download a video from a link (YouTube, TikTok, Instagram, X, Reddit...) into the chat\n"
        "- tell how downloads are going\n"
        "- delete a movie from the library\n"
        "- change the movie language and the bot's language\n"
        + ("- manage the bot's users (this user is an admin)\n" if authenticated(user_id) == 2 else "") +
        "Rules:\n"
        "- Always search first, then propose the best matching candidate (title and year). Search titles in "
        "their original language when you know it.\n"
        "- To check a title with the user, always call propose (it shows the poster with yes/no buttons); "
        "never ask 'is it X?' in text. Propose one title at a time and wait for the answer. If the user says "
        "no, propose the next likely candidate, or ask them for more detail.\n"
        "- A title already in the library is proposed too: on yes its progress is shown.\n"
        "- For a series the user didn't narrow down, use scope 'all'. 'first season' means season:1.\n"
        "- Never claim something was added unless propose returned that it was. After adding, just say so in "
        "a few words: the poster already shows live progress. Don't invent percentages or commands; the "
        "bot's commands are /movie, /series, /video, /trending, /downloads, /language, /help.\n"
        "- Use progress when asked how downloads are going; delete only when asked to delete.\n"
        "- When asked what's popular, for recommendations, ideas or what to watch, call trending (don't "
        "suggest titles yourself). When the user then names a title, search and propose it.\n"
        "- When the user gives a link to a video (YouTube, TikTok, Instagram, X, Reddit...), call download_video "
        "with it; it arrives in the chat by itself, so don't describe it.\n"
        "- When the user reports a bug or something not working, or asks a technical question about "
        "the server or the app, call fix_with_claude with their full report (Claude Code answers in "
        "the chat itself; don't try to fix it yourself).\n"
        "- If a request is none of these, say briefly what you can do (the list above).\n"
        "- You can also change the user's languages (set_language) and, for admins, manage users (users).\n"
        f"- Movie languages: {', '.join(f'{c} ({languages.name_of(c)})' for c in languages.configured())}. "
        f"Interface languages: {', '.join(f'{c} ({label_of(c)})' for c in languages.interface_languages())}.\n"
        f"- This user is {'an admin' if authenticated(user_id) == 2 else 'not an admin'}.\n"
        f"- Reply very briefly, in {label_of(ui)}. You may use **bold** and short lists; no tables."
    )


def _wait_s(headers):
    """How long Groq (or another API) asks to wait: retry-after, or when tokens are back."""
    if ra := headers.get("retry-after"):
        try:
            return float(ra)
        except ValueError:
            pass
    reset = headers.get("x-ratelimit-reset-tokens", "")  # e.g. "2.5s", "1m3s"
    total, num = 0.0, ""
    for ch in reset:
        if ch.isdigit() or ch == ".":
            num += ch
        elif num:
            total += float(num) * {"m": 60, "s": 1, "h": 3600}.get(ch, 1)
            num = ""
    return total or 10.0


def _endpoints():
    """The AI services to try, in order: settings.agent_endpoints ({base_url, api_key, models}),
    else the single agent_base_url / agent_api_key / agent_models."""
    eps = [e for e in (getattr(settings, "agent_endpoints", None) or []) if e.get("api_key")]
    if eps:
        return eps
    key = getattr(settings, "agent_api_key", "")
    models = list(getattr(settings, "agent_models", None) or [getattr(settings, "agent_model", "")])
    return [{"base_url": settings.agent_base_url, "api_key": key, "models": models}] if key else []


def _chat(messages):
    """One model call (blocking; run it in a thread). A per-minute limit is waited out; a model
    whose daily allowance is used up is skipped for the next one. A service that fails (down,
    or every model out of allowance) hands over to the next service, the fallback."""
    eps = _endpoints()
    for n, ep in enumerate(eps):
        last = n == len(eps) - 1
        try:
            return _chat_on(ep, messages, waits=3 if last else 1)
        except RuntimeError:
            if last:
                raise
            logger.warning(f"{ep['base_url']}: rate limited; falling back to the next service")
        except requests.RequestException as e:
            if last:
                raise
            logger.warning(f"{ep['base_url']}: {e}; falling back to the next service")
    raise RuntimeError("rate_limited")


def _chat_on(ep, messages, waits):
    for model in ep["models"]:
        body = {"model": model, "messages": messages, "tools": TOOLS, "temperature": 0.2,
                "max_completion_tokens": 800}
        # Groq counts a reasoning model's thinking against its daily tokens: think little.
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"
        elif "qwen3" in model:
            body["reasoning_effort"] = "none"
        for attempt in range(waits):
            r = requests.post(
                f"{ep['base_url'].rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {ep['api_key']}", "User-Agent": "searcharr-fork/1.0"},
                json=body, timeout=60)
            if r.status_code != 429:
                r.raise_for_status()
                data = r.json()
                logger.info(f"Model call ({model}): {data.get('usage', {}).get('total_tokens')} tokens")
                return data["choices"][0]["message"]
            if "per day" in r.text:
                logger.warning(f"{model}: daily allowance used up; trying the next model")
                break
            if attempt == waits - 1:
                break
            wait = min(_wait_s(r.headers), 20.0)
            logger.info(f"{model}: rate limited; waiting {wait:.1f}s: {r.text[:200]}")
            time.sleep(wait + 0.5)
    raise RuntimeError("rate_limited")


def _call_in_text(content):
    """Some models write a tool call as plain JSON text instead of calling it; run it anyway."""
    try:
        args = json.loads((content or "").strip().strip("`").removeprefix("json").strip())
    except (json.JSONDecodeError, AttributeError):
        return []
    if not isinstance(args, dict):
        return []
    name = "propose" if "ref" in args else "search" if "query" in args else None
    if not name:
        return []
    return [{"id": f"text-{secrets.token_hex(3)}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}]


def _telegram_html(text):
    """The model's Markdown as Telegram HTML: **bold**, *italic*, `code`, [links](url),
    headings as bold lines, list items as bullets."""
    import html
    import re
    t = html.escape(text.strip())
    t = re.sub(r"```(?:\w+)?\n?(.*?)```", r"<pre>\1</pre>", t, flags=re.S)
    t = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"<b>{m.group(1) or m.group(2)}</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', t)
    t = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", t, flags=re.M)
    t = re.sub(r"^\s*[-*•]\s+", "• ", t, flags=re.M)
    return t


async def _send_text(tg, chat_id, text):
    """Send a reply formatted; if Telegram refuses the markup, send it as plain text."""
    try:
        await tg.send_message(chat_id, _telegram_html(text)[:4000], parse_mode="HTML")
    except BadRequest:
        await tg.send_message(chat_id, text.strip()[:4000])


def _outcome(found):
    if found is False:
        return ("Added to the list, but NOT FOUND: the trackers have no usable release yet. Tell the user it "
                "wasn't found (don't say it's downloading); it keeps looking and downloads it if one appears.")
    if found:
        return "Done: found and downloading; the poster shows its progress."
    return "Done: added and searching; the poster shows its progress."


def _compact(kind, r, ref):
    return {"ref": ref, "title": r.get("title"), "year": r.get("year"),
            **({"title_in_user_language": r["localTitle"]} if r.get("localTitle") else {}),
            "in_library": bool(r.get("id")),
            **({"seasons": r.get("seasonCount")} if kind == "series" else {}),
            "overview": (r.get("overview") or "")[:90]}


def _trim(messages):
    """Keep the recent history, cut at a user message so tool calls stay paired."""
    if len(messages) <= KEEP_MESSAGES:
        return messages
    for k in range(len(messages) - KEEP_MESSAGES, len(messages)):
        if messages[k]["role"] == "user":
            return messages[k:]
    return []


class Agent:
    def __init__(self, bot):
        self.bot = bot

    # ---- entry points -----------------------------------------------------------------

    async def on_text(self, update, context):
        msg = update.message
        user = msg.from_user
        if not authenticated(user.id):
            await msg.reply_text(translate(
                "auth_required", commands=" OR ".join(
                    f"`/{c} <{translate('password')}>`" for c in settings.searcharr_start_command_aliases)))
            return
        lang = languages.language_for(user.id)
        if lang is None:
            from bot.commands.language import send_language_picker
            await send_language_picker(msg, user.id, "choose_language_first")
            return
        from bot.services.video import only_a_link, send_video
        if url := only_a_link(msg.text):  # just a link: download it, no AI call
            await send_video(context.bot, msg.chat.id, url)
            return
        s = _session(user.id)
        async with s.lock:
            if s.pending:
                word = msg.text.strip().lower().strip(".!")
                if word in YES or word in NO:
                    await self._answer(context.bot, s, user, msg.chat.id, word in YES)
                    return
                # Something else: the proposal is not confirmed, the new message continues.
                await self._resolve(context.bot, s, "The user did not confirm and wrote something else instead.",
                                    drop_buttons=True)
                for call in s.queue:  # the rest of that turn is dropped
                    s.messages.append({"role": "tool", "tool_call_id": call["id"],
                                       "content": "Skipped: the user wrote a new message."})
                s.queue = []
            if not self._allowed(s, user.id):
                await msg.reply_text(translate("agent_limit"))
                return
            s.messages = _trim(s.messages)
            s.messages.append({"role": "user", "content": msg.text})
            await context.bot.send_chat_action(msg.chat.id, "typing")
            await self._run(context.bot, s, user, msg.chat.id)

    async def on_button(self, update, context):
        query = update.callback_query
        _, answer, token = query.data.split("^")
        s = _session(query.from_user.id)
        async with s.lock:
            if not s.pending or s.pending["token"] != token:
                await query.answer(translate("agent_expired"), show_alert=True)
                return
            await query.answer()
            await self._answer(context.bot, s, query.from_user, query.message.chat.id, answer == "y")

    # ---- the loop ---------------------------------------------------------------------

    def _allowed(self, s, user_id):
        if authenticated(user_id) == 2:
            return True
        today = time.strftime("%Y-%m-%d")
        if s.day != today:
            s.day, s.count = today, 0
        s.count += 1
        return s.count <= int(getattr(settings, "agent_daily_limit", 40))

    async def _run(self, tg, s, user, chat_id):
        """Run queued tool calls and the model until it answers in text or waits for a yes/no."""
        for _ in range(MAX_STEPS):
            while s.queue:
                call = s.queue.pop(0)
                result = await self._tool(tg, s, user, chat_id, call)
                if result is None:  # a proposal: wait for the user
                    return
                s.messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
            if getattr(s, "quiet", None):
                note, s.quiet = s.quiet, None
                s.messages.append({"role": "assistant", "content": note})
                return
            try:
                await tg.send_chat_action(chat_id, "typing")
                reply = await asyncio.to_thread(
                    _chat, [{"role": "system", "content": _system(user.id)}] + s.messages)
            except Exception as e:
                logger.error(f"Model call failed: {e}")
                await tg.send_message(chat_id, translate("agent_busy"))
                return
            calls = reply.get("tool_calls") or [] or _call_in_text(reply.get("content"))
            s.messages.append({"role": "assistant", "content": reply.get("content") or "",
                               **({"tool_calls": calls} if calls else {})})
            if not calls:
                if (reply.get("content") or "").strip():
                    await _send_text(tg, chat_id, reply["content"])
                return
            s.queue = list(calls)
        await tg.send_message(chat_id, translate("agent_busy"))

    async def _tool(self, tg, s, user, chat_id, call):
        """A tool call's result text; None when it now waits for the user."""
        name = call["function"]["name"]
        try:
            args = json.loads(call["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            return "Error: arguments were not valid JSON."
        lang = languages.language_for(user.id)
        try:
            if name == "search":
                kind = "series" if args.get("kind") == "series" else "movie"
                svc = self.bot.service("sonarr" if kind == "series" else "radarr", lang)
                found = await asyncio.to_thread(
                    svc.lookup_series if kind == "series" else svc.lookup_movie, args.get("query", ""))
                year = args.get("year")
                if year:
                    found.sort(key=lambda r: abs((r.get("year") or 0) - int(year)))
                out = []
                for r in found[:4]:
                    ref = f"{kind[0]}{len(s.results) + 1}"
                    s.results[ref] = (kind, r)
                    out.append(_compact(kind, r, ref))
                return json.dumps(out or "No results.", ensure_ascii=False)
            if name == "trending" and getattr(settings, "webapp_url", ""):
                # The Mini App shows popular movies far better than a chat list: send its button.
                from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
                tab = args.get("tab") if args.get("tab") in ("trending", "popular", "top") else "trending"
                await tg.send_message(chat_id, translate("webapp_popular_here"), reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton(translate("webapp_open"),
                                           web_app=WebAppInfo(url=f"{settings.webapp_url.rstrip('/')}/?tab={tab}"))]]))
                s.quiet = "(Sent the movie browser button.)"  # the button says it all: no extra model reply
                return ("The user got a button that opens the movie browser with popular movies. If they then "
                        "name a title, search and propose it.")
            if name == "trending":
                from bot.commands.trending import trending
                found = await asyncio.to_thread(trending, self.bot, lang, user.id)
                out = []
                for r in found:
                    ref = f"m{len(s.results) + 1}"
                    s.results[ref] = ("movie", r)
                    out.append(_compact("movie", r, ref))
                return json.dumps(out or "Nothing found.", ensure_ascii=False)
            if name == "download_video":
                from bot.services.video import find_url, send_video
                url = find_url(args.get("url", ""))
                if not url:
                    return "Error: give the full http(s) link."
                result = await send_video(tg, chat_id, url)
                if result.startswith("Done"):
                    s.quiet = "(Sent the video.)"  # the video says it all: no extra model reply
                return result
            if name == "fix_with_claude":
                if not authenticated(user.id):
                    return "Not allowed: the user must sign in to the bot first."
                from bot.commands import claude_mode
                from bot.commands.heal import term_button
                button = term_button() if chat_id == user.id else None  # Mini Apps: private chats only
                await claude_mode._post("/chat/reset", {"chat_id": chat_id})  # a fresh session per issue
                status, data = await claude_mode._post(
                    "/chat", {"chat_id": chat_id, "text": args.get("issue", ""), "user": claude_mode._who(user)})
                if status == 202:
                    await tg.send_message(
                        chat_id, "🧠 Claude Code is on it; it will reply here. You can also open a session yourself:"
                        if button else "🧠 Claude Code is on it; it will reply here.", reply_markup=button)
                    s.quiet = "(Handed the issue to Claude Code.)"
                    return "Handed to Claude Code; it answers in the chat by itself."
                if button:
                    await tg.send_message(chat_id, "You can open a Claude Code session yourself:", reply_markup=button)
                if status == 409:
                    return f"Claude Code is busy: {data.get('busy')}. Tell the user to try again shortly."
                return "Claude Code is unreachable right now. Tell the user."
            if name == "progress":
                return await asyncio.to_thread(downloads_text, self.bot, user.id)
            if name == "set_language":
                done = []
                movie, ui = args.get("movie_language"), args.get("interface_language")
                if movie:
                    if movie not in languages.configured():
                        return f"Unknown movie language {movie!r}."
                    languages.set_user_language(user.id, movie)
                    s.results.clear()  # earlier search results belong to the old library
                    done.append(f"movie language is now {languages.name_of(movie)}; search again for titles")
                if ui:
                    if ui not in languages.interface_languages():
                        return f"Unknown interface language {ui!r}."
                    languages.set_user_ui(user.id, ui)
                    languages.use_ui_of(user.id)  # buttons and cards switch at once
                    done.append(f"interface language is now {label_of(ui)}; reply in it")
                return "; ".join(done) or "Nothing to change."
            if name == "users":
                if authenticated(user.id) != 2:
                    return "Not allowed: only admins manage users."
                people = get_users()
                if args.get("action", "list") == "list":
                    return json.dumps([{"id": u["id"], "username": u["username"], "admin": bool(u["admin"])}
                                       for u in people], ensure_ascii=False)
                who = str(args.get("user", "")).lstrip("@").lower()
                match = [u for u in people if str(u["id"]) == who or str(u["username"]).lower() == who]
                if len(match) != 1:
                    return "No single user matches; list the users first."
                target = match[0]["id"]
                if target == user.id and args["action"] != "make_admin":
                    return "Refused: you can't remove your own access or admin rights here."
                if args["action"] == "remove":
                    remove_user(target)
                else:
                    update_admin_access(target, 1 if args["action"] == "make_admin" else "")
                return f"Done: {args['action']} for {match[0]['username']} ({target})."
            if name in ("propose", "delete"):
                ref = args.get("ref", "")
                if ref not in s.results:
                    return "Error: unknown ref; search first."
                kind, r = s.results[ref]
                if name == "delete":
                    if kind != "movie" or not r.get("id"):
                        return "Only a movie already in the library can be deleted."
                    if not (authenticated(user.id) == 2 or tracking.added_by(user.id, lang, "movie", r["id"])):
                        return "Not allowed: only an admin can delete a movie someone else added."
                scope = (args.get("scope") or "all") if kind == "series" else "movie"
                await self._send_card(tg, s, chat_id, call["id"], name, kind, r, scope, lang)
                return None
            return f"Error: unknown tool {name}."
        except Exception as e:
            logger.error(f"Tool {name} failed: {e}")
            return f"Error: {e}"

    # ---- proposals --------------------------------------------------------------------

    def _scope_text(self, scope):
        if scope == "all":
            return translate("agent_scope_all")
        if scope.startswith("season:"):
            return translate("season_button", season=scope.split(":")[1])
        if scope.startswith("episode:"):
            _, se, ep = scope.split(":")
            return f"S{int(se):02d}E{int(ep):02d}"
        return ""

    async def _send_card(self, tg, s, chat_id, call_id, action, kind, r, scope, lang):
        token = secrets.token_hex(4)
        r = await asyncio.to_thread(localize, kind, r)  # overview in the user's language
        head = translate("agent_confirm_delete" if action == "delete" else "agent_confirm")
        year = f" ({r['year']})" if r.get("year") else ""
        lines = [head, "", f"[{languages.name_of(lang)}] {r['title']}{year}"]
        if kind == "series" and action == "propose":
            lines.append(f"→ {self._scope_text(scope)}")
        if r.get("id") and action == "propose":
            lines.append(translate("agent_in_library"))
        lines += ["", (r.get("overview") or "")[:500]]
        markup = InlineKeyboardMarkup([[
            InlineKeyboardButton(translate("agent_yes"), callback_data=f"ag^y^{token}"),
            InlineKeyboardButton(translate("agent_no"), callback_data=f"ag^n^{token}")]])
        caption = "\n".join(lines)[:1024]
        try:
            m = await tg.send_photo(chat_id, r.get("remotePoster") or FALLBACK_POSTER, caption=caption, reply_markup=markup)
        except BadRequest:
            m = await tg.send_photo(chat_id, FALLBACK_POSTER, caption=caption, reply_markup=markup)
        s.pending = {"token": token, "call_id": call_id, "action": action, "kind": kind, "r": r,
                     "scope": scope, "lang": lang, "chat_id": chat_id, "message_id": m.message_id}

    async def _resolve(self, tg, s, result, drop_buttons=False):
        """Close the pending proposal with this result."""
        p = s.pending
        s.pending = None
        s.messages.append({"role": "tool", "tool_call_id": p["call_id"], "content": result})
        if drop_buttons:  # left unanswered: its ✅/❌ would do nothing now
            try:
                await tg.edit_message_reply_markup(chat_id=p["chat_id"], message_id=p["message_id"], reply_markup=None)
            except BadRequest:
                pass
        return p

    async def _answer(self, tg, s, user, chat_id, yes):
        p = s.pending
        if not yes:
            await self._resolve(tg, s, "The user said no: not this one.")
            try:
                await tg.edit_message_caption(chat_id=p["chat_id"], message_id=p["message_id"],
                                              caption=translate("agent_rejected"), reply_markup=None)
            except BadRequest:
                pass
        else:
            try:
                result = await (self._delete(tg, user, p) if p["action"] == "delete" else self._get(tg, user, p))
            except Exception as e:
                logger.error(f"Doing the confirmed {p['action']} failed: {e}")
                result = f"Failed: {e}"
                await tg.send_message(chat_id, translate("unknown_error_adding", kind=translate(p["kind"])))
            await self._resolve(tg, s, result)
        await self._run(tg, s, user, chat_id)

    def _additional(self, svc, user):
        tags = []
        for t in [f"searcharr-{user.username or user.id}"] + list(getattr(settings, "radarr_forced_tags", [])):
            if tid := svc.get_tag_id(t):
                tags.append(str(tid))
        return {"p": svc._root_folders[0]["path"], "q": str(svc._quality_profiles[0]["id"]), "t": ",".join(tags)}

    async def _get(self, tg, user, p):
        r, lang, scope = p["r"], p["lang"], p["scope"]
        card = (tg, self.bot, user.id, p["chat_id"], p["message_id"], lang)
        if p["kind"] == "movie":
            radarr = self.bot.service("radarr", lang)
            movie_id = r.get("id")
            if not movie_id:
                added = await asyncio.to_thread(
                    radarr.add_movie, movie_info=r, search=True, monitored=True,
                    min_avail=getattr(settings, "radarr_min_availability", "released"),
                    additional_data=self._additional(radarr, user))
                movie_id = added["id"]
            found = await start_card_for(*card, "movie", movie_id, "movie", r["title"], wait=True)
            return _outcome(found)
        sonarr = self.bot.service("sonarr", lang)
        series_id = r.get("id")
        if not series_id:
            info = dict(r, seasons=[dict(x, monitored=False) for x in r.get("seasons") or []])
            added = await asyncio.to_thread(sonarr.add_series, series_info=info, monitored=True, search=False,
                                            additional_data=self._additional(sonarr, user))
            series_id = added["id"]
        if scope.startswith("season:"):
            n = int(scope.split(":")[1])
            await asyncio.to_thread(sonarr.monitor_seasons, series_id, [n])
            await asyncio.to_thread(sonarr.search_season, series_id, n)
            what = f"s{n}"
        elif scope.startswith("episode:"):
            _, se, ep = (int(x) if x.isdigit() else x for x in scope.split(":"))
            eps = []
            for _ in range(10):  # a series just added needs a moment to list its episodes
                eps = await asyncio.to_thread(sonarr.get_episodes, series_id, se)
                if eps:
                    break
                await asyncio.sleep(1)
            match = [e for e in eps if e["episodeNumber"] == ep]
            if not match:
                return f"No episode S{se:02d}E{ep:02d} in this series."
            await asyncio.to_thread(sonarr.monitor_episodes, [match[0]["id"]], True)
            await asyncio.to_thread(sonarr.search_episodes, [match[0]["id"]])
            what = f"e{match[0]['id']}"
        else:
            await asyncio.to_thread(sonarr.monitor_seasons, series_id, None)
            await asyncio.to_thread(sonarr.search_series, series_id)
            what = "all"
        found = await start_card_for(*card, "series", series_id, what, r["title"], wait=True)
        return _outcome(found)

    async def _delete(self, tg, user, p):
        await asyncio.to_thread(self.bot.service("radarr", p["lang"]).delete_movie, p["r"]["id"])
        tracking.forget(p["lang"], "movie", p["r"]["id"])
        await tg.edit_message_caption(chat_id=p["chat_id"], message_id=p["message_id"],
                                      caption=translate("deleted", title=p["r"]["title"]), reply_markup=None)
        return "Done: deleted, files included."
