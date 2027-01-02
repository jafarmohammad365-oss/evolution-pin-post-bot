
import os
import re
import json
import asyncio
import logging
import sqlite3
import urllib.request
from datetime import timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# ==========================================
# YOUR ORIGINAL BOT SETTINGS
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

CHANNELS = [
    {
        "name": "Crypto Evolution Calls",
        "username": "@Crypto_Evolution_Calls"
    }
]

SUPPORT = "https://t.me/Eric_hoover2"

SOL_WALLET = "5pT6zB3LcVZ9AkKLaWqKDpyiS9rFwGLcRiESuFe2Jo8Q"
BNB_WALLET = "0xc6A81767ae94D66b0ddA9EFB5815009E26D05105"

PACKAGES = {
    "6": {"days": 6, "price": 40},
    "10": {"days": 10, "price": 60},
    "12": {"days": 12, "price": 80},
    "life": {"days": 0, "price": 150}
}

DB = "orders.db"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


# ==========================================
# DATABASE
# ==========================================

def db():
    return sqlite3.connect(DB)


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user INTEGER NOT NULL,
                channel TEXT NOT NULL,
                package TEXT NOT NULL,
                network TEXT NOT NULL,
                tx_hash TEXT NOT NULL,
                ad TEXT DEFAULT '',
                status TEXT NOT NULL,
                post_id INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                image_url TEXT DEFAULT ''
            )
        """)

        # Upgrade existing database safely
        columns = [
            row[1] for row in
            con.execute("PRAGMA table_info(orders)").fetchall()
        ]

        if "image_url" not in columns:
            con.execute(
                "ALTER TABLE orders ADD COLUMN image_url TEXT DEFAULT ''"
            )


def create_order(user, channel, package, network, tx_hash):
    with db() as con:
        cur = con.execute("""
            INSERT INTO orders
            (user, channel, package, network, tx_hash, status)
            VALUES (?, ?, ?, ?, ?, 'pending_payment')
        """, (user, channel, package, network, tx_hash))
        return str(cur.lastrowid)


def get_order(oid):
    with db() as con:
        row = con.execute(
            "SELECT * FROM orders WHERE id=?", (int(oid),)
        ).fetchone()

    if not row:
        return None

    keys = [
        "id", "user", "channel", "package", "network",
        "tx_hash", "ad", "status", "post_id",
        "created_at", "image_url"
    ]
    return dict(zip(keys, row))


def update_order(oid, field, value):
    allowed = {"status", "ad", "post_id", "image_url"}
    if field not in allowed:
        return

    with db() as con:
        con.execute(
            f"UPDATE orders SET {field}=? WHERE id=?",
            (value, int(oid))
        )


def user_orders(uid):
    with db() as con:
        return con.execute("""
            SELECT id, package, status
            FROM orders WHERE user=?
            ORDER BY id DESC LIMIT 20
        """, (uid,)).fetchall()


# ==========================================
# KEYBOARDS
# ==========================================

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Select Channel", callback_data="channels")],
        [InlineKeyboardButton("👑 VIP Packages", callback_data="prices")],
        [InlineKeyboardButton("📖 Customer Guide", callback_data="guide")],
        [InlineKeyboardButton("📋 My Orders", callback_data="myorders")],
        [InlineKeyboardButton("📞 Support", url=SUPPORT)]
    ])


def channel_keyboard():
    rows = []
    for i, channel in enumerate(CHANNELS):
        rows.append([
            InlineKeyboardButton(
                f"📢 {channel['name']}",
                callback_data=f"channel_{i}"
            )
        ])
    rows.append([
        InlineKeyboardButton("⬅️ Back", callback_data="home")
    ])
    return InlineKeyboardMarkup(rows)


def package_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("6 Days - $40", callback_data="pkg_6")],
        [InlineKeyboardButton("10 Days - $60", callback_data="pkg_10")],
        [InlineKeyboardButton("12 Days - $80", callback_data="pkg_12")],
        [InlineKeyboardButton("Lifetime - $150", callback_data="pkg_life")],
        [InlineKeyboardButton("⬅️ Back", callback_data="channels")],
        [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
    ])


def network_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("USDT - BNB (BEP20)", callback_data="net_bnb")],
        [InlineKeyboardButton("USDT - Solana (SPL)", callback_data="net_sol")],
        [InlineKeyboardButton("⬅️ Back", callback_data="prices")],
        [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
    ])


def ad_method_keyboard(oid):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "✍️ I Will Create My Own Post",
            callback_data=f"manual_{oid}"
        )],
        [InlineKeyboardButton(
            "🤖 Create Post for Me (CA Address)",
            callback_data=f"ca_{oid}"
        )],
        [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
    ])


def draft_keyboard(oid):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "✅ Submit for Approval",
            callback_data=f"draftsubmit_{oid}"
        )],
        [InlineKeyboardButton(
            "✏️ Edit Post",
            callback_data=f"draftedit_{oid}"
        )],
        [InlineKeyboardButton(
            "❌ Cancel Draft",
            callback_data=f"draftcancel_{oid}"
        )]
    ])


def admin_ad_keyboard(oid):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✅ Owner Approve & Publish",
                callback_data=f"adapprove_{oid}"
            ),
            InlineKeyboardButton(
                "❌ Reject",
                callback_data=f"adreject_{oid}"
            )
        ]
    ])


# ==========================================
# SCREEN SYSTEM
# ==========================================

async def edit_screen(query, context, text, keyboard):
    await query.edit_message_text(
        text=text,
        reply_markup=keyboard
    )

    context.user_data["menu_chat_id"] = query.message.chat_id
    context.user_data["menu_message_id"] = query.message.message_id


async def user_screen(context, uid, text, keyboard=None):
    chat_id = context.user_data.get("menu_chat_id", uid)
    message_id = context.user_data.get("menu_message_id")

    if message_id:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=keyboard
            )
            return
        except Exception:
            logger.warning("Could not edit menu message")

    sent = await context.bot.send_message(
        chat_id=uid,
        text=text,
        reply_markup=keyboard
    )

    context.user_data["menu_chat_id"] = sent.chat_id
    context.user_data["menu_message_id"] = sent.message_id


async def subscriber_count(context, channel):
    try:
        return str(await context.bot.get_chat_member_count(
            channel["username"]
        ))
    except Exception:
        return "Unavailable"


# ==========================================
# DEXSCREENER CA LOOKUP
# ==========================================

def fetch_token_details_sync(ca):
    """
    Search DexScreener and require an exact contract match.
    """

    url = (
        "https://api.dexscreener.com/latest/dex/search"
        "?q=" + urllib.parse.quote(ca)
    )

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))

    pairs = data.get("pairs") or []

    matches = []

    for pair in pairs:
        base = pair.get("baseToken") or {}
        quote = pair.get("quoteToken") or {}

        base_address = (base.get("address") or "").lower()
        quote_address = (quote.get("address") or "").lower()

        if ca.lower() == base_address:
            token = base
        elif ca.lower() == quote_address:
            token = quote
        else:
            continue

        liquidity = pair.get("liquidity") or {}
        liquidity_usd = float(liquidity.get("usd") or 0)

        matches.append((liquidity_usd, pair, token))

    if not matches:
        return None

    matches.sort(key=lambda x: x[0], reverse=True)

    liquidity_usd, pair, token = matches[0]

    txns = pair.get("txns") or {}
    h24 = txns.get("h24") or {}

    volume = pair.get("volume") or {}
    price_change = pair.get("priceChange") or {}

    info = pair.get("info") or {}
    websites = info.get("websites") or []
    socials = info.get("socials") or []

    website = ""
    telegram = ""
    twitter = ""

    for item in websites:
        if item.get("url"):
            website = item["url"]
            break

    for item in socials:
        kind = (item.get("type") or "").lower()
        link = item.get("url") or ""

        if "telegram" in kind:
            telegram = link
        elif kind in ("twitter", "x"):
            twitter = link

    return {
        "name": token.get("name") or "Unknown",
        "symbol": token.get("symbol") or "Unknown",
        "address": token.get("address") or ca,
        "chain": pair.get("chainId") or "Unknown",
        "dex": pair.get("dexId") or "Unknown",
        "price": pair.get("priceUsd") or "N/A",
        "market_cap": pair.get("marketCap") or pair.get("fdv") or "N/A",
        "fdv": pair.get("fdv") or "N/A",
        "liquidity": liquidity_usd,
        "volume": volume.get("h24") or 0,
        "change": price_change.get("h24") or 0,
        "buys": h24.get("buys") or 0,
        "sells": h24.get("sells") or 0,
        "pair_url": pair.get("url") or "",
        "website": website,
        "telegram": telegram,
        "twitter": twitter,
        "image": (info.get("imageUrl") or "")
    }


async def fetch_token_details(ca):
    return await asyncio.to_thread(fetch_token_details_sync, ca)


def money(value):
    try:
        return "${:,.2f}".format(float(value))
    except (ValueError, TypeError):
        return str(value)


def make_token_post(info):
    links = []

    if info["website"]:
        links.append("🌐 Website: " + info["website"])

    if info["telegram"]:
        links.append("💬 Telegram: " + info["telegram"])

    if info["twitter"]:
        links.append("🐦 X/Twitter: " + info["twitter"])

    if info["pair_url"]:
        links.append("📊 Chart: " + info["pair_url"])

    links_text = "\n".join(links) if links else "No social links found."

    return (
        "🚀 " + info["name"] + " ($" + info["symbol"] + ")\n\n"
        "🔥 TOKEN INFORMATION\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⛓ Chain: " + str(info["chain"]) + "\n"
        "🏦 DEX: " + str(info["dex"]) + "\n"
        "💵 Price: " + money(info["price"]) + "\n"
        "📈 Market Cap: " + money(info["market_cap"]) + "\n"
        "💎 FDV: " + money(info["fdv"]) + "\n"
        "💧 Liquidity: " + money(info["liquidity"]) + "\n"
        "📊 24h Volume: " + money(info["volume"]) + "\n"
        "📉 24h Change: " + str(info["change"]) + "%\n"
        "🟢 24h Buys: " + str(info["buys"]) + "\n"
        "🔴 24h Sells: " + str(info["sells"]) + "\n\n"
        "🔗 OFFICIAL LINKS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        + links_text + "\n\n"
        "📜 Contract Address:\n"
        + info["address"] + "\n\n"
        "⚠️ DYOR. Crypto assets involve risk. "
        "This post is promotional information, not financial advice."
    )


# ==========================================
# CUSTOMER GUIDE
# ==========================================

GUIDE = """
📖 CRYPTO EVOLUTION VIP GUIDE

1. Select your channel.
2. Choose a VIP package.
3. Select payment network.
4. Pay the exact USDT amount.
5. Send your Transaction Hash.
6. Admin manually verifies payment.
7. After payment approval, choose:

✍️ Create your own advertisement
OR
🤖 Send your Token CA Address.

8. Review your advertisement preview.
9. Submit it for owner approval.
10. After owner approval, the bot publishes and pins it.

VIP PACKAGES:

6 Days = $40
10 Days = $60
12 Days = $80
Lifetime = $150

PAYMENT NETWORKS:

• USDT BNB Smart Chain (BEP20)
• USDT Solana (SPL)

IMPORTANT:

Payment is manually checked.
A transaction hash is not payment approval.
Posts require owner approval before publication.
"""


# ==========================================
# START AND COMMANDS
# ==========================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    channel = CHANNELS[0]
    count = await subscriber_count(context, channel)

    sent = await update.effective_message.reply_text(
        "🚀 WELCOME TO CRYPTO EVOLUTION VIP BOT\n\n"
        f"📢 Channel: {channel['name']}\n"
        f"👥 Subscribers: {count}\n\n"
        "Choose an option:",
        reply_markup=main_keyboard()
    )

    context.user_data["menu_chat_id"] = sent.chat_id
    context.user_data["menu_message_id"] = sent.message_id
    context.user_data.pop("flow", None)


async def prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "👑 VIP ADVERTISEMENT PACKAGES\n\n"
        "6 Days = $40\n"
        "10 Days = $60\n"
        "12 Days = $80\n"
        "Lifetime = $150\n\n"
        "Select a channel to order.",
        reply_markup=main_keyboard()
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.effective_message.reply_text("Admin only!")
        return

    with db() as con:
        rows = con.execute(
            "SELECT status, COUNT(*) FROM orders GROUP BY status"
        ).fetchall()

    counts = dict(rows)

    await update.effective_message.reply_text(
        "📊 ADMIN STATISTICS\n\n"
        f"Total orders: {sum(counts.values())}\n"
        f"Pending payment: {counts.get('pending_payment', 0)}\n"
        f"Awaiting ad: {counts.get('awaiting_ad', 0)}\n"
        f"Draft: {counts.get('draft_ad', 0)}\n"
        f"Pending owner approval: {counts.get('pending_ad', 0)}\n"
        f"Published: {counts.get('published', 0)}\n"
        f"Rejected: {counts.get('rejected', 0)}"
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("flow", None)

    await user_screen(
        context,
        update.effective_user.id,
        "❌ Current process cancelled.\n\nChoose an option:",
        main_keyboard()
    )


# ==========================================
# SEND DRAFT TO OWNER
# ==========================================

async def send_to_owner(context, order):
    oid = order["id"]

    text = (
        "📢 NEW ADVERTISEMENT - OWNER REVIEW\n\n"
        f"Order: #{oid}\n"
        f"Customer ID: {order['user']}\n"
        f"Channel: {order['channel']}\n"
        f"Package: {order['package']}\n\n"
        "ADVERTISEMENT:\n\n"
        + (order["ad"] or "")
    )

    if len(text) > 4000:
        text = text[:3900] + "\n\n[Text shortened for review]"

    await context.bot.send_message(
        chat_id=ADMIN_ID,
        text=text,
        reply_markup=admin_ad_keyboard(oid)
    )


# ==========================================
# PUBLISH APPROVED POST
# ==========================================

async def publish_order(context, order):
    channel = order["channel"]
    ad = order["ad"]
    image = order.get("image_url") or ""

    # Send image when available, then send full text.
    if image:
        try:
            await context.bot.send_photo(
                chat_id=channel,
                photo=image
            )
        except Exception:
            logger.exception("Image sending failed; sending text only")

    sent = await context.bot.send_message(
        chat_id=channel,
        text="📢 ADVERTISEMENT\n\n" + ad
    )

    await context.bot.pin_chat_message(
        chat_id=channel,
        message_id=sent.message_id
    )

    update_order(order["id"], "status", "published")
    update_order(order["id"], "post_id", sent.message_id)

    days = PACKAGES.get(order["package"], {}).get("days", 0)

    if days > 0 and context.job_queue:
        context.job_queue.run_once(
            unpin_post,
            when=timedelta(days=days),
            data={
                "channel": channel,
                "message_id": sent.message_id,
                "order_id": order["id"]
            },
            name=f"unpin_{order['id']}"
        )

    await context.bot.send_message(
        chat_id=order["user"],
        text=(
            f"🎉 ORDER #{order['id']} PUBLISHED!\n\n"
            "Your advertisement has been posted and pinned."
        )
    )


async def unpin_post(context: ContextTypes.DEFAULT_TYPE):
    job = context.job

    try:
        await context.bot.unpin_chat_message(
            chat_id=job.data["channel"],
            message_id=job.data["message_id"]
        )

        update_order(job.data["order_id"], "status", "expired")

    except Exception:
        logger.exception("Automatic unpin failed")


# ==========================================
# BUTTON HANDLER
# ==========================================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    uid = query.from_user.id
    data = query.data

    # HOME
    if data == "home":
        context.user_data.pop("flow", None)
        channel = CHANNELS[0]
        count = await subscriber_count(context, channel)

        await edit_screen(
            query, context,
            "🚀 CRYPTO EVOLUTION VIP BOT\n\n"
            f"📢 {channel['name']}\n"
            f"👥 Subscribers: {count}\n\n"
            "Choose an option:",
            main_keyboard()
        )
        return

    # GUIDE
    if data == "guide":
        await edit_screen(
            query, context, GUIDE,
            InlineKeyboardMarkup([
                [InlineKeyboardButton("📢 Select Channel", callback_data="channels")],
                [InlineKeyboardButton("⬅️ Back", callback_data="home")],
                [InlineKeyboardButton("📞 Support", url=SUPPORT)]
            ])
        )
        return

    # CHANNELS
    if data == "channels":
        await edit_screen(
            query, context,
            "📢 SELECT AN AVAILABLE CHANNEL:",
            channel_keyboard()
        )
        return

    # SELECT CHANNEL
    if data.startswith("channel_"):
        try:
            index = int(data.split("_")[1])
            channel = CHANNELS[index]
        except (ValueError, IndexError):
            await query.answer("Invalid channel!", show_alert=True)
            return

        context.user_data["flow"] = {
            "channel": channel["username"]
        }

        count = await subscriber_count(context, channel)

        await edit_screen(
            query, context,
            f"✅ Selected: {channel['name']}\n"
            f"👥 Subscribers: {count}\n\n"
            "Select your VIP package:",
            package_keyboard()
        )
        return

    # PRICES
    if data == "prices":
        await edit_screen(
            query, context,
            "👑 VIP PACKAGES\n\n"
            "6 Days = $40\n"
            "10 Days = $60\n"
            "12 Days = $80\n"
            "Lifetime = $150",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("📢 Select Channel", callback_data="channels")],
                [InlineKeyboardButton("⬅️ Back", callback_data="home")]
            ])
        )
        return

    # MY ORDERS
    if data == "myorders":
        found = user_orders(uid)

        if found:
            lines = []
            for oid, package, status in found:
                duration = "Lifetime" if package == "life" else f"{package} Days"
                lines.append(f"Order #{oid} | {duration} | {status}")

            text = "📋 YOUR ORDERS\n\n" + "\n".join(lines)
        else:
            text = "You have no orders yet."

        await edit_screen(
            query, context, text,
            InlineKeyboardMarkup([
                [InlineKeyboardButton("📢 New Order", callback_data="channels")],
                [InlineKeyboardButton("⬅️ Back", callback_data="home")]
            ])
        )
        return

    # PACKAGE
    if data.startswith("pkg_"):
        key = data[4:]
        flow = context.user_data.get("flow", {})

        if key not in PACKAGES or not flow.get("channel"):
            await edit_screen(
                query, context,
                "Please select a channel first.",
                channel_keyboard()
            )
            return

        flow["package"] = key

        await edit_screen(
            query, context,
            f"👑 Package: {key}\n"
            f"💰 Price: ${PACKAGES[key]['price']}\n\n"
            "Choose payment network:",
            network_keyboard()
        )
        return

    # NETWORK
    if data.startswith("net_"):
        flow = context.user_data.get("flow", {})
        network = data[4:]

        if not flow.get("package") or not flow.get("channel"):
            await edit_screen(
                query, context,
                "Please start again.",
                main_keyboard()
            )
            return

        if network == "bnb":
            wallet = BNB_WALLET
            network_name = "BNB Smart Chain (BEP20)"
            token = "USDT BEP20"
        elif network == "sol":
            wallet = SOL_WALLET
            network_name = "Solana (SPL)"
            token = "USDT SPL"
        else:
            return

        flow["network"] = network
        flow["step"] = "hash"

        price = PACKAGES[flow["package"]]["price"]

        await edit_screen(
            query, context,
            "💳 PAYMENT DETAILS\n\n"
            f"Network: {network_name}\n"
            f"Token: {token}\n"
            f"Amount: ${price} USD\n\n"
            f"Wallet Address:\n{wallet}\n\n"
            "After payment, send your Transaction Hash here.\n\n"
            "⚠️ Use the correct network and token.\n"
            "Admin will manually verify payment.",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Back", callback_data=f"pkg_{flow['package']}")],
                [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
            ])
        )
        return

    # PAYMENT APPROVAL / REJECTION
    if data.startswith("payapprove_") or data.startswith("payreject_"):
        if uid != ADMIN_ID:
            await query.answer("Admin only!", show_alert=True)
            return

        action, oid = data.split("_", 1)
        order = get_order(oid)

        if not order or order["status"] != "pending_payment":
            await query.edit_message_text("Order not found or already processed.")
            return

        if action == "payapprove":
            update_order(oid, "status", "awaiting_ad")

            await context.bot.send_message(
                chat_id=order["user"],
                text=(
                    f"✅ PAYMENT APPROVED - ORDER #{oid}\n\n"
                    "Now choose how you want to create your advertisement:"
                ),
                reply_markup=ad_method_keyboard(oid)
            )

            await query.edit_message_text(
                f"✅ Payment approved for Order #{oid}."
            )
        else:
            update_order(oid, "status", "rejected")

            await context.bot.send_message(
                chat_id=order["user"],
                text=f"❌ Payment for Order #{oid} was rejected. Contact support."
            )

            await query.edit_message_text(
                f"❌ Payment for Order #{oid} rejected."
            )
        return

    # CUSTOMER CHOOSES OWN POST
    if data.startswith("manual_"):
        oid = data.split("_", 1)[1]
        order = get_order(oid)

        if not order or order["user"] != uid or order["status"] != "awaiting_ad":
            await query.answer("This order is not available.", show_alert=True)
            return

        context.user_data["flow"] = {
            "step": "manual_ad",
            "order_id": oid
        }

        await edit_screen(
            query, context,
            "✍️ CREATE YOUR OWN POST\n\n"
            "Send your advertisement text now.\n"
            "You will receive a preview before submitting it for approval.",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("❌ Cancel", callback_data="home")]
            ])
        )
        return

    # CUSTOMER CHOOSES CA POST
    if data.startswith("ca_"):
        oid = data.split("_", 1)[1]
        order = get_order(oid)

        if not order or order["user"] != uid or order["status"] != "awaiting_ad":
            await query.answer("This order is not available.", show_alert=True)
            return

        context.user_data["flow"] = {
            "step": "ca",
            "order_id": oid
        }

        await edit_screen(
            query, context,
            "🤖 AUTOMATIC TOKEN POST\n\n"
            "Send your Token Contract Address (CA).\n\n"
            "The bot will search DexScreener for matching token information and prepare an advertisement.\n\n"
            "⚠️ Only exact contract-address matches are accepted.",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Back", callback_data=f"manual_{oid}")],
                [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
            ])
        )
        return

    # CUSTOMER SUBMITS DRAFT FOR OWNER APPROVAL
    if data.startswith("draftsubmit_"):
        oid = data.split("_", 1)[1]
        order = get_order(oid)

        if (
            not order or order["user"] != uid
            or order["status"] != "draft_ad"
            or not order["ad"]
        ):
            await query.answer("Draft not available.", show_alert=True)
            return

        update_order(oid, "status", "pending_ad")
        order = get_order(oid)

        await send_to_owner(context, order)

        await query.edit_message_text(
            f"✅ Your advertisement for Order #{oid} has been sent to the owner for approval.\n\n"
            "It will be published only after approval."
        )
        return

    # EDIT DRAFT
    if data.startswith("draftedit_"):
        oid = data.split("_", 1)[1]
        order = get_order(oid)

        if not order or order["user"] != uid or order["status"] != "draft_ad":
            await query.answer("Draft not available.", show_alert=True)
            return

        context.user_data["flow"] = {
            "step": "edit_ad",
            "order_id": oid
        }

        await edit_screen(
            query, context,
            "✏️ EDIT YOUR ADVERTISEMENT\n\n"
            "Send the complete updated advertisement text.",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
            ])
        )
        return

    # CANCEL DRAFT
    if data.startswith("draftcancel_"):
        oid = data.split("_", 1)[1]
        order = get_order(oid)

        if not order or order["user"] != uid or order["status"] != "draft_ad":
            await query.answer("Draft not available.", show_alert=True)
            return

        update_order(oid, "status", "awaiting_ad")
        update_order(oid, "ad", "")
        update_order(oid, "image_url", "")

        context.user_data.pop("flow", None)

        await query.edit_message_text(
            "❌ Draft cancelled.\n\nYou can start again from the main menu."
        )
        return

    # OWNER APPROVES AD
    if data.startswith("adapprove_") or data.startswith("adreject_"):
        if uid != ADMIN_ID:
            await query.answer("Owner/Admin only!", show_alert=True)
            return

        action, oid = data.split("_", 1)
        order = get_order(oid)

        if not order or order["status"] != "pending_ad":
            await query.edit_message_text(
                "Advertisement not found or already processed."
            )
            return

        if action == "adapprove":
            try:
                await publish_order(context, order)

                await query.edit_message_text(
                    f"✅ ORDER #{oid} PUBLISHED AND PINNED."
                )

            except Exception:
                logger.exception("Publishing failed")
                await query.answer(
                    "Publishing failed. Check bot admin permissions.",
                    show_alert=True
                )

        else:
            update_order(oid, "status", "ad_rejected")

            await context.bot.send_message(
                chat_id=order["user"],
                text=(
                    f"❌ Advertisement for Order #{oid} was rejected.\n"
                    "Please contact support."
                )
            )

            await query.edit_message_text(
                f"❌ Advertisement for Order #{oid} rejected."
            )
        return


# ==========================================
# CUSTOMER MESSAGE INPUT
# ==========================================

async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    msg = update.effective_message
    flow = context.user_data.get("flow", {})

    # TRANSACTION HASH
    if flow.get("step") == "hash":
        tx_hash = (msg.text or "").strip()

        if len(tx_hash) < 20:
            await user_screen(
                context, uid,
                "❌ Transaction Hash looks too short.\n"
                "Please send the correct transaction hash.",
                main_keyboard()
            )
            return

        oid = create_order(
            user=uid,
            channel=flow["channel"],
            package=flow["package"],
            network=flow["network"],
            tx_hash=tx_hash
        )

        package = PACKAGES[flow["package"]]
        duration = (
            "Lifetime" if package["days"] == 0
            else f"{package['days']} Days"
        )

        network_name = (
            "BNB Smart Chain BEP20"
            if flow["network"] == "bnb"
            else "Solana SPL"
        )

        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "✅ Approve Payment",
                callback_data=f"payapprove_{oid}"
            ),
            InlineKeyboardButton(
                "❌ Reject Payment",
                callback_data=f"payreject_{oid}"
            )
        ]])

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "💳 NEW PAYMENT FOR VERIFICATION\n\n"
                f"Order: #{oid}\n"
                f"Customer ID: {uid}\n"
                f"Channel: {flow['channel']}\n"
                f"Package: {duration}\n"
                f"Amount: ${package['price']}\n"
                f"Network: {network_name}\n\n"
                f"Transaction Hash:\n{tx_hash}\n\n"
                "Verify the correct chain, USDT token, amount and wallet."
            ),
            reply_markup=keyboard
        )

        flow.clear()

        await user_screen(
            context, uid,
            f"✅ Transaction Hash received.\n\n"
            f"Order: #{oid}\n"
            "Waiting for admin payment verification.",
            main_keyboard()
        )
        return

    # CA ADDRESS INPUT
    if flow.get("step") == "ca":
        ca = (msg.text or "").strip()

        if len(ca) < 20 or len(ca) > 120 or " " in ca:
            await user_screen(
                context, uid,
                "❌ Invalid CA format.\n\nSend the correct token contract address.",
                main_keyboard()
            )
            return

        oid = flow.get("order_id")
        order = get_order(oid)

        if not order or order["status"] != "awaiting_ad":
            context.user_data.pop("flow", None)
            await user_screen(
                context, uid,
                "This order is not waiting for an advertisement.",
                main_keyboard()
            )
            return

        await user_screen(
            context, uid,
            "🔎 Searching DexScreener...\n\nPlease wait while the bot checks the contract address.",
            None
        )

        try:
            info = await fetch_token_details(ca)
        except Exception:
            logger.exception("DexScreener lookup failed")
            info = None

        if not info:
            await user_screen(
                context, uid,
                "❌ Token not found with an exact CA match.\n\n"
                "Check the contract address and try again.",
                main_keyboard()
            )
            return

        ad = make_token_post(info)

        update_order(oid, "ad", ad)
        update_order(oid, "image_url", info.get("image") or "")
        update_order(oid, "status", "draft_ad")

        context.user_data.pop("flow", None)

        await user_screen(
            context, uid,
            "✅ TOKEN POST CREATED!\n\n"
            "📋 PREVIEW:\n\n" + ad +
            "\n\nCheck the details carefully. Submit it for owner approval when ready.",
            draft_keyboard(oid)
        )
        return

    # MANUAL ADVERTISEMENT
    if flow.get("step") in ("manual_ad", "edit_ad"):
        ad = (msg.text or "").strip()

        if len(ad) < 5:
            await user_screen(
                context, uid,
                "Please send a longer advertisement text.",
                main_keyboard()
            )
            return

        if len(ad) > 3900:
            await user_screen(
                context, uid,
                "❌ Your advertisement is too long. Please keep it under 3900 characters.",
                main_keyboard()
            )
            return

        oid = flow.get("order_id")
        order = get_order(oid)

        if not order or order["user"] != uid:
            context.user_data.pop("flow", None)
            await user_screen(
                context, uid,
                "Order not found.",
                main_keyboard()
            )
            return

        update_order(oid, "ad", ad)
        update_order(oid, "image_url", "")
        update_order(oid, "status", "draft_ad")

        context.user_data.pop("flow", None)

        await user_screen(
            context, uid,
            f"📋 ADVERTISEMENT PREVIEW - ORDER #{oid}\n\n"
            + ad +
            "\n\nSubmit this post for owner approval?",
            draft_keyboard(oid)
        )
        return

    await user_screen(
        context, uid,
        "Please use the menu buttons to begin.",
        main_keyboard()
    )


# ==========================================
# MAIN
# ==========================================

def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN is missing.")

    if ADMIN_ID <= 0:
        raise ValueError("ADMIN_ID is missing or invalid.")

    init_db()

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("prices", prices))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("cancel", cancel))

    app.add_handler(CallbackQueryHandler(buttons))

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            receive_text
        )
    )

    logger.info("Crypto Evolution VIP Bot started!")
    app.run_polling()


if __name__ == "__main__":
    main()
