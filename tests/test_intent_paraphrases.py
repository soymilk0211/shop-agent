import json
from pathlib import Path

from shop_agent.intents import detect

DATA = json.loads((Path(__file__).parent / "data" / "intent_paraphrases.json").read_text(encoding="utf-8"))


def test_paraphrase_accuracy():
    total = ok = 0
    misses, rows = [], []
    for intent, phrases in DATA.items():
        hit = 0
        for p in phrases:
            got = detect(p)
            hit += got == intent
            if got != intent:
                misses.append(f"  {p!r}: expected {intent}, got {got}")
        rows.append((intent, hit, len(phrases)))
        total, ok = total + len(phrases), ok + hit
    print("\n%-14s %5s %6s" % ("intent", "hit", "rate"))
    for i, h, n in rows:
        print("%-14s %2d/%-2d %5.0f%%" % (i, h, n, 100 * h / n))
    print("%-14s %2d/%-2d %5.0f%%" % ("TOTAL", ok, total, 100 * ok / total))
    print("\n".join(["misses:"] + misses) if misses else "no misses")
    assert ok / total >= 0.95
    assert all(h / n >= 0.9 for _, h, n in rows)
