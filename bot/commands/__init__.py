"""
Searcharr
Sonarr & Radarr Telegram Bot
Command Handlers Registration
By Todd Roberts
https://github.com/toddrob99/searcharr
"""
from telegram.ext import CommandHandler

import settings
from bot.commands.start import start_command
from bot.commands.help import help_command
from bot.commands.series import series_command
from bot.commands.movie import movie_command
from bot.commands.users import users_command
from bot.commands.language import language_command
from bot.commands.downloads import downloads_command
from bot.commands.trending import trending_command
from bot.commands.video import video_command
from bot.commands.heal import heal_command, healstatus_command, healstop_command, term_command
from bot.commands import claude_mode


def register_commands(application, bot):
    """Register all command handlers with the application.
    
    Args:
        application: The telegram application
        bot: The SearcharrBot instance
    """
    logger = bot.logger
    
    # Register help commands
    for cmd in settings.searcharr_help_command_aliases:
        logger.debug(f"Registering [/{cmd}] as a help command")
        application.add_handler(
            CommandHandler(cmd, lambda update, context: help_command(update, context, bot))
        )
    
    # Register start commands
    for cmd in settings.searcharr_start_command_aliases:
        logger.debug(f"Registering [/{cmd}] as a start command")
        application.add_handler(
            CommandHandler(cmd, lambda update, context: start_command(update, context, bot))
        )
    
    # Register series commands if sonarr is enabled
    if bot.sonarr:
        for cmd in settings.sonarr_series_command_aliases:
            logger.debug(f"Registering [/{cmd}] as a series command")
            application.add_handler(
                CommandHandler(cmd, lambda update, context: series_command(update, context, bot))
            )
    
    # Register movie commands if radarr is enabled
    if bot.radarr:
        for cmd in settings.radarr_movie_command_aliases:
            logger.debug(f"Registering [/{cmd}] as a movie command")
            application.add_handler(
                CommandHandler(cmd, lambda update, context: movie_command(update, context, bot))
            )
    
    # Register users management commands
    for cmd in settings.searcharr_users_command_aliases:
        logger.debug(f"Registering [/{cmd}] as a users command")
        application.add_handler(
            CommandHandler(cmd, lambda update, context: users_command(update, context, bot))
        )

    # Fork: pick the language searches go to (only with several languages configured)
    for cmd in getattr(settings, "searcharr_language_command_aliases", ["language"]):
        logger.debug(f"Registering [/{cmd}] as a language command")
        application.add_handler(
            CommandHandler(cmd, lambda update, context: language_command(update, context, bot))
        )

    # Fork: progress of what you got
    for cmd in getattr(settings, "searcharr_downloads_command_aliases", ["downloads", "d"]):
        logger.debug(f"Registering [/{cmd}] as a downloads command")
        application.add_handler(
            CommandHandler(cmd, lambda update, context: downloads_command(update, context, bot))
        )

    # Fork: this week's popular movies
    if bot.radarr:
        for cmd in getattr(settings, "searcharr_trending_command_aliases", ["trending", "popular"]):
            application.add_handler(
                CommandHandler(cmd, lambda update, context: trending_command(update, context, bot))
            )


    # Fork: a video from a link (YouTube, TikTok, Instagram...) sent into the chat
    for cmd in getattr(settings, "searcharr_video_command_aliases", ["video", "v"]):
        logger.debug(f"Registering [/{cmd}] as a video command")
        application.add_handler(
            CommandHandler(cmd, lambda update, context: video_command(update, context, bot))
        )

    # Fork: admin control of the VPS healer agent
    for cmd, fn in (("heal", heal_command), ("healstatus", healstatus_command), ("healstop", healstop_command),
                    ("term", term_command)):
        application.add_handler(
            CommandHandler(cmd, lambda update, context, fn=fn: fn(update, context, bot))
        )

    # Fork: Claude Code mode (admins). Registered here, before the AI agent's text handler and
    # the generic callback handler, so a chat in the mode and the cc^enter button win.
    claude_mode.register(application, bot)
