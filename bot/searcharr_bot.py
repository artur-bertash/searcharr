"""
Searcharr
Sonarr & Radarr Telegram Bot
Main Bot Class
By Todd Roberts
https://github.com/toddrob99/searcharr
"""
from telegram.ext import ApplicationBuilder, CallbackQueryHandler

from api.sonarr import Sonarr
from api.radarr import Radarr
from bot.utils.log import set_up_logger
from bot.utils.database import init_db
from bot.commands import register_commands
from bot.callbacks import main_callback_handler
import settings
from config.language import load_language
from bot.utils import languages, tracking


class SearcharrBot:
    """Main Searcharr bot class that initializes and runs the Telegram bot."""
    
    def __init__(self, token, dev_mode=False, verbose=False):
        """Initialize the Searcharr bot.
        
        Args:
            token (str): Telegram bot token
            dev_mode (bool, optional): Enable developer mode. Defaults to False.
            verbose (bool, optional): Enable verbose logging. Defaults to False.
        """
        self.dev_mode = dev_mode
        self.token = token
        self.logger = set_up_logger("bot")
        self.logger.info("Initializing SearcharrBot...")
        
        # Initialize database
        init_db()
        languages.init_table()
        tracking.init_table()
        
        # Load language
        self.lang = load_language()
        
        # Initialize service clients: one Sonarr and one Radarr per language (fork), or
        # the single sonarr_*/radarr_* ones. self.sonarr/self.radarr: the first language's,
        # used to know whether the commands exist at all.
        self.instances = {}
        langs = languages.configured()
        for code, opts in (langs.items() if langs else [(languages.DEFAULT, None)]):
            self.instances[code] = {
                "sonarr": self._init_service("sonarr", verbose, opts),
                "radarr": self._init_service("radarr", verbose, opts),
            }
        first = next(iter(self.instances.values()))
        self.sonarr = first["sonarr"]
        self.radarr = first["radarr"]
        
        # Check and validate settings
        self._validate_settings()
        
    def service(self, service_name, lang=None):
        """The Sonarr/Radarr client of a language (fork); the first one when lang is None."""
        inst = self.instances.get(lang) if lang else None
        return (inst or next(iter(self.instances.values())))[service_name]

    def _init_service(self, service_name, verbose, opts=None):
        """Initialize a service client with error handling.
        
        Args:
            service_name (str): Name of the service to initialize (sonarr, radarr)
            verbose (bool): Enable verbose logging
            
        Returns:
            object: Service client or None if not enabled/failed
        """
        # Check if service is enabled
        enabled_setting = f"{service_name}_enabled"
        if not hasattr(settings, enabled_setting):
            # Setting doesn't exist, create it and set to False
            setattr(settings, enabled_setting, False)
            self.logger.warning(
                f"No {enabled_setting} setting found. If you want Searcharr to support {service_name.title()}, "
                f"please refer to the sample settings on github and add settings for {service_name.title()} to settings.py."
            )
            return None
        elif not getattr(settings, enabled_setting):
            # Setting exists but is False
            self.logger.info(f"{service_name.title()} is disabled in settings")
            return None
        
        # Sonarr/Radarr may still be starting (they come up with the bot): retry for about
        # two minutes instead of leaving this language without the service until a restart.
        import time
        for attempt in range(12):
            client = self._try_service(service_name, verbose, opts)
            if client is not None or attempt == 11:
                return client
            time.sleep(10)

    def _try_service(self, service_name, verbose, opts=None):
        """One attempt at a service client; None (logged) when it cannot be reached."""
        try:
            if service_name == "sonarr":
                from bot.services.sonarr_service import configure_sonarr
                opts = opts or {}
                client = Sonarr(opts.get("sonarr_url", settings.sonarr_url),
                                opts.get("sonarr_api_key", settings.sonarr_api_key), verbose)
                return configure_sonarr(client, opts)
            
            elif service_name == "radarr":
                from bot.services.radarr_service import configure_radarr
                opts = opts or {}
                client = Radarr(opts.get("radarr_url", settings.radarr_url),
                                opts.get("radarr_api_key", settings.radarr_api_key), verbose)
                return configure_radarr(client, opts)
            
            else:
                self.logger.error(f"Unknown service: {service_name}")
                return None
            
        except Exception as e:
            # Not disabled for every language: one stack being down must not hide the others.
            self.logger.error(f"Failed to initialize {service_name.title()}: {e}")
            return None
    
    def _validate_settings(self):
        """Validate and set defaults for settings."""
        from config.validator import validate_settings
        validate_settings()
    
    async def _handle_error(self, update, context):
        """Generic error handler for the bot.
        
        Args:
            update (Update): The update that caused the error
            context (CallbackContext): The context that raised the error
        """
        self.logger.error(f"Error occurred: {context.error}")
        try:
            await update.callback_query.answer()
        except Exception:
            pass
    
    def run(self):
        """Initialize and run the Telegram bot."""
        self.logger.info("Starting Searcharr bot...")
        
        # Build the application
        # Fork: a background check that tells users what became ready
        async def start_watch(app):
            from bot.services.progress import watch
            from bot.webapp.server import start as start_webapp
            app.create_task(watch(app, self))
            await start_webapp(self, app)  # the Mini App, when webapp_url is set
            from bot.commands.menu import set_menu
            await set_menu(self, app)  # the "/" list in Telegram

        application = (ApplicationBuilder().token(self.token).job_queue(None)
                       .post_init(start_watch).build())
        
        # Register command handlers from each module
        register_commands(application, self)
        
        # Register the main callback handler
        # Fork: every update is answered in its user's interface language
        from telegram.ext import TypeHandler
        from telegram import Update

        async def set_ui(update, context):
            languages.use_ui_of(update.effective_user.id if update.effective_user else None)
        application.add_handler(TypeHandler(Update, set_ui), group=-1)

        from bot.services.progress import refresh_handler
        application.add_handler(CallbackQueryHandler(refresh_handler(self), pattern=r"^prog\^\d+$"))
        # Fork: the AI agent (free text instead of commands), when configured
        from bot.services import agent as agent_mod
        if agent_mod.enabled():
            from telegram.ext import MessageHandler, filters
            self.agent = agent_mod.Agent(self)
            application.add_handler(CallbackQueryHandler(self.agent.on_button, pattern=r"^ag\^[yn]\^[0-9a-f]+$"))
            application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.agent.on_text))
            self.logger.info(f"AI agent on, model {getattr(__import__('settings'), 'agent_model', '?')}")
        
        application.add_handler(CallbackQueryHandler(main_callback_handler(self)))

        # Add error handler if not in dev mode
        if not self.dev_mode:
            application.add_error_handler(self._handle_error)
        else:
            self.logger.info("Developer mode is enabled; skipping registration of error handler--exceptions will be raised.")
        
        # Start the bot
        application.run_polling()
