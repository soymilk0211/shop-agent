import re

ANGRY = r"很爛|太爛|不滿意|生氣|火大|失望|退錢|投訴|客訴|詐騙|很扯|太扯|離譜|氣死|等很久|等太久|等.{0,4}(禮拜|星期|週|周|天).{0,6}(沒|還沒)|!!!|！！！|complain|refund"

# Order matters: first match wins.
RULES = [
    ("human", r"真人|人工|客服人員|專人|找.{0,3}老闆|human|agent|real person|轉接"),
    ("complaint", ANGRY + r"|抱怨|壞掉|破損|漏水|發霉|過期|寄錯|少寄"),
    ("order_status", r"(訂單|訂購|包裹|物流|出貨).{0,6}(進度|狀態|到哪|查|還沒|沒收到|編號|了沒|了嗎)|查.{0,3}訂單|我的訂單|order status|where is my order|tracking"),
    ("stock", r"有貨|沒貨|缺貨|庫存|現貨|補貨|到貨|還有.{0,3}嗎|還剩|剩幾|尺寸|多少錢|價格|售價|價錢|幾元"),
    ("wholesale", r"批發|團購|尾牙|大量|盤商|餐廳|咖啡廳|咖啡店|民宿|企業|公司採購|經銷|wholesale|bulk"),
    ("quote", r"詢價|報價|估價|訂做|客製|訂製|想買|想訂|要訂|下單|預購|quote|price quote"),
]

# Clinic guardrail: symptoms, medication, diagnosis/treatment advice. Over-triggering is the safe failure.
MEDICAL = (r"症狀|不舒服|流血|出血|腫|痛|疼|發炎|化膿|膿|發燒|過敏|麻麻|酸軟|鬆動|搖晃|"
           r"藥|抗生素|消炎|劑量|副作用|診斷|"
           r"怎麼辦|該怎麼處理|要不要(拔|補|治療|看|做|吃)|需不需要|需要(拔|補|治療|根管)|該不該|嚴重嗎|會不會(變嚴重|惡化)|可以(吃|喝)")
URGENT = r"劇痛|很痛|痛到|腫脹|臉.{0,2}腫|呼吸|吞嚥|流血不止|大量出血|外傷|撞到|斷裂|發燒"


def detect(text: str) -> str:
    t = text.lower()
    for name, pat in RULES:
        if re.search(pat, t):
            return name
    return "faq"


def mood(text: str) -> str:
    return "生氣" if re.search(ANGRY, text.lower()) else "一般"


def is_medical(text: str) -> bool:
    return bool(re.search(MEDICAL, text.lower()))


def is_urgent(text: str) -> bool:
    return bool(re.search(URGENT, text))
