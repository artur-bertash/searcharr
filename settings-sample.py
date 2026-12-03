"""
Searcharr
Sonarr & Radarr Telegram Bot
By Todd Roberts
https://github.com/toddrob99/searcharr
"""

# Searcharr Bot
searcharr_password = ""  # Used to authenticate as a regular user to add series/movies
searcharr_admin_password = ""  # Used to authenticate as admin to manage users
searcharr_language = "en-us"  # yml file in the lang folder
searcharr_start_command_aliases = ["start"]  # Override /start command
searcharr_help_command_aliases = ["help"]  # Override /help command
searcharr_users_command_aliases = ["users"]  # Override /users command

# Telegram
tgram_token = ""

# Sonarr
sonarr_enabled = True
sonarr_url = ""  # http://192.168.0.100:8989
sonarr_api_key = ""
sonarr_quality_profile_id = ["HD - 720p/1080p"]  # can be name or id value - include multiple to allow the user to choose
sonarr_add_monitored = True
sonarr_search_on_add = True
sonarr_tag_with_username = True
sonarr_forced_tags = []  # e.g. ["searcharr", "friends-and-family"] - leave empty for none
sonarr_allow_user_to_select_tags = True
sonarr_user_selectable_tags = []  # e.g. ["custom-tag-1", "custom-tag-2"] - leave empty to let user choose from all tags in Sonarr
sonarr_series_command_aliases = ["series"]  # e.g. ["series", "tv", "t"]
sonarr_series_paths = []  # e.g. ["/tv", "/anime"] - can be full path or id value - leave empty to enable all
sonarr_episode_picker = False  # Fork: True - after Add, choose Whole series / Season N / one episode (season = one season search, finds packs); also lets you get more of a series already added
sonarr_season_monitor_prompt = False  # False - always monitor all seasons; True - prompt user to select from All, First, or Latest season(s)

# Radarr
radarr_enabled = True
radarr_url = ""  # http://192.168.0.100:7878
radarr_api_key = ""
radarr_quality_profile_id = ["HD - 720p/1080p"]  # can be name or id value - include multiple to allow the user to choose
radarr_add_monitored = True
radarr_search_on_add = True
radarr_tag_with_username = True
radarr_forced_tags = []  # e.g. ["searcharr", "friends-and-family"] - leave empty for none
radarr_allow_user_to_select_tags = True
radarr_user_selectable_tags = []  # e.g. ["custom-tag-1", "custom-tag-2"] - leave empty to let user choose from all tags in Radarr
radarr_min_availability = "released"  # options: "announced", "inCinemas", "released"
radarr_movie_command_aliases = ["movie"]  # e.g. ["movie", "mv", "m"]
radarr_movie_paths = []  # e.g. ["/movies", "/other-movies"] - can be full path or id value - leave empty to enable all

# Fork: one Sonarr and one Radarr per language. Users pick theirs with /language; each search
# and Add goes to that language's instances. Any sonarr_*/radarr_* key above (url, api_key,
# quality_profile_id, series_paths, movie_paths) can be set per language; the rest are shared.
# Leave empty ({}) to use the single sonarr_*/radarr_* settings above.
searcharr_languages = {
    # "fr": {
    #     "name": "Français",
    #     "sonarr_url": "http://sonarr-fr:8989", "sonarr_api_key": "...",
    #     "radarr_url": "http://radarr-fr:7878", "radarr_api_key": "...",
    # },
    # "uk": {"name": "Українська", "sonarr_url": "http://sonarr-uk:8989", "sonarr_api_key": "...",
    #        "radarr_url": "http://radarr-uk:7878", "radarr_api_key": "..."},
}
searcharr_language_command_aliases = ["language"]

# Fork: AI agent. Users write freely ("install Amélie and Lupin season 1") instead of commands;
# the model searches, shows a poster to confirm (✅/❌ or yes/no), then adds it with live progress.
# Any OpenAI-compatible API with tool calling (Groq, Cloudflare Workers AI:
# https://api.cloudflare.com/client/v4/accounts/<account id>/ai/v1 with "@cf/openai/gpt-oss-120b", OpenAI, Ollama...). Messages are sent to it.
agent_enabled = False
agent_base_url = "https://api.groq.com/openai/v1"
agent_api_key = ""
agent_model = "qwen/qwen3.8-27b"
agent_models = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]  # tried in order; a model out of its daily allowance is skipped
# Optional: several AI services, tried in order; one that is down or out of allowance hands over
# to the next (e.g. Groq, then DeepInfra). When set, it replaces the three settings above.
# agent_endpoints = [
#     {"base_url": "https://api.groq.com/openai/v1", "api_key": "", "models": ["qwen/qwen3.8-27b"]},
#     {"base_url": "https://api.deepinfra.com/v1/openai", "api_key": "", "models": ["openai/gpt-oss-120b"]},
# ]
agent_daily_limit = 40  # messages per user per day (admins: no limit)

tmdb_api_key = ""  # Fork: TMDB v3 API key for /trending (and the agent's "what's popular?")
webapp_url = ""  # Fork: public HTTPS address of the Mini App (movie browser inside Telegram), e.g. https://pick.example.com
webapp_port = 8020  # where the bot serves it; point webapp_url at this port (reverse proxy or tunnel)


# Fork: /video <link> (and plain links sent to the agent): YouTube, TikTok, Instagram... via yt-dlp
searcharr_video_command_aliases = ["video", "v"]
video_cookies_file = ""  # optional Netscape cookies.txt (e.g. for Instagram posts that need a login)
