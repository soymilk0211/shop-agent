"""Questions the bot could not answer: logged, grouped by similar wording, exported weekly."""
import csv
import io

from . import retrieval

SIMILAR = 0.5  # Jaccard overlap of bigram sets


def log(db, conv_id: int, text: str, reason: str) -> None:
    db.x("INSERT INTO unanswered(conv_id,text,reason) VALUES(?,?,?)", (conv_id, text[:300], reason))


def groups(db, days: int | None = None) -> list[dict]:
    from .agent import MIN_CONFIDENCE  # lazy: agent imports this module
    where, args = ("WHERE created >= datetime('now', ?)", (f"-{int(days)} day",)) if days else ("", ())
    out: list[dict] = []
    for r in db.q(f"SELECT * FROM unanswered {where} ORDER BY id", args):
        toks = set(retrieval.tokenize(r["text"]))
        g = next((g for g in out if toks and any(len(toks & m) / len(toks | m) >= SIMILAR for m in g["sets"])), None)
        if not g:
            g = {"text": r["text"], "sets": [], "count": 0, "first": r["created"], "last": r["created"], "conv_id": r["conv_id"], "texts": []}
            out.append(g)
        g["count"] += 1
        g["last"], g["conv_id"] = r["created"], r["conv_id"]
        g["sets"].append(toks)
        g["texts"].append(r["text"])
    for g in out:
        g["text"] = max(set(g["texts"]), key=g["texts"].count)  # most common wording represents the group
        hits = retrieval.get_index(db).search(g["text"], k=1)
        g["covered"] = bool(hits) and hits[0][2] >= MIN_CONFIDENCE  # a FAQ/doc now answers it
    return sorted(out, key=lambda g: (-g["count"], g["last"]))


def open_count(db) -> int:
    return sum(1 for g in groups(db) if not g["covered"])


def export(db, fmt: str, shop: str) -> tuple[str, str]:
    gs = groups(db, days=7)
    n = lambda sql: db.one(sql)["n"]
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["question", "count", "first_seen", "last_seen", "conversation_id", "covered"])
        for g in gs:
            w.writerow([("'" + g["text"]) if g["text"][:1] in "=+-@" else g["text"], g["count"], g["first"], g["last"], g["conv_id"], int(g["covered"])])
        return "﻿" + buf.getvalue(), "text/csv; charset=utf-8"
    convs = n("SELECT COUNT(*) n FROM conversations WHERE created >= datetime('now','-7 day')")
    human = n("SELECT COUNT(*) n FROM conversations WHERE needs_human=1 AND updated >= datetime('now','-7 day')")
    lines = [f"# {shop} 每週摘要", "", f"- 近 7 天新對話：{convs}", f"- 需要真人處理：{human}", f"- 答不出來的問題：{len(gs)} 類", "",
             "## 答不出來的問題", "", "| 問題 | 次數 | 首次 | 最後 | 狀態 |", "|---|---|---|---|---|"]
    lines += [f"| {g['text'].replace('|', '/')} | {g['count']} | {g['first']} | {g['last']} | {'已收錄' if g['covered'] else '待補'} |" for g in gs]
    return "\n".join(lines) + "\n", "text/markdown; charset=utf-8"
