"""
Searcharr (fork)
Languages: one Sonarr and one Radarr per language (settings.searcharr_languages), and the
language each user picked (/language). Without searcharr_languages the bot works as before,
with the single sonarr_*/radarr_* settings.
"""
from bot.utils.database import execute_insert, get_connection, DBLOCK
from bot.utils.log import set_up_logger
import settings

logger = set_up_logger("languages")
DEFAULT = "default"  # the single-instance setup's only "language"


def configured():
    """{code: options} from settings, or {} for the single-instance setup."""
    langs = getattr(settings, "searcharr_languages", None) or {}
    return {str(k): v for k, v in langs.items()}


def name_of(code):
    return configured().get(code, {}).get("name", code)


def init_table():
    con, cur = get_connection()
    with DBLOCK:
        cur.execute("""CREATE TABLE IF NOT EXISTS user_language (
            id integer primary key,
            language text not null
        );""")
    con.commit()
    con.close()


def get_user_language(user_id):
    """The language this user picked, if it is still configured."""
    con, cur = get_connection()
    row = cur.execute("SELECT language FROM user_language WHERE id=?", (user_id,)).fetchone()
    con.close()
    code = row["language"] if row else None
    return code if code in configured() else None


def set_user_language(user_id, code):
    return execute_insert("INSERT OR REPLACE INTO user_language (id, language) VALUES (?, ?)",
                          (user_id, code))


def language_for(user_id):
    """The language a search acts in: the user's pick; the only one if just one is
    configured; DEFAULT without languages; None when the user still has to pick."""
    langs = configured()
    if not langs:
        return DEFAULT
    if len(langs) == 1:
        return next(iter(langs))
    return get_user_language(user_id)
