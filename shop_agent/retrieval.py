"""Offline BM25 over Chinese character bigrams + English words. No dependencies."""
import math
import re
from collections import Counter

# Filler characters split a query into segments so "請問你們運費" doesn't yield noise bigrams.
STOP = set("請問你們您我想要的嗎呢吧了是有可以什麼怎麼樣麽如何一下嘛啊喔哦哪個這那還能會都也就和跟與及或幾")
CJK = re.compile(r"[一-鿿]")
WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    text = re.sub(r"多少錢?", " ", text.lower())
    toks = WORD.findall(text)
    seg = ""
    segs = []
    for ch in text:
        if CJK.match(ch) and ch not in STOP:
            seg += ch
        else:
            if seg:
                segs.append(seg)
            seg = ""
    if seg:
        segs.append(seg)
    for s in segs:
        if len(s) == 1:
            toks.append(s)
        toks += [s[i:i + 2] for i in range(len(s) - 1)]
    return toks


class Index:
    def __init__(self, items: list[dict]):
        """items: {label, title, text, kind}"""
        self.items = items
        self.docs = [Counter(tokenize(i["title"] + " " + i["title"] + " " + i["text"])) for i in items]
        self.len = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 1
        df = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self.max_idf = math.log(1 + n + 0.5) if n else 1.0

    def search(self, query: str, k: int = 3, k1: float = 1.4, b: float = 0.75):
        """Returns [(item, score, confidence)], best first. confidence = idf-weighted query coverage 0..1."""
        q = set(tokenize(query))
        if not q or not self.items:
            return []
        total = sum(self.idf.get(t, self.max_idf) for t in q)
        out = []
        for item, d, ln in zip(self.items, self.docs, self.len):
            score = cov = 0.0
            for t in q:
                f = d.get(t)
                if not f:
                    continue
                idf = self.idf[t]
                score += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * ln / self.avg))
                cov += idf
            if score > 0:
                out.append((item, score, cov / total))
        out.sort(key=lambda r: r[1], reverse=True)
        return out[:k]


def build_items(db) -> list[dict]:
    items = []
    for f in db.q("SELECT * FROM faq ORDER BY id"):
        items.append({"label": f"常見問題：{f['question']}", "title": f["question"], "text": f["answer"], "kind": "faq",
                      "doc_id": None, "chunk": None})
    for d in db.q("SELECT * FROM docs ORDER BY id"):
        for para in [p.strip() for p in d["body"].split("\n\n") if p.strip()]:
            items.append({"label": f"{d['title']}", "title": d["title"], "text": para, "kind": "doc", "doc_id": None, "chunk": None})
    for c in db.q("""SELECT c.*, d.title doc_title FROM kb_chunks c JOIN kb_docs d ON d.id=c.doc_id ORDER BY c.id"""):
        label = c["doc_title"] + (f" · {c['section']}" if c["section"] else "")
        items.append({"label": label, "title": f"{c['doc_title']} {c['section']}", "text": c["text"], "kind": "kb",
                      "doc_id": c["doc_id"], "chunk": c["idx"]})
    return items


_cache: dict[int, tuple[int, Index]] = {}


def get_index(db) -> Index:
    hit = _cache.get(id(db))
    if not hit or hit[0] != db.version:
        hit = (db.version, Index(build_items(db)))
        _cache[id(db)] = hit
    return hit[1]


def source(item: dict) -> dict:
    """Citation payload shown to customers and returned by the API."""
    return {"title": item["label"], "snippet": item["text"][:160], "doc_id": item["doc_id"], "chunk": item["chunk"]}
