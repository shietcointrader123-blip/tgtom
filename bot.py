#!/usr/bin/env python3
"""
FUNKY SHOP — Telegram shop bot (standard library only, no pip installs needed).

Features
  • Commands: /start /shop /support /reviews /help
  • Opens the Mini App (funky colorful shop)
  • Receives the cart from the Mini App and sends a USDT payment message
    (product list, price, USDT address, "✅ I've Paid" button)
  • Inline buying:  @yourbot <search>  -> pick a product -> get a pay message
  • Long-polling, so no public webhook/server is required

Run
  export BOT_TOKEN="123456:ABC..."         # your @BotFather token
  export MINIAPP_URL="https://your-miniapp-url"   # the hosted index.html (HTTPS)
  export USDT_ADDRESS="TXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"  # TRC-20 address
  export ADMIN_ID="123456789"              # (optional) your numeric Telegram id for order alerts
  export SUPPORT_HANDLE="@your_support"    # (optional) support contact
  python3 bot.py

Requires Python 3.7+. Nothing else.
"""

import os
import json
import time
import uuid
import urllib.parse
import urllib.request

# ----------------------------------------------------------------------------
# Load a local .env file (if present) so hosting needs no manual `export`.
# Format: KEY=value per line. Lines starting with # are ignored.
# ----------------------------------------------------------------------------
def _load_dotenv():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            # Don't override a variable already set in the real environment.
            os.environ.setdefault(key, val)

_load_dotenv()

# ----------------------------------------------------------------------------
# Config (from environment / .env — never hard-code your token in a shared file)
# ----------------------------------------------------------------------------
BOT_TOKEN      = os.environ.get("BOT_TOKEN", "").strip()
MINIAPP_URL    = os.environ.get("MINIAPP_URL", "https://example.com").strip()
USDT_ADDRESS   = os.environ.get("USDT_ADDRESS", "YOUR_USDT_TRC20_ADDRESS_HERE").strip()
USDT_NETWORK   = os.environ.get("USDT_NETWORK", "TRC-20 (Tron)").strip()
ADMIN_ID       = os.environ.get("ADMIN_ID", "").strip()
SUPPORT_HANDLE = os.environ.get("SUPPORT_HANDLE", "@your_support").strip()

if not BOT_TOKEN:
    raise SystemExit("ERROR: set BOT_TOKEN env var (get it from @BotFather).")

API = "https://api.telegram.org/bot%s/" % BOT_TOKEN

# ----------------------------------------------------------------------------
# Product catalog — keep in sync with PRODUCTS in miniapp/index.html
# ----------------------------------------------------------------------------
CURRENCY = "USDT"

CATEGORIES = [
    {"id": "ccc",  "name": "CCC",      "emoji": "🎩"},
    {"id": "kein", "name": "Kein",     "emoji": "👟"},
    {"id": "bo",   "name": "BO Stuff", "emoji": "🧢"},
]

PRODUCTS = [
    # CCC
    {"id": "ccc1", "cat": "ccc",  "name": "Classic Cap",   "desc": "Clean curved-brim cap.",    "price": 12, "emoji": "🧢"},
    {"id": "ccc2", "cat": "ccc",  "name": "Crew Tee",      "desc": "Heavyweight cotton tee.",   "price": 18, "emoji": "👕"},
    {"id": "ccc3", "cat": "ccc",  "name": "Canvas Tote",   "desc": "Big roomy everyday tote.",  "price": 9,  "emoji": "👜"},
    {"id": "ccc4", "cat": "ccc",  "name": "Chunky Hoodie", "desc": "Oversized fleece hoodie.",  "price": 34, "emoji": "🧥"},
    # Kein
    {"id": "kein1", "cat": "kein", "name": "Runner Sneaks", "desc": "Lightweight daily runners.", "price": 49, "emoji": "👟"},
    {"id": "kein2", "cat": "kein", "name": "Slide Sandals", "desc": "Comfy summer slides.",       "price": 16, "emoji": "🩴"},
    {"id": "kein3", "cat": "kein", "name": "Ankle Socks x3","desc": "Pack of 3 cushioned socks.", "price": 8,  "emoji": "🧦"},
    {"id": "kein4", "cat": "kein", "name": "Trail Boots",   "desc": "Grippy all-weather boots.",  "price": 62, "emoji": "🥾"},
    # BO Stuff
    {"id": "bo1",  "cat": "bo",   "name": "Sticker Pack",  "desc": "20 funky vinyl stickers.",  "price": 5,  "emoji": "✨"},
    {"id": "bo2",  "cat": "bo",   "name": "Enamel Pin",    "desc": "Glossy collectible pin.",   "price": 7,  "emoji": "📍"},
    {"id": "bo3",  "cat": "bo",   "name": "Keychain",      "desc": "Chunky rubber keychain.",   "price": 6,  "emoji": "🔑"},
    {"id": "bo4",  "cat": "bo",   "name": "Mystery Box",   "desc": "Random goodies, big value.", "price": 25, "emoji": "🎁"},
]

PRODUCT_BY_ID = {p["id"]: p for p in PRODUCTS}

# Demo reviews (replace with your own)
REVIEWS = [
    ("Alex ⭐⭐⭐⭐⭐", "Fast delivery, items exactly as shown. Will order again!"),
    ("Mika ⭐⭐⭐⭐⭐", "Smooth USDT payment, support answered in minutes."),
    ("Jo ⭐⭐⭐⭐",    "Mystery Box was 🔥 — great value."),
]

# ----------------------------------------------------------------------------
# Tiny Telegram API client (stdlib only)
# ----------------------------------------------------------------------------
def api(method, **params):
    data = {}
    for k, v in params.items():
        if v is None:
            continue
        data[k] = v if isinstance(v, str) else json.dumps(v)
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(API + method, data=body)
    try:
        with urllib.request.urlopen(req, timeout=65) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print("API error on %s: %s" % (method, e))
        return {"ok": False, "error": str(e)}


def send(chat_id, text, reply_markup=None, parse_mode="HTML", **kw):
    return api("sendMessage", chat_id=str(chat_id), text=text,
               parse_mode=parse_mode, reply_markup=reply_markup,
               disable_web_page_preview=True, **kw)

# ----------------------------------------------------------------------------
# Keyboards
# ----------------------------------------------------------------------------
def main_reply_keyboard():
    # A reply-keyboard web_app button is what lets the Mini App send the cart
    # back to the bot via Telegram.WebApp.sendData().
    return {
        "keyboard": [
            [{"text": "🛍️ Open Shop", "web_app": {"url": MINIAPP_URL}}],
            [{"text": "⭐ Reviews"}, {"text": "🆘 Support"}],
            [{"text": "❓ Help"}],
        ],
        "resize_keyboard": True,
    }


def inline_menu():
    return {"inline_keyboard": [
        [{"text": "🛍️ Open the Shop", "web_app": {"url": MINIAPP_URL}}],
        [{"text": "⭐ Reviews", "callback_data": "reviews"},
         {"text": "🆘 Support", "callback_data": "support"}],
        [{"text": "🔎 Buy inline (any chat)", "switch_inline_query": ""}],
    ]}


def pay_keyboard(order_id):
    return {"inline_keyboard": [
        [{"text": "📋 Copy address", "callback_data": "copy:" + order_id}],
        [{"text": "✅ I've Paid", "callback_data": "paid:" + order_id}],
        [{"text": "❌ Cancel", "callback_data": "cancel:" + order_id}],
    ]}

# ----------------------------------------------------------------------------
# Message builders
# ----------------------------------------------------------------------------
def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


WELCOME = (
    "✦ <b>Welcome to FUNKY SHOP</b> ✦\n\n"
    "The brightest little shop on Telegram. Tap <b>🛍️ Open Shop</b> to browse, "
    "stack your cart, and pay in {cur} — quick and clean.\n\n"
    "Commands:\n"
    "/shop — open the mini app\n"
    "/reviews — what buyers say\n"
    "/support — reach a human\n"
    "/help — how it all works\n\n"
    "💡 You can also buy inline anywhere: type <code>@{bot} cap</code> in any chat."
)

HELP = (
    "❓ <b>How FUNKY SHOP works</b>\n\n"
    "1️⃣ Tap <b>🛍️ Open Shop</b> (or /shop) to launch the mini app.\n"
    "2️⃣ Browse categories: <b>CCC</b>, <b>Kein</b>, <b>BO Stuff</b>. Hit ➕ to add.\n"
    "3️⃣ Open your cart and press <b>⚡ PAY WITH USDT ⚡</b>.\n"
    "4️⃣ I'll send you an order with the <b>{net}</b> USDT address and amount.\n"
    "5️⃣ Send the USDT, then tap <b>✅ I've Paid</b>. We confirm & ship. 🎉\n\n"
    "🔎 <b>Inline buying:</b> type <code>@{bot} socks</code> in any chat to send a product card instantly.\n\n"
    "Need a hand? /support"
)


def order_text(items, total, order_id):
    lines = ["🧾 <b>Your Order</b>  <code>#%s</code>\n" % order_id]
    for it in items:
        lines.append("• %s %s ×%d — <b>%d %s</b>" % (
            it.get("emoji", "🛒"), esc(it["name"]), it["qty"],
            it["price"] * it["qty"], CURRENCY))
    lines.append("\n💰 <b>Total: %d %s</b>" % (total, CURRENCY))
    lines.append("🌐 Network: <b>%s</b>" % esc(USDT_NETWORK))
    lines.append("📬 Send exactly <b>%d %s</b> to:" % (total, CURRENCY))
    lines.append("<code>%s</code>" % esc(USDT_ADDRESS))
    lines.append("\n⚠️ Send only USDT on %s. After paying, tap <b>✅ I've Paid</b>." % esc(USDT_NETWORK))
    return "\n".join(lines)

# ----------------------------------------------------------------------------
# In-memory order store (swap for a DB if you want persistence)
# ----------------------------------------------------------------------------
ORDERS = {}  # order_id -> {items,total,chat_id,status}


def new_order_id():
    return uuid.uuid4().hex[:6].upper()

# ----------------------------------------------------------------------------
# Handlers
# ----------------------------------------------------------------------------
def handle_command(chat_id, text, bot_username):
    cmd = text.strip().lower().split()[0].lstrip("/")
    cmd = cmd.split("@")[0]  # strip /cmd@botname

    if cmd in ("start",):
        send(chat_id, WELCOME.format(cur=CURRENCY, bot=bot_username),
             reply_markup=main_reply_keyboard())
        send(chat_id, "👇 Jump in:", reply_markup=inline_menu())
    elif cmd in ("shop", "🛍️") or "open shop" in text.lower():
        send(chat_id, "🛍️ Tap below to open the shop — add items, then pay in %s." % CURRENCY,
             reply_markup=inline_menu())
    elif cmd in ("help",) or text.strip() == "❓ Help":
        send(chat_id, HELP.format(bot=bot_username, net=USDT_NETWORK))
    elif cmd in ("support",) or text.strip() == "🆘 Support":
        send(chat_id,
             "🆘 <b>Support</b>\n\nMessage %s and we'll help you out — orders, payments, shipping, anything.\n\n⏱️ Typical reply: under an hour." % esc(SUPPORT_HANDLE))
    elif cmd in ("reviews",) or text.strip() == "⭐ Reviews":
        body = "⭐ <b>What buyers say</b>\n\n" + "\n\n".join(
            "<b>%s</b>\n%s" % (esc(n), esc(t)) for n, t in REVIEWS)
        send(chat_id, body)
    else:
        send(chat_id, "🤖 Not sure what that means. Try /shop or /help.",
             reply_markup=inline_menu())


def handle_web_app_data(chat_id, raw):
    """Cart sent from the Mini App via Telegram.WebApp.sendData()."""
    try:
        payload = json.loads(raw)
        items = payload.get("items", [])
        total = int(payload.get("total", 0))
    except Exception:
        send(chat_id, "⚠️ Couldn't read that order. Please try again from the shop.")
        return
    if not items:
        send(chat_id, "🫙 Your cart was empty.")
        return

    order_id = new_order_id()
    ORDERS[order_id] = {"items": items, "total": total, "chat_id": chat_id, "status": "pending"}
    send(chat_id, order_text(items, total, order_id), reply_markup=pay_keyboard(order_id))

    if ADMIN_ID:
        summary = ", ".join("%dx %s" % (i["qty"], i["name"]) for i in items)
        send(ADMIN_ID, "🆕 <b>New order</b> #%s\n%s\n<b>%d %s</b>\nfrom chat <code>%s</code>" %
             (order_id, esc(summary), total, CURRENCY, chat_id))


def handle_callback(cq):
    data = cq.get("data", "")
    cq_id = cq["id"]
    msg = cq.get("message", {})
    chat_id = msg.get("chat", {}).get("id")

    if data == "reviews":
        api("answerCallbackQuery", callback_query_id=cq_id)
        body = "⭐ <b>What buyers say</b>\n\n" + "\n\n".join(
            "<b>%s</b>\n%s" % (esc(n), esc(t)) for n, t in REVIEWS)
        send(chat_id, body); return
    if data == "support":
        api("answerCallbackQuery", callback_query_id=cq_id)
        send(chat_id, "🆘 Message %s for help." % esc(SUPPORT_HANDLE)); return

    if ":" in data:
        action, oid = data.split(":", 1)
        order = ORDERS.get(oid)
        if action == "copy":
            api("answerCallbackQuery", callback_query_id=cq_id,
                text="Address sent below 👇", show_alert=False)
            send(chat_id, "<code>%s</code>" % esc(USDT_ADDRESS)); return
        if action == "paid":
            api("answerCallbackQuery", callback_query_id=cq_id, text="Thanks! Verifying… ⏳")
            if order:
                order["status"] = "claimed_paid"
            send(chat_id,
                 "🙌 <b>Thanks!</b> We're checking the %s network for your payment.\n"
                 "You'll get a confirmation shortly. Questions? %s" % (esc(USDT_NETWORK), esc(SUPPORT_HANDLE)))
            if ADMIN_ID and order:
                send(ADMIN_ID, "💸 Order #%s marked <b>PAID</b> by buyer (chat <code>%s</code>). Verify on-chain." %
                     (oid, order["chat_id"]))
            return
        if action == "cancel":
            api("answerCallbackQuery", callback_query_id=cq_id, text="Order cancelled.")
            if order:
                order["status"] = "cancelled"
            send(chat_id, "❌ Order <code>#%s</code> cancelled. Open the shop anytime to start again." % oid)
            return
        if action == "buy":  # inline-selected product -> make an order
            api("answerCallbackQuery", callback_query_id=cq_id)
            p = PRODUCT_BY_ID.get(oid)
            if not p:
                send(chat_id, "⚠️ Product not found."); return
            order_id = new_order_id()
            item = {"id": p["id"], "name": p["name"], "price": p["price"], "qty": 1, "emoji": p["emoji"]}
            ORDERS[order_id] = {"items": [item], "total": p["price"], "chat_id": chat_id, "status": "pending"}
            send(chat_id, order_text([item], p["price"], order_id), reply_markup=pay_keyboard(order_id))
            return

    api("answerCallbackQuery", callback_query_id=cq_id)


def handle_inline_query(iq):
    q = (iq.get("query") or "").strip().lower()
    results = []
    for p in PRODUCTS:
        if q and q not in p["name"].lower() and q not in p["desc"].lower() and q not in p["cat"]:
            continue
        results.append({
            "type": "article",
            "id": p["id"],
            "title": "%s %s — %d %s" % (p["emoji"], p["name"], p["price"], CURRENCY),
            "description": p["desc"],
            "input_message_content": {
                "message_text": "%s <b>%s</b> — %d %s\n%s\n\nTap below to order 👇" % (
                    p["emoji"], esc(p["name"]), p["price"], CURRENCY, esc(p["desc"])),
                "parse_mode": "HTML",
            },
            "reply_markup": {"inline_keyboard": [[
                {"text": "🛒 Order %s" % p["name"], "callback_data": "buy:" + p["id"]}
            ]]},
        })
        if len(results) >= 48:
            break
    api("answerInlineQuery", inline_query_id=iq["id"], results=results, cache_time=5)

# ----------------------------------------------------------------------------
# Main long-poll loop
# ----------------------------------------------------------------------------
def main():
    me = api("getMe")
    bot_username = me.get("result", {}).get("username", "your_bot") if me.get("ok") else "your_bot"
    print("FUNKY SHOP bot online as @%s" % bot_username)
    print("Mini App URL:", MINIAPP_URL)
    print("USDT address:", USDT_ADDRESS, "(", USDT_NETWORK, ")")

    # Register slash commands so they show in the Telegram menu
    api("setMyCommands", commands=[
        {"command": "start",   "description": "Start / main menu"},
        {"command": "shop",    "description": "Open the shop (mini app)"},
        {"command": "reviews", "description": "See buyer reviews"},
        {"command": "support", "description": "Contact support"},
        {"command": "help",    "description": "How it works"},
    ])

    offset = None
    while True:
        resp = api("getUpdates", offset=offset, timeout=50)
        if not resp.get("ok"):
            time.sleep(3)
            continue
        for upd in resp.get("result", []):
            offset = upd["update_id"] + 1
            try:
                if "message" in upd:
                    m = upd["message"]
                    chat_id = m["chat"]["id"]
                    if "web_app_data" in m:
                        handle_web_app_data(chat_id, m["web_app_data"]["data"])
                    elif "text" in m:
                        handle_command(chat_id, m["text"], bot_username)
                elif "callback_query" in upd:
                    handle_callback(upd["callback_query"])
                elif "inline_query" in upd:
                    handle_inline_query(upd["inline_query"])
            except Exception as e:
                print("handler error:", e)


if __name__ == "__main__":
    main()
