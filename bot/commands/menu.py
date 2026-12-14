"""
Searcharr (fork)
The "/" command list in Telegram, set at every start so a new command shows up there by itself.
Descriptions come from the lang files (menu_<command>); Telegram picks the list by the user's
app language, the default list is English.
"""
from telegram import BotCommand, BotCommandScopeChat

from bot.utils.log import set_up_logger
from config.language import _file

logger = set_up_logger("menu")
# in menu order; movie/series/trending only when Radarr/Sonarr are on
COMMANDS = ["language", "movie", "series", "video", "trending", "downloads", "start", "help"]
APP_LANGUAGES = {None: "en-us", "en": "en-us", "uk": "uk-ua", "fr": "fr-fr"}
# admins' own chats also list these (the healer agent on the VPS)
ADMIN_COMMANDS = [("term", "Claude Code terminal on the server"),
                  ("heal", "Healer: check and fix the server (or /heal <task>)"),
                  ("healstatus", "Healer: what it is doing"),
                  ("healstop", "Healer: stop the current task"),
                  ("claude", "Claude Code mode: chat with Claude Code on the server"),
                  ("new", "Claude Code: fresh session"),
                  ("exit", "Claude Code: leave the mode")]


async def set_menu(bot, application):
    wanted = [c for c in COMMANDS
              if not (c == "movie" and not bot.radarr) and not (c == "series" and not bot.sonarr)
              and not (c == "trending" and not bot.radarr)]
    english = _file("en-us")
    from bot.utils.auth import get_users
    admins = [u["id"] for u in get_users(admin=True)]
    for code, lang in APP_LANGUAGES.items():
        texts = _file(lang)
        commands = [BotCommand(c, texts.get(f"menu_{c}") or english.get(f"menu_{c}") or c) for c in wanted]
        try:
            await application.bot.set_my_commands(commands, language_code=code)
        except Exception as e:
            logger.warning(f"Could not set the command menu ({code}): {e}")
        for admin_id in admins:
            try:
                await application.bot.set_my_commands(
                    commands + [BotCommand(c, d) for c, d in ADMIN_COMMANDS],
                    scope=BotCommandScopeChat(admin_id), language_code=code)
            except Exception as e:
                logger.warning(f"Could not set the admin command menu ({admin_id}, {code}): {e}")
    logger.info(f"Command menu: {', '.join('/' + c for c in wanted)}")
