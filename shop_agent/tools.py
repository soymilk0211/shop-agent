"""Agent tools over the shop's own tables. Deterministic on purpose: the LLM never sees other customers' rows
and cannot skip the order verification."""
import re
from dataclasses import dataclass, field

from . import datasource
from .datasource import DataError

CJK = re.compile(r"[一-鿿]")
FILLER = re.compile(r"還有貨嗎|有沒有貨|有貨嗎|還有|還剩|剩幾|有貨|沒貨|缺貨|現貨|庫存|補貨|到貨|多少錢|多少|價格|售價|價錢|幾元|請問|你們|"
                    r"有賣|有沒有|嗎|呢|吧|的|了|我|想|要|買|幾|貨|賣|有|沒|嘛|啊|[\s?？!！。，,~]")
MIN_COVER = 0.6
ORDER_ID = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,4})-?(\d{4,8})(?!\d)")
LAST4 = re.compile(r"(?<!\d)(\d{4})(?!\d)")
UNITS = {"ml": "瓶", "g": "罐", "片": "盒"}


@dataclass
class Result:
    kind: str                       # found | out | ambiguous | ask | none | error | ok | denied | need_id | need_last4
    text: str = ""
    sources: list[dict] = field(default_factory=list)
    chips: list[str] = field(default_factory=list)
    row: dict | None = None


def _items(s: str) -> set[str]:
    s = s.lower()
    return set(re.findall(r"[a-z0-9]+", s)) | {c for c in s if CJK.match(c)}


def _label(r: dict) -> str:
    return f"{r['name']} {r['variant']}".strip()


def _unit(r: dict) -> str:
    v = r["variant"].lower()
    for k, u in UNITS.items():
        if re.search(r"\d\s*" + k, v):
            return u
    return "件"


def _md(date: str) -> str:
    m = re.match(r"\d{4}-(\d{2})-(\d{2})", date or "")
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def _src(table, row: dict, snippet: str) -> list[dict]:
    return [{"title": table.cite(row), "snippet": snippet[:160], "doc_id": None, "chunk": None}]


def check_stock(db, query: str) -> Result:
    try:
        table = datasource.get(db).table("inventory")
    except DataError:
        return Result("error")
    q = _items(FILLER.sub(" ", query))
    rows = [r for r in table.rows if r["name"]]
    if not q:
        names = list(dict.fromkeys(r["name"] for r in rows))[:6]
        return Result("ask", "請問想查哪一項商品？", chips=names)
    scored = []
    for r in rows:
        hit = len(q & _items(f"{r['sku']} {r['name']} {r['variant']}"))
        scored.append((hit / len(q), hit, r))
    best = max((s for s, _, _ in scored), default=0)
    top = [(h, r) for s, h, r in scored if s == best]
    if best < MIN_COVER or top[0][0] < 2:
        return Result("none")
    if len(top) > 1:
        return Result("ambiguous", "這個商品有不同款式，請問您指的是哪一款？", chips=[_label(r) for _, r in top][:8])
    r = top[0][1]
    try:
        stock = int(float(r["stock"]))
    except ValueError:
        return Result("error")
    price = f"NT${r['price']}" if r["price"] else ""
    snippet = f"{r['sku']}｜{_label(r)}｜{price}｜庫存 {stock}"
    if stock > 0:
        few = "（數量不多）" if stock <= 3 else ""
        text = f"{_label(r)} 目前還有 {stock} {_unit(r)}{few}，售價 {price}。 [1]"
        return Result("found", text, _src(table, r, snippet), row=r)
    when = f"預計 {_md(r['restock_date'])} 補貨" if _md(r["restock_date"]) else "補貨日期還沒確定"
    text = f"{_label(r)} 目前缺貨，{when}。需要補貨時通知您嗎？ [1]"
    return Result("out", text, _src(table, r, snippet), chips=["補貨時通知我", "不用了"], row=r)


def parse_order_query(text: str) -> tuple[str | None, str | None]:
    """Pull an order id (KS-10231) and phone last 4 out of free text; either may be missing."""
    m = ORDER_ID.search(text)
    oid = f"{m.group(1)}-{m.group(2)}".upper() if m else None
    rest = text.replace(m.group(0), " ") if m else text
    l = LAST4.search(rest)
    return oid, l.group(1) if l else None


def redact_last4(text: str) -> str:
    """Mask the phone digits in a stored order query but leave the order number itself readable."""
    m = ORDER_ID.search(text)
    if not m:
        return LAST4.sub("****", text)
    return LAST4.sub("****", text[:m.start()]) + m.group(0) + LAST4.sub("****", text[m.end():])


def order_status(db, order_id: str, last4: str) -> Result:
    """Reveal an order only when BOTH id and phone last 4 match one row; any mismatch gives the same answer."""
    try:
        table = datasource.get(db).table("orders")
    except DataError:
        return Result("error")
    oid, l4 = order_id.strip().upper(), last4.strip().zfill(4)
    row = next((r for r in table.rows if r["order_id"].upper() == oid and r["phone_last4"].zfill(4) == l4), None)
    if not row:
        return Result("denied", "查不到符合的訂單。請確認訂單編號與下單手機後四碼是否正確。")
    parts = [f"訂單 {row['order_id']}（{row['customer_name']}）目前狀態：{row['status']}。"]
    if row["items"]:
        parts.append(f"內容：{row['items']}，合計 NT${row['total']}。")
    if row["status"] == "待付款":
        parts.append("尚未收到款項，完成付款後才會安排出貨。")
    elif row["status"] == "已付款待出貨":
        parts.append("已收到款項，正在備貨，出貨後會通知您物流單號。")
    elif row["shipped_at"]:
        parts.append(f"出貨日 {_md(row['shipped_at'])}，物流：{row['carrier']}，單號 {row['tracking_no']}。")
    snippet = f"{row['order_id']}｜{row['status']}｜{row['carrier']} {row['tracking_no']}".strip()
    return Result("ok", " ".join(parts) + " [1]", _src(table, row, snippet), row=row)
