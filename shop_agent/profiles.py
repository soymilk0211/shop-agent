"""Business profiles: one active at a time. Each bundles branding, settings, FAQ, docs, KB files, demo data and guardrails."""
import csv
from pathlib import Path

from . import kb
from .config import env

INV_HEAD = "sku,name,variant,price,stock,restock_date,note\n"
SHOP_INVENTORY = INV_HEAD + """SK-001,玫瑰保濕精華,30ml,880,12,,質地清爽，日夜皆可使用
SK-002,溫和胺基酸洗面乳,100ml,420,25,,
SK-002,溫和胺基酸洗面乳,200ml,680,0,2026-12-18,家庭號，預計下週補貨
SK-003,積雪草舒緩面膜,5片裝,360,0,2026-12-12,熱銷缺貨中
SK-004,山茶花護手霜,50g,260,40,,
SK-005,米糠修護面霜,50g,780,3,,庫存不多
CL-101,亞麻襯衫,米白 S,1280,4,,水洗後會有自然皺褶
CL-101,亞麻襯衫,米白 M,1280,6,,
CL-101,亞麻襯衫,米白 L,1280,3,,
CL-101,亞麻襯衫,黑 M,1280,0,2026-12-20,
CL-102,羊毛針織圍巾,灰,980,9,,
CL-102,羊毛針織圍巾,駝,980,5,,
CL-103,棉質寬版T恤,白 M,590,15,,
CL-103,棉質寬版T恤,白 L,590,11,,
CL-103,棉質寬版T恤,黑 M,590,7,,
CL-104,帆布托特包,卡其,720,14,,
"""
ORD_HEAD = "order_id,customer_name,phone_last4,items,total,paid,status,shipped_at,carrier,tracking_no,updated_at\n"
SHOP_ORDERS = ORD_HEAD + """KS-10231,王小姐,0188,玫瑰保濕精華 30ml ×1；山茶花護手霜 50g ×2,1400,Y,已出貨,2026-12-03,黑貓宅急便,TC0000000001,2026-12-03 15:40
KS-10232,林小姐,0245,亞麻襯衫 米白 M ×1,1280,Y,已付款待出貨,,,,2026-12-05 10:12
KS-10233,陳先生,0377,羊毛針織圍巾 灰 ×1,980,N,待付款,,,,2026-12-05 16:05
KS-10234,張小姐,0466,溫和胺基酸洗面乳 100ml ×2,840,Y,已送達,2026-11-28,7-ELEVEN 店到店,SE0000000002,2026-11-30 09:30
KS-10235,黃小姐,0599,積雪草舒緩面膜 5片裝 ×2,720,Y,已取消,,,,2026-12-01 11:00
"""

SHOP_FAQ = [
    ("運費怎麼算？多少錢免運？", "宅配（黑貓）運費 NT$100，超商店到店 NT$60；單筆滿 NT$1,200 免運。離島與海外目前未開放。", "運送"),
    ("多久會出貨？幾天可以收到？", "週一至週五 15:00 前完成付款，當天出貨；之後的訂單隔個工作日出貨。宅配通常隔天到，超商約 2–3 天。預購商品會在商品頁標示出貨日。", "運送"),
    ("可以用哪些方式付款？", "接受 ATM 轉帳、LINE Pay 與超商取貨付款。ATM 轉帳請於下單後 24 小時內完成，逾時訂單將自動取消。", "付款"),
    ("可以退貨或換貨嗎？", "商品到貨 7 天內，未拆封、未使用且保持完整包裝可申請退換貨。保養品一經拆封恕不退換；若商品瑕疵或寄錯，我們負擔來回運費並盡快補寄。", "售後"),
    ("衣服尺寸怎麼選？", "每件衣服的商品頁都有實平尺寸（肩寬、胸寬、衣長）。亞麻襯衫偏寬鬆，身高 160 公分上下建議選 M；不確定的話把身高體重告訴我們，由夥伴為您建議。", "商品"),
    ("敏感肌可以用嗎？", "保養品成分標示於商品頁。每個人膚況不同，建議先在耳後或手臂內側小範圍試用 24 小時；使用後如有不適請停用並諮詢醫師。", "商品"),
    ("缺貨的商品什麼時候補貨？", "缺貨商品會標示預計補貨日。您可以直接問我「○○還有貨嗎」，缺貨時留下聯絡方式，補貨後我們會通知您。", "商品"),
    ("客服時間是什麼時候？", "週一至週五 10:00–19:00，國定假日休息。非客服時間的訊息，我們會在下個工作日盡快回覆。", "店務"),
    ("可以開發票嗎？", "可以。下單時備註統一編號，出貨時會一併寄出紙本發票；個人電子發票會寄到您的 Email。", "付款"),
    ("怎麼查詢訂單進度？", "直接告訴我「訂單編號」（例如 KS-10231）與下單手機的後四碼，我會幫您查詢目前狀態與物流單號。", "訂單"),
]
SHOP_DOCS = [
    ("關於霧島小舖", "霧島小舖（Kirishima Select）是一間 LINE 小網拍，賣日常保養品與簡單的衣物。商品少量選入、標示清楚，訂單由店主手工包裝。\n\n聯絡方式（示範用）：電話 0900-000-000，Email hello@example.com，LINE 官方帳號 @kirishima-demo。"),
]
SHOP_POLICY = """# 運送與退換貨政策

## 運送
宅配運費 NT$100，超商店到店 NT$60，單筆滿 NT$1,200 免運。週一至週五 15:00 前付款的訂單當日出貨。

## 退換貨
到貨 7 天內，未拆封且保持完整包裝可退換貨。保養品拆封後恕不退換。商品瑕疵或寄錯，請於收貨後 3 天內拍照聯絡客服。

## 預購
預購商品於商品頁標示預計出貨日，與現貨商品分開包裝出貨。
"""
SHOP_SIZE_CSV = """商品,尺寸,肩寬,胸寬,衣長
亞麻襯衫,S,44,56,70
亞麻襯衫,M,46,58,72
亞麻襯衫,L,48,61,74
棉質寬版T恤,M,50,60,68
棉質寬版T恤,L,52,63,70
"""

CLINIC_FAQ = [
    ("營業時間與看診時段", "週一至週五 09:00–12:00、14:00–20:00，週六 09:00–17:00，週日與國定假日休診。", "診所"),
    ("洗牙（超音波）費用多少？", "全口超音波洗牙 NT$1,200；加上噴砂拋光 NT$1,800。本診所為自費診所，費用以現場診斷後確認為準。", "價目"),
    ("自費項目價目表", "初診諮詢 NT$300（當日療程可折抵）、X 光全口 NT$600、樹脂補牙每顆 NT$1,500 起、牙齒美白（冷光）NT$8,000、牙套諮詢免費。實際費用依個人狀況由醫師說明。", "價目"),
    ("要怎麼預約？", "可以來電 0900-000-000（示範電話）、用 LINE 官方帳號留言，或到櫃台預約。請提供姓名、聯絡電話與方便的時段，我們會回覆確認時間。初診建議提早 10 分鐘到。", "預約"),
    ("初診要帶什麼？", "請攜帶身分證件。若有近期的牙科 X 光片、正在服用的藥物清單或過去的治療紀錄，請一併帶來。", "預約"),
    ("診所有停車位嗎？", "診所旁「示範停車場」可停車，持櫃台蓋章的停車券可折抵 2 小時。附近也有公車站與捷運出口，步行約 5 分鐘。", "交通"),
    ("有健保嗎？可以申請保險理賠嗎？", "本診所為自費診所，不使用健保給付。需要申請商業保險理賠時，櫃台可開立收據與診斷證明（診斷證明需由醫師開立，另收工本費）。", "費用"),
    ("可以刷卡或分期嗎？", "可使用現金、信用卡與行動支付。牙套等大額療程可洽櫃台了解分期方案。", "費用"),
]
CLINIC_DOCS = [("關於晨光牙醫診所", "晨光牙醫診所（虛構示範診所）是一間自費牙醫與物理治療診所，這個助理只負責行政問題：看診時間、自費價目、預約、初診須知、交通停車與保險基本資訊。\n\n地址（虛構）：示範市示範路 0 號。電話（示範）：0900-000-000。")]
CLINIC_POLICY = """# 初診與費用須知

## 初診流程
掛號 → 填寫初診資料 → 醫師檢查與說明 → 確認療程與費用 → 開始治療。

## 取消與改期
請於預約時間前一天通知；當天臨時取消或爽約超過兩次，之後預約需先確認。

## 隱私
就診資料僅用於診療與行政聯絡，不會提供給第三方。
"""

SHOP_GREETING = "您好，歡迎來到霧島小舖！可以問我商品有沒有貨、查訂單進度，或運費與退換貨。"
SHOP_UNITS = {"ml": "瓶", "g": "罐", "片": "盒"}

PROFILES = {
    "shop": {
        "label": "網拍店",
        "data": True, "guard": False,
        "settings": {
            "shop_name": "霧島小舖", "shop_name_en": "Kirishima Select",
            "persona": "你是霧島小舖（LINE 小網拍：保養品與簡單衣物）的客服小幫手，語氣親切、簡潔，使用繁體中文。",
            "business_hours": "週一至週五 10:00–19:00，國定假日休息",
            "handoff_message": "這個問題我想交給真人夥伴處理，比較準確。已通知店主，客服時間（{hours}）內通常 30 分鐘內回覆您。",
            "product_choices": "玫瑰保濕精華,亞麻襯衫,積雪草舒緩面膜,其他商品",
            "greeting": SHOP_GREETING, "unit_hint": "2 件",
            "chips": "玫瑰精華還有貨嗎？|我的訂單出貨了沒？|等一個禮拜了還沒收到，很扯",
        },
        "faq": SHOP_FAQ, "docs": SHOP_DOCS,
        "kb": [("運送與退換貨政策", "policy.md", SHOP_POLICY), ("衣物尺寸表", "size-chart.csv", SHOP_SIZE_CSV)],
        "csv": {"inventory.csv": SHOP_INVENTORY, "orders.csv": SHOP_ORDERS},
    },
    "clinic": {
        "label": "診所",
        "data": False, "guard": True,
        "settings": {
            "shop_name": "晨光牙醫診所（虛構）", "shop_name_en": "Morning Light Dental",
            "persona": ("你是晨光牙醫診所的行政助理，只回答看診時間、自費價目、預約、初診須知、交通停車與保險基本資訊，使用繁體中文。"
                        "絕對不可回答任何症狀、用藥、診斷或治療建議的問題，遇到這類問題只回覆 [[HANDOFF]]。"),
            "business_hours": "週一至週五 09:00–12:00、14:00–20:00，週六 09:00–17:00",
            "handoff_message": "這個問題需要由醫護人員評估，我無法在這裡提供醫療建議。已通知診所，櫃台會在看診時間（{hours}）內與您聯絡。",
            "product_choices": "洗牙,牙齒美白,補牙,牙套諮詢",
            "greeting": "您好，這裡是晨光牙醫診所的行政助理。可以問我看診時間、自費價目、怎麼預約、初診要帶什麼。症狀或用藥的問題我無法回答，會轉給診所同仁。",
            "unit_hint": "1 位",
            "chips": "洗牙多少錢？|要怎麼預約？|牙齦流血怎麼辦？",
        },
        "faq": CLINIC_FAQ, "docs": CLINIC_DOCS,
        "kb": [("初診與費用須知", "visit.md", CLINIC_POLICY)],
        "csv": {},
    },
}


def _tea() -> dict:
    from . import seed as s
    return {"label": "茶舖（舊版示範）", "data": False, "guard": False,
            "settings": {**s.DEFAULT_SETTINGS, "greeting": "您好，歡迎來到青嵐茶舖！可以問我運費、付款、泡茶方式，或直接說「我想詢價」。",
                         "unit_hint": "2 罐、5 台斤", "chips": "運費怎麼算|怎麼泡烏龍|我想詢價|批發合作|找真人"},
            "faq": s.FAQ, "docs": s.DOCS,
            "kb": [("商品目錄（CSV）", "catalogue.csv", s.CATALOGUE_CSV), ("運送與退換貨政策", "policy.md", s.POLICY_MD),
                   ("沖泡與保存指南", "brewing.md", s.BREWING_MD)], "csv": {}}


def get(name: str) -> dict:
    return _tea() if name == "tea" else PROFILES[name]


NAMES = ["shop", "clinic", "tea"]


def active(db) -> str:
    name = db.get("profile")
    return name if name in NAMES else "shop"


def cfg(db) -> dict:
    return get(active(db))


def apply(db, name: str) -> None:
    """Replace branding, FAQ, docs and KB with the profile's seed (conversations/leads are kept)."""
    from . import datasource
    p = get(name)
    db.x("DELETE FROM faq")
    db.x("DELETE FROM docs")
    db.x("DELETE FROM kb_docs")  # chunks cascade
    for k, v in p["settings"].items():
        db.set(k, v)
    for q, a, c in p["faq"]:
        db.x("INSERT INTO faq(question,answer,category) VALUES(?,?,?)", (q, a, c))
    for t, b in p["docs"]:
        db.x("INSERT INTO docs(title,body) VALUES(?,?)", (t, b))
    for title, fname, body in p["kb"]:
        kb.add_doc(db, title, fname, body.encode())
    folder = datasource.data_dir(db, name)
    for fname, body in p["csv"].items():
        if not (folder / fname).exists():  # never overwrite the owner's own sheet
            folder.mkdir(parents=True, exist_ok=True)
            (folder / fname).write_text(body, encoding="utf-8")
    db.set("profile", name)
    db.touch()


def initial_name(db) -> str:
    n = env("SHOP_PROFILE", "shop")
    return n if n in NAMES else "shop"
