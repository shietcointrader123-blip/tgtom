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
  export BOT_TOKEN="9117816108:AAEDm4tUtmHF4WRMcakSv3dplUDOz7tlN8M"         # your @BotFather token
  export MINIAPP_URL="https://tomtg.vercel.app"   # the hosted index.html (HTTPS)
  export USDT_ADDRESS="TXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"  # TRC-20 address
  export ADMIN_ID="8421736410"              # (optional) your numeric Telegram id for order alerts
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
MINIAPP_URL    = "https://tgggt.vercel.app/"  # pinned to the live Vercel shop (ignores .env)
USDT_ADDRESS   = os.environ.get("USDT_ADDRESS", "YOUR_USDT_TRC20_ADDRESS_HERE").strip()
USDT_NETWORK   = os.environ.get("USDT_NETWORK", "TRC-20 (Tron)").strip()
ADMIN_ID       = os.environ.get("ADMIN_ID", "").strip()
SUPPORT_HANDLE = os.environ.get("SUPPORT_HANDLE", "@your_support").strip()

if not BOT_TOKEN:
    raise SystemExit("ERROR: set BOT_TOKEN env var (get it from @BotFather).")

API = "https://api.telegram.org/bot%s/" % BOT_TOKEN

# ----------------------------------------------------------------------------
# Product catalog — loaded from miniapp/products.json (ONE source of truth that
# the website reads too). Edit that file by hand, or use the admin chat commands
# /list /add /del /setprice /rename /addcat /delcat /reload  (see /dbhelp).
# ----------------------------------------------------------------------------
PRODUCTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "miniapp", "products.json")

CATALOG = {"currency": "USDT", "categories": [], "products": [], "reviews": []}
CURRENCY = "USDT"
CATEGORIES = []
PRODUCTS = []
PRODUCT_BY_ID = {}
REVIEWS = []


def load_products():
    """(Re)load the catalog from products.json into the module globals."""
    global CATALOG, CURRENCY, CATEGORIES, PRODUCTS, PRODUCT_BY_ID, REVIEWS
    try:
        with open(PRODUCTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print("Could not read %s: %s" % (PRODUCTS_FILE, e))
        return False
    CATALOG = data
    CURRENCY = data.get("currency", "USDT")
    CATEGORIES = data.get("categories", [])
    PRODUCTS = data.get("products", [])
    PRODUCT_BY_ID = {p["id"]: p for p in PRODUCTS}
    REVIEWS = [(r.get("name", ""), r.get("text", "")) for r in data.get("reviews", [])]
    return True


def save_products():
    """Write the current catalog back to products.json (atomic)."""
    CATALOG["currency"] = CURRENCY
    CATALOG["categories"] = CATEGORIES
    CATALOG["products"] = PRODUCTS
    tmp = PRODUCTS_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(CATALOG, f, ensure_ascii=False, indent=2)
        os.replace(tmp, PRODUCTS_FILE)
        return True
    except Exception as e:
        print("Could not write products.json: %s" % e)
        return False


load_products()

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
def parse_start_cart(payload):
    """Decode a website deep-link cart: '<id>q<qty>' items joined by '-'."""
    items = []
    for chunk in payload.split("-"):
        if "q" not in chunk:
            continue
        pid, _, q = chunk.partition("q")
        p = PRODUCT_BY_ID.get(pid)
        if not p:
            continue
        try:
            qty = int(q)
        except ValueError:
            qty = 1
        qty = max(1, min(qty, 999))
        items.append({"id": p["id"], "name": p["name"], "price": p["price"],
                      "qty": qty, "emoji": p["emoji"]})
    return items


def send_order(chat_id, items):
    total = sum(i["price"] * i["qty"] for i in items)
    order_id = new_order_id()
    ORDERS[order_id] = {"items": items, "total": total, "chat_id": chat_id, "status": "pending"}
    send(chat_id, order_text(items, total, order_id), reply_markup=pay_keyboard(order_id))
    if ADMIN_ID:
        summary = ", ".join("%dx %s" % (i["qty"], i["name"]) for i in items)
        send(ADMIN_ID, "🆕 <b>New order</b> #%s\n%s\n<b>%d %s</b>\nfrom chat <code>%s</code>" %
             (order_id, esc(summary), total, CURRENCY, chat_id))


ADMIN_CMDS = ("list", "add", "del", "setprice", "rename", "addcat", "delcat", "reload", "dbhelp")


def is_admin(chat_id):
    return bool(ADMIN_ID) and str(chat_id) == str(ADMIN_ID)


def handle_admin(chat_id, cmd, arg):
    """Admin-only product-database editing from chat. Writes products.json."""
    if cmd == "reload":
        ok = load_products()
        send(chat_id, "🔄 Reloaded — %d products." % len(PRODUCTS) if ok else "⚠️ Reload failed.")
        return
    if cmd == "dbhelp":
        send(chat_id,
             "🛠️ <b>Manage products</b> (admin)\n"
             "/list — show the catalog\n"
             "/add &lt;cat&gt; &lt;id&gt; &lt;price&gt; &lt;name&gt;\n"
             "/setprice &lt;id&gt; &lt;price&gt;\n"
             "/rename &lt;id&gt; &lt;name&gt;\n"
             "/del &lt;id&gt;\n"
             "/addcat &lt;id&gt; &lt;Name&gt;  ·  /delcat &lt;id&gt;\n"
             "/reload — re-read products.json\n\n"
             "Chat edits take effect in the bot immediately. The website updates "
             "after you redeploy: <code>cd D:\\mznx\\miniapp &amp;&amp; npx vercel --prod</code>")
        return
    if cmd == "list":
        lines = ["📦 <b>Catalog</b> — currency <b>%s</b>\n" % esc(CURRENCY)]
        for c in CATEGORIES:
            lines.append("%s <b>%s</b> <code>%s</code>" % (c.get("emoji", ""), esc(c["name"]), esc(c["id"])))
            for p in PRODUCTS:
                if p["cat"] == c["id"]:
                    lines.append("   <code>%s</code> %s — <b>%s %s</b>" %
                                 (esc(p["id"]), esc(p["name"]), p["price"], esc(CURRENCY)))
        lines.append("\n/dbhelp for editing commands.")
        send(chat_id, "\n".join(lines))
        return
    if cmd == "add":
        parts = arg.split(maxsplit=3)
        if len(parts) < 4:
            send(chat_id, "Usage: <code>/add &lt;cat&gt; &lt;id&gt; &lt;price&gt; &lt;name&gt;</code>\n"
                          "e.g. <code>/add bo bo500 2800 Bo Peeps 500g</code>")
            return
        cat, pid, price_s, name = parts
        if not any(c["id"] == cat for c in CATEGORIES):
            send(chat_id, "No category <code>%s</code>. Create it: <code>/addcat %s Name</code>" %
                 (esc(cat), esc(cat)))
            return
        try:
            price = int(price_s)
        except ValueError:
            send(chat_id, "Price must be a whole number.")
            return
        emoji = next((c.get("emoji", "🛒") for c in CATEGORIES if c["id"] == cat), "🛒")
        existing = PRODUCT_BY_ID.get(pid)
        if existing:
            existing.update({"cat": cat, "name": name, "price": price})
        else:
            p = {"id": pid, "cat": cat, "name": name, "desc": "", "price": price, "emoji": emoji}
            PRODUCTS.append(p)
            PRODUCT_BY_ID[pid] = p
        save_products()
        send(chat_id, "✅ Saved <code>%s</code> — %s %s. Redeploy the site to update the web." %
             (esc(pid), price, esc(CURRENCY)))
        return
    if cmd == "del":
        pid = arg.strip()
        if pid in PRODUCT_BY_ID:
            PRODUCTS[:] = [p for p in PRODUCTS if p["id"] != pid]
            PRODUCT_BY_ID.pop(pid, None)
            save_products()
            send(chat_id, "🗑️ Removed <code>%s</code>." % esc(pid))
        else:
            send(chat_id, "No product <code>%s</code>." % esc(pid))
        return
    if cmd == "setprice":
        parts = arg.split()
        if len(parts) != 2:
            send(chat_id, "Usage: <code>/setprice &lt;id&gt; &lt;price&gt;</code>")
            return
        pid, price_s = parts
        p = PRODUCT_BY_ID.get(pid)
        if not p:
            send(chat_id, "No product <code>%s</code>." % esc(pid)); return
        try:
            p["price"] = int(price_s)
        except ValueError:
            send(chat_id, "Price must be a whole number."); return
        save_products()
        send(chat_id, "✅ <code>%s</code> → <b>%s %s</b>." % (esc(pid), p["price"], esc(CURRENCY)))
        return
    if cmd == "rename":
        parts = arg.split(maxsplit=1)
        if len(parts) < 2:
            send(chat_id, "Usage: <code>/rename &lt;id&gt; &lt;new name&gt;</code>"); return
        pid, name = parts
        p = PRODUCT_BY_ID.get(pid)
        if not p:
            send(chat_id, "No product <code>%s</code>." % esc(pid)); return
        p["name"] = name
        save_products()
        send(chat_id, "✅ Renamed <code>%s</code> → %s." % (esc(pid), esc(name)))
        return
    if cmd == "addcat":
        parts = arg.split(maxsplit=1)
        if len(parts) < 2:
            send(chat_id, "Usage: <code>/addcat &lt;id&gt; &lt;Name&gt;</code>"); return
        cid, name = parts
        if any(c["id"] == cid for c in CATEGORIES):
            send(chat_id, "Category <code>%s</code> already exists." % esc(cid)); return
        CATEGORIES.append({"id": cid, "name": name, "emoji": "🛒"})
        save_products()
        send(chat_id, "✅ Added category <code>%s</code> — %s." % (esc(cid), esc(name)))
        return
    if cmd == "delcat":
        cid = arg.strip()
        if any(c["id"] == cid for c in CATEGORIES):
            CATEGORIES[:] = [c for c in CATEGORIES if c["id"] != cid]
            PRODUCTS[:] = [p for p in PRODUCTS if p["cat"] != cid]
            PRODUCT_BY_ID.clear()
            PRODUCT_BY_ID.update({p["id"]: p for p in PRODUCTS})
            save_products()
            send(chat_id, "🗑️ Removed category <code>%s</code> and its products." % esc(cid))
        else:
            send(chat_id, "No category <code>%s</code>." % esc(cid))
        return


def handle_command(chat_id, text, bot_username):
    parts = text.strip().split(maxsplit=1)
    cmd = parts[0].lstrip("/").split("@")[0].lower()  # strip /cmd@botname
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd == "start":
        if arg:  # deep link from the website carries a cart
            items = parse_start_cart(arg)
            if items:
                send(chat_id, "🛒 <b>Order received from the shop!</b> Payment details below 👇",
                     reply_markup=main_reply_keyboard())
                send_order(chat_id, items)
                return
        send(chat_id, WELCOME.format(cur=CURRENCY, bot=bot_username),
             reply_markup=main_reply_keyboard())
        send(chat_id, "👇 Jump in:", reply_markup=inline_menu())
    elif cmd in ADMIN_CMDS:
        if is_admin(chat_id):
            handle_admin(chat_id, cmd, arg)
        else:
            send(chat_id, "🔒 That's an admin command.")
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

    # Point the chat menu button at the Vercel shop (overrides any old URL,
    # e.g. a Claude artifact link set earlier in BotFather).
    api("setChatMenuButton", menu_button={
        "type": "web_app",
        "text": "🛍️ Shop",
        "web_app": {"url": MINIAPP_URL},
    })
    print("Menu button set to:", MINIAPP_URL)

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
