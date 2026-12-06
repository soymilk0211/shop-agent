import csv
import hashlib
import hmac
import io
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import agent, chatwoot, datasource, kb, llm, pipeline, profiles, unanswered
from .channels import (CHANNELS, parse_line, parse_telegram, safe_send, verify_line_signature,
                       verify_telegram_secret)
from .config import env, load_dotenv, local_day_bounds
from .db import DB
from .retrieval import get_index
from .seed import seed

BASE = Path(__file__).parent
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
SESSION_TTL = 8 * 3600
CHAT_LIMIT = (30, 60)          # web chat messages per client address per minute (CHAT_RATE_PER_MIN overrides the count)
DEMO_CHAT_CEILING = (300, 60)  # public demo only: all visitors together, so the host cannot be used as a free chat service
DEMO_SWITCH_LIMIT = (10, 60)   # public demo only: profile switches per address per minute
DEMO_KEEP_SECONDS = 6 * 3600   # public demo only: visitor conversations and leads are deleted after this long
REPO_URL = "https://github.com/soymilk0211/shop-agent"
CHAT_BODY_MAX = 16 * 1024      # bytes accepted by /api/chat
REQUEST_MAX = 4 * 1024 * 1024  # hard cap for any request with a Content-Length (uploads are limited to 2 MB elsewhere)
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "connect-src 'self'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'; object-src 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def _throttle(store: dict, key: str, limit: tuple[int, int]) -> bool:
    """True when `key` is over limit[0] hits within limit[1] seconds; records the hit otherwise."""
    now = time.time()
    recent = [t for t in store.get(key, []) if t > now - limit[1]]
    if len(recent) >= limit[0]:
        store[key] = recent
        return True
    store[key] = recent + [now]
    if len(store) > 5000:  # keep the table bounded under address-rotation floods
        for k in [k for k, v in store.items() if not v or v[-1] < now - limit[1]]:
            store.pop(k, None)
    return False


class NeedLogin(Exception):
    pass


def with_sources(r: agent.Reply) -> str:
    """Plain-text channels (Telegram/LINE): the [n] markers in the text, then a numbered source list."""
    return r.text + ("\n\n" + "\n".join(f"[{i}] {s['title']}" for i, s in enumerate(r.sources, 1)) if r.sources else "")


def create_app(db_path: str | None = None) -> FastAPI:
    load_dotenv()
    db = DB(db_path or env("SHOP_DB", "./data/shop.db"))
    seed(db)
    app = FastAPI(title="shop-agent", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db = db
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
    tpl = Jinja2Templates(directory=BASE / "templates")
    from .config import localtime as _lt
    tpl.env.filters["lt"] = _lt
    tpl.env.filters["intent_zh"] = lambda x: {"quote": "詢價", "wholesale": "批發", "order_status": "查訂單", "complaint": "客訴", "restock": "補貨通知", "stock": "問庫存", "human": "要真人", "faq": "一般問題", "medical": "醫療問題", "lead": "留資"}.get(x or "", x or "")
    fails: dict[str, list[float]] = {}
    inq_hits: dict[str, list[float]] = {}
    chat_hits: dict[str, list[float]] = {}
    switch_hits: dict[str, list[float]] = {}
    public_demo = env("PUBLIC_DEMO").lower() in ("1", "true", "yes")
    chat_limit = (int(env("CHAT_RATE_PER_MIN") or CHAT_LIMIT[0]), CHAT_LIMIT[1])
    purge_state = {"last": 0.0}
    if public_demo:
        db.set("auto_csv", "0")  # no growing CSV file on a throw-away host

    if not db.get("secret"):
        db.set("secret", env("SECRET_KEY") or secrets.token_hex(32))
    secret = (env("SECRET_KEY") or db.get("secret")).encode()

    def purge_demo() -> None:
        """Public demo only, at most every 10 minutes: drop visitor data older than DEMO_KEEP_SECONDS (disk stays small, nothing lingers)."""
        now = time.time()
        if now - purge_state["last"] < 600:
            return
        purge_state["last"] = now
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now - DEMO_KEEP_SECONDS))
        for sql in ("DELETE FROM conversations WHERE updated < ?", "DELETE FROM leads WHERE created < ?", "DELETE FROM outbox WHERE created < ?",
                    "DELETE FROM pipeline_runs WHERE created < ?", "DELETE FROM unanswered WHERE created < ?"):
            db.x(sql, (cutoff,))

    def admin_password() -> str | None:
        # "demo" is a convenience default for DEMO MODE only; once a key is configured a real password is required.
        # A public demo never has the default password: the back office stays closed unless the owner sets ADMIN_PASSWORD.
        if public_demo:
            return env("ADMIN_PASSWORD") or None
        return env("ADMIN_PASSWORD") or (None if llm.llm_config(db) else "demo")

    if admin_password() == "demo":  # never true in a public demo
        import logging
        logging.getLogger("shop_agent").warning("Demo mode: admin password is 'demo' and anyone can switch demo profiles. "
                                                "Set ADMIN_PASSWORD (or an LLM key) before exposing this server.")

    def sign(exp: int) -> str:
        # the epoch is bumped on logout, which invalidates every outstanding admin cookie (single-owner tool)
        epoch = db.get("session_epoch") or "0"
        return f"{exp}.{hmac.new(secret, f'{exp}:{epoch}'.encode(), hashlib.sha256).hexdigest()}"

    def logged_in(request: Request) -> bool:
        tok = request.cookies.get("admin", "")
        exp, _, _sig = tok.partition(".")
        return (exp.isascii() and exp.isdigit() and int(exp) > time.time()
                and hmac.compare_digest(sign(int(exp)).encode(), tok.encode()))

    def require_admin(request: Request):
        if not logged_in(request):
            raise NeedLogin

    admin = Depends(require_admin)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            if int(request.headers.get("content-length") or 0) > REQUEST_MAX:
                return PlainTextResponse("payload too large", 413)
        except ValueError:
            return PlainTextResponse("bad request", 400)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            # CSRF defence in depth on top of SameSite=strict: a browser always sends Origin on cross-site POSTs.
            origin = request.headers.get("origin")
            if origin is not None:
                allowed = {request.headers.get("host", ""), urlparse(env("PUBLIC_URL")).netloc}
                if urlparse(origin).netloc not in allowed - {""}:
                    return PlainTextResponse("cross-origin request blocked", 403)
        resp = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp

    @app.exception_handler(NeedLogin)
    async def _need_login(request, exc):
        return RedirectResponse("/admin/login", 303)

    def page(request, name, **ctx):
        p = profiles.cfg(db)
        ctx.update(shop=db.get("shop_name"), shop_en=db.get("shop_name_en"), path=request.url.path, profile=profiles.active(db),
                   profile_data=p["data"], greeting=db.get("greeting"), chips=[c for c in db.get("chips").split("|") if c],
                   can_switch=admin_password() == "demo" or public_demo or logged_in(request), public_demo=public_demo, repo_url=REPO_URL, switchable=["shop", "clinic"], pnames={n: profiles.get(n)["label"] for n in profiles.NAMES})
        return tpl.TemplateResponse(request, name, ctx)

    SWATCH = {"米白": "#e9e1cf", "白": "#f4f1ea", "黑": "#2b2a27", "灰": "#9a9892", "駝": "#b58d62", "卡其": "#c2ad82"}

    def catalog():
        """Landing-page product list read from the shop's own inventory table."""
        try:
            rows = datasource.get(db).table("inventory").rows
        except datasource.DataError:
            return []
        out: dict[str, dict] = {}
        for r in rows:
            c = out.setdefault(r["name"], {"name": r["name"], "sku": r["sku"], "variants": [], "price": None, "note": "", "stock": 0, "restock": ""})
            try:
                st = int(float(r["stock"]))
            except ValueError:
                st = 0
            c["variants"].append({"label": r["variant"], "stock": st, "sw": next((h for k, h in SWATCH.items() if r["variant"].startswith(k)), "")})
            c["stock"] += st
            if st <= 0 and r["restock_date"] and (not c["restock"] or r["restock_date"] < c["restock"]):
                c["restock"] = r["restock_date"]
            if r["note"] and not (st > 0 and "補貨" in r["note"]):  # a variant's restock note must not label an in-stock variant
                c["note"] = c["note"] or r["note"]
            if r["price"].isdigit():
                c["price"] = min(c["price"] or 10**9, int(r["price"]))
        for c in out.values():
            if c["stock"] > 0 and "補貨" in c["note"]:
                c["note"] = ""
            c["restock_md"] = c["restock"][5:].replace("-", "/") if c["stock"] <= 0 and c["restock"] else ""
            c["grp"] = c["sku"][:2]
            c["multi"] = len({v["label"] for v in c["variants"]}) > 1
        return list(out.values())

    # ---------- public ----------
    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return page(request, f"index_{profiles.active(db)}.html", hours=db.get("business_hours"), demo=admin_password() == "demo",
                    faqs=db.q("SELECT * FROM faq ORDER BY id LIMIT 4"), catalog=catalog() if profiles.cfg(db)["data"] else [])

    @app.post("/demo/profile")
    def demo_profile(request: Request, name: str = Form("")):
        """Prospects can flip between the shop and clinic demos; outside demo mode only the admin may."""
        if admin_password() != "demo" and not public_demo and not logged_in(request):
            raise HTTPException(403)
        if public_demo and _throttle(switch_hits, request.client.host if request.client else "?", DEMO_SWITCH_LIMIT):
            raise HTTPException(429, "too many requests")
        if name not in ("shop", "clinic"):
            raise HTTPException(400)
        if name != profiles.active(db):
            profiles.apply(db, name)
        return RedirectResponse("/", 303)

    @app.get("/chat", response_class=HTMLResponse)
    def chat_page(request: Request):
        return page(request, "chat.html")

    @app.post("/api/chat")
    async def api_chat(request: Request):
        ip = request.client.host if request.client else "?"
        if _throttle(chat_hits, ip, chat_limit) or (public_demo and _throttle(chat_hits, "*", DEMO_CHAT_CEILING)):
            raise HTTPException(429, "too many requests")
        if public_demo:
            purge_demo()
        raw = b""
        async for chunk in request.stream():  # never buffer more than the cap, whatever Content-Length claims
            raw += chunk
            if len(raw) > CHAT_BODY_MAX:
                raise HTTPException(413, "message too large")
        try:
            data = json.loads(raw)
            sid, msg = str(data["session"]), str(data["message"]).strip()
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, "bad request")
        if not SESSION_RE.match(sid) or not msg:
            raise HTTPException(400, "bad request")
        r = agent.handle(db, "web", sid, msg, client_ip=ip)
        if r is None:
            return {"reply": None, "human": True}
        return {"reply": r.text, "sources": r.sources, "chips": r.chips, "handoff": r.handoff}

    @app.get("/api/chat/{sid}/messages")
    def api_poll(sid: str, after: int = 0):
        """Lets the web widget pick up admin (human) replies."""
        if not SESSION_RE.match(sid):
            raise HTTPException(400, "bad request")
        rows = db.q("""SELECT m.id,m.role,m.text FROM messages m JOIN conversations c ON c.id=m.conv_id
                       WHERE c.channel='web' AND c.external_id=? AND m.id>? AND m.role='human' ORDER BY m.id""", (sid, after))
        return {"messages": rows}

    @app.get("/inquiry", response_class=HTMLResponse)
    def inquiry_form(request: Request):
        return page(request, "inquiry.html", error=None, done=False, v={}, cats=pipeline.CATS)

    @app.post("/inquiry", response_class=HTMLResponse)
    def inquiry_submit(request: Request, name: str = Form(""), contact: str = Form(""), category: str = Form(""),
                       message: str = Form(""), website: str = Form("")):
        ip = request.client.host if request.client else "?"
        recent = [t for t in inq_hits.get(ip, []) if t > time.time() - 600]
        v = {"name": name.strip()[:30], "contact": contact.strip(), "category": category, "message": message.strip()[:agent.MAX_LEN]}
        c = agent.normalize_contact(v["contact"])
        err = ("送出次數過多，請稍後再試。" if len(recent) >= 5 else "請填寫稱呼與訊息內容。" if not (v["name"] and v["message"])
               else "聯絡方式格式不正確：請填手機、Email 或 LINE ID（如 LINE: myid）。" if not c else None)
        if website:  # honeypot: bots fill hidden fields; pretend success
            return page(request, "inquiry.html", error=None, done=True, v={}, cats=pipeline.CATS)
        if err:
            return page(request, "inquiry.html", error=err, done=False, v=v, cats=pipeline.CATS)
        inq_hits[ip] = recent + [time.time()]
        conv = agent.get_conversation(db, "form", secrets.token_hex(8))
        agent.add_message(db, conv["id"], "user", v["message"])
        db.x("UPDATE conversations SET needs_human=1 WHERE id=?", (conv["id"],))
        hint = {"詢價": "quote", "批發": "wholesale", "訂單問題": "order_status", "客訴": "complaint"}.get(v["category"])
        pipeline.execute(db, {"source": "form", "conv_id": conv["id"], "message": v["message"], "name": v["name"], "contact": c, "hint": hint})
        try:
            chatwoot.sync(db, conv["id"], handoff=True)
        except Exception:  # noqa: BLE001 - optional integration must not fail the form
            pass
        return page(request, "inquiry.html", error=None, done=True, v={}, cats=pipeline.CATS)

    @app.get("/healthz")
    def healthz():
        return PlainTextResponse("ok")

    # ---------- channels ----------
    @app.post("/webhook/telegram")
    async def wh_telegram(request: Request):
        if not CHANNELS["telegram"].enabled():
            raise HTTPException(404)
        if not verify_telegram_secret(env("TELEGRAM_WEBHOOK_SECRET"), request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")):
            raise HTTPException(403, "bad secret")
        p = parse_telegram(await request.json())
        if p:
            r = agent.handle(db, "telegram", *p)
            if r:
                safe_send("telegram", p[0], with_sources(r), r.chips)
        return {"ok": True}

    @app.post("/webhook/line")
    async def wh_line(request: Request):
        if not CHANNELS["line"].enabled():
            raise HTTPException(404)
        body = await request.body()
        if not verify_line_signature(env("LINE_CHANNEL_SECRET"), body, request.headers.get("X-Line-Signature", "")):
            raise HTTPException(403, "bad signature")
        for uid, text, token in parse_line(json.loads(body)):
            r = agent.handle(db, "line", uid, text)
            if r:
                safe_send("line", uid, with_sources(r), r.chips, reply_token=token)
        return {"ok": True}

    @app.post("/webhook/chatwoot")
    async def wh_chatwoot(request: Request, token: str = ""):
        if not chatwoot.enabled():
            raise HTTPException(404)
        if not chatwoot.token_ok(token):
            raise HTTPException(403, "bad token")
        payload = await request.json()
        cid = chatwoot.incoming(db, payload)
        if cid:
            text = payload["content"].strip()[:agent.MAX_LEN]
            c = db.one("SELECT * FROM conversations WHERE id=?", (cid,))
            agent.add_message(db, cid, "human", text)
            db.x("UPDATE conversations SET human_taken_over=1, needs_human=1 WHERE id=?", (cid,))
            safe_send(c["channel"], c["external_id"], text)  # web customers receive it via polling
        return {"ok": True}

    # ---------- admin ----------
    @app.get("/admin/login", response_class=HTMLResponse)
    def login_form(request: Request):
        return page(request, "admin/login.html", error=None, demo=admin_password() == "demo", disabled=admin_password() is None, public_demo=public_demo, repo_url=REPO_URL)

    @app.post("/admin/login")
    def login(request: Request, password: str = Form("")):
        ip = request.client.host if request.client else "?"
        recent = [t for t in fails.get(ip, []) if t > time.time() - 300]
        pw = admin_password()
        if len(recent) >= 5:
            err = "嘗試次數過多，請 5 分鐘後再試。"
        elif pw and hmac.compare_digest(password.encode(), pw.encode()):
            resp = RedirectResponse("/admin", 303)
            resp.set_cookie("admin", sign(int(time.time()) + SESSION_TTL), httponly=True, samesite="strict", max_age=SESSION_TTL,
                            secure=request.url.scheme == "https" or env("PUBLIC_URL").startswith("https://"))
            return resp
        else:
            fails[ip] = recent + [time.time()]
            err = "密碼不正確。" if pw else "尚未設定 ADMIN_PASSWORD，後台已停用。"
        return page(request, "admin/login.html", error=err, demo=pw == "demo", disabled=pw is None, public_demo=public_demo, repo_url=REPO_URL)

    @app.post("/admin/logout")
    def logout(request: Request):
        if logged_in(request):  # a stateless cookie cannot be deleted server-side, so rotate the signing epoch
            db.set("session_epoch", str(int(db.get("session_epoch") or 0) + 1))
        resp = RedirectResponse("/admin/login", 303)
        resp.delete_cookie("admin")
        return resp

    @app.get("/admin", response_class=HTMLResponse, dependencies=[admin])
    def dashboard(request: Request):
        n = lambda sql, *a: db.one(sql, a)["n"]
        t0, t1 = local_day_bounds()
        stats = {
            "conversations": n("SELECT COUNT(*) n FROM conversations"),
            "needs_human": n("SELECT COUNT(*) n FROM conversations WHERE needs_human=1"),
            "leads": n("SELECT COUNT(*) n FROM leads"),
            "messages_today": n("SELECT COUNT(*) n FROM messages WHERE created >= ? AND created < ?", t0, t1),
            "faq": n("SELECT COUNT(*) n FROM faq"),
            "convs_today": n("SELECT COUNT(*) n FROM conversations WHERE created >= ? AND created < ?", t0, t1),
            "handoffs_today": n("SELECT COUNT(*) n FROM outbox WHERE subject LIKE '【需要真人】%' AND created >= ? AND created < ?", t0, t1),
            "leads_today": n("SELECT COUNT(*) n FROM leads WHERE created >= ? AND created < ?", t0, t1),
            "runs": n("SELECT COUNT(*) n FROM pipeline_runs"),
            "unanswered": unanswered.open_count(db),
        }
        top = db.q("SELECT text, COUNT(*) n FROM messages WHERE role='user' GROUP BY text ORDER BY n DESC, MAX(id) DESC LIMIT 5")
        recent = db.q("""SELECT c.*, (SELECT text FROM messages WHERE conv_id=c.id ORDER BY id DESC LIMIT 1) last
                         FROM conversations c ORDER BY updated DESC LIMIT 6""")
        cfg = llm.llm_config(db)
        return page(request, "admin/dashboard.html", stats=stats, recent=recent, top=top, mode=f"{cfg['provider']} · {cfg['model']}" if cfg else "展示模式（規則＋檢索）",
                    channels={k: c.enabled() for k, c in CHANNELS.items() if k != "whatsapp"})

    def crud(table: str, fields: list[str], title: str):
        @app.get(f"/admin/{table}", response_class=HTMLResponse, dependencies=[admin], name=f"{table}_list")
        def lst(request: Request):
            return page(request, f"admin/{table}.html", rows=db.q(f"SELECT * FROM {table} ORDER BY id"), item=None)

        @app.get(f"/admin/{table}/{{rid}}", response_class=HTMLResponse, dependencies=[admin], name=f"{table}_edit")
        def edit(request: Request, rid: str):
            item = None if rid == "new" else db.one(f"SELECT * FROM {table} WHERE id=?", (rid,))
            if rid != "new" and not item:
                raise HTTPException(404)
            return page(request, f"admin/{table}.html", rows=db.q(f"SELECT * FROM {table} ORDER BY id"),
                        item=item or {"id": "new", **{f: request.query_params.get(f, "") for f in fields}})  # ?question=… pre-fills

        @app.post(f"/admin/{table}/{{rid}}", dependencies=[admin], name=f"{table}_save")
        async def save(request: Request, rid: str):
            form = await request.form()
            vals = [str(form.get(f, "")).strip() for f in fields]
            if not all(vals[: 2]):
                raise HTTPException(400, "missing fields")
            if rid == "new":
                db.x(f"INSERT INTO {table}({','.join(fields)}) VALUES({','.join('?' * len(fields))})", vals)
            else:
                db.x(f"UPDATE {table} SET {','.join(f + '=?' for f in fields)} WHERE id=?", (*vals, rid))
            db.touch()
            return RedirectResponse(f"/admin/{table}", 303)

        @app.post(f"/admin/{table}/{{rid}}/delete", dependencies=[admin], name=f"{table}_delete")
        def delete(rid: int):
            db.x(f"DELETE FROM {table} WHERE id=?", (rid,))
            db.touch()
            return RedirectResponse(f"/admin/{table}", 303)

    crud("faq", ["question", "answer", "category"], "FAQ")
    crud("docs", ["title", "body"], "docs")

    @app.get("/admin/conversations", response_class=HTMLResponse, dependencies=[admin])
    def conversations(request: Request, flag: str = ""):
        where = "WHERE c.needs_human=1" if flag == "human" else ""
        rows = db.q(f"""SELECT c.*, (SELECT text FROM messages WHERE conv_id=c.id ORDER BY id DESC LIMIT 1) last,
                        (SELECT COUNT(*) FROM messages WHERE conv_id=c.id) n FROM conversations c {where} ORDER BY updated DESC""")
        return page(request, "admin/conversations.html", rows=rows, flag=flag)

    @app.get("/admin/conversations/{cid}", response_class=HTMLResponse, dependencies=[admin])
    def conversation(request: Request, cid: int):
        c = db.one("SELECT * FROM conversations WHERE id=?", (cid,))
        if not c:
            raise HTTPException(404)
        msgs = db.q("SELECT * FROM messages WHERE conv_id=? ORDER BY id", (cid,))
        for m in msgs:
            m["sources"] = [x for x in json.loads(m["sources"]) if isinstance(x, dict)]
        return page(request, "admin/conversation.html", c=c, msgs=msgs, leads=db.q("SELECT * FROM leads WHERE conv_id=?", (cid,)))

    @app.post("/admin/conversations/{cid}/reply", dependencies=[admin])
    def human_reply(cid: int, text: str = Form(...)):
        c = db.one("SELECT * FROM conversations WHERE id=?", (cid,))
        text = text.strip()[:agent.MAX_LEN]
        if not c or not text:
            raise HTTPException(400)
        agent.add_message(db, cid, "human", text)
        db.x("UPDATE conversations SET human_taken_over=1 WHERE id=?", (cid,))
        safe_send(c["channel"], c["external_id"], text)  # web customers receive it via polling
        return RedirectResponse(f"/admin/conversations/{cid}", 303)

    @app.post("/admin/conversations/{cid}/release", dependencies=[admin])
    def release(cid: int):
        db.x("UPDATE conversations SET human_taken_over=0, needs_human=0 WHERE id=?", (cid,))
        return RedirectResponse(f"/admin/conversations/{cid}", 303)

    @app.get("/admin/leads", response_class=HTMLResponse, dependencies=[admin])
    def leads(request: Request):
        return page(request, "admin/leads.html", rows=db.q("SELECT * FROM leads ORDER BY id DESC"))

    @app.get("/admin/leads.csv", dependencies=[admin])
    def leads_csv():
        cols = ["id", "created", "kind", "product", "quantity", "name", "contact", "contact_time"]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols)
        for r in db.q("SELECT * FROM leads ORDER BY id"):
            # prefix cells that spreadsheets would execute as formulas
            w.writerow([("'" + str(r[c])) if str(r[c]).startswith(("=", "+", "-", "@")) else r[c] for c in cols])
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=leads.csv"})

    @app.get("/admin/kb", response_class=HTMLResponse, dependencies=[admin])
    def kb_page(request: Request, q: str = "", error: str = ""):
        hits = [{"label": i["label"], "text": i["text"], "score": round(sc, 2), "conf": round(cf * 100)}
                for i, sc, cf in get_index(db).search(q, k=5)] if q.strip() else []
        return page(request, "admin/kb.html", docs=kb.list_docs(db), q=q, hits=hits, error=error)

    @app.post("/admin/kb/upload", dependencies=[admin])
    async def kb_upload(file: UploadFile | None = File(None), title: str = Form(""), text: str = Form("")):
        try:
            if file and file.filename:
                kb.add_doc(db, title, file.filename, await file.read(kb.MAX_BYTES + 1))
            elif text.strip():
                kb.add_pasted(db, title, text)
            else:
                raise kb.KBError("請選擇檔案或貼上文字")
        except kb.KBError as e:
            return RedirectResponse("/admin/kb?error=" + quote(str(e)), 303)
        return RedirectResponse("/admin/kb", 303)

    @app.post("/admin/kb/{did}/delete", dependencies=[admin])
    def kb_delete(did: int):
        kb.delete_doc(db, did)
        return RedirectResponse("/admin/kb", 303)

    def sheet_path():
        return pipeline.CsvSheetSink(db).path

    @app.get("/admin/automation", response_class=HTMLResponse, dependencies=[admin])
    def automation(request: Request, saved: int = 0):
        runs = db.q("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT 50")
        for r in runs:
            r["steps"] = json.loads(r["steps"])
        p = sheet_path()
        rows = list(csv.reader(p.open(encoding="utf-8-sig"))) if p.exists() else []
        return page(request, "admin/automation.html", runs=runs, sheet=rows[:1] + rows[1:][-30:][::-1], comps=pipeline.components(db),
                    outbox=db.q("SELECT * FROM outbox ORDER BY id DESC LIMIT 30"), saved=saved,
                    cw=chatwoot.enabled(), mirror=db.get("chatwoot_mirror_all") == "1")

    @app.post("/admin/automation", dependencies=[admin])
    async def automation_save(request: Request):
        form = await request.form()
        for c in pipeline.components(db):
            db.set(f"auto_{c['name']}", "1" if form.get(f"auto_{c['name']}") else "0")
        db.set("chatwoot_mirror_all", "1" if form.get("chatwoot_mirror_all") else "0")
        return RedirectResponse("/admin/automation?saved=1", 303)

    @app.get("/admin/automation/sheet.csv", dependencies=[admin])
    def sheet_download():
        p = sheet_path()
        return Response(p.read_bytes() if p.exists() else "\ufeff".encode() + ",".join(pipeline.COLS).encode() + b"\n",
                        media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=leads-sheet.csv"})

    @app.get("/admin/unanswered", response_class=HTMLResponse, dependencies=[admin])
    def unanswered_page(request: Request):
        return page(request, "admin/unanswered.html", groups=unanswered.groups(db))

    @app.get("/admin/unanswered/export.{fmt}", dependencies=[admin])
    def unanswered_export(fmt: str):
        if fmt not in ("csv", "md"):
            raise HTTPException(404)
        body, mime = unanswered.export(db, fmt, db.get("shop_name"))
        return Response(body, media_type=mime, headers={"Content-Disposition": f"attachment; filename=weekly-summary.{fmt}"})

    # ---------- the shop's own data tables ----------
    def data_view(request, error: str = "", saved: int = 0):
        src, tables, err = datasource.get(db), {}, {}
        for name in datasource.TABLES:
            try:
                tables[name] = src.table(name)
            except datasource.DataError as e:
                err[name] = str(e)
        return page(request, "admin/data.html", src=src, tables=tables, errors=err, ds=datasource.settings(db), error=error, saved=saved,
                    heads={k: v[1] for k, v in datasource.TABLES.items()})

    @app.get("/admin/data", response_class=HTMLResponse, dependencies=[admin])
    def data_page(request: Request, error: str = "", saved: int = 0):
        return data_view(request, error, saved)

    @app.post("/admin/data/upload", dependencies=[admin])
    async def data_upload(table: str = Form(""), file: UploadFile = File(...)):
        if table not in datasource.TABLES:
            raise HTTPException(400)
        raw = await file.read(kb.MAX_BYTES + 1)
        try:
            if len(raw) > kb.MAX_BYTES:
                raise datasource.DataError("file too large")
            datasource.parse_csv(table, raw)  # validate columns before replacing the live file
        except datasource.DataError as e:
            return RedirectResponse("/admin/data?error=" + quote(f"{table}.csv 無法使用：{e}"), 303)
        folder = datasource.data_dir(db, profiles.active(db))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{table}.csv").write_bytes(raw)
        return RedirectResponse("/admin/data?saved=1", 303)

    @app.post("/admin/data/source", dependencies=[admin])
    async def data_source(request: Request):
        form = await request.form()
        db.set("data_source", "gsheets" if form.get("source") == "gsheets" else "csv")
        sheet_id = str(form.get("data_sheet_id", "")).strip()
        if sheet_id and not re.fullmatch(r"[A-Za-z0-9_-]{10,100}", sheet_id):
            raise HTTPException(400, "bad sheet id")
        for k in ("data_sheet_id", "data_tab_inventory", "data_tab_orders"):
            db.set(k, str(form.get(k, "")).strip()[:100])
        return RedirectResponse("/admin/data?saved=1", 303)

    SETTING_FIELDS = ["shop_name", "shop_name_en", "persona", "business_hours", "handoff_message", "product_choices",
                      "llm_provider", "llm_base_url", "llm_model", "greeting"]

    @app.get("/admin/settings", response_class=HTMLResponse, dependencies=[admin])
    def settings(request: Request, saved: int = 0):
        eff = llm.effective(db)
        vals = {k: db.get(k) or eff.get(k[4:], "") for k in SETTING_FIELDS}
        return page(request, "admin/settings.html", v=vals, masked=llm.mask(eff["api_key"]), saved=saved, names=profiles.NAMES)

    def bad_base_url(u: str) -> bool:
        """The LLM base URL is requested server-side with the API key attached: allow http(s) only and never link-local
        addresses (cloud metadata). Private/localhost stay allowed because Ollama and self-hosted gateways need them."""
        p = urlparse(u)
        host = (p.hostname or "").lower()
        return (p.scheme not in ("http", "https") or not host or host.startswith("169.254.") or host.endswith(".internal")
                or host in ("metadata", "metadata.google.internal", "fd00:ec2::254"))

    @app.post("/admin/settings", dependencies=[admin])
    async def settings_save(request: Request):
        form = await request.form()
        if form.get("llm_base_url", "").strip() and bad_base_url(str(form["llm_base_url"]).strip()):
            raise HTTPException(400, "llm_base_url must be an http(s) URL")
        new = str(form.get("profile", ""))
        if new in profiles.NAMES and new != profiles.active(db):
            profiles.apply(db, new)  # replaces FAQ, docs and KB with the profile's seed; the posted fields below then win
            return RedirectResponse("/admin/settings?saved=1", 303)
        for k in SETTING_FIELDS:
            if k in form:
                db.set(k, str(form[k]).strip())
        key = str(form.get("llm_api_key", "")).strip()
        if key:  # blank keeps the stored key; the key is never rendered back
            db.set("llm_api_key", key)
        if form.get("clear_key"):
            db.set("llm_api_key", "")
        return RedirectResponse("/admin/settings?saved=1", 303)

    return app


def app_factory():
    return create_app()
