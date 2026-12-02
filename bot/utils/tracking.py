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
    # Fork: the poster message that shows the request's live progress
    cols = {r["name"] for r in cur.execute("PRAGMA table_info(requests)").fetchall()}
    for col, typ in (("message_id", "integer"), ("last_text", "text")):
        if col not in cols:
            with DBLOCK:
                cur.execute(f"ALTER TABLE requests ADD COLUMN {col} {typ}")
    con.commit()
    con.close()


def add_request(user_id, chat_id, lang, kind, arr_id, scope, title, message_id=None):
    """Store the request; returns its id."""
    con, cur = get_connection()
    with DBLOCK:
        cur.execute(
            "INSERT INTO requests (user_id, chat_id, lang, kind, arr_id, scope, title, created, message_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, chat_id, lang, kind, arr_id, scope, title, time.time(), message_id))
        req_id = cur.lastrowid
    con.commit()
    con.close()
    return req_id


def get_request(req_id):
    con, cur = get_connection()
    row = cur.execute("SELECT * FROM requests WHERE id=?", (req_id,)).fetchone()
    con.close()
    return row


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


def added_by(user_id, lang, kind, arr_id):
    """Whether this user got it through the bot."""
    con, cur = get_connection()
    row = cur.execute("SELECT 1 FROM requests WHERE user_id=? AND lang=? AND kind=? AND arr_id=? LIMIT 1",
                      (user_id, lang, kind, arr_id)).fetchone()
    con.close()
    return bool(row)


def forget(lang, kind, arr_id):
    """It was deleted: no more progress for it."""
    return execute_insert("UPDATE requests SET done=1, last_text='deleted' WHERE lang=? AND kind=? AND arr_id=?",
                          (lang, kind, arr_id))

