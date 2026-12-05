"""Local use without a public URL: python -m shop_agent.telegram_polling"""
import time

import httpx

from . import agent
from .channels import CHANNELS, parse_telegram
from .config import env, load_dotenv
from .db import DB
from .seed import seed


def run():
    load_dotenv()
    token = env("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN first (see README).")
    db = DB(env("SHOP_DB", "./data/shop.db"))
    seed(db)
    base, offset = f"https://api.telegram.org/bot{token}", 0
    httpx.post(f"{base}/deleteWebhook", timeout=15)  # polling and webhooks are mutually exclusive
    print("Polling Telegram… Ctrl+C to stop.")
    while True:
        try:
            r = httpx.post(f"{base}/getUpdates", json={"offset": offset, "timeout": 25}, timeout=40).json()
            for u in r.get("result", []):
                offset = u["update_id"] + 1
                p = parse_telegram(u)
                if p:
                    rep = agent.handle(db, "telegram", p[0], p[1])
                    if rep:
                        CHANNELS["telegram"].send(p[0], rep.text, rep.chips)
        except httpx.HTTPError as e:
            print("network error:", type(e).__name__)
            time.sleep(3)


if __name__ == "__main__":
    run()
