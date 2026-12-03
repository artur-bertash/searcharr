"""
Searcharr (fork)
Telegram Mini App: browse popular movies (TMDB, in the user's interface language) inside
Telegram and download one with a tap. The page is index.html; this serves it and a small JSON
API. Every API call carries Telegram's signed initData, checked with the bot token, so only
users the bot knows can use it. A download posts the usual poster into the chat, which becomes
the live progress card.
"""
import asyncio
import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl

import requests
from aiohttp import web

from bot.services.progress import start_card_for
from bot.utils import languages
from bot.utils.auth import authenticated
from bot.utils.log import set_up_logger
from config.language import current_ui
from bot.utils.text import translate
import settings

logger = set_up_logger("webapp")
TMDB = "https://api.themoviedb.org/3"
TMDB_LANG = {"uk-ua": "uk-UA", "fr-fr": "fr-FR", "en-us": "en-US"}
IMG = "https://image.tmdb.org/t/p/"
STRINGS = ["webapp_trending", "webapp_popular", "webapp_top", "webapp_search", "webapp_download",
           "webapp_in_library", "webapp_not_out", "webapp_added", "webapp_trailer", "webapp_director",
           "webapp_cast", "webapp_more", "webapp_no_language", "webapp_error", "webapp_all_genres",
           "webapp_searching"]
_library = {}  # lang -> (time, {tmdbId})


def _user(request, bot_token):
    """The Telegram user who opened the Mini App (initData checked), or None."""
    data = dict(parse_qsl(request.headers.get("X-Init-Data", ""), keep_blank_values=True))
    their_hash = data.pop("hash", "")
    if not their_hash:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), their_hash):
        return None
    if time.time() - int(data.get("auth_date", 0)) > 24 * 3600:
        return None
    user = json.loads(data.get("user", "{}"))
    return user if user.get("id") and authenticated(user["id"]) else None


def _tmdb(path, ui, **params):
    r = requests.get(f"{TMDB}{path}", params={"api_key": settings.tmdb_api_key,
                                             "language": TMDB_LANG.get(ui, "en-US"), **params}, timeout=15)
    r.raise_for_status()
    return r.json()


def _in_library(bot, lang):
    cached = _library.get(lang)
    if cached and time.time() - cached[0] < 60:
        return cached[1]
    radarr = bot.service("radarr", lang)
    if radarr is None:  # this language's Radarr unreachable: show the films, none marked owned
        return set()
    ids = {m.get("tmdbId") for m in radarr._api_get("movie", {}) or []}
    _library[lang] = (time.time(), ids)
    return ids


def _card(m, library):
    return {"id": m["id"], "title": m.get("title"), "year": (m.get("release_date") or "")[:4],
            "rating": round(m.get("vote_average") or 0, 1), "votes": m.get("vote_count") or 0,
            "poster": f"{IMG}w342{m['poster_path']}" if m.get("poster_path") else None,
            "overview": m.get("overview") or "", "in_library": m["id"] in library}


class WebApp:
    def __init__(self, bot, application):
        self.bot, self.app = bot, application

    def _ctx(self, request):
        user = _user(request, self.bot.token)
        if not user:
            raise web.HTTPUnauthorized(text="not allowed")
        ui = languages.get_user_ui(user["id"]) or getattr(settings, "searcharr_language", "en-us")
        current_ui.set(ui)
        return user, ui, languages.language_for(user["id"])

    async def index(self, request):
        return web.FileResponse(os.path.join(os.path.dirname(__file__), "index.html"))

    async def me(self, request):
        user, ui, lang = self._ctx(request)
        genres = await asyncio.to_thread(_tmdb, "/genre/movie/list", ui)
        return web.json_response({
            "language": languages.name_of(lang) if lang else None,
            "strings": {k: translate(k) for k in STRINGS},
            "genres": genres.get("genres", [])})

    async def movies(self, request):
        user, ui, lang = self._ctx(request)
        q = request.query
        page = int(q.get("page", 1))
        tab = q.get("tab", "trending")
        if q.get("q"):
            path, params = "/search/movie", {"query": q["q"], "page": page}
        elif q.get("genre"):
            path, params = "/discover/movie", {"with_genres": q["genre"], "sort_by": "popularity.desc",
                                                "vote_count.gte": 200, "page": page}
        else:
            path, params = {"trending": ("/trending/movie/week", {}), "popular": ("/movie/popular", {}),
                            "top": ("/movie/top_rated", {})}.get(tab, ("/trending/movie/week", {}))
            params = {**params, "page": page}
        data, library = await asyncio.gather(asyncio.to_thread(_tmdb, path, ui, **params),
                                             asyncio.to_thread(_in_library, self.bot, lang) if lang else _empty())
        return web.json_response({"results": [_card(m, library) for m in data.get("results", [])],
                                  "more": page < (data.get("total_pages") or 1)})

    async def movie(self, request):
        user, ui, lang = self._ctx(request)
        tmdb_id = int(request.match_info["id"])
        m = await asyncio.to_thread(_tmdb, f"/movie/{tmdb_id}", ui, append_to_response="credits,videos",
                                    include_video_language=f"{TMDB_LANG.get(ui, 'en-US')[:2]},en")
        library = await asyncio.to_thread(_in_library, self.bot, lang) if lang else set()
        crew = m.get("credits", {}).get("crew", [])
        videos = [v for v in m.get("videos", {}).get("results", []) if v.get("site") == "YouTube" and v.get("type") == "Trailer"]
        found = await asyncio.to_thread(self.bot.service("radarr", lang).lookup_movie, None, tmdb_id) if lang else []
        out_yet = bool(found) and _released(found[0])
        return web.json_response({
            **_card(m, library),
            "backdrop": f"{IMG}w780{m['backdrop_path']}" if m.get("backdrop_path") else None,
            "genres": [g["name"] for g in m.get("genres", [])], "runtime": m.get("runtime"),
            "tagline": m.get("tagline") or "",
            "director": ", ".join(c["name"] for c in crew if c.get("job") == "Director"),
            "cast": [c["name"] for c in m.get("credits", {}).get("cast", [])[:6]],
            "trailer": f"https://www.youtube.com/watch?v={videos[0]['key']}" if videos else None,
            "out_yet": out_yet})

    async def get(self, request):
        user, ui, lang = self._ctx(request)
        if not lang:
            return web.json_response({"error": translate("webapp_no_language")}, status=400)
        tmdb_id = int((await request.json())["id"])
        radarr = self.bot.service("radarr", lang)
        found = await asyncio.to_thread(radarr.lookup_movie, None, tmdb_id)
        if not found:
            return web.json_response({"error": translate("webapp_error")}, status=404)
        r = found[0]
        movie_id = r.get("id")
        if not movie_id:
            added = await asyncio.to_thread(radarr.add_movie, movie_info=r, search=True, monitored=True,
                                            min_avail=getattr(settings, "radarr_min_availability", "released"),
                                            additional_data=_additional(radarr, user))
            movie_id = added["id"]
            _library.pop(lang, None)
        # The usual poster in the chat, which becomes the live progress card.
        caption = f"[{languages.name_of(lang)}] {r['title']}" + (f" ({r['year']})" if r.get("year") else "")
        tg = self.app.bot
        try:
            msg = await tg.send_photo(user["id"], r.get("remotePoster"), caption=caption)
        except Exception:
            msg = await tg.send_message(user["id"], caption)
        found = await start_card_for(tg, self.bot, user["id"], user["id"], msg.message_id if msg.photo else None,
                                     lang, "movie", movie_id, "movie", r["title"], wait=True)
        return web.json_response({"ok": True, "message": translate(
            "webapp_not_found" if found is False else "webapp_added")})


async def _empty():
    return set()


def _released(r):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    return any(r.get(k) and datetime.fromisoformat(r[k].replace("Z", "+00:00")) <= now
               for k in ("digitalRelease", "physicalRelease"))


def _additional(svc, user):
    tags = []
    for t in [f"searcharr-{user.get('username') or user['id']}"] + list(getattr(settings, "radarr_forced_tags", [])):
        if tid := svc.get_tag_id(t):
            tags.append(str(tid))
    return {"p": svc._root_folders[0]["path"], "q": str(svc._quality_profiles[0]["id"]), "t": ",".join(tags)}


async def start(bot, application):
    """Serve the Mini App (when webapp_url and tmdb_api_key are set) and put it in the menu button."""
    url, port = getattr(settings, "webapp_url", ""), int(getattr(settings, "webapp_port", 8020))
    if not url or not getattr(settings, "tmdb_api_key", ""):
        return
    w = WebApp(bot, application)
    app = web.Application()
    app.add_routes([web.get("/", w.index), web.get("/api/me", w.me), web.get("/api/movies", w.movies),
                    web.get("/api/movie/{id}", w.movie), web.post("/api/get", w.get)])
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    from telegram import MenuButtonWebApp, WebAppInfo
    try:
        await application.bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text=translate("webapp_menu"), web_app=WebAppInfo(url=url)))
    except Exception as e:
        logger.warning(f"Could not set the menu button: {e}")
    logger.info(f"Mini App on port {port}, opened at {url}")
