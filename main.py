import os
import re
import json
import time
import html
import sqlite3
import logging
import asyncio
import urllib.request
import urllib.parse
from datetime import datetime, timezone

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

# ============================================================
# CRYPTO EVOLUTION VIP POST BOT
# Tracking ID system is intentionally NOT included.
# Payment verification uses the customer's transaction hash/link.
# ============================================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "7566005180"))

CHANNELS = [
    {"name": "Crypto Evolution Calls", "username": "@Crypto_Evolution_Calls"}
]
PUBLIC_CHANNEL = "https://t.me/Crypto_Evolution_Calls"
SUPPORT = "https://t.me/Eric_hoover2"

WALLETS = {
    "BNB (BEP20)": "0xc6A81767ae94D66b0ddA9EFB5815009E26D05105",
    "Solana": "5pT6zB3LcVZ9AkKLaWqKDpyiS9rFwGLcRiESuFe2Jo8Q",
}
PACKAGES = {
    "6": {"name": "6 Days", "price": 40, "days": 6},
    "10": {"name": "10 Days", "price": 60, "days": 10},
    "12": {"name": "12 Days", "price": 80, "days": 12},
    "life": {"name": "Lifetime", "price": 150, "days": 0},
}

DB_PATH = os.getenv("DB_PATH", "vip_bot.db")
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("crypto-evolution-vip")

# Per-user temporary workflow state. Persistent orders/payments are in SQLite.
USER_STATE = {}
USER_PANEL = {}


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        # Migrate the earlier simple bot database without deleting old orders.
        existing = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='orders'").fetchone()
        if existing:
            cols = {row[1] for row in con.execute("PRAGMA table_info(orders)").fetchall()}
            if "user_id" not in cols:
                con.execute("ALTER TABLE orders RENAME TO legacy_orders")
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            referred_by INTEGER, joined_at INTEGER)""")
        con.execute("""CREATE TABLE IF NOT EXISTS payments(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            username TEXT, package_key TEXT NOT NULL, network TEXT NOT NULL,
            tx_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL, reviewed_at INTEGER, reviewer INTEGER)""")
        con.execute("""CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            payment_id INTEGER, channel TEXT NOT NULL, package_key TEXT NOT NULL,
            post_type TEXT, ad_text TEXT, photo_file_id TEXT, ca_address TEXT,
            status TEXT NOT NULL DEFAULT 'draft', message_id INTEGER,
            created_at INTEGER NOT NULL, published_at INTEGER, unpin_at INTEGER)""")
        con.execute("""CREATE TABLE IF NOT EXISTS referrals(
            referrer_id INTEGER NOT NULL, referred_id INTEGER NOT NULL UNIQUE,
            created_at INTEGER NOT NULL, PRIMARY KEY(referrer_id,referred_id))""")
        # Compatibility with the earlier Crypto Evolution bot database.
        try:
            con.execute("SELECT id FROM orders LIMIT 1")
        except sqlite3.OperationalError:
            pass


def now_ts():
    return int(time.time())


def esc(value):
    return html.escape(str(value or ""))


def package_text(key):
    p = PACKAGES[key]
    duration = "Lifetime" if p["days"] == 0 else f'{p["days"]} days'
    return f'{p["name"]} — ${p["price"]} ({duration})'


def user_link(user_id, username=None):
    if username:
        return f"@{esc(username)}"
    return f'<a href="tg://user?id={user_id}">User {user_id}</a>'


async def safe_edit(query, text, keyboard=None, parse_mode=ParseMode.HTML):
    try:
        await query.edit_message_text(
            text=text, reply_markup=keyboard, parse_mode=parse_mode,
            disable_web_page_preview=True,
        )
    except TelegramError:
        try:
            await query.message.reply_text(
                text=text, reply_markup=keyboard, parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
        except TelegramError:
            log.exception("Could not update user panel")


async def show_panel(update_or_query, context, text, keyboard=None):
    """Keep navigation in one message whenever possible."""
    if hasattr(update_or_query, "edit_message_text"):
        await safe_edit(update_or_query, text, keyboard)
        return
    update = update_or_query
    uid = update.effective_user.id
    panel_id = USER_PANEL.get(uid)
    if panel_id:
        try:
            await context.bot.edit_message_text(
                chat_id=uid, message_id=panel_id, text=text,
                reply_markup=keyboard, parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
            return
        except TelegramError:
            pass
    msg = await update.effective_message.reply_text(
        text, reply_markup=keyboard, parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )
    USER_PANEL[uid] = msg.message_id


def kb(rows):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data=data) for label, data in row]
        for row in rows
    ])


def main_keyboard():
    return kb([
        [("📤 Submit Post", "submit"), ("💎 Buy VIP", "buy")],
        [("📋 VIP Plans", "plans"), ("📖 Customer Guide", "guide")],
        [("👤 My Status", "status"), ("👥 Referrals", "referrals")],
        [("📢 Public Channel", "public"), ("🆘 Support", "support")],
    ])


def back_keyboard():
    return kb([[("⬅️ Back to Menu", "home")]])


async def register_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    referrer = None
    if context.args:
        try:
            candidate = int(context.args[0])
            if candidate != u.id:
                referrer = candidate
        except ValueError:
            pass
    with db() as con:
        existing = con.execute("SELECT user_id FROM users WHERE user_id=?", (u.id,)).fetchone()
        con.execute(
            """INSERT OR IGNORE INTO users(user_id,username,first_name,referred_by,joined_at)
               VALUES(?,?,?,?,?)""",
            (u.id, u.username, u.first_name, referrer, now_ts()),
        )
        con.execute(
            "UPDATE users SET username=?, first_name=? WHERE user_id=?",
            (u.username, u.first_name, u.id),
        )
        if referrer and not existing:
            con.execute(
                "INSERT OR IGNORE INTO referrals(referrer_id,referred_id,created_at) VALUES(?,?,?)",
                (referrer, u.id, now_ts()),
            )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await register_user(update, context)
    USER_STATE.pop(update.effective_user.id, None)
    await show_panel(
        update, context,
        "👋 <b>Welcome to Crypto Evolution VIP Post Bot</b>\n\n"
        "Choose an option below. Payment is verified by your transaction hash/link. "
        "There is no Tracking ID system.",
        main_keyboard(),
    )


async def home(query, context):
    USER_STATE.pop(query.from_user.id, None)
    await safe_edit(
        query,
        "🏠 <b>Crypto Evolution VIP Post Bot</b>\n\nSelect an option:",
        main_keyboard(),
    )


async def plans_text():
    lines = ["💎 <b>VIP Advertisement Plans</b>\n"]
    for key, p in PACKAGES.items():
        duration = "Lifetime pin" if p["days"] == 0 else f'{p["days"]} days'
        lines.append(f'• <b>{esc(p["name"])}</b> — <b>${p["price"]}</b> ({duration})')
    lines.append("\nOne approved payment gives one advertisement placement.")
    return "\n".join(lines)


async def channel_count(context, channel):
    try:
        count = await context.bot.get_chat_member_count(channel)
        return f"{count:,}"
    except TelegramError:
        return "Not available"


async def show_channel_choices(query, context, action="choose_channel"):
    rows = []
    for i, ch in enumerate(CHANNELS):
        count = await channel_count(context, ch["username"])
        rows.append([(f'📢 {ch["name"]} · {count} members', f'{action}:{i}')])
    rows.append([("⬅️ Back", "home")])
    await safe_edit(query, "📢 <b>Select your channel</b>", kb(rows))


async def begin_buy(query, context):
    rows = [[(f'💎 {p["name"]} — ${p["price"]}', f'package:{key}')]
            for key, p in PACKAGES.items()]
    rows.append([("⬅️ Back", "home")])
    await safe_edit(query, await plans_text() + "\n\nChoose a package to buy:", kb(rows))


async def select_network(query, context, package_key):
    p = PACKAGES[package_key]
    USER_STATE[query.from_user.id] = {"step": "payment_network", "package": package_key}
    rows = [[(name, f'network:{name}')] for name in WALLETS]
    rows.append([("⬅️ Back", "buy")])
    await safe_edit(
        query,
        f"💳 <b>Selected:</b> {esc(package_text(package_key))}\n\n"
        "Choose your payment network:",
        kb(rows),
    )


async def send_wallet(query, context, network):
    state = USER_STATE.get(query.from_user.id, {})
    package_key = state.get("package")
    if package_key not in PACKAGES or network not in WALLETS:
        await safe_edit(query, "Session expired. Please start again.", main_keyboard())
        return
    state.update({"step": "payment_hash", "network": network})
    USER_STATE[query.from_user.id] = state
    await safe_edit(
        query,
        f"💳 <b>Payment details</b>\n\n"
        f"<b>Package:</b> {esc(package_text(package_key))}\n"
        f"<b>Network:</b> {esc(network)}\n"
        f"<b>Amount:</b> ${PACKAGES[package_key]['price']} USDT\n\n"
        f"<b>Wallet address:</b>\n<code>{esc(WALLETS[network])}</code>\n\n"
        "1. Send the exact amount on the selected network.\n"
        "2. Copy your transaction hash or transaction link.\n"
        "3. Send it here in this chat.\n\n"
        "⚠️ Do not send your seed phrase or private key.",
        back_keyboard(),
    )


async def payment_hash_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    state = USER_STATE.get(uid, {})
    if state.get("step") != "payment_hash":
        return False
    tx = (update.effective_message.text or "").strip()
    if len(tx) < 8 or len(tx) > 500:
        await update.effective_message.reply_text("Please send a valid transaction hash or link.")
        return True
    package_key = state["package"]
    network = state["network"]
    with db() as con:
        cur = con.execute(
            """INSERT INTO payments(user_id,username,package_key,network,tx_hash,status,created_at)
               VALUES(?,?,?,?,?,'pending',?)""",
            (uid, update.effective_user.username, package_key, network, tx, now_ts()),
        )
        payment_id = cur.lastrowid
    USER_STATE[uid] = {"step": "payment_pending", "payment_id": payment_id}
    admin_text = (
        "💳 <b>NEW PAYMENT REVIEW</b>\n\n"
        f"<b>Payment:</b> #{payment_id}\n"
        f"<b>User:</b> {user_link(uid, update.effective_user.username)}\n"
        f"<b>User ID:</b> <code>{uid}</code>\n"
        f"<b>Package:</b> {esc(package_text(package_key))}\n"
        f"<b>Network:</b> {esc(network)}\n"
        f"<b>Transaction hash/link:</b>\n<code>{esc(tx)}</code>"
    )
    try:
        await context.bot.send_message(
            ADMIN_ID, admin_text, parse_mode=ParseMode.HTML,
            reply_markup=kb([[
                ("✅ Approve Payment", f"payapprove:{payment_id}"),
                ("❌ Reject Payment", f"payreject:{payment_id}"),
            ]]),
            disable_web_page_preview=True,
        )
    except TelegramError:
        log.exception("Unable to notify admin about payment")
    await update.effective_message.reply_text(
        "✅ Your transaction hash/link has been submitted.\n"
        "Your payment is now waiting for admin verification. "
        "After approval, the bot will let you create your advertisement."
    )
    return True


async def active_orders(uid):
    with db() as con:
        return con.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,)
        ).fetchall()


async def show_status(query, context):
    with db() as con:
        payments = con.execute(
            "SELECT COUNT(*) n FROM payments WHERE user_id=? AND status='approved'",
            (query.from_user.id,),
        ).fetchone()["n"]
        pending = con.execute(
            "SELECT COUNT(*) n FROM payments WHERE user_id=? AND status='pending'",
            (query.from_user.id,),
        ).fetchone()["n"]
        referrals = con.execute(
            "SELECT COUNT(*) n FROM referrals WHERE referrer_id=?",
            (query.from_user.id,),
        ).fetchone()["n"]
        orders = con.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 5",
            (query.from_user.id,),
        ).fetchall()
    lines = [
        "👤 <b>My Status</b>\n",
        f"Approved payments: <b>{payments}</b>",
        f"Payments awaiting review: <b>{pending}</b>",
        f"Referrals: <b>{referrals}</b>",
        "\n<b>Recent advertisements:</b>",
    ]
    if not orders:
        lines.append("No advertisements yet.")
    for o in orders:
        lines.append(f'• Order #{o["id"]}: {esc(o["status"].title())} — {esc(o["channel"])}')
    await safe_edit(query, "\n".join(lines), back_keyboard())


async def show_referrals(query, context):
    uid = query.from_user.id
    bot = await context.bot.get_me()
    with db() as con:
        count = con.execute(
            "SELECT COUNT(*) n FROM referrals WHERE referrer_id=?", (uid,)
        ).fetchone()["n"]
    link = f"https://t.me/{bot.username}?start={uid}"
    await safe_edit(
        query,
        "👥 <b>Referral Program</b>\n\n"
        f"Your referral link:\n<code>{esc(link)}</code>\n\n"
        f"People who joined with your link: <b>{count}</b>\n"
        "Share your link with friends. Referral activity is tracked here.",
        back_keyboard(),
    )


async def show_guide(query):
    await safe_edit(
        query,
        "📖 <b>Customer Guide</b>\n\n"
        "1. Choose <b>Buy VIP</b> and select an advertisement package.\n"
        "2. Select BNB (BEP20) or Solana and pay the displayed amount.\n"
        "3. Send the transaction hash/link to the bot.\n"
        "4. Wait for admin payment verification.\n"
        "5. After payment approval, choose Submit Post.\n"
        "6. Create your own post with text/photo, or generate one using a token CA.\n"
        "7. Review the preview and submit it for owner approval.\n"
        "8. After owner approval, the bot publishes and pins the post.\n\n"
        "Never share your wallet seed phrase or private key.",
        back_keyboard(),
    )


async def get_approved_payment(uid):
    with db() as con:
        return con.execute(
            """SELECT * FROM payments WHERE user_id=? AND status='approved'
               AND id NOT IN (SELECT payment_id FROM orders WHERE payment_id IS NOT NULL)
               ORDER BY id ASC LIMIT 1""",
            (uid,),
        ).fetchone()


async def start_submit(query, context):
    payment = await get_approved_payment(query.from_user.id)
    if not payment:
        await safe_edit(
            query,
            "⚠️ <b>No unused approved payment found.</b>\n\n"
            "Please buy a package and wait for admin payment approval before submitting a post.",
            kb([[("💎 Buy VIP", "buy")], [("⬅️ Back", "home")]]),
        )
        return
    USER_STATE[query.from_user.id] = {
        "step": "select_channel", "payment_id": payment["id"],
        "package": payment["package_key"],
    }
    await show_channel_choices(query, context)


async def ask_post_type(query, context):
    state = USER_STATE.get(query.from_user.id, {})
    if state.get("step") != "select_channel":
        return
    idx = int(state.get("channel_index", 0))
    channel = CHANNELS[idx]
    state["channel"] = channel["username"]
    state["step"] = "post_type"
    USER_STATE[query.from_user.id] = state
    await safe_edit(
        query,
        f"📢 Selected channel: <b>{esc(channel['name'])}</b>\n\n"
        "Choose how you want to create your post:",
        kb([
            [("✍️ I Will Create My Own Post", "postmanual")],
            [("🤖 Create Post for Me (CA Address)", "postca")],
            [("⬅️ Back", "submit")],
        ]),
    )


async def begin_manual(query):
    state = USER_STATE.get(query.from_user.id, {})
    state["step"] = "manual_text"
    state["post_type"] = "manual"
    USER_STATE[query.from_user.id] = state
    await safe_edit(
        query,
        "✍️ <b>Create Your Own Post</b>\n\n"
        "Send your advertisement text now. You can include links and emojis. "
        "After the text, you may send a photo.",
        back_keyboard(),
    )


async def begin_ca(query):
    state = USER_STATE.get(query.from_user.id, {})
    state["step"] = "ca_address"
    state["post_type"] = "ca"
    USER_STATE[query.from_user.id] = state
    await safe_edit(
        query,
        "🤖 <b>Automatic CA Post Creator</b>\n\n"
        "Send the token Contract Address (CA). The bot will look up public token/pair data "
        "from DexScreener and prepare a draft for you to review.",
        back_keyboard(),
    )


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def find_token_data(ca):
    url = "https://api.dexscreener.com/latest/dex/search?q=" + urllib.parse.quote(ca)
    data = fetch_json(url)
    pairs = data.get("pairs") or []
    matches = []
    ca_lower = ca.lower()
    for pair in pairs:
        base = (pair.get("baseToken") or {}).get("address", "").lower()
        quote = (pair.get("quoteToken") or {}).get("address", "").lower()
        if ca_lower in (base, quote):
            matches.append(pair)
    if not matches:
        raise ValueError("No matching token pair found for this contract address.")
    matches.sort(key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0), reverse=True)
    p = matches[0]
    base = p.get("baseToken") or {}
    quote = p.get("quoteToken") or {}
    info = p.get("info") or {}
    socials = info.get("socials") or []
    websites = info.get("websites") or []
    social_lines = []
    for item in socials:
        typ = item.get("type", "Social")
        url = item.get("url", "")
        if url:
            social_lines.append(f'{typ}: {url}')
    for item in websites:
        if item.get("url"):
            social_lines.append(f'Website: {item["url"]}')
    txns = (p.get("txns") or {}).get("h24") or {}
    vol = (p.get("volume") or {}).get("h24")
    change = (p.get("priceChange") or {}).get("h24")
    liq = (p.get("liquidity") or {}).get("usd")
    return {
        "name": base.get("name", "Unknown Token"),
        "symbol": base.get("symbol", ""),
        "chain": p.get("chainId", "Unknown"),
        "dex": p.get("dexId", "Unknown"),
        "price": p.get("priceUsd"),
        "marketcap": p.get("marketCap"),
        "fdv": p.get("fdv"),
        "liquidity": liq,
        "volume": vol,
        "change": change,
        "buys": txns.get("buys"),
        "sells": txns.get("sells"),
        "pair": p.get("url", ""),
        "image": info.get("imageUrl"),
        "socials": social_lines,
        "ca": ca,
    }


def money(value):
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "N/A"


def make_ca_post(info):
    socials = "\n".join(info["socials"][:6]) or "Not listed"
    change = info["change"]
    change_text = f"{change}%" if change is not None else "N/A"
    return (
        f"🚀 <b>{esc(info['name'])} ({esc(info['symbol'])})</b>\n\n"
        f"⛓ Chain: <b>{esc(info['chain'])}</b>\n"
        f"💱 DEX: <b>{esc(info['dex'])}</b>\n"
        f"💵 Price: <b>{money(info['price'])}</b>\n"
        f"📊 Market Cap: <b>{money(info['marketcap'])}</b>\n"
        f"💎 FDV: <b>{money(info['fdv'])}</b>\n"
        f"💧 Liquidity: <b>{money(info['liquidity'])}</b>\n"
        f"📈 24h Volume: <b>{money(info['volume'])}</b>\n"
        f"📉 24h Change: <b>{esc(change_text)}</b>\n"
        f"🟢 Buys / 🔴 Sells (24h): <b>{esc(info['buys'])} / {esc(info['sells'])}</b>\n\n"
        f"🧾 <b>Contract Address:</b>\n<code>{esc(info['ca'])}</code>\n\n"
        f"🔗 <a href=\"{esc(info['pair'])}\">View Chart / Pair</a>\n"
        f"🌐 <b>Links:</b>\n{esc(socials)}\n\n"
        "⚠️ DYOR. Crypto assets are risky. This is promotional information, not financial advice."
    )


async def show_draft(query, context, state):
    text = state.get("ad_text", "")
    photo = state.get("photo_file_id")
    state["step"] = "draft_preview"
    USER_STATE[query.from_user.id] = state
    preview = (
        "👀 <b>POST PREVIEW</b>\n\n"
        f"{text}\n\n"
        "Check your advertisement. You can edit it, cancel it, or submit it for owner approval."
    )
    if photo:
        try:
            await context.bot.send_photo(
                chat_id=query.from_user.id, photo=photo, caption=preview,
                parse_mode=ParseMode.HTML,
                reply_markup=kb([
                    [("✏️ Edit Post", "draftedit"), ("✅ Submit for Approval", "draftsubmit")],
                    [("❌ Cancel Draft", "draftcancel")],
                ]),
            )
            await safe_edit(query, "📷 Preview sent above. Choose an action:", back_keyboard())
            return
        except TelegramError:
            pass
    await safe_edit(
        query, preview,
        kb([
            [("✏️ Edit Post", "draftedit"), ("✅ Submit for Approval", "draftsubmit")],
            [("❌ Cancel Draft", "draftcancel")],
        ]),
    )


async def handle_text_or_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    state = USER_STATE.get(uid, {})
    step = state.get("step")
    msg = update.effective_message

    if step == "payment_hash":
        return await payment_hash_received(update, context)

    if step == "manual_text":
        if not msg.text:
            await msg.reply_text("Please send the advertisement as text first.")
            return
        state["ad_text"] = msg.text_html or html.escape(msg.text)
        state["step"] = "manual_photo"
        USER_STATE[uid] = state
        await msg.reply_text(
            "✅ Text received. Now send one photo for the post, or send /skip to continue without a photo."
        )
        return

    if step == "manual_photo":
        if msg.photo:
            state["photo_file_id"] = msg.photo[-1].file_id
        elif msg.text and msg.text.strip().lower() == "/skip":
            state["photo_file_id"] = None
        else:
            await msg.reply_text("Send a photo, or /skip to continue without a photo.")
            return
        state["step"] = "draft_ready"
        USER_STATE[uid] = state
        await msg.reply_text("Draft prepared. Open the bot menu and tap Submit Post to preview it.")
        await send_draft_preview_message(uid, context, state)
        return

    if step == "ca_address":
        ca = (msg.text or "").strip()
        if not ca or len(ca) < 20:
            await msg.reply_text("Please send a valid token contract address.")
            return
        await msg.reply_text("🔎 Looking up token information. Please wait...")
        try:
            info = await asyncio.to_thread(find_token_data, ca)
            state["ad_text"] = make_ca_post(info)
            state["photo_file_id"] = None
            state["ca_address"] = ca
            state["step"] = "draft_ready"
            USER_STATE[uid] = state
            if info.get("image"):
                try:
                    file = await context.bot.send_photo(
                        uid, photo=info["image"], caption="Token image found. It can be used in your post."
                    )
                    state["photo_file_id"] = file.photo[-1].file_id
                except TelegramError:
                    pass
            await send_draft_preview_message(uid, context, state)
        except Exception as e:
            log.info("CA lookup failed: %s", e)
            await msg.reply_text(
                f"❌ Could not create a token post: {esc(e)}\n"
                "Check the contract address and try again."
            )
        return

    if step == "manual_edit":
        if not msg.text:
            await msg.reply_text("Please send the updated advertisement text.")
            return
        state["ad_text"] = msg.text_html or html.escape(msg.text)
        state["step"] = "draft_ready"
        USER_STATE[uid] = state
        await send_draft_preview_message(uid, context, state)
        return


async def send_draft_preview_message(uid, context, state):
    preview = (
        "👀 <b>POST PREVIEW</b>\n\n" + state.get("ad_text", "") +
        "\n\nReview your post. Submit it for owner approval when ready."
    )
    keyboard = kb([
        [("✏️ Edit Post", "draftedit"), ("✅ Submit for Approval", "draftsubmit")],
        [("❌ Cancel Draft", "draftcancel")],
    ])
    photo = state.get("photo_file_id")
    try:
        if photo:
            m = await context.bot.send_photo(
                uid, photo=photo, caption=preview, parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        else:
            m = await context.bot.send_message(
                uid, preview, parse_mode=ParseMode.HTML, reply_markup=keyboard,
                disable_web_page_preview=True,
            )
        USER_PANEL[uid] = m.message_id
        state["step"] = "draft_preview"
        USER_STATE[uid] = state
    except TelegramError:
        log.exception("Preview failed")


async def submit_draft_for_owner(query, context):
    uid = query.from_user.id
    state = USER_STATE.get(uid, {})
    if state.get("step") not in ("draft_preview", "draft_ready"):
        await safe_edit(query, "Draft session expired. Please start again.", main_keyboard())
        return
    payment_id = state.get("payment_id")
    if not payment_id:
        # Restore selected approved payment if panel was refreshed.
        payment = await get_approved_payment(uid)
        payment_id = payment["id"] if payment else None
    if not payment_id:
        await safe_edit(query, "No unused approved payment found.", main_keyboard())
        return
    with db() as con:
        cur = con.execute(
            """INSERT INTO orders(user_id,payment_id,channel,package_key,post_type,ad_text,
               photo_file_id,ca_address,status,created_at)
               VALUES(?,?,?,?,?,?,?,?, 'owner_review', ?)""",
            (uid, payment_id, state["channel"], state["package"], state.get("post_type"),
             state.get("ad_text"), state.get("photo_file_id"), state.get("ca_address"), now_ts()),
        )
        order_id = cur.lastrowid
    state["step"] = "owner_review"
    USER_STATE[uid] = state
    order_text = (
        "🛡️ <b>NEW ADVERTISEMENT — OWNER APPROVAL REQUIRED</b>\n\n"
        f"<b>Order:</b> #{order_id}\n"
        f"<b>Customer:</b> {user_link(uid, query.from_user.username)}\n"
        f"<b>User ID:</b> <code>{uid}</code>\n"
        f"<b>Channel:</b> {esc(state['channel'])}\n"
        f"<b>Package:</b> {esc(package_text(state['package']))}\n\n"
        f"{state.get('ad_text','')}"
    )
    try:
        if state.get("photo_file_id"):
            await context.bot.send_photo(
                ADMIN_ID, photo=state["photo_file_id"], caption=order_text[:1024],
                parse_mode=ParseMode.HTML,
                reply_markup=kb([[
                    ("✅ Approve & Publish", f"postapprove:{order_id}"),
                    ("❌ Reject Post", f"postreject:{order_id}"),
                ]]),
            )
            if len(order_text) > 1024:
                await context.bot.send_message(ADMIN_ID, order_text[1024:], parse_mode=ParseMode.HTML)
        else:
            await context.bot.send_message(
                ADMIN_ID, order_text, parse_mode=ParseMode.HTML,
                reply_markup=kb([[
                    ("✅ Approve & Publish", f"postapprove:{order_id}"),
                    ("❌ Reject Post", f"postreject:{order_id}"),
                ]]),
                disable_web_page_preview=True,
            )
    except TelegramError:
        log.exception("Owner notification failed")
        await safe_edit(query, "Could not notify owner. Please contact support.", main_keyboard())
        return
    await safe_edit(
        query,
        f"✅ <b>Order #{order_id} submitted.</b>\n\n"
        "Your advertisement is waiting for owner approval. "
        "It will only be published after approval.",
        main_keyboard(),
    )


async def publish_order(order_id, context):
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            raise ValueError("Order not found")
        if order["status"] == "published":
            return order
    channel = order["channel"]
    ad_text = order["ad_text"] or ""
    photo = order["photo_file_id"]
    if photo:
        sent = await context.bot.send_photo(
            chat_id=channel, photo=photo, caption=ad_text[:1024],
            parse_mode=ParseMode.HTML,
        )
        if len(ad_text) > 1024:
            await context.bot.send_message(channel, ad_text[1024:], parse_mode=ParseMode.HTML)
    else:
        sent = await context.bot.send_message(
            chat_id=channel, text=ad_text, parse_mode=ParseMode.HTML,
            disable_web_page_preview=False,
        )
    try:
        await context.bot.pin_chat_message(
            chat_id=channel, message_id=sent.message_id, disable_notification=True
        )
    except TelegramError:
        log.exception("Post sent but pin failed")
    package = PACKAGES[order["package_key"]]
    unpin_at = None if package["days"] == 0 else now_ts() + package["days"] * 86400
    with db() as con:
        con.execute(
            """UPDATE orders SET status='published',message_id=?,published_at=?,unpin_at=?
               WHERE id=?""",
            (sent.message_id, now_ts(), unpin_at, order_id),
        )
    if unpin_at:
        context.job_queue.run_once(
            unpin_job, when=package["days"] * 86400,
            data={"channel": channel, "message_id": sent.message_id, "order_id": order_id},
            name=f"unpin-{order_id}",
        )
    return order


async def unpin_job(context: ContextTypes.DEFAULT_TYPE):
    data = context.job.data
    try:
        await context.bot.unpin_chat_message(
            chat_id=data["channel"], message_id=data["message_id"]
        )
        with db() as con:
            con.execute("UPDATE orders SET status='expired' WHERE id=?", (data["order_id"],))
    except TelegramError:
        log.exception("Automatic unpin failed for order %s", data["order_id"])


async def restore_unpin_jobs(app):
    with db() as con:
        rows = con.execute(
            "SELECT id,channel,message_id,unpin_at FROM orders "
            "WHERE status='published' AND unpin_at IS NOT NULL"
        ).fetchall()
    for row in rows:
        remaining = max(1, row["unpin_at"] - now_ts())
        app.job_queue.run_once(
            unpin_job, when=remaining,
            data={"channel": row["channel"], "message_id": row["message_id"], "order_id": row["id"]},
            name=f"unpin-{row['id']}",
        )


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    uid = q.from_user.id

    if data == "home":
        await home(q, context)
    elif data == "plans":
        await safe_edit(q, await plans_text(), back_keyboard())
    elif data == "buy":
        await begin_buy(q, context)
    elif data.startswith("package:"):
        await select_network(q, context, data.split(":", 1)[1])
    elif data.startswith("network:"):
        await send_wallet(q, context, data.split(":", 1)[1])
    elif data == "submit":
        await start_submit(q, context)
    elif data.startswith("choose_channel:"):
        state = USER_STATE.get(uid, {})
        state["channel_index"] = int(data.split(":")[1])
        USER_STATE[uid] = state
        await ask_post_type(q, context)
    elif data == "postmanual":
        await begin_manual(q)
    elif data == "postca":
        await begin_ca(q)
    elif data == "guide":
        await show_guide(q)
    elif data == "status":
        await show_status(q, context)
    elif data == "referrals":
        await show_referrals(q, context)
    elif data == "public":
        await safe_edit(q, f"📢 <b>Public Channel</b>\n\n{esc(PUBLIC_CHANNEL)}",
                        kb([[("Open Channel", "open_public")], [("⬅️ Back", "home")]]))
    elif data == "open_public":
        await q.message.reply_text(PUBLIC_CHANNEL, disable_web_page_preview=True)
    elif data == "support":
        await safe_edit(q, f"🆘 <b>Support</b>\n\nContact: {esc(SUPPORT)}",
                        kb([[("Contact Support", "open_support")], [("⬅️ Back", "home")]]))
    elif data == "open_support":
        await q.message.reply_text(SUPPORT, disable_web_page_preview=True)
    elif data == "draftedit":
        state = USER_STATE.get(uid, {})
        state["step"] = "manual_edit"
        USER_STATE[uid] = state
        await safe_edit(q, "✏️ Send the complete updated post text. The current text will be replaced.",
                        back_keyboard())
    elif data == "draftcancel":
        USER_STATE.pop(uid, None)
        await safe_edit(q, "❌ Draft cancelled.", main_keyboard())
    elif data == "draftsubmit":
        await submit_draft_for_owner(q, context)
    elif data.startswith("payapprove:") or data.startswith("payreject:"):
        if uid != ADMIN_ID:
            await q.answer("Admin only.", show_alert=True)
            return
        action, raw_id = data.split(":")
        payment_id = int(raw_id)
        status = "approved" if action == "payapprove" else "rejected"
        with db() as con:
            payment = con.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
            if not payment or payment["status"] != "pending":
                await safe_edit(q, "This payment has already been reviewed.")
                return
            con.execute(
                "UPDATE payments SET status=?,reviewed_at=?,reviewer=? WHERE id=?",
                (status, now_ts(), uid, payment_id),
            )
        if status == "approved":
            message = (
                "✅ Your payment has been approved!\n\n"
                "You can now tap Submit Post and create your advertisement."
            )
            await safe_edit(q, f"✅ Payment #{payment_id} approved.", None)
        else:
            message = (
                "❌ Your payment was rejected. Please contact support if you believe this is a mistake."
            )
            await safe_edit(q, f"❌ Payment #{payment_id} rejected.", None)
        try:
            await context.bot.send_message(payment["user_id"], message)
        except TelegramError:
            pass
    elif data.startswith("postapprove:") or data.startswith("postreject:"):
        if uid != ADMIN_ID:
            await q.answer("Admin only.", show_alert=True)
            return
        action, raw_id = data.split(":")
        order_id = int(raw_id)
        with db() as con:
            order = con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if not order or order["status"] != "owner_review":
                await safe_edit(q, "This post has already been reviewed.")
                return
            if action == "postreject":
                con.execute("UPDATE orders SET status='rejected' WHERE id=?", (order_id,))
        if action == "postreject":
            await safe_edit(q, f"❌ Post #{order_id} rejected.")
            try:
                await context.bot.send_message(
                    order["user_id"],
                    f"❌ Your advertisement order #{order_id} was rejected by the owner. "
                    "Please contact support for details.",
                )
            except TelegramError:
                pass
        else:
            try:
                await publish_order(order_id, context)
                await safe_edit(q, f"✅ Post #{order_id} published and pinned in {esc(order['channel'])}.")
                await context.bot.send_message(
                    order["user_id"],
                    f"🎉 Your advertisement order #{order_id} has been approved, published and pinned in {order['channel']}!",
                )
            except Exception as e:
                log.exception("Publishing failed")
                await safe_edit(q, f"❌ Could not publish order #{order_id}: {esc(e)}")
    else:
        await q.answer("Unknown option.", show_alert=True)


async def my_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = await active_orders(update.effective_user.id)
    if not rows:
        await update.effective_message.reply_text("You have no orders yet.")
        return
    lines = ["📦 Your latest orders:"]
    for r in rows:
        lines.append(f'#{r["id"]} — {r["status"]} — {r["channel"]}')
    await update.effective_message.reply_text("\n".join(lines))


async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    with db() as con:
        users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        pending = con.execute("SELECT COUNT(*) n FROM payments WHERE status='pending'").fetchone()["n"]
        review = con.execute("SELECT COUNT(*) n FROM orders WHERE status='owner_review'").fetchone()["n"]
        published = con.execute("SELECT COUNT(*) n FROM orders WHERE status='published'").fetchone()["n"]
    await update.effective_message.reply_text(
        f"📊 Admin Stats\nUsers: {users}\nPending payments: {pending}\n"
        f"Posts awaiting approval: {review}\nCurrently published: {published}"
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.exception("Unhandled bot error", exc_info=context.error)


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is missing.")
    init_db()
    async def post_init(application):
        await restore_unpin_jobs(application)

    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("orders", my_orders))
    app.add_handler(CommandHandler("adminstats", admin_stats))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(
        filters.TEXT | filters.PHOTO, handle_text_or_photo
    ))
    app.add_error_handler(error_handler)
    log.info("Crypto Evolution VIP bot starting...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
