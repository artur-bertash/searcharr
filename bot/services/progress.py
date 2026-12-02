"""
Searcharr (fork)
Progress of what users got: /downloads, and a background check that says when something is
ready in the library, or that nothing has been found yet.
"""
import asyncio
import time
from datetime import datetime, timezone

from bot.utils import tracking
from bot.utils.log import set_up_logger
from bot.utils.text import translate

logger = set_up_logger("progress")
CHECK_EVERY_S = 120


def _left(timeleft):
    """Sonarr/Radarr "1.02:03:04" or "00:12:34" -> "1d 2h", "12 min"."""
    if not timeleft:
        return ""
    days, _, hms = timeleft.rpartition(".")
    h, m, _ = (int(x) for x in hms.split(":"))
    days = int(days or 0)
    if days:
        return f"{days}d {h}h"
    return f"{h}h {m}min" if h else f"{max(m, 1)} min"


def _pct(items):
    size = sum(x.get("size") or 0 for x in items)
    left = sum(x.get("sizeleft") or 0 for x in items)
    return int(100 * (size - left) / size) if size else 0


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


def status(bot, req):
    """("done" | "downloading" | "searching", the line /downloads shows)."""
    if req["kind"] == "movie":
        radarr = bot.service("radarr", req["lang"])
        if radarr.get_movie(req["arr_id"]).get("hasFile"):
            return "done", translate("progress_ready", title=req["title"])
        queue = radarr.get_queue(req["arr_id"])
        if queue:
            return "downloading", translate("progress_downloading", title=req["title"], pct=_pct(queue),
                                            left=_left(queue[0].get("timeleft")) or "?")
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
        left = max((q.get("timeleft") or "" for q in queue), key=len, default="")
        line = translate("progress_downloading", title=label, pct=_pct(queue), left=_left(left) or "?")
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
            if state == "done" and not req["done"]:
                tracking.update(req["id"], done=1)
        except Exception as e:
            logger.error(f"Progress of request {req['id']} failed: {e}")
            line = translate("progress_unknown", title=_label(req))
        lines.append(line)
    return "\n".join(lines)


async def watch(application, bot):
    """Every couple of minutes: tell users what became ready, or what found nothing yet."""
    while True:
        await asyncio.sleep(CHECK_EVERY_S)
        for req in tracking.open_requests():
            try:
                state, _ = await asyncio.to_thread(status, bot, req)
            except Exception as e:
                logger.error(f"Progress check of request {req['id']} failed: {e}")
                continue
            try:
                if state == "done":
                    tracking.update(req["id"], done=1)
                    await application.bot.send_message(req["chat_id"], translate("notify_ready", title=_label(req)))
                elif state == "downloading" and not req["grabbed"]:
                    tracking.update(req["id"], grabbed=1)
                elif (state == "searching" and not req["grabbed"] and not req["not_found_told"]
                      and time.time() - req["created"] > tracking.NOT_FOUND_AFTER_S):
                    tracking.update(req["id"], not_found_told=1)
                    await application.bot.send_message(req["chat_id"], translate("notify_not_found", title=_label(req)))
            except Exception as e:
                logger.error(f"Notifying about request {req['id']} failed: {e}")
