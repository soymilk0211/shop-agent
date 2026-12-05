"""Sliding-window counters kept in SQLite so limits survive restarts and are shared across web, LINE and Telegram.
Used to throttle order look-ups (see agent.order_step): a per-conversation cap alone is bypassed by opening a new session."""
import time

ORDER_ID_LIMIT = (5, 900)    # wrong guesses per order number, whatever session or channel they come from
ORDER_IP_LIMIT = (15, 900)   # wrong guesses per client address (web)


def hits(db, key: str, window: int) -> int:
    row = db.one("SELECT COUNT(*) n FROM rate_hits WHERE key=? AND ts>?", (key, time.time() - window))
    return row["n"]


def blocked(db, key: str, limit: tuple[int, int]) -> bool:
    return hits(db, key, limit[1]) >= limit[0]


def record(db, key: str, window: int = 900) -> None:
    now = time.time()
    db.x("INSERT INTO rate_hits(key,ts) VALUES(?,?)", (key, now))
    db.x("DELETE FROM rate_hits WHERE ts<?", (now - max(window, 86400),))
