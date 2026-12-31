"""읽기 전용 SQLite. 챗봇이 만든 SQL은 허용한 테이블의 SELECT만 실행된다."""
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import config

KST = timezone(timedelta(hours=9))
CHAT_TABLES = {
    "daily_player_hitter", "daily_player_pitcher", "daily_team_ranking", "daily_team_stats", "game",
    "prediction_result", "fa_market", "gg_leaderboard", "player", "team",
}
MAX_ROWS = 20
MAX_SECONDS = 3
_conn = None


def _connect():
    c = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro&immutable=1", uri=True, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def conn():
    global _conn
    if _conn is None:
        _conn = _connect()
    return _conn


def one(sql, *args):
    row = conn().execute(sql, args).fetchone()
    return dict(row) if row else None


def rows(sql, *args):
    return [dict(r) for r in conn().execute(sql, args)]


def _authorize(action, arg1, arg2, dbname, source):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_DENY if arg2 == "load_extension" else sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and arg1 in CHAT_TABLES:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def extract_sql(raw):
    m = re.search(r"```(?:sql)?\s*(.*?)```", raw, re.S | re.I)
    text = (m.group(1) if m else raw).strip()
    m = re.search(r"\b(SELECT|WITH)\b", text, re.I)
    if not m:
        return ""
    return text[m.start():].split(";")[0].strip()


def run_chat_sql(sql):
    """MySQL에서만 되는 함수는 같은 이름으로 만들어 준다."""
    if not re.match(r"(SELECT|WITH)\b", sql, re.I):
        raise ValueError("SELECT가 아님")
    c = _connect()
    try:
        now = datetime.now(KST)
        c.create_function("CURDATE", 0, lambda: now.strftime("%Y-%m-%d"))
        c.create_function("NOW", 0, lambda: now.strftime("%Y-%m-%d %H:%M:%S"))
        for name, part in (("YEAR", slice(0, 4)), ("MONTH", slice(5, 7)), ("DAY", slice(8, 10))):
            c.create_function(name, 1, lambda v, p=part: int(v[p]) if v else None)
        c.create_function("CONCAT", -1, lambda *a: None if None in a else "".join(map(str, a)))
        c.set_authorizer(_authorize)
        deadline = time.monotonic() + MAX_SECONDS
        c.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
        return [dict(r) for r in c.execute(sql).fetchmany(MAX_ROWS)]
    finally:
        c.close()
