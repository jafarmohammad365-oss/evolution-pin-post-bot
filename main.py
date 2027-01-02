
import os
import logging
import sqlite3
from datetime import timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# ==========================================
# BOT SETTINGS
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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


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
        "tx_hash", "ad", "status", "post_id", "created_at"
    ]
    return dict(zip(keys, row))


def update_order(oid, field, value):
    allowed = {"status", "ad", "post_id"}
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

def back_keyboard(destination="home"):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back", callback_data=f"back_{destination}")],
        [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
    ])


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
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="home")])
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


# ==========================================
# SINGLE MESSAGE SCREEN SYSTEM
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
            logger.warning("Could not edit customer menu message")

    sent = await context.bot.send_message(
        chat_id=uid,
        text=text,
        reply_markup=keyboard
    )
    context.user_data["menu_chat_id"] = sent.chat_id
    context.user_data["menu_message_id"] = sent.message_id


# ==========================================
# CHANNEL INFORMATION
# ==========================================

async def subscriber_count(context, channel):
    try:
        count = await context.bot.get_chat_member_count(
            channel["username"]
        )
        return str(count)
    except Exception:
        logger.exception("Subscriber count error")
        return "Unavailable"


# ==========================================
# START
# ==========================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    channel = CHANNELS[0]
    count = await subscriber_count(context, channel)

    text = (
        "🚀 WELCOME TO CRYPTO EVOLUTION VIP BOT\n\n"
        f"📢 Channel: {channel['name']}\n"
        f"👥 Subscribers: {count}\n\n"
        "Choose an option below:"
    )

    sent = await update.effective_message.reply_text(
        text,
        reply_markup=main_keyboard()
    )

    context.user_data["menu_chat_id"] = sent.chat_id
    context.user_data["menu_message_id"] = sent.message_id
    context.user_data.pop("flow", None)


# ==========================================
# GUIDE
# ==========================================

GUIDE = """
📖 CUSTOMER GUIDE

Welcome to Crypto Evolution VIP Advertisement!

HOW TO ORDER:

1. Select an available channel.
2. Choose your VIP package.
3. Select your payment network.
4. Pay the exact amount to the displayed wallet.
5. Send your Transaction Hash to the bot.
6. Admin manually checks and approves payment.
7. After payment approval, send your advertisement.
8. Admin reviews your advertisement.
9. After approval, bot publishes and pins your post.

VIP PACKAGES:

6 Days = $40
10 Days = $60
12 Days = $80
Lifetime = $150

PAYMENT METHODS:

• USDT on BNB Smart Chain (BEP20)
• USDT on Solana (SPL)

IMPORTANT:

Use the correct network and USDT token.
Admin checks the transaction manually.
Sending a transaction hash does not mean payment
has been approved.

ADVERTISEMENT RULES:

• Clear advertisement text.
• Include business name.
• Include website or Telegram link.
• No illegal or fraudulent advertisements.
• Admin approval is required.

For help, contact Support.
"""


# ==========================================
# COMMANDS
# ==========================================

async def prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sent = await update.effective_message.reply_text(
        "👑 VIP ADVERTISEMENT PACKAGES\n\n"
        "6 Days = $40\n"
        "10 Days = $60\n"
        "12 Days = $80\n"
        "Lifetime = $150\n\n"
        "Select a channel to place your order.",
        reply_markup=main_keyboard()
    )
    context.user_data["menu_chat_id"] = sent.chat_id
    context.user_data["menu_message_id"] = sent.message_id


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.effective_message.reply_text("Admin only!")
        return

    with db() as con:
        rows = con.execute(
            "SELECT status, COUNT(*) FROM orders GROUP BY status"
        ).fetchall()

    counts = dict(rows)
    total = sum(counts.values())

    await update.effective_message.reply_text(
        "📊 ADMIN STATISTICS\n\n"
        f"Total orders: {total}\n"
        f"Pending payment: {counts.get('pending_payment', 0)}\n"
        f"Awaiting advertisement: {counts.get('awaiting_ad', 0)}\n"
        f"Pending advertisement: {counts.get('pending_ad', 0)}\n"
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
# BUTTON HANDLER
# ==========================================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    uid = query.from_user.id
    data = query.data

    # HOME
    if data == "home":
        channel = CHANNELS[0]
        count = await subscriber_count(context, channel)

        context.user_data.pop("flow", None)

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
            f"✅ Selected Channel: {channel['name']}\n"
            f"👥 Subscribers: {count}\n\n"
            "Now select your VIP package:",
            package_keyboard()
        )
        return

    # PRICES
    if data == "prices":
        await edit_screen(
            query, context,
            "👑 VIP ADVERTISEMENT PACKAGES\n\n"
            "6 Days = $40\n"
            "10 Days = $60\n"
            "12 Days = $80\n"
            "Lifetime = $150\n\n"
            "Select a channel to continue.",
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
                duration = (
                    "Lifetime" if package == "life"
                    else f"{package} Days"
                )
                lines.append(
                    f"Order #{oid} | {duration} | {status}"
                )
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

    # BACK BUTTONS
    if data == "back_home":
        await query.edit_message_text(
            "Choose an option:",
            reply_markup=main_keyboard()
        )
        return

    if data == "back_channels":
        await edit_screen(
            query, context,
            "📢 SELECT AN AVAILABLE CHANNEL:",
            channel_keyboard()
        )
        return

    # PACKAGE SELECT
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
            f"👑 Package selected: {key}\n"
            f"💰 Price: ${PACKAGES[key]['price']}\n\n"
            "Choose your payment network:",
            network_keyboard()
        )
        return

    # NETWORK SELECT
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
            "Admin will manually verify your payment.",
            InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Back", callback_data=f"pkg_{flow['package']}")],
                [InlineKeyboardButton("🏠 Main Menu", callback_data="home")]
            ])
        )
        return

    # ADMIN PAYMENT APPROVAL / REJECTION
    if data.startswith("payapprove_") or data.startswith("payreject_"):
        if uid != ADMIN_ID:
            await query.answer("Admin only!", show_alert=True)
            return

        action, oid = data.split("_", 1)
        order = get_order(oid)

        if not order or order["status"] != "pending_payment":
            await query.edit_message_text(
                "Order not found or already processed."
            )
            return

        if action == "payapprove":
            update_order(oid, "status", "awaiting_ad")

            await context.bot.send_message(
                chat_id=order["user"],
                text="✅ PAYMENT APPROVED!\n\n"
                     f"Your payment for Order #{oid} has been approved.\n\n"
                     "Now send your advertisement text to the bot."
            )

            # Start ad submission in customer's existing menu
            user_data = context.application.user_data.get(order["user"])
            if user_data is not None:
                user_data["flow"] = {
                    "step": "ad",
                    "order_id": oid
                }

            await query.edit_message_text(
                f"✅ PAYMENT APPROVED\n\nOrder #{oid}\n"
                "Customer has been asked to submit advertisement."
            )

        else:
            update_order(oid, "status", "rejected")

            await context.bot.send_message(
                chat_id=order["user"],
                text=f"❌ Payment for Order #{oid} was rejected.\n"
                     "Please contact support."
            )

            await query.edit_message_text(
                f"❌ Payment for Order #{oid} rejected."
            )
        return

    # ADMIN ADVERTISEMENT APPROVAL / REJECTION
    if data.startswith("adapprove_") or data.startswith("adreject_"):
        if uid != ADMIN_ID:
            await query.answer("Admin only!", show_alert=True)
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
                sent = await context.bot.send_message(
                    chat_id=order["channel"],
                    text="📢 ADVERTISEMENT\n\n" + order["ad"]
                )

                await context.bot.pin_chat_message(
                    chat_id=order["channel"],
                    message_id=sent.message_id
                )

                update_order(oid, "status", "published")
                update_order(oid, "post_id", sent.message_id)

                days = PACKAGES[order["package"]]["days"]

                if days > 0 and context.job_queue:
                    context.job_queue.run_once(
                        unpin_post,
                        when=timedelta(days=days),
                        data={
                            "channel": order["channel"],
                            "message_id": sent.message_id,
                            "order_id": oid
                        },
                        name=f"unpin_{oid}"
                    )

                await context.bot.send_message(
                    chat_id=order["user"],
                    text=f"🎉 ORDER #{oid} PUBLISHED!\n\n"
                         "Your advertisement has been posted and pinned."
                )

                await query.edit_message_text(
                    f"✅ ORDER #{oid} PUBLISHED AND PINNED."
                )

            except Exception:
                logger.exception("Advertisement publishing failed")
                await query.answer(
                    "Publishing failed. Check bot admin permissions.",
                    show_alert=True
                )

        else:
            update_order(oid, "status", "ad_rejected")

            await context.bot.send_message(
                chat_id=order["user"],
                text=f"❌ Advertisement for Order #{oid} was rejected.\n"
                     "Please contact support."
            )

            await query.edit_message_text(
                f"❌ Advertisement for Order #{oid} rejected."
            )
        return


# ==========================================
# AUTOMATIC UNPIN
# ==========================================

async def unpin_post(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    channel = job.data["channel"]
    message_id = job.data["message_id"]
    oid = job.data["order_id"]

    try:
        await context.bot.unpin_chat_message(
            chat_id=channel,
            message_id=message_id
        )
        update_order(oid, "status", "expired")
        logger.info("Order %s automatically unpinned", oid)

    except Exception:
        logger.exception("Automatic unpin failed")


# ==========================================
# CUSTOMER TEXT INPUT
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
                "❌ Transaction Hash looks too short.\n\n"
                "Please send the correct transaction hash.",
                back_keyboard("home")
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

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Approve Payment",
                    callback_data=f"payapprove_{oid}"
                ),
                InlineKeyboardButton(
                    "❌ Reject Payment",
                    callback_data=f"payreject_{oid}"
                )
            ]
        ])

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
                "⚠️ Verify the correct chain, USDT token, "
                "amount and receiving wallet on the block explorer."
            ),
            reply_markup=keyboard
        )

        flow.clear()

        await user_screen(
            context, uid,
            f"✅ Transaction Hash received.\n\n"
            f"Order: #{oid}\n"
            "Your payment is waiting for admin verification.\n\n"
            "You will be asked to send your advertisement "
            "after payment approval.",
            main_keyboard()
        )
        return

    # ADVERTISEMENT TEXT AFTER PAYMENT APPROVAL
    if flow.get("step") == "ad":
        ad = (msg.text or "").strip()

        if len(ad) < 5:
            await user_screen(
                context, uid,
                "Please send a longer advertisement text.",
                back_keyboard("home")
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

        update_order(oid, "ad", ad)
        update_order(oid, "status", "pending_ad")

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Approve Advertisement",
                    callback_data=f"adapprove_{oid}"
                ),
                InlineKeyboardButton(
                    "❌ Reject Advertisement",
                    callback_data=f"adreject_{oid}"
                )
            ]
        ])

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "📢 ADVERTISEMENT APPROVAL REQUIRED\n\n"
                f"Order: #{oid}\n"
                f"Customer ID: {uid}\n"
                f"Channel: {order['channel']}\n"
                f"Package: {order['package']}\n\n"
                f"Advertisement:\n{ad}\n\n"
                "Review the advertisement before approving."
            ),
            reply_markup=keyboard
        )

        context.user_data.pop("flow", None)

        await user_screen(
            context, uid,
            f"✅ Advertisement received for Order #{oid}.\n\n"
            "It has been sent to admin for review.\n"
            "Your post will be published after approval.",
            main_keyboard()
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

    app = Application.builder().token(BOT_TOKEN).build()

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
