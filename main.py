import os, re, json, sqlite3, secrets, logging
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import requests
from cryptography.fernet import Fernet, InvalidToken
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, filters

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
FERNET_KEY = os.getenv("FERNET_KEY", "").strip()
DB_PATH = os.getenv("DB_PATH", "bot_data.sqlite3")
API_URL = "https://notpanel.com/api/v3"
SERVICE_ID = "2829"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("reaction-bot")

if not BOT_TOKEN:
    raise RuntimeError("Set BOT_TOKEN in environment variables.")
if not FERNET_KEY:
    raise RuntimeError("Set FERNET_KEY in environment variables. Generate with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"")
cipher = Fernet(FERNET_KEY.encode())

EMOJIS = ["👍","👎","❤️","🔥","🥰","👏","😁","🤔","🤯","😱","🤬","😢","🎉","🤩","🤮","💩","🙏","👌","🕊️","🤡","🥱","🥴","😍","🐳","❤️‍🔥","🌚","🌭","💯","🤣","⚡","🍌","🏆","💔","🤨","😐","🍓","🍾","💋","🖕","😈","😴","😭","🤓","👻","👨‍💻","👀","🎃","🙈","😇","😨","🤝","✍️","🤗","🫡","🎅","🎄","☃️","💅","🤪","🗿","🆒","💘","🙉","🦄","😘","💊","🙊","😎","👾","🤷‍♂️","🤷","🤷‍♀️","😡"]

def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
          user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
          api_key BLOB, blocked INTEGER DEFAULT 0, joined_at TEXT
        );
        CREATE TABLE IF NOT EXISTS orders(
          id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, order_id TEXT,
          request_id TEXT UNIQUE, link TEXT, quantity INTEGER, reactions TEXT,
          charge TEXT, currency TEXT, status TEXT, created_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
        """)

def user_touch(u):
    with db() as c:
        c.execute("""INSERT INTO users(user_id,username,first_name,joined_at)
        VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name""",
        (u.id, u.username or "", u.first_name or "", datetime.now(timezone.utc).isoformat()))

def is_admin(uid): return uid in ADMIN_IDS

def get_user(uid):
    with db() as c: return c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()

def get_key(uid):
    row = get_user(uid)
    if not row or not row["api_key"]: return None
    try: return cipher.decrypt(row["api_key"]).decode()
    except InvalidToken: return None

def save_key(uid, key):
    token = cipher.encrypt(key.encode())
    with db() as c: c.execute("UPDATE users SET api_key=? WHERE user_id=?", (token, uid))

def api(key, action, **params):
    data = {"key": key, "action": action, **params}
    r = requests.post(API_URL, data=data, timeout=25)
    r.raise_for_status()
    try: out = r.json()
    except ValueError: raise RuntimeError("NotPanel returned a non-JSON response.")
    if isinstance(out, dict) and out.get("error"):
        raise RuntimeError(f'{out.get("error")} [{out.get("error_code","API_ERROR")}]')
    return out

def valid_post_link(link):
    return bool(re.fullmatch(r"https://t\.me/[A-Za-z0-9_]{5,}/\d+", link.strip()))

def main_menu(uid):
    rows = [
      [InlineKeyboardButton("🛒 New Reaction Order", callback_data="new")],
      [InlineKeyboardButton("🔑 Set / Change API Key", callback_data="setkey"),
       InlineKeyboardButton("🗑 Remove API Key", callback_data="delkey")],
      [InlineKeyboardButton("💰 NotPanel Wallet Balance", callback_data="balance")],
      [InlineKeyboardButton("📦 My Orders", callback_data="orders"),
       InlineKeyboardButton("🔎 Check Order", callback_data="check")],
    ]
    if is_admin(uid): rows.append([InlineKeyboardButton("🛡 Admin Panel", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user; user_touch(u)
    row = get_user(u.id)
    if row and row["blocked"] and not is_admin(u.id):
        await update.message.reply_text("⛔ আপনার অ্যাকাউন্ট বন্ধ করা হয়েছে।")
        return
    await update.message.reply_text(
      "👋 Welcome to Telegram Reaction Bot!\n\n"
      "NotPanel #2829 দিয়ে public Telegram channel post-এ reactions order করুন।\n"
      "প্রতি order-এর টাকা আপনার নিজের NotPanel wallet থেকে কাটবে। Bot-এ কোনো credit/recharge নেই।",
      reply_markup=main_menu(u.id))

async def cancel(update, context):
    context.user_data.clear()
    await update.message.reply_text("Cancelled.", reply_markup=ReplyKeyboardRemove())
    await update.message.reply_text("Main menu:", reply_markup=main_menu(update.effective_user.id))

async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query; await q.answer()
    uid = q.from_user.id; user_touch(q.from_user)
    row = get_user(uid)
    if row and row["blocked"] and not is_admin(uid):
        await q.edit_message_text("⛔ Your account is blocked."); return
    data = q.data
    if data == "setkey":
        context.user_data["step"]="api_key"
        await q.message.reply_text("আপনার NotPanel API Key পাঠান। এটি encrypted অবস্থায় DB-তে থাকবে। নিরাপত্তার জন্য পাঠানোর পর নিজের chat থেকে key message delete করুন।\nCancel: /cancel")
    elif data == "delkey":
        with db() as c: c.execute("UPDATE users SET api_key=NULL WHERE user_id=?", (uid,))
        await q.edit_message_text("✅ API key removed.", reply_markup=main_menu(uid))
    elif data == "new":
        if not get_key(uid):
            await q.message.reply_text("আগে 🔑 Set API Key করুন।", reply_markup=main_menu(uid)); return
        context.user_data.clear(); context.user_data["step"]="link"
        await q.message.reply_text("Public channel post link পাঠান। উদাহরণ: https://t.me/channelname/123\nশুধু public post link সমর্থিত।")
    elif data == "balance":
        key=get_key(uid)
        if not key: await q.message.reply_text("আগে API Key সেট করুন।"); return
        try:
            b=api(key,"balance")
            await q.message.reply_text(f"💰 NotPanel balance: {b.get('balance','?')} {b.get('currency','')}" if isinstance(b,dict) else str(b))
        except Exception as e: await q.message.reply_text(f"API error: {e}")
    elif data == "orders":
        with db() as c: rows=c.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10",(uid,)).fetchall()
        if not rows: await q.message.reply_text("এখনও কোনো order নেই।"); return
        msg="📦 আপনার সর্বশেষ ১০টি order:\n\n"
        for o in rows: msg += f"#{o['order_id']} | {o['quantity']} | {o['status'] or 'Unknown'} | {o['created_at'][:10]}\n"
        await q.message.reply_text(msg)
    elif data == "check":
        context.user_data["step"]="check_order"
        await q.message.reply_text("NotPanel Order ID পাঠান:")
    elif data == "admin":
        if not is_admin(uid): return
        await q.message.reply_text("🛡 Admin Panel\n/stats — statistics\n/users — recent users\n/broadcast — broadcast message\n/block USER_ID\n/unblock USER_ID\n/orders — latest orders\n/botstatus — bot status\n/stopbot and /startbot")
    elif data == "confirm":
        await place_order(q, context)
    elif data == "abort":
        context.user_data.clear(); await q.message.reply_text("Order cancelled by you.")
    elif data.startswith("mode:"):
        context.user_data["mode"]=data.split(":",1)[1]
        if context.user_data["mode"]=="mix":
            context.user_data["step"]="emoji_mix"
            await q.message.reply_text("Emoji গুলো comma দিয়ে পাঠান (সর্বোচ্চ ১১টি)। উদাহরণ: 👍,❤️,🔥")
        else:
            context.user_data["step"]="emoji_exact"
            await q.message.reply_text("Exact format পাঠান: 👍:60,❤️:30,🔥:10 (প্রতিটি count কমপক্ষে 1; মোট 10–10000)")
    elif data == "speed:no":
        context.user_data["speed"]=0; await show_quote(q, context)
    elif data.startswith("speed:"):
        mins=int(data.split(":")[1]); context.user_data["speed"]=mins; await show_quote(q, context)

async def show_quote(q, context):
    d=context.user_data
    qty=int(d["quantity"]); reactions=d["reactions"]
    key=get_key(q.from_user.id)
    try:
        services=api(key,"services")
        svc=next((x for x in services if str(x.get("service"))==SERVICE_ID),None)
        if not svc: raise RuntimeError("Service #2829 আপনার API catalog-এ পাওয়া যায়নি।")
        rate=Decimal(str(svc.get("rate","0")))
        charge=(rate*Decimal(qty)/Decimal(1000)).quantize(Decimal("0.000001"))
        d["estimated_charge"]=str(charge); d["currency"]=svc.get("currency","")
        d["step"]="confirm"
        txt=(f"🧾 Order Summary\n\nService: #2829\nLink: {d['link']}\nQuantity: {qty}\nReactions: {reactions}\n"
             f"Speed: {d.get('speed',0)} minutes\nEstimated price: {charge} {d['currency']}\n\n"
             "Confirm করলে আপনার NotPanel wallet থেকে টাকা কাটা হবে।")
        await q.message.reply_text(txt, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Confirm & Place Order",callback_data="confirm"),
             InlineKeyboardButton("❌ Cancel",callback_data="abort")]]))
    except Exception as e: await q.message.reply_text(f"Price check failed: {e}")

async def place_order(q, context):
    d=context.user_data; uid=q.from_user.id
    if d.get("step")!="confirm": await q.message.reply_text("Order session expired. আবার শুরু করুন /start"); return
    key=get_key(uid)
    request_id="tg"+str(uid)+"-"+secrets.token_hex(8)
    params={"service":SERVICE_ID,"link":d["link"],"reactions":d["reactions"],"request_id":request_id}
    if ":" not in d["reactions"]: params["quantity"]=str(d["quantity"])
    if d.get("speed"): params["drip_feed_total_minutes"]=str(d["speed"])
    try:
        result=api(key,"add",**params)
        oid=str(result.get("order",""))
        if not oid: raise RuntimeError("API response-এ order ID নেই; NotPanel order_details দিয়ে request ID যাচাই করুন: "+request_id)
        with db() as c:
            c.execute("""INSERT INTO orders(user_id,order_id,request_id,link,quantity,reactions,charge,status,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",(uid,oid,request_id,d["link"],d["quantity"],d["reactions"],str(result.get("charge","")),result.get("status","Pending"),datetime.now(timezone.utc).isoformat()))
        await q.message.reply_text(f"✅ Order placed!\nOrder ID: {oid}\nCharge: {result.get('charge','?')} {result.get('currency','')}\nStatus: {result.get('status','Pending')}\n\nMy Orders থেকে status দেখুন।")
    except Exception as e: await q.message.reply_text(f"❌ Order failed/uncertain: {e}\nকোনো timeout হলে একই order বারবার দেবেন না; Admin-কে request ID দিন: {request_id}")
    context.user_data.clear()

async def text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid=update.effective_user.id; user_touch(update.effective_user)
    row=get_user(uid)
    if row and row["blocked"] and not is_admin(uid): return
    step=context.user_data.get("step"); value=update.message.text.strip()
    if not step: return
    if step=="api_key":
        if len(value)<12 or len(value)>300:
            await update.message.reply_text("API key format ঠিক মনে হচ্ছে না। আবার পাঠান বা /cancel।"); return
        save_key(uid,value)
        try:
            api(value,"balance")
            await update.message.reply_text("✅ API Key saved & verified. Key message নিজের chat থেকে delete করে দিন।", reply_markup=main_menu(uid))
            context.user_data.clear()
        except Exception as e:
            with db() as c: c.execute("UPDATE users SET api_key=NULL WHERE user_id=?",(uid,))
            await update.message.reply_text(f"❌ API key verification failed: {e}\nআবার চেষ্টা করুন।")
    elif step=="link":
        if not valid_post_link(value):
            await update.message.reply_text("Invalid link. এই format দিন: https://t.me/channelname/123"); return
        context.user_data["link"]=value; context.user_data["step"]="quantity"
        await update.message.reply_text("Quantity দিন (10 থেকে 10,000):")
    elif step=="quantity":
        if not value.isdigit() or not 10<=int(value)<=10000:
            await update.message.reply_text("Quantity 10–10,000 এর মধ্যে দিন।"); return
        context.user_data["quantity"]=int(value); context.user_data["step"]="mode"
        await update.message.reply_text("Reaction mode নির্বাচন করুন:", reply_markup=InlineKeyboardMarkup([
          [InlineKeyboardButton("🎲 Random Mix",callback_data="mode:mix"),
           InlineKeyboardButton("🎯 Exact Counts",callback_data="mode:exact")]]))
    elif step in ("emoji_mix","emoji_exact"):
        items=[x.strip() for x in value.split(",") if x.strip()]
        if not 1<=len(items)<=11:
            await update.message.reply_text("১–১১টি unique emoji দিন।"); return
        if step=="emoji_mix":
            if len(set(items))!=len(items) or any(x not in EMOJIS for x in items):
                await update.message.reply_text("Allowed emoji list থেকে ১–১১টি unique emoji comma দিয়ে দিন।"); return
            context.user_data["reactions"]=",".join(items)
        else:
            parsed=[]
            try:
                for item in items:
                    em,count=item.rsplit(":",1)
                    if em not in EMOJIS or not count.isdigit() or int(count)<1: raise ValueError()
                    parsed.append((em,int(count)))
                if len({e for e,_ in parsed}) != len(parsed): raise ValueError()
            except Exception:
                await update.message.reply_text("Format ভুল। উদাহরণ: 👍:60,❤️:30,🔥:10"); return
            total=sum(n for _,n in parsed)
            if not 10<=total<=10000:
                await update.message.reply_text("Exact counts-এর মোট 10–10,000 হতে হবে।"); return
            context.user_data["quantity"]=total
            context.user_data["reactions"]=",".join(f"{e}:{n}" for e,n in parsed)
        context.user_data["step"]="speed"
        await update.message.reply_text("Delivery speed? (0 = default, সর্বোচ্চ 48 ঘণ্টা)", reply_markup=InlineKeyboardMarkup([
          [InlineKeyboardButton("No speed / Default",callback_data="speed:no")],
          [InlineKeyboardButton("30 min",callback_data="speed:30"),InlineKeyboardButton("60 min",callback_data="speed:60")],
          [InlineKeyboardButton("120 min",callback_data="speed:120"),InlineKeyboardButton("24 hours",callback_data="speed:1440")]]))
    elif step=="check_order":
        if not value.isdigit(): await update.message.reply_text("শুধু numeric Order ID দিন।"); return
        key=get_key(uid)
        try:
            res=api(key,"status",order=value)
            if isinstance(res,list): res=res[0] if res else {}
            await update.message.reply_text(f"Order: {value}\nStatus: {res.get('status','?')}\nStart count: {res.get('start_count','?')}\nRemains: {res.get('remains','?')}\nCharge: {res.get('charge','?')} {res.get('currency','')}\nCan cancel: {res.get('can_cancel',res.get('cancel_available','?'))}")
        except Exception as e: await update.message.reply_text(f"Status error: {e}")
        context.user_data.clear()
    elif step=="broadcast" and is_admin(uid):
        with db() as c: users=c.execute("SELECT user_id FROM users WHERE blocked=0").fetchall()
        sent=0
        for item in users:
            try: await context.bot.send_message(item["user_id"],value); sent+=1
            except Exception: pass
        context.user_data.clear()
        await update.message.reply_text(f"Broadcast complete: {sent}/{len(users)} sent.")

async def place_order_callback(update, context):
    pass

async def stats(update, context):
    if not is_admin(update.effective_user.id): return
    with db() as c:
        u=c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        b=c.execute("SELECT COUNT(*) n FROM users WHERE blocked=1").fetchone()["n"]
        o=c.execute("SELECT COUNT(*) n FROM orders").fetchone()["n"]
    await update.message.reply_text(f"📊 Stats\nUsers: {u}\nBlocked: {b}\nOrders: {o}\nBot: {'ON' if not context.application.bot_data.get('paused') else 'OFF'}")

async def users_cmd(update, context):
    if not is_admin(update.effective_user.id): return
    with db() as c: rows=c.execute("SELECT user_id,username,first_name,blocked FROM users ORDER BY joined_at DESC LIMIT 25").fetchall()
    await update.message.reply_text("👥 Recent users:\n"+"\n".join(f"{r['user_id']} @{r['username']} {r['first_name']} {'BLOCKED' if r['blocked'] else ''}" for r in rows)[:4000])

async def admin_orders(update, context):
    if not is_admin(update.effective_user.id): return
    with db() as c: rows=c.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 20").fetchall()
    await update.message.reply_text("📦 Latest orders:\n"+"\n".join(f"#{r['order_id']} user:{r['user_id']} qty:{r['quantity']} {r['status']}" for r in rows) or "No orders.")

async def block_cmd(update, context, blocked):
    if not is_admin(update.effective_user.id): return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /block USER_ID"); return
    with db() as c: c.execute("UPDATE users SET blocked=? WHERE user_id=?",(1 if blocked else 0,int(context.args[0])))
    await update.message.reply_text("User updated.")

async def broadcast_cmd(update, context):
    if not is_admin(update.effective_user.id): return
    context.user_data["step"]="broadcast"
    await update.message.reply_text("Broadcast message পাঠান। Cancel করতে /cancel দিন।")

async def stopbot(update, context):
    if not is_admin(update.effective_user.id): return
    context.application.bot_data["paused"]=True
    await update.message.reply_text("Bot paused for users. Admin commands remain available.")

async def startbot(update, context):
    if not is_admin(update.effective_user.id): return
    context.application.bot_data["paused"]=False
    await update.message.reply_text("Bot resumed.")

async def guard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.application.bot_data.get("paused") and not is_admin(update.effective_user.id):
        if update.message: await update.message.reply_text("🔧 Bot maintenance চলছে। পরে চেষ্টা করুন।")
        return
    await start(update,context)

async def error_handler(update, context):
    log.exception("Unhandled bot error", exc_info=context.error)
    if update and update.effective_message:
        await update.effective_message.reply_text("দুঃখিত, একটি internal error হয়েছে। পরে আবার চেষ্টা করুন।")

def main():
    init_db()
    app=Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start",guard))
    app.add_handler(CommandHandler("cancel",cancel))
    app.add_handler(CommandHandler("stats",stats))
    app.add_handler(CommandHandler("users",users_cmd))
    app.add_handler(CommandHandler("orders",admin_orders))
    app.add_handler(CommandHandler("block",lambda u,c: block_cmd(u,c,True)))
    app.add_handler(CommandHandler("unblock",lambda u,c: block_cmd(u,c,False)))
    app.add_handler(CommandHandler("broadcast",broadcast_cmd))
    app.add_handler(CommandHandler("stopbot",stopbot))
    app.add_handler(CommandHandler("startbot",startbot))
    app.add_handler(CommandHandler("botstatus",stats))
    app.add_handler(CallbackQueryHandler(button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input))
    app.add_error_handler(error_handler)
    log.info("Telegram reaction bot is starting")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
