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
    cols = {r["name"] for r in cur.execute("PRAGMA table_info(user_language)").fetchall()}
    if "ui" not in cols:
        with DBLOCK:
            cur.execute("ALTER TABLE user_language ADD COLUMN ui text")
    con.commit()
    con.close()


def interface_languages():
    """The interface languages offered (files in lang/)."""
    return list(getattr(settings, "searcharr_interface_languages", ["en-us", "fr-fr", "uk-ua"]))


def get_user_ui(user_id):
    con, cur = get_connection()
    row = cur.execute("SELECT ui FROM user_language WHERE id=?", (user_id,)).fetchone()
    con.close()
    return row["ui"] if row and row["ui"] else None


def set_user_ui(user_id, code):
    con, cur = get_connection()
    with DBLOCK:
        cur.execute("INSERT OR IGNORE INTO user_language (id, language) VALUES (?, '')", (user_id,))
        cur.execute("UPDATE user_language SET ui=? WHERE id=?", (code, user_id))
    con.commit()
    con.close()


def use_ui_of(user_id):
    """Speak this user's interface language for the rest of this update."""
    from config.language import current_ui
    current_ui.set(get_user_ui(user_id) if user_id else None)


def get_user_language(user_id):
    """The language this user picked, if it is still configured."""
    con, cur = get_connection()
    row = cur.execute("SELECT language FROM user_language WHERE id=?", (user_id,)).fetchone()
    con.close()
    code = row["language"] if row else None
    return code if code in configured() else None


def set_user_language(user_id, code):
    con, cur = get_connection()
    with DBLOCK:
        cur.execute("INSERT OR IGNORE INTO user_language (id, language) VALUES (?, '')", (user_id,))
        cur.execute("UPDATE user_language SET language=? WHERE id=?", (code, user_id))
    con.commit()
    con.close()


def language_for(user_id):
    """The language a search acts in: the user's pick; the only one if just one is
    configured; DEFAULT without languages; None when the user still has to pick."""
    langs = configured()
    if not langs:
        return DEFAULT
    if len(langs) == 1:
        return next(iter(langs))
    return get_user_language(user_id)
