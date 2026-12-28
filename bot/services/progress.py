"""
Searcharr (fork)
Progress of what users got: /downloads, and a background check that says when something is
ready in the library, or that nothing has been found yet.
"""
import asyncio
import time

import requests
from datetime import datetime, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, TelegramError

from bot.utils import tracking, languages
from bot.utils.log import set_up_logger
from bot.utils.text import translate

logger = set_up_logger("progress")
CHECK_EVERY_S = 30
HEARTBEAT = "data/progress.heartbeat"  # touched every cycle; the server's healer checks its age


def _left(timeleft):
    """Sonarr/Radarr "1.02:03:04" or "00:12:34" -> "1d 2h", "12 min"."""
    if not timeleft:
        return ""
    days, _, hms = timeleft.rpartition(".")
    h, m, _ = (int(x) for x in hms.split(":"))
    days = int(days or 0)
    d_, h_, m_ = translate("unit_day"), translate("unit_hour"), translate("unit_min")
    if days:
        return f"{days} {d_} {h} {h_}"
    return f"{h} {h_} {m} {m_}" if h else f"{max(m, 1)} {m_}"


def _pct(items):
    size = sum(x.get("size") or 0 for x in items)
    left = sum(x.get("sizeleft") or 0 for x in items)
    return int(100 * (size - left) / size) if size else 0


def _downloading(title, queue):
    """"⬇️ title: 42%, 15 min left", or "waiting for seeders" while nothing comes in."""
    left = max((q.get("timeleft") or "" for q in queue), key=len, default="")
    if not left:
        return translate("progress_stalled", title=title, pct=_pct(queue))
    return translate("progress_downloading", title=title, pct=_pct(queue), left=_left(left))


def _aired(e):
    if e.get("hasFile"):
        return True
    air = e.get("airDateUtc")
    return bool(air) and datetime.fromisoformat(air.replace("Z", "+00:00")) <= datetime.now(timezone.utc)


def _label(req):
    scope = req["scope"]
    if scope.startswith("s"):
        return f"{req['title']} S{int(scope[1:]):02d}"
    return req["title"]


def _gone(e):
    """The title was deleted from Radarr/Sonarr (by a user or the disk cleanup)."""
    return isinstance(e, requests.HTTPError) and getattr(e.response, "status_code", None) == 404


def status(bot, req):
    """("done" | "downloading" | "searching" | "deleted", the line /downloads shows)."""
    try:
        return _status(bot, req)
    except Exception as e:
        if _gone(e):
            return "deleted", translate("deleted", title=_label(req))
        raise


def _status(bot, req):
    if req["kind"] == "movie":
        radarr = bot.service("radarr", req["lang"])
        if radarr.get_movie(req["arr_id"]).get("hasFile"):
            return "done", translate("progress_ready", title=req["title"])
        queue = radarr.get_queue(req["arr_id"])
        if queue:
            return "downloading", _downloading(req["title"], queue)
        return "searching", translate("progress_searching", title=req["title"])

    sonarr = bot.service("sonarr", req["lang"])
    scope = req["scope"]
    if scope.startswith("e"):
        episode_id = int(scope[1:])
        eps = [e for e in sonarr.get_episodes(req["arr_id"]) if e["id"] == episode_id]
        if eps:
            e = eps[0]
            label = f"{req['title']} S{e['seasonNumber']:02d}E{e['episodeNumber']:02d}"
        else:
            label = req["title"]
    else:
        season = int(scope[1:]) if scope.startswith("s") else None
        eps = [e for e in sonarr.get_episodes(req["arr_id"], season) if e["seasonNumber"] > 0 and _aired(e)]
        label = _label(req)
    if not eps:
        return "searching", translate("progress_searching", title=label)
    ids = {e["id"] for e in eps}
    have = sum(1 for e in eps if e.get("hasFile"))
    if have == len(eps):
        return "done", translate("progress_ready", title=label)
    queue = [q for q in sonarr.get_queue(req["arr_id"]) if q.get("episodeId") in ids]
    count = f"{have}/{len(eps)} " + translate("progress_episodes_ready") if len(eps) > 1 else ""
    if queue:
        line = _downloading(label, queue)
        return "downloading", f"{line}{' · ' + count if count else ''}"
    line = translate("progress_searching", title=label)
    return "searching", f"{line}{' · ' + count if count and have else ''}"


def downloads_text(bot, user_id):
    reqs = tracking.requests_of(user_id)
    if not reqs:
        return translate("progress_none")
    lines = []
    for req in reqs:
        try:
            state, line = status(bot, req)
            if state == "searching" and req["not_found_told"]:
                line = translate("progress_not_found", title=_label(req))
            if state in ("done", "deleted") and not req["done"]:
                tracking.update(req["id"], done=1)
        except Exception as e:
            logger.error(f"Progress of request {req['id']} failed: {e}")
            line = translate("progress_unknown", title=_label(req))
        lines.append(line)
    return "\n".join(lines)


def _markup(req_id, done):
    if done:
        return None
    return InlineKeyboardMarkup([[InlineKeyboardButton(translate("refresh_button"),
                                                       callback_data=f"prog^{req_id}")]])


async def update_card(tg_bot, bot, req_id):
    """Check a request, show it on its poster message, and say when it is ready (or once,
    when nothing was found for a while)."""
    req = tracking.get_request(req_id)
    try:
        state, line = await asyncio.to_thread(status, bot, req)
    except Exception as e:
        logger.error(f"Progress check of request {req_id} failed: {e}")
        return None
    if state == "deleted":  # nothing left to follow; the card keeps its last text
        tracking.update(req_id, done=1)
        return state
    if state == "searching" and req["not_found_told"]:
        line = translate("progress_not_found", title=_label(req))
    done = state == "done"
    text = f"{line}\n\n{translate('card_done_hint' if done else 'card_hint')}"[:1024]
    if req["message_id"] and text != req["last_text"]:
        try:
            await tg_bot.edit_message_caption(chat_id=req["chat_id"], message_id=req["message_id"],
                                              caption=text, reply_markup=_markup(req_id, done))
        except BadRequest as e:
            if "not modified" not in str(e).lower():
                logger.warning(f"Could not update the message of request {req_id}: {e}")
        except TelegramError as e:  # network trouble: try again on the next check
            logger.warning(f"Could not reach Telegram for request {req_id}: {e}")
            return state
        tracking.update(req_id, last_text=text)
    try:
        if done and not req["done"]:
            tracking.update(req_id, done=1)
            await tg_bot.send_message(req["chat_id"], translate("notify_ready", title=_label(req)),
                                      reply_to_message_id=req["message_id"])
        elif state == "downloading" and not req["grabbed"]:
            tracking.update(req_id, grabbed=1)
        elif (state == "searching" and not req["grabbed"] and not req["not_found_told"]
              and time.time() - req["created"] > tracking.NOT_FOUND_AFTER_S):
            tracking.update(req_id, not_found_told=1)
            await tg_bot.send_message(req["chat_id"], translate("notify_not_found", title=_label(req)),
                                      reply_to_message_id=req["message_id"])
    except Exception as e:
        logger.error(f"Notifying about request {req_id} failed: {e}")
    return state


SEARCHES = {"MoviesSearch", "SeriesSearch", "SeasonSearch", "EpisodeSearch"}


def _first_search(bot, req):
    """The result of the search started by this request: True (something grabbed), False (the
    trackers had nothing usable), None (couldn't tell)."""
    import re
    svc = bot.service("radarr" if req["kind"] == "movie" else "sonarr", req["lang"])
    deadline = time.time() + 45
    while time.time() < deadline:
        time.sleep(3)
        for c in svc._api_get("command", {}) or []:
            body = c.get("body") or {}
            ours = (req["arr_id"] in (body.get("movieIds") or [])) or body.get("seriesId") == req["arr_id"] \
                or (c.get("name") == "EpisodeSearch" and req["kind"] == "series")
            if c.get("name") in SEARCHES and ours and c.get("status") == "completed":
                m = re.search(r"(\d+) reports? downloaded", c.get("message") or "")
                if m:
                    return int(m.group(1)) > 0
    return None


async def _check_first_search(tg_bot, bot, req_id):
    req = tracking.get_request(req_id)
    try:
        found = await asyncio.to_thread(_first_search, bot, req)
    except Exception as e:
        logger.warning(f"First search of request {req_id} unknown: {e}")
        return None
    if found is False:
        tracking.update(req_id, not_found_told=1)  # the card says it now; no message 2 hours later
        await update_card(tg_bot, bot, req_id)
    return found


async def start_card_for(tg_bot, bot, user_id, chat_id, message_id, lang, kind, arr_id, scope, title, wait=False):
    """A poster message (message_id) becomes the request's live progress. Its first search is
    checked: with wait, returns whether something was found (True/False/None); else in the
    background."""
    req_id = tracking.add_request(user_id, chat_id, lang or "default", kind, arr_id, scope, title, message_id)
    await update_card(tg_bot, bot, req_id)
    if wait:
        return await _check_first_search(tg_bot, bot, req_id)
    asyncio.get_running_loop().create_task(_check_first_search(tg_bot, bot, req_id))


async def start_card(query, bot, lang, kind, arr_id, scope, title):
    """After Add/Get: the poster message becomes the request's live progress."""
    await start_card_for(query.get_bot(), bot, query.from_user.id, query.message.chat.id,
                         query.message.message_id, lang, kind, arr_id, scope, title)


def refresh_handler(bot):
    """The 🔄 button on a progress message."""
    async def handle(update, context):
        query = update.callback_query
        req_id = int(query.data.split("^")[1])
        req = tracking.get_request(req_id)
        if req and req["user_id"] == query.from_user.id:
            await update_card(context.bot, bot, req_id)
        await query.answer(translate("refreshed"))
    return handle


async def watch(application, bot):
    """Keeps every open request's message up to date."""
    while True:
        await asyncio.sleep(CHECK_EVERY_S)
        try:
            with open(HEARTBEAT, "w") as f:
                f.write(str(int(time.time())))
        except OSError as e:
            logger.warning(f"Could not write the heartbeat: {e}")
        try:
            reqs = tracking.open_requests()
        except Exception as e:
            logger.error(f"Reading the open requests failed: {e}")
            continue
        for req in reqs:
            # One failing request (or Telegram being unreachable) must never stop the loop:
            # an exception here used to end it for good and every card froze.
            try:
                languages.use_ui_of(req["user_id"])
                await update_card(application.bot, bot, req["id"])
            except Exception as e:
                logger.error(f"Progress update of request {req['id']} failed: {e}")
