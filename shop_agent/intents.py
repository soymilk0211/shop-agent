import json
import re

from . import llm

ANGRY = r"很爛|太爛|不滿意|生氣|火大|失望|退錢|投訴|客訴|詐騙|很扯|太扯|離譜|氣死|等很久|等太久|等.{0,4}(禮拜|星期|週|周|天).{0,6}(沒|還沒)|!!!|！！！|complain|refund"

# Weighted cues per intent; the highest total wins. Weight 3 = strong, 2 = normal, 1 = weak.
CUES = {
    "human": [(5, r"真人|人工|客服人員|專人|(找|叫).{0,4}(老闆|店員|小編)|human|real person|轉接|\bagent\b|有人在嗎|找客服|客服在嗎|機器人|(跟|和).{0,3}(店員|人|老闆)(講|說|聊)|讓?人(來)?回(我|覆)")],
    "complaint": [(5, ANGRY + r"|抱怨|壞掉|破損|漏水|發霉|過期|寄錯|少寄|爛掉|瑕疵")],
    "order_status": [
        (3, r"訂單|單號|追蹤|物流|包裹|宅配|貨運|my order|order (status|number|id)|tracking|where is my"),
        (3, r"(寄|出貨|發貨|送|配送)(出|走|了|到)?(了)?(沒|嗎|吧)|寄出|寄了|出貨了|已出貨|有寄"),
        (5, r"(還)?沒(有)?(收到|到貨|收到貨)|收到(貨|東西|包裹)?(了)?(沒|嗎)|貨到了|到貨了(沒|嗎)|還沒到|還沒送|還沒寄|(怎麼|為什麼|為何)還沒|在路上|查(一下)?單|下單的.{0,4}(出|寄)|出了(嗎|沒)"),
        (3, r"(什麼|甚麼|啥|何)時(候)?(會|才)?(到|送|寄|出貨)|幾天(會|可以)?(到|寄|送)|多久(會|可以)?(到|寄|送|出貨)|送達|送到|到哪|超商.{0,3}取貨|取貨通知"),
        (3, r"我(買|訂|下單|點|網購)的|我的(東西|貨|包裹|訂單|商品|單)|(訂單|出貨|寄送|處理)?進度"),
    ],
    "stock": [
        (3, r"有貨|沒貨|缺貨|庫存|現貨|補貨|有沒有(賣|貨)|有賣嗎|賣完|售完|還有.{0,3}嗎|還剩|剩幾|剩下|有庫存|還有沒有|(再|重新)?進貨|買得到|能買|可以買(嗎|了嗎)|(款|色|個|種|號).{0,2}(有|還有)(嗎|沒)"),
        (2, r"尺寸|多少錢|價格|售價|價錢|幾元|多少$|怎麼賣|一[盒包罐個件組]多少"),
        (1, r"(?<!收)到貨"),
    ],
    "wholesale": [(4, r"批發|團購|尾牙|大量|盤商|餐廳|咖啡廳|咖啡店|民宿|企業|公司採購|經銷|wholesale|bulk")],
    "quote": [(3, r"詢價|報價|估價|訂做|客製|訂製|預購|quote"), (2, r"想買|想訂|要訂|下單(?!的)")],
    "faq": [(4, r"運費|郵資|免運|退貨|退換|退款|換貨|付款|刷卡|轉帳|貨到付款|營業|幾點|開店|休息|地址|門市|發票|保固|保存|效期|會員|可以(寄|送).{0,3}(國外|離島|海外)"), (2, r"優惠|折扣")],
}
CUES = {k: [(w, re.compile(p)) for w, p in v] for k, v in CUES.items()}
INTENTS = list(CUES)
LOW_CONF = 0.5


def detect_scored(text: str) -> tuple[str, float]:
    """(intent, confidence 0-1). No cue → ('faq', 0); a tie → low confidence, first-listed intent wins."""
    t = text.lower()
    scores = {k: sum(w for w, p in v if p.search(t)) for k, v in CUES.items()}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])  # stable: dict order breaks ties
    (top, s1), (_, s2) = ranked[0], ranked[1]
    if s1 == 0:
        return "faq", 0.0
    return top, round(min(1.0, (s1 - s2) / 3), 2) if s1 > s2 else 0.3


def detect(text: str) -> str:
    return detect_scored(text)[0]


_CACHE: dict[str, tuple[str, float]] = {}


def detect_llm(db, text: str) -> str:
    """Rules first; only a low-confidence result goes to one short LLM call. Any failure keeps the rule result."""
    intent, conf = detect_scored(text)
    cfg = llm.llm_config(db)
    if conf >= LOW_CONF or not cfg:
        return intent
    key = re.sub(r"[\s\W_]+", "", text.lower())[:200]
    if key not in _CACHE:
        system = ("你是小店客服的意圖分類器。只輸出 JSON：{\"intent\": ..., \"confidence\": 0-1}。intent 必須是其中之一："
                  + ", ".join(INTENTS) + "。stock=問有沒有貨/價格；order_status=問自己訂單的出貨/物流；human=要真人；complaint=生氣客訴；"
                  "wholesale=批發團購；quote=詢價訂做；faq=其他一般問題。")
        try:
            m = re.search(r"\{.*\}", llm.complete(cfg, system, [{"role": "user", "content": text[:300]}],
                                                  temperature=0, max_tokens=50, timeout=5.0), re.S)
            d = json.loads(m.group(0)) if m else {}
            c = float(d["confidence"])
            if d["intent"] not in INTENTS or not 0 <= c <= 1:
                raise ValueError
            _CACHE[key] = (d["intent"], c)
        except (llm.LLMError, ValueError, KeyError, TypeError):
            return intent  # not cached: a transient outage should not stick
        if len(_CACHE) > 500:
            _CACHE.pop(next(iter(_CACHE)))
    got, c = _CACHE[key]
    return got if c >= LOW_CONF else intent


# Clinic guardrail: symptoms, medication, diagnosis/treatment advice. Over-triggering is the safe failure.
MEDICAL = (r"症狀|不舒服|流血|出血|腫|痛|疼|發炎|化膿|膿|發燒|過敏|麻麻|酸軟|鬆動|搖晃|"
           r"藥|抗生素|消炎|劑量|副作用|診斷|"
           r"怎麼辦|該怎麼處理|要不要(拔|補|治療|看|做|吃)|需不需要|需要(拔|補|治療|根管)|該不該|嚴重嗎|會不會(變嚴重|惡化)|可以(吃|喝)")
URGENT = r"劇痛|很痛|痛到|腫脹|臉.{0,2}腫|呼吸|吞嚥|流血不止|大量出血|外傷|撞到|斷裂|發燒"


def mood(text: str) -> str:
    return "生氣" if re.search(ANGRY, text.lower()) else "一般"


def is_medical(text: str) -> bool:
    return bool(re.search(MEDICAL, text.lower()))


def is_urgent(text: str) -> bool:
    return bool(re.search(URGENT, text))
