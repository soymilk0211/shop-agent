import os
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            v = v.split("  #")[0].strip().strip('"').strip("'")
            os.environ.setdefault(k.strip(), v)


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


# --- display timezone (DB stores UTC via SQLite CURRENT_TIMESTAMP) ---
from datetime import datetime as _dt, timezone as _tz
from zoneinfo import ZoneInfo as _ZI


def display_tz():
    import os
    try:
        return _ZI(os.environ.get("TZ_DISPLAY") or "Asia/Taipei")
    except Exception:
        return _ZI("UTC")


def localtime(value, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Render a stored UTC timestamp ('YYYY-MM-DD HH:MM:SS' or ISO) in TZ_DISPLAY."""
    if not value:
        return ""
    if isinstance(value, _dt):
        d = value
    else:
        try:
            d = _dt.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return str(value)
    if d.tzinfo is None:
        d = d.replace(tzinfo=_tz.utc)
    return d.astimezone(display_tz()).strftime(fmt)


def now_local_iso() -> str:
    return _dt.now(_tz.utc).astimezone(display_tz()).isoformat(timespec="seconds")


def local_day_bounds(now=None) -> tuple[str, str]:
    """[start, end) of the display-timezone calendar day containing `now`, as UTC 'YYYY-MM-DD HH:MM:SS' (matches SQLite CURRENT_TIMESTAMP)."""
    from datetime import timedelta
    n = (now or _dt.now(_tz.utc))
    n = (n.replace(tzinfo=_tz.utc) if n.tzinfo is None else n).astimezone(display_tz())
    start = n.replace(hour=0, minute=0, second=0, microsecond=0)
    f = lambda d: d.astimezone(_tz.utc).strftime("%Y-%m-%d %H:%M:%S")
    return f(start), f(start + timedelta(days=1))  # shortcut: +24h, off by an hour only on a DST-change day
