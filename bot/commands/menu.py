"""
Searcharr (fork)
The "/" command list in Telegram, set at every start so a new command shows up there by itself.
Descriptions come from the lang files (menu_<command>); Telegram picks the list by the user's
app language, the default list is English.
"""
from telegram import BotCommand

from bot.utils.log import set_up_logger
from config.language import _file

logger = set_up_logger("menu")
# in menu order; movie/series/trending only when Radarr/Sonarr are on
COMMANDS = ["language", "movie", "series", "video", "trending", "downloads", "start", "help"]
APP_LANGUAGES = {None: "en-us", "en": "en-us", "uk": "uk-ua", "fr": "fr-fr"}


async def set_menu(bot, application):
    wanted = [c for c in COMMANDS
              if not (c == "movie" and not bot.radarr) and not (c == "series" and not bot.sonarr)
              and not (c == "trending" and not bot.radarr)]
    english = _file("en-us")
    for code, lang in APP_LANGUAGES.items():
        texts = _file(lang)
        commands = [BotCommand(c, texts.get(f"menu_{c}") or english.get(f"menu_{c}") or c) for c in wanted]
        try:
            await application.bot.set_my_commands(commands, language_code=code)
        except Exception as e:
            logger.warning(f"Could not set the command menu ({code}): {e}")
    logger.info(f"Command menu: {', '.join('/' + c for c in wanted)}")
