"""
Searcharr (fork)
What each user got through the bot, so /downloads can show its progress and the bot can say
when it is ready (or when nothing has been found for a while).
"""
import time

from bot.utils.database import execute_insert, get_connection, DBLOCK

NOT_FOUND_AFTER_S = 2 * 3600  # say "nothing found yet" once, after this long without a grab


def init_table():
    con, cur = get_connection()
    with DBLOCK:
        cur.execute("""CREATE TABLE IF NOT EXISTS requests (
            id integer primary key autoincrement,
            user_id integer not null,
            chat_id integer not null,
            lang text not null,
            kind text not null,          -- movie | series
            arr_id integer not null,     -- Radarr movie id / Sonarr series id
            scope text not null,         -- movie: "movie"; series: all | s<N> | e<episodeId>
            title text not null,
            created real not null,
            grabbed integer default 0,   -- seen downloading at least once
            not_found_told integer default 0,
            done integer default 0
        );""")
    con.commit()
    con.close()


def add_request(user_id, chat_id, lang, kind, arr_id, scope, title):
    return execute_insert(
        "INSERT INTO requests (user_id, chat_id, lang, kind, arr_id, scope, title, created) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, chat_id, lang, kind, arr_id, scope, title, time.time()))


def requests_of(user_id, limit=15):
    """The user's latest requests, the unfinished first."""
    con, cur = get_connection()
    rows = cur.execute("SELECT * FROM requests WHERE user_id=? ORDER BY done, id DESC LIMIT ?",
                       (user_id, limit)).fetchall()
    con.close()
    return rows


def open_requests():
    con, cur = get_connection()
    rows = cur.execute("SELECT * FROM requests WHERE done=0").fetchall()
    con.close()
    return rows


def update(req_id, **fields):
    sets = ", ".join(f"{k}=?" for k in fields)
    return execute_insert(f"UPDATE requests SET {sets} WHERE id=?", (*fields.values(), req_id))
