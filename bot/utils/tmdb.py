"""
Searcharr (fork)
A film's or show's title and overview in the user's interface language, from TMDB. Radarr and
Sonarr give them in their own metadata language (English), so search results and the agent's
"Is this it?" card were English whatever the interface. Without a TMDB key, or when TMDB has
no text in that language, the Radarr/Sonarr text stays.
"""
import requests

from config.language import current_ui
from bot.utils.log import set_up_logger
import settings

logger = set_up_logger("tmdb")
TMDB = "https://api.themoviedb.org/3"
TMDB_LANG = {"uk-ua": "uk-UA", "fr-fr": "fr-FR", "en-us": "en-US"}
_cache = {}  # (kind, id, language) -> (title, overview)


def _get(path, language, **params):
    r = requests.get(f"{TMDB}{path}", params={"api_key": settings.tmdb_api_key,
                                             "language": language, **params}, timeout=10)
    r.raise_for_status()
    return r.json()


def _fetch(kind, r, language):
    if kind == "movie" and r.get("tmdbId"):
        m = _get(f"/movie/{r['tmdbId']}", language)
        return m.get("title"), m.get("overview")
    if kind == "series" and r.get("tvdbId"):
        found = _get(f"/find/{r['tvdbId']}", language, external_source="tvdb_id")
        tv = (found.get("tv_results") or [None])[0]
        if tv:
            return tv.get("name"), tv.get("overview")
    return None, None


def localize(kind, r):
    """r (a Radarr/Sonarr lookup result) with its overview in the user's language, the local
    title first when it differs (as /trending does). Returns r unchanged on any failure."""
    ui = current_ui.get() or getattr(settings, "searcharr_language", "en-us")
    language = TMDB_LANG.get(ui)
    if not language or language == "en-US" or not getattr(settings, "tmdb_api_key", ""):
        return r
    if r.get("localized") == language:
        return r
    key = (kind, r.get("tmdbId") or r.get("tvdbId"), language)
    if key not in _cache:
        try:
            _cache[key] = _fetch(kind, r, language)
        except Exception as e:  # TMDB down or slow: keep the English text
            logger.warning(f"TMDB text for {key} failed: {e}")
            return r
    title, overview = _cache[key]
    if not overview:
        return r
    out = dict(r, localized=language)
    out["overview"] = f"{title}\n\n{overview}" if title and title != r.get("title") else overview
    return out
