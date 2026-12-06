# shop-agent · 會查你自己資料的 LINE AI 客服

**繁體中文** · [English](#english)

小店老闆最怕兩件事：半夜有人問「這個還有貨嗎？」沒人回，客人已經在別家下單；白天則被「我的訂單到哪了」淹沒櫃台。shop-agent 是可自行架設的 AI 客服，**直接讀店家自己的試算表（庫存、訂單）回答**，每個答案附出處，答不出來或客人生氣時轉給真人並通知老闆。

內建兩個虛構示範：LINE 小網拍「霧島小舖 Kirishima Select」（保養品＋簡單衣物）與自費牙醫「晨光牙醫診所（虛構）」行政助理。所有人名、電話、地址皆為假資料。

[![教學影片：點圖片開啟（4 分半、繁中字幕、7 MB）](docs/demo.gif)](docs/tutorial.mp4)

**教學影片（4 分半，繁中字幕、無配音）**：[docs/tutorial.mp4](docs/tutorial.mp4)（在 GitHub 上點開即可播放）。內容：客人問現貨、問出貨、生氣轉真人並通知老闆、後台設定、自動寫進試算表、診所模式、部署。

![查庫存](docs/screenshots/chat-stock.png)

## 解決什麼問題

- 半夜、假日沒人回「有貨嗎」，客人轉頭就去別家。
- 「我的訂單出貨了沒」占掉大半訊息，每次都要翻訂單表。
- 純問答機器人很快會被 LINE 官方的 AI 取代；店家真正需要的是**接上自己的資料**，並且在該找真人時確實找到人。

## 功能

- **查庫存**：模糊比對商品名與款式（「玫瑰精華還有貨嗎？」），缺貨時回覆補貨日並可留下聯絡方式（目前只記錄到名單與試算表，不會自動主動通知）；款式不明確時用快速按鈕請客人選
- **查訂單**：需訂單編號＋手機後四碼才會透露任何內容；查無結果一律回「查不到」（不洩漏訂單是否存在）；每個對話最多嘗試 5 次
- **附出處**：表格答案標示來源，例如「出處：庫存表 inventory.csv · 第 4 列（更新於 12/05 18:30）」或 Google 試算表分頁與列號；知識庫答案維持 [n] 引用
- **轉真人並通知老闆**：客人生氣（很爛、退錢、等很久、投訴…）、機器人答不出來、客人要求真人時，對話標記為待處理並通知老闆：「【需要真人】霧島小舖 · 客人 #1043 情緒：生氣 · 摘要：… · 開啟對話 →」
- **答不出來的問題**：後台把相近的提問合併計次，一鍵「加入 FAQ」，並可匯出每週摘要（Markdown／CSV）
- **知識庫（RAG）**：上傳 `.md/.txt/.csv/.pdf`，離線 BM25 檢索（中文雙字詞），回答附編號引用
- **自動寫進試算表**：詢價與補貨通知寫入 CSV 或 Google 試算表
- **診所行政模式**：只答時間、自費價目、預約、初診須知、停車與保險基本資訊；任何症狀、用藥、診斷、治療建議一律不回答（規則式偵測，**在任何 LLM 呼叫之前**），轉真人並通知櫃台，緊急時提示致電診所或撥 119
- **Chatwoot（選配）**：轉真人時鏡像到自架的開源客服系統
- 頻道：LINE（headline）、網頁聊天（無 LINE 也能試用）、Telegram；WhatsApp 預留介面
- 後台 `/admin`：總覽、資料表、答不出來的問題、對話（可真人回覆並接手）、詢價名單、FAQ、店家資料、知識庫、自動化、設定（含範本切換）

![訂單查詢](docs/screenshots/chat-order.png)
![轉真人](docs/screenshots/chat-handoff.png)
![資料表](docs/screenshots/admin-data.png)
![答不出來的問題](docs/screenshots/admin-unanswered.png)
![老闆收到的通知](docs/screenshots/owner-notification.png)
![診所護欄](docs/screenshots/clinic-guardrail.png)

## 快速開始

```bash
./run.sh          # 建立 venv、安裝、初始化示範資料、啟動 http://localhost:8000
```

或 Docker：

```bash
cp .env.example .env   # 可選
docker compose up
```

`make run` / `make test` 也可用（Makefile 有這兩個目標；沒有 make 時直接用 `./run.sh` 與 `.venv/bin/pytest -q`）。`PUBLIC_URL`（預設 `http://localhost:8000`）用於老闆通知裡的「開啟對話 →」連結；`TZ_DISPLAY`（預設 `Asia/Taipei`）決定後台時間顯示的時區。後台 `/admin`：展示模式預設密碼 `demo`；設定了金鑰後必須設定 `ADMIN_PASSWORD`，否則後台停用。首頁上方的「網拍店／診所」可切換示範範本（展示模式；正式環境只有登入的管理員能切換）。`SHOP_PROFILE=shop|clinic|tea` 決定第一次啟動的範本；之後在後台「設定」切換（會以範本的 FAQ、店家資料與知識庫取代現有內容，CSV 資料表不會被覆蓋）。


### 不用 API 金鑰就能試的問題（展示模式）

網拍店：「玫瑰精華還有貨嗎？」「積雪草面膜有貨嗎」（缺貨＋補貨日＋留下聯絡方式）「洗面乳還有嗎」（選款式）「亞麻襯衫 黑 M」「T恤有貨嗎」「我的訂單出貨了沒？」→ `KS-10231` → `0188`（已出貨＋物流單號）；`KS-10232 / 0245`（已付款待出貨）；`KS-10233 / 0377`（待付款）；「等一個禮拜了還沒收到，很扯」（轉真人＋通知老闆）；「運費怎麼算」「可以退貨嗎」「你們有賣咖啡豆嗎」（答不出來清單）。
診所：「洗牙多少錢？」「要怎麼預約？」「初診要帶什麼」「有停車位嗎」「牙齦流血怎麼辦？」「可以吃止痛藥嗎」（不回答，轉真人）。

## 連接你自己的資料表

資料放在 `data/<範本>/inventory.csv` 與 `orders.csv`（首次啟動寫入示範資料；檔案改了立即生效）。欄位固定：

- `inventory.csv`：`sku, name, variant, price, stock, restock_date, note`
- `orders.csv`：`order_id, customer_name, phone_last4, items, total, paid, status, shipped_at, carrier, tracking_no, updated_at`（status：待付款／已付款待出貨／已出貨／已送達／已取消）

後台「資料表」可看到兩張表、最後同步時間，並上傳 CSV 取代（欄位不符會被拒絕，不會蓋掉現有檔案）。

### 連接 Google 試算表

1. 準備兩個分頁，第一列為上述欄位名稱（可直接把 CSV 匯入 Google 試算表）。
2. 公開（任何知道連結者可檢視）的試算表：到 Google Cloud 建立 API 金鑰並啟用 Sheets API，`.env` 設 `DATA_SHEET_API_KEY`。私人試算表：建立服務帳戶，把試算表分享給它的 Email，設定 `GOOGLE_SERVICE_ACCOUNT_JSON`（需 `pip install google-auth requests`）。
3. 在後台「資料表」填入試算表 ID（網址 `/d/` 與 `/edit` 之間）與兩個分頁名稱，資料來源選「Google 試算表」；或用環境變數 `DATA_SOURCE=gsheets`、`DATA_SHEET_ID`、`DATA_SHEET_INVENTORY_TAB`、`DATA_SHEET_ORDERS_TAB`。

程式以 Sheets REST `values.get` 唯讀讀取；讀不到時不會拿舊資料回答，而是轉真人。

## 展示模式 vs 自備金鑰

| | 展示模式 | 自備金鑰 |
|---|---|---|
| 設定 | 不用 | `.env` 或後台「設定」 |
| 回答 | 最相符的 FAQ／資料段落原文 | LLM 依檢索資料改寫，附來源 |
| 庫存／訂單 | 規則查表，附出處 | 同左（工具以意圖預先路由，不交給模型決定，驗證無法被繞過） |
| 費用 | 無 | 依你的供應商計費（用的是店家自己的金鑰） |

**意圖判斷**：以加權關鍵線索評分（「我的東西寄出了嗎」「還沒收到貨」都會判成訂單查詢），不需金鑰。有設定金鑰時，只有信心低（沒線索或平手）的訊息才多一次極短的分類呼叫（5 秒逾時、temperature 0、依文字快取，失敗就沿用規則結果）；診所的醫療問題永遠不送模型。

`.env` 範例（見 `.env.example`）：`LLM_PROVIDER=openai|gemini`、`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`。Ollama 可用 `LLM_BASE_URL=http://localhost:11434/v1` 且不需金鑰。後台儲存的值優先於環境變數；金鑰只存在伺服器端，頁面只顯示遮罩。

## 線上展示站（公開示範模式）

想讓別人直接點開試用、又不想被拿去當免費聊天機器人或被亂動後台時，設 `PUBLIC_DEMO=1`：

- **永遠不呼叫任何 LLM**：即使環境裡有金鑰也一律走規則＋檢索，不會產生模型費用。
- **後台預設關閉**：沒有預設密碼；只有設定了 `ADMIN_PASSWORD` 才開放，否則登入頁會顯示「後台沒有開放」。
- **三層速率限制**：每個位址每分鐘 30 則（`CHAT_RATE_PER_MIN` 可調）、全站每分鐘 300 則上限、切換示範店家每位址每分鐘 10 次。
- **訪客資料自動清除**：對話、留單、通知與未答問題超過 6 小時就刪除；不寫 CSV。介面提醒訪客「請勿輸入真實個資」。

`render.yaml` 是給 [Render](https://render.com) 免費方案的 Blueprint（Docker，不需綁卡）：在 Render 選 New → Blueprint → 選這個 repo → Apply，約數分鐘後取得 `https://….onrender.com` 網址；若網址與 `render.yaml` 裡的 `PUBLIC_URL` 不同，請到環境變數改成實際網址。

公開示範的限制（請先知道）：

- 免費方案閒置 15 分鐘會休眠，下一位訪客第一次開啟要等約 1 分鐘；磁碟不保留，重啟後資料回到示範初始值。
- 所有訪客共用同一個資料庫與同一個示範店家（切換店家會影響同時在看的人，6 小時後清除）。
- Render 前面的代理讓每個位址的限額實際上較接近全站共用，所以預設調成 90 並另設全站上限；真實位址行為需上線後再驗證。
- Dockerfile 與 `render.yaml` 尚未在本機建置驗證（作者環境沒有 Docker）。

## 資料隱私

- 查訂單需要「訂單編號＋手機後四碼」都正確；錯誤與不存在回覆相同，不洩漏其他客人的資料。
- 診所模式下，症狀與用藥問題**不會**送到任何 LLM（含自動分類），只存在你自己的資料庫並通知櫃台。
- 自備金鑰時，客人訊息會送到你選的 LLM 供應商，費用與資料政策依該供應商。
- 示範資料全部虛構；請勿把真實客人資料放進公開的 repo 或截圖。
- 客人輸入的手機後四碼在存進對話紀錄前會遮成 `****`（訂單編號保留，方便店家查）。

## 上線前的安全檢查

- 正式環境務必設定 `ADMIN_PASSWORD`（或設定 LLM 金鑰，此時沒有密碼後台會停用）；展示模式的預設密碼 `demo` 只適合本機。`run.sh` 預設只綁 `127.0.0.1`，`docker-compose.yml` 也只對本機開 8000：請放在有 TLS 的反向代理後面，並把 `PUBLIC_URL` 設成 `https://…`（後台 cookie 會加上 `Secure`）。
- 反向代理需要傳遞正確的 `Host`，或把 `PUBLIC_URL` 設成對外網址；後台 POST 會檢查 `Origin`，跨站來源一律 403。
- 查訂單：同一個訂單編號 15 分鐘內答錯 5 次就鎖定並轉真人（不論開了幾個新對話），同一個來源位址 15 分鐘內最多答錯 15 次；網頁聊天每個位址每分鐘最多 30 則。
- 試算表資料來源只需要讀取權限：請用唯讀的服務帳戶或唯讀公開表。

## LINE 與費用

LINE 官方帳號的訊息有每月則數額度。本專案的設計：**回覆客人的訊息一律使用 Reply API（用 replyToken，不消耗每月推播額度）**；只有「通知老闆」與「後台真人回覆」這類主動訊息才使用 Push API，會計入額度。因此客人問再多，額度消耗的只有轉真人時的老闆通知。

## 連接 Telegram

1. 在 Telegram 找 `@BotFather` → `/newbot`，取得 token。
2. `.env` 設 `TELEGRAM_BOT_TOKEN` 與任意隨機字串 `TELEGRAM_WEBHOOK_SECRET`。
3. 有公開網址：
   ```bash
   curl "https://api.telegram.org/bot<TOKEN>/setWebhook" -d url=https://你的網域/webhook/telegram -d secret_token=<SECRET>
   ```
   本機沒有公開網址：`python -m shop_agent.telegram_polling`（會先移除 webhook）。

## 連接 LINE

1. 2024-09-04 起不能直接在 LINE Developers Console 建 Messaging API channel。請先註冊 LINE Business ID、建立 LINE 官方帳號，再到 LINE Official Account Manager →「設定」→ Messaging API 按「啟用」（會要你選 Provider，選定後不能更改）。
2. 到 LINE Developers Console 找到該 channel：Basic settings 取得 Channel secret，Messaging API 分頁發行 Channel access token，填入 `LINE_CHANNEL_SECRET`、`LINE_CHANNEL_ACCESS_TOKEN`。
3. Webhook URL 設為 `https://你的網域/webhook/line`（需 HTTPS），按 Verify，開啟「Use webhook」，並在 LINE Official Account Manager 關閉自動回應訊息與加入好友歡迎訊息。
4. 每個請求都會以 `X-Line-Signature`（HMAC-SHA256）驗證。

## 後台使用

- **資料表**：檢視庫存／訂單、資料來源與最後同步時間、上傳 CSV、Google 試算表設定
- **答不出來的問題**：相近提問合併計次、一鍵加入 FAQ、每週摘要匯出（.md／.csv）

- **總覽**：對話、待真人處理、詢價數量與頻道狀態。
- **常見問題／店家資料**：修改後立即生效；店家資料以空行分段，每段是一個可被引用的片段。
- **對話**：檢視逐字稿；在對話內回覆即「真人接手」，機器人在該對話停止回答，按「交還機器人」恢復。
- **詢價名單**：匯出 CSV（已防範試算表公式注入）。
- **設定**：供應商、模型、金鑰、語氣、營業時間、轉接訊息、詢價選項。

![admin](docs/screenshots/admin-dashboard.png)
![knowledge](docs/screenshots/admin-knowledge.png)
![automation](docs/screenshots/admin-automation.png)
![faq](docs/screenshots/admin-faq.png)
![conversations](docs/screenshots/admin-conversations.png)
![leads](docs/screenshots/admin-leads.png)

## 知識庫與引用

後台「知識庫」：上傳檔案或貼上文字即可。PDF 以純 Python 的 `pypdf` 抽文字（掃描圖片 PDF 無法辨識）；CSV 第一列為欄位名稱，每一列變成一個片段（例：`品名：…｜價格：…｜規格：…`）。刪除文件會一併刪除片段。API 回傳 `sources: [{title, snippet, doc_id, chunk}]`，聊天視窗把 `[n]` 顯示為小註腳。示範資料（FAQ、商品目錄 CSV、運送退換貨政策、沖泡指南）在第一次啟動時寫入。

## 自動化：試算表與通知

流程：**分類 → 寫入試算表 → 通知老闆**（客人留了 Email 時另寄自動回覆）。後台「自動化」可看每次執行的時間軸與步驟、試算表預覽（可下載）、通知紀錄，並切換各輸出。

| 項目 | 預設 | 啟用方式（環境變數） |
|---|---|---|
| CSV 試算表 | 開 | `SHEET_CSV_PATH`（預設與資料庫同資料夾的 `leads.csv`） |
| 通知紀錄（**沙盒**，不會真的寄出） | 開 | — |
| Google 試算表 | 關 | `GOOGLE_SHEETS_ID`、`GOOGLE_SERVICE_ACCOUNT_JSON`，並 `pip install google-auth requests` |
| Email（SMTP） | 關 | `SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASSWORD`、`OWNER_EMAIL` |
| Telegram | 關 | `TELEGRAM_BOT_TOKEN`、`OWNER_TELEGRAM_CHAT_ID` |
| LINE | 關 | `LINE_CHANNEL_ACCESS_TOKEN`、`OWNER_LINE_USER_ID` |
| Webhook | 關 | `NOTIFY_WEBHOOK_URL`（POST JSON：subject, body, run_id） |

**Google 試算表設定**：Google Cloud 建立專案並啟用 Sheets API → 建立服務帳戶並下載 JSON 金鑰 → 把試算表「共用」給服務帳戶的 email（編輯者）→ 設定上表兩個環境變數 → 後台「自動化」勾選。欄位依序為：time, source, name, contact, product, quantity, intent, category, urgency, summary, message。啟用的項目若缺環境變數會在後台標示「未設定」並被略過。

## 選用：Chatwoot（開源 Intercom）

1. 依 [Chatwoot 官方文件](https://www.chatwoot.com/docs/self-hosted) 自架（Docker Compose）。
2. 在 Chatwoot 建立 **API** 類型的 Inbox，取得 *Inbox identifier*；Webhook URL 設為 `https://你的網域/webhook/chatwoot?token=<CHATWOOT_WEBHOOK_TOKEN>`。
3. `.env` 設 `CHATWOOT_BASE_URL`、`CHATWOOT_INBOX_IDENTIFIER`、`CHATWOOT_WEBHOOK_TOKEN`。三項都設才會啟用（沒有 token 時 webhook 一律拒絕）。
4. 轉真人時建立聯絡人與對話並同步訊息；後台「自動化」可勾選「鏡像所有對話」。真人回覆（`message_created`、outgoing、非私人備註）會轉送回網頁／Telegram／LINE，並讓機器人停止回答該對話。網頁聊天以輪詢 `/api/chat/{session}/messages?after=` 收到真人回覆。

使用的是 Client API，不需要 agent token。


## 架構

```mermaid
flowchart LR
  C[客人] --> L[LINE 官方帳號]
  C --> W[網頁聊天 / Telegram]
  L -->|webhook 簽章驗證| API
  W --> API[FastAPI]
  API --> G{診所護欄：症狀 / 用藥？}
  G -->|是：不呼叫 LLM| H
  G -->|否| A[agent：意圖路由]
  A -->|庫存 / 訂單| T[tools：check_stock / order_status]
  T --> DS[DataSource：CSV 或 Google 試算表]
  A -->|其他問題| R[BM25：FAQ + 知識庫]
  R -->|有金鑰| P[OpenAI 相容 / Gemini]
  A -->|生氣 / 答不出來 / 要真人| H[轉真人]
  H --> PL[通知老闆：沙盒 / LINE push / Telegram / Email]
  H --> U[(答不出來的問題)]
  H -->|選配| CW[Chatwoot]
  A --> DB[(SQLite)]
  API -->|Reply API 回覆客人| L
```

## 專案結構

```
shop_agent/
  main.py        路由、後台、webhook
  agent.py       對話引擎：護欄、意圖路由、留單、訂單驗證流程
  profiles.py    範本：shop / clinic / tea（品牌、FAQ、知識庫、示範資料、護欄）
  datasource.py  CsvDataSource（修改即重讀）、GoogleSheetsDataSource（values.get）
  tools.py       check_stock、order_status
  unanswered.py  答不出來的問題：記錄、合併、每週摘要
  intents.py     意圖、生氣、醫療規則
  retrieval.py   BM25 檢索（FAQ、店家資料、知識庫片段）
  kb.py          知識庫：切片、CSV/PDF 匯入
  pipeline.py    自動化：分類、SheetSink、Notifier、老闆通知
  chatwoot.py    Chatwoot Client API 整合
  llm.py         OpenAI 相容 / Gemini
  channels.py    頻道抽象、Telegram、LINE、WhatsApp 樁
  telegram_polling.py
  db.py seed.py config.py
  templates/ static/
scripts/demo_reset.py   重設為示範初始狀態（錄影用）：python scripts/demo_reset.py [shop|clinic|tea]
tests/
```

## 測試

```bash
make test        # 或 .venv/bin/pytest -q；測試不連網（HTTP 皆以 mock）
python scripts/demo_reset.py   # 錄影前重設示範資料
```

涵蓋：庫存（有貨／缺貨／款式不明）、訂單驗證（正確／錯誤後四碼／不存在／次數上限）、出處含檔名與列號、Google 試算表請求格式、生氣訊息轉真人並通知、答不出來清單合併與加入 FAQ、診所症狀問題不會呼叫 LLM、診所行政問題附引用、範本切換，以及前兩階段的檢索、留單、頻道、自動化與 Chatwoot。

## 已知限制

- 診所偵測是規則式，寧可誤攔也不漏攔（例如「洗牙會痛嗎」也會轉真人）；診所範本沒有預約留單流程，預約說明走 FAQ。
- Google 試算表每則訊息讀取一次（未做快取）；流量大時請改用 CSV 或加快取。
- 庫存查詢是文字模糊比對，沒有同義詞表；商品別名請寫在 `name` 或 `note`。
- 單一行程、SQLite，適合小店流量；速率限制記在本機（網頁聊天為記憶體、查訂單為 SQLite），不是分散式；若前面有反向代理，請確認 uvicorn 看到的是客人的真實位址（`--forwarded-allow-ips`），否則所有人會共用同一個額度。

## 路線圖

- WhatsApp Cloud API（`WhatsAppChannel` 已預留）
- 向量嵌入檢索（可選）、補貨後自動主動通知（目前只留下名單）、多語系介面

授權：MIT © 2026 soymilk0211

---

<a name="english"></a>
# English

**shop-agent** is a self-hostable LINE-first customer-service agent that **reads the shop's own spreadsheets** (inventory and orders), cites the exact file and row for every answer, and hands off to a human, with an owner notification, when a customer is angry or the bot cannot answer. Two fictional demo profiles ship: a LINE skincare/clothing shop (Kirishima Select) and a self-pay dental clinic's admin assistant. All names, phones and addresses are fake. The UI is Traditional Chinese.

## Why

Small LINE shops lose customers who ask "is this in stock?" at midnight, and drown in "where is my order?" during the day. Pure Q&A bots will be commoditised by LINE's own AI; connecting the shop's data and escalating properly is what stays valuable.

## Features

- **Stock lookup** with fuzzy Chinese matching, variant disambiguation chips, restock date and a notify-me lead for sold-out items (the lead is only recorded; no automatic proactive message yet)
- **Order lookup** only after order id + phone last 4 match; wrong id and wrong digits give the identical "not found" reply; 5 attempts per conversation
- **Citations**: `出處：庫存表 inventory.csv · 第 4 列（更新於 12/05 18:30)` or the Google Sheet tab and row; knowledge-base answers keep `[n]` citations
- **Handoff + owner notification** on angry customers, "can't answer" and explicit human requests: `【需要真人】霧島小舖 · 客人 #1043 情緒：生氣 · 摘要：… · 開啟對話 →` (sandbox outbox by default; LINE push / Telegram / email / webhook when configured)
- **Unanswered-questions inbox**: similar questions grouped with counts, one-click "add to FAQ", weekly summary export (Markdown/CSV)
- **Clinic mode**: administrative answers only (hours, self-pay prices, booking, what to bring, parking, insurance basics). A rule-based detector runs before any retrieval or LLM call; symptom, medication, diagnosis or treatment questions are never answered, never sent to an LLM, and handed off with owner notification; urgent wording advises phoning the clinic or emergency services
- **Automation**: inquiries and restock leads (web chat, LINE/Telegram, the `/inquiry` form) go classify → append to a CSV or Google Sheet → notify the owner; admin → 自動化 shows each run
- Offline BM25 retrieval, knowledge base upload (md/txt/csv/pdf), optional Chatwoot mirroring, Telegram, LINE (HMAC-verified), WhatsApp stub
- Intent detection is weighted-cue scoring (no key needed). With a key, only low-confidence messages (no cue or a tie) get one short cached classification call (5 s timeout, temperature 0); any failure keeps the rule result, and clinic medical messages never go to the LLM
- Own-key LLM mode (OpenAI-compatible or Gemini). Stock and order tools are **pre-routed by intent** rather than left to the model, so verification cannot be skipped and other customers' rows never reach the model

## Quick start

```bash
./run.sh                      # venv + install + seed + http://localhost:8000
# or
docker compose up
```

Demo GIF: `docs/demo.gif` · 4.5-minute tutorial (Traditional Chinese subtitles, no voiceover): [`docs/tutorial.mp4`](docs/tutorial.mp4) (opens in GitHub's player).

Admin: `/admin` (demo password `demo` in demo mode; set `ADMIN_PASSWORD` once an LLM key is configured; the admin is disabled otherwise). `PUBLIC_URL` (default `http://localhost:8000`) sets the link in owner notifications. `make run` / `make test` exist in the Makefile. Switch demo profiles with the 網拍店 / 診所 switch in the demo-page header or in admin Settings. `SHOP_PROFILE=shop|clinic|tea` picks the profile on first run.

## Your own data

`data/<profile>/inventory.csv` (`sku,name,variant,price,stock,restock_date,note`) and `orders.csv` (`order_id,customer_name,phone_last4,items,total,paid,status,shipped_at,carrier,tracking_no,updated_at`) are re-read when they change. Admin → 資料表 shows both tables, the active source and last sync, and accepts CSV uploads (columns validated before replacing). For Google Sheets read-only access set `DATA_SOURCE=gsheets`, `DATA_SHEET_ID`, tab names, and either `DATA_SHEET_API_KEY` (public sheet) or a service account (`GOOGLE_SERVICE_ACCOUNT_JSON`). If the sheet cannot be read the bot hands off instead of answering from stale data.

## LINE quota

Replies to customer messages use the LINE **Reply API** (reply token), which does not consume the monthly push quota. Only owner notifications and admin replies use **Push**, which counts toward the quota.

## Privacy

Order details need id + last 4 digits. Clinic symptom/medication text is never sent to an LLM (including auto-classification). With your own key, customer messages go to your chosen provider and are billed to your account. Demo data is fictional.

## Telegram / LINE / Chatwoot

Telegram: BotFather token → `TELEGRAM_BOT_TOKEN` + `TELEGRAM_WEBHOOK_SECRET` → `setWebhook` with `secret_token`, or `python -m shop_agent.telegram_polling`. LINE: Messaging API channel → `LINE_CHANNEL_SECRET`, `LINE_CHANNEL_ACCESS_TOKEN`, webhook `https://YOUR_HOST/webhook/line`, disable auto-reply; set `OWNER_LINE_USER_ID` for owner push. Chatwoot: self-host, create an API inbox, set `CHATWOOT_BASE_URL`, `CHATWOOT_INBOX_IDENTIFIER`, `CHATWOOT_WEBHOOK_TOKEN`.

## Tests

`make test` (no network; HTTP is mocked).

## Limitations

Rule-based medical detection errs on the side of handing off. No booking flow in clinic mode. Google Sheets is read on every lookup (no cache). Single process + SQLite; rate limits are per process (in-memory for chat, SQLite for order lookups), not distributed.

## Roadmap

WhatsApp Cloud API adapter, proactive restock notifications, embeddings retrieval.

License: MIT © 2026 soymilk0211

---

教學影片配樂：Erik Satie《Gymnopédie No. 1》與《No. 3》，Wikimedia Commons 使用者 Teknopazzo 演奏錄音，CC0 1.0（[No. 1](https://commons.wikimedia.org/wiki/File:Gymnopedie_No._1..ogg)、[No. 3](https://commons.wikimedia.org/wiki/File:Gymnop%C3%A9die_no.3.ogg)）。影片無 AI 配音。 / Tutorial music: Satie, Gymnopédie No. 1 and No. 3, recordings by Teknopazzo on Wikimedia Commons, CC0 1.0.
