"""
Searcharr
Sonarr & Radarr Telegram Bot
Sonarr-Specific Callback Handlers
By Todd Roberts
https://github.com/toddrob99/searcharr
"""
from bot.utils.conversation import get_add_data, update_add_data, delete_conversation
from bot.utils.formatting import prepare_response
from bot.utils.text import translate
from bot.utils.log import set_up_logger
from bot.utils import tracking
from bot.callbacks.base import (
    handle_navigation,
    handle_cancel,
    check_path_selection,
    check_quality_selection,
    handle_tag_selection,
    process_tags,
    update_media_message
)
import asyncio

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

import settings

logger = set_up_logger("callbacks.sonarr")

# Create a config object for Sonarr-specific settings
SONARR_CONFIG = {
    "tag_with_username": settings.sonarr_tag_with_username,
    "forced_tags": settings.sonarr_forced_tags,
    "allow_user_to_select_tags": settings.sonarr_allow_user_to_select_tags,
    "user_selectable_tags": settings.sonarr_user_selectable_tags,
    "add_monitored": settings.sonarr_add_monitored,
    "search_on_add": settings.sonarr_search_on_add,
    "season_monitor_prompt": settings.sonarr_season_monitor_prompt
}


async def handle_sonarr_callback(update, context, bot, convo, cid, i, op, op_flags):
    """Handle callbacks related to Sonarr (series).
    
    Args:
        update: The update with the callback query
        context: The callback context
        bot: The SearcharrBot instance
        convo: The conversation data
        cid: The conversation ID
        i: The current index
        op: The operation
        op_flags: Additional operation flags
    """
    query = update.callback_query
    
    # Handle operations
    if op == "add":
        await handle_add_series(update, context, bot, convo, cid, i, op_flags)
    elif op == "prev" or op == "next":
        await handle_navigation(update, context, "series", convo, cid, i, op)
    elif op == "cancel" or op == "done":
        await handle_cancel(update, context, convo, cid, i, op)
    else:
        # Default action for unrecognized operations
        await query.answer()


async def handle_add_series(update, context, bot, convo, cid, i, op_flags):
    """Handle adding a series to Sonarr.
    
    Args:
        update: The update with the callback query
        context: The callback context
        bot: The SearcharrBot instance
        convo: The conversation data
        cid: The conversation ID
        i: The current index
        op_flags: Additional operation flags
    """
    query = update.callback_query
    service = bot.service("sonarr", get_add_data(cid).get("lang"))  # fork: the search's language
    
    # Get the series result
    r = convo["results"][i]
    picker = getattr(settings, "sonarr_episode_picker", False)
    
    # If we have flags, process them first
    if op_flags:
        for k, v in op_flags.items():
            logger.debug(f"Adding/Updating additional data for cid=[{cid}], key=[{k}], value=[{v}]...")
            update_add_data(cid, k, v)
        
        # If this is a tag selection, handle it and return
        if op_flags.get("tt") or op_flags.get("td"):
            handled = await handle_tag_selection(update, context, service, SONARR_CONFIG, convo, cid, i, op_flags)
            if handled:
                return
    
    # Get the additional data that has been collected so far
    additional_data = get_add_data(cid)
    logger.debug(f"Additional data: {additional_data}")

    # Fork: first ask what to get (whole series, one season, or an episode)
    series_id = additional_data.get("sid") or r.get("id")
    if picker:
        what = additional_data.get("w")
        if not what or what == "p":
            await show_what_menu(query, r, cid, i, choose_season_for_episode=(what == "p"))
            return
        if series_id:  # already in Sonarr: no folder, profile or tags to choose
            await get_what(query, service, r, cid, i, int(series_id), what)
            return
    
    # Step 1: Check for root folder selection
    if not await check_path_selection(update, context, service, "series", convo, cid, i):
        return
    
    # Step 2: Check for quality profile selection
    if not await check_quality_selection(update, context, service, "series", convo, cid, i):
        return
    
    # Step 3: Check for season monitor options
    if (
        not picker
        and SONARR_CONFIG["season_monitor_prompt"]
        and additional_data.get("m", False) is False
    ):
        # Need to prompt user to select season monitoring option
        monitor_options = [
            translate("all_seasons"),
            translate("first_season"),
            translate("latest_season"),
        ]
        reply_message, reply_markup = prepare_response(
            "series",
            r,
            cid,
            i,
            len(convo["results"]),
            add=True,
            monitor_options=monitor_options,
        )
        await update_media_message(
                query.message,
                r["remotePoster"],
                caption=reply_message,
                reply_markup=reply_markup
            )
        await query.answer()
        return
    
    # Step 4: Check for tag selection
    if SONARR_CONFIG["allow_user_to_select_tags"] and not additional_data.get("td"):
        all_tags = service.get_filtered_tags(
            SONARR_CONFIG["user_selectable_tags"],
            SONARR_CONFIG["forced_tags"],
        )
        
        if not all_tags:
            logger.warning(
                "User tagging is enabled, but no tags found. Make sure there are tags in Sonarr matching your Searcharr configuration."
            )
        elif not additional_data.get("tt"):
            # Need to prompt user to select tags
            reply_message, reply_markup = prepare_response(
                "series",
                r,
                cid,
                i,
                len(convo["results"]),
                add=True,
                tags=all_tags,
            )
            await update_media_message(
                query.message,
                r["remotePoster"],
                caption=reply_message,
                reply_markup=reply_markup
            )
            await query.answer()
            return
    
    # Step 5: Process tags (username tag and forced tags)
    await process_tags(service, SONARR_CONFIG, cid, query.from_user)
    
    # Fork: add the series with nothing wanted yet, then get what was picked
    if picker:
        try:
            info = dict(r, seasons=[dict(x, monitored=False) for x in r.get("seasons") or []])
            added = service.add_series(series_info=info, monitored=True, search=False,
                                       additional_data=get_add_data(cid))
        except Exception as e:
            logger.error(f"Error adding series: {e}")
            added = False
        if not added:
            await query.message.reply_text(translate("unknown_error_adding", kind="series"))
            await query.answer()
            return
        update_add_data(cid, "sid", str(added["id"]))
        await get_what(query, service, r, cid, i, added["id"], get_add_data(cid)["w"])
        return

    # Step 6: All data collected, add the series
    logger.debug("All data is accounted for, proceeding to add...")
    try:
        added = service.add_series(
            series_info=r,
            monitored=SONARR_CONFIG["add_monitored"],
            search=SONARR_CONFIG["search_on_add"],
            additional_data=get_add_data(cid),
        )
    except Exception as e:
        logger.error(f"Error adding series: {e}")
        added = False
    
    logger.debug(f"Result of attempt to add series: {added}")
    
    # Step 7: Handle the result
    if added:
        delete_conversation(cid)
        await query.message.reply_text(translate("added", title=r["title"]))
        await query.message.delete()
    else:
        await query.message.reply_text(
            translate("unknown_error_adding", kind="series")
        )
    
    await query.answer()


# ---- Fork: whole series, one season, or a single episode ----------------------------

def _button(text, cid, i, what):
    return InlineKeyboardButton(text, callback_data=f"{cid}^^^{i}^^^add^^^w={what}")


def _cancel_row(cid, i):
    return [InlineKeyboardButton(translate("cancel_search_button"), callback_data=f"{cid}^^^{i}^^^cancel")]


def _seasons(r):
    return sorted(x["seasonNumber"] for x in r.get("seasons") or [] if x["seasonNumber"] > 0)


async def show_what_menu(query, r, cid, i, choose_season_for_episode=False):
    """Whole series / Season N / Pick an episode; or, to pick an episode, its season."""
    seasons = _seasons(r)
    rows = []
    if not choose_season_for_episode:
        rows.append([_button(translate("whole_series_button"), cid, i, "all")])
    prefix = "p" if choose_season_for_episode else "s"
    buttons = [_button(translate("season_button", season=n), cid, i, f"{prefix}{n}") for n in seasons]
    rows += [buttons[k:k + 3] for k in range(0, len(buttons), 3)]
    if not choose_season_for_episode:
        rows.append([_button(translate("pick_episode_button"), cid, i, "p")])
    rows.append(_cancel_row(cid, i))
    text = translate("pick_season_of_episode" if choose_season_for_episode else "get_what",
                     title=r["title"])
    await update_media_message(query.message, r["remotePoster"], caption=text,
                               reply_markup=InlineKeyboardMarkup(rows))
    await query.answer()


async def _episodes(service, series_id, season):
    """The season's episodes; a series Sonarr has just added needs a moment to list them."""
    for _ in range(10):
        eps = service.get_episodes(series_id, season)
        if eps:
            return eps
        await asyncio.sleep(1)
    return []


async def get_what(query, service, r, cid, i, series_id, what):
    """Mark what was picked as wanted and search for it. A season is one season search, so
    season packs are found; the whole series is searched season by season."""
    try:
        if what == "all":
            service.monitor_seasons(series_id, None)
            service.search_series(series_id)
            done = translate("getting_series", title=r["title"])
        elif what.startswith("s"):
            n = int(what[1:])
            service.monitor_seasons(series_id, [n])
            service.search_season(series_id, n)
            done = translate("getting_season", title=r["title"], season=n)
        elif what.startswith("p"):  # show the season's episodes to pick one
            n = int(what[1:])
            eps = await _episodes(service, series_id, n)
            if not eps:
                await query.message.reply_text(translate("no_episodes_yet"))
                await query.answer()
                return
            buttons = [_button(f"{e['episodeNumber']}", cid, i, f"e{e['id']}") for e in eps]
            rows = [buttons[k:k + 6] for k in range(0, len(buttons), 6)]
            rows.append(_cancel_row(cid, i))
            lines = "\n".join(f"{e['episodeNumber']}. {e.get('title') or ''}" for e in eps)
            text = (translate("pick_episode", title=r["title"], season=n) + "\n\n" + lines)[:1024]
            await update_media_message(query.message, r["remotePoster"], caption=text,
                                       reply_markup=InlineKeyboardMarkup(rows))
            await query.answer()
            return
        elif what.startswith("e"):
            episode_id = int(what[1:])
            service.monitor_episodes([episode_id], True)
            service.search_episodes([episode_id])
            ep = next((e for e in service.get_episodes(series_id) if e["id"] == episode_id), {})
            done = translate("getting_episode", title=r["title"],
                             episode=f"S{ep.get('seasonNumber', 0):02d}E{ep.get('episodeNumber', 0):02d}")
        else:
            await query.answer()
            return
    except Exception as e:
        logger.error(f"Error getting [{what}] of series {series_id}: {e}")
        await query.message.reply_text(translate("unknown_error_adding", kind="series"))
        await query.answer()
        return
    tracking.add_request(query.from_user.id, query.message.chat.id,
                         get_add_data(cid).get("lang") or "default", "series", series_id,
                         what, r["title"])
    delete_conversation(cid)
    await query.message.reply_text(done + "\n" + translate("see_downloads"))
    await query.message.delete()
    await query.answer()
