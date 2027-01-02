Python

import os
import logging
from datetime import timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters
)

# ==============================
# BOT SETTINGS
# ==============================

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

orders = {}
user_data = {}
order_counter = 1000

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


# ==============================
# KEYBOARDS
# ==============================

def main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Select Channel", callback_data="channels")],
        [InlineKeyboardButton("👑 VIP Packages", callback_data="prices")],
        [InlineKeyboardButton("📖 Customer Guide", callback_data="guide")],
        [InlineKeyboardButton("📋 My Orders", callback_data="myorders")],
        [InlineKeyboardButton("📞 Support", url=SUPPORT)]
    ])


def channel_keyboard():
    buttons = []

    for i, channel in enumerate(CHANNELS):
        buttons.append([
            InlineKeyboardButton(
                "📢 " + channel["name"],
                callback_data=f"channel_{i}"
            )
        ])

    return InlineKeyboardMarkup(buttons)


def package_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("6 Days - $40", callback_data="pkg_6")],
        [InlineKeyboardButton("10 Days - $60", callback_data="pkg_10")],
        [InlineKeyboardButton("12 Days - $80", callback_data="pkg_12")],
        [InlineKeyboardButton("Lifetime - $150", callback_data="pkg_life")]
    ])


def network_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("USDT - BNB (BEP20)", callback_data="net_bnb")],
        [InlineKeyboardButton("USDT - Solana (SPL)", callback_data="net_sol")]
    ])


# ==============================
# CUSTOMER GUIDE
# ==============================

GUIDE = """
📖 CUSTOMER GUIDE
━━━━━━━━━━━━━━━━━━

Welcome to Crypto Evolution VIP Advertisement!

How to publish your advertisement:

1️⃣ Press Select Channel.
2️⃣ Select an available channel.
3️⃣ Choose your VIP package.
4️⃣ Send your advertisement text.
5️⃣ Select BNB or Solana payment network.
6️⃣ Pay the exact package amount.
7️⃣ Send your transaction hash to the bot.
8️⃣ Admin will check your payment.
9️⃣ After payment approval, your advertisement
will automatically be published and pinned.

━━━━━━━━━━━━━━━━━━

💰 VIP PACKAGES

6 Days = $40
10 Days = $60
12 Days = $80
Lifetime = $150

━━━━━━━━━━━━━━━━━━

💳 PAYMENT METHODS

• USDT on BNB Smart Chain (BEP20)
• USDT on Solana (SPL)

IMPORTANT:
Always use the selected network and token.
Wrong network or token may result in lost funds.

━━━━━━━━━━━━━━━━━━

📢 ADVERTISEMENT RULES

• Send clear advertisement text.
• Include your business name.
• Include your website or Telegram link.
• No illegal or fraudulent advertisements.
• Admin approval is required.
• Payment is manually verified.

━━━━━━━━━━━━━━━━━━

📌 POSTING

Your post will be published and pinned
after admin confirms your payment.

For help, press the Support button.
"""


# ==============================
# CHANNEL SUBSCRIBERS
# ==============================

async def get_subscriber_count(context, channel):
    try:
        count = await context.bot.get_chat_member_count(
            chat_id=channel["username"]
        )
        return str(count)
    except Exception:
        logger.exception("Could not get subscriber count")
        return "Unavailable"


# ==============================
# START
# ==============================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    channel = CHANNELS[0]
    count = await get_subscriber_count(context, channel)

    await update.effective_message.reply_text(
        "🚀 WELCOME TO CRYPTO EVOLUTION VIP BOT\n\n"
        "📢 Available Channel:\n"
        f"{channel['name']}\n"
        f"👥 Subscribers: {count}\n\n"
        "Choose an option below:",
        reply_markup=main_keyboard()
    )


# ==============================
# COMMANDS
# ==============================

async def prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "👑 VIP ADVERTISEMENT PACKAGES\n\n"
        "6 Days = $40\n"
        "10 Days = $60\n"
        "12 Days = $80\n"
        "Lifetime = $150\n\n"
        "Select Channel to place your order.",
        reply_markup=main_keyboard()
    )


async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.effective_message.reply_text("Admin only!")
        return

    total = len(orders)
    pending = sum(o["status"] == "pending" for o in orders.values())
    approved = sum(o["status"] == "approved" for o in orders.values())
    rejected = sum(o["status"] == "rejected" for o in orders.values())

    await update.effective_message.reply_text(
        "📊 ADMIN STATISTICS\n\n"
        f"Total orders: {total}\n"
        f"Pending: {pending}\n"
        f"Approved: {approved}\n"
        f"Rejected: {rejected}"
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_data.pop(update.effective_user.id, None)
    await update.effective_message.reply_text(
        "Order cancelled.",
        reply_markup=main_keyboard()
    )


# ==============================
# BUTTON HANDLER
# ==============================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global order_counter

    q = update.callback_query
    await q.answer()

    uid = q.from_user.id
    data = q.data

    # CUSTOMER GUIDE
    if data == "guide":
        await q.message.reply_text(
            GUIDE,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📢 Select Channel", callback_data="channels")],
                [InlineKeyboardButton("📞 Support", url=SUPPORT)]
            ])
        )

    # CHANNEL LIST
    elif data == "channels":
        await q.message.reply_text(
            "📢 SELECT AN AVAILABLE CHANNEL:",
            reply_markup=channel_keyboard()
        )

    # SELECT CHANNEL
    elif data.startswith("channel_"):
        try:
            index = int(data.split("_")[1])
            channel = CHANNELS[index]
        except (ValueError, IndexError):
            await q.message.reply_text("Invalid channel selection.")
            return

        user_data[uid] = {
            "channel": channel["username"],
            "step": "package"
        }

        count = await get_subscriber_count(context, channel)

        await q.message.reply_text(
            f"✅ Selected Channel: {channel['name']}\n"
            f"👥 Subscribers: {count}\n\n"
            "Now select your VIP package:",
            reply_markup=package_keyboard()
        )

    # PRICES
    elif data == "prices":
        await q.message.reply_text(
            "👑 VIP PACKAGES\n\n"
            "6 Days = $40\n"
            "10 Days = $60\n"
            "12 Days = $80\n"
            "Lifetime = $150",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📢 Select Channel", callback_data="channels")]
            ])
        )

    # MY ORDERS
    elif data == "myorders":
        found = [
            f"Order #{oid}: {o['status']}"
            for oid, o in orders.items()
            if o["user"] == uid
        ]

        await q.message.reply_text(
            "\n".join(found) if found else "You have no orders yet."
        )

    # SELECT PACKAGE
    elif data.startswith("pkg_"):
        key = data[4:]

        if key not in PACKAGES:
            return

        state = user_data.get(uid, {})

        if not state.get("channel"):
            await q.message.reply_text(
                "Please select a channel first.",
                reply_markup=channel_keyboard()
            )
            return

        state["package"] = key
        state["step"] = "advertisement"

        await q.message.reply_text(
            "📝 SEND YOUR ADVERTISEMENT TEXT\n\n"
            "Please include:\n"
            "• Business name\n"
            "• Description\n"
            "• Website or Telegram link\n\n"
            "Only text advertisements are accepted."
        )

    # SELECT PAYMENT NETWORK
    elif data.startswith("net_"):
        state = user_data.get(uid, {})

        if not state.get("package") or not state.get("ad"):
            await q.message.reply_text(
                "Please start again using /start."
            )
            return

        network = data[4:]

        if network == "bnb":
            wallet = BNB_WALLET
            network_name = "BNB Smart Chain (BEP20)"
            token_note = "USDT - BNB Smart Chain"
        elif network == "sol":
            wallet = SOL_WALLET
            network_name = "Solana (SPL)"
            token_note = "USDT - Solana SPL"
        else:
            return

        price = PACKAGES[state["package"]]["price"]

        state["network"] = network
        state["step"] = "hash"

        await q.message.reply_text(
            "💳 PAYMENT DETAILS\n\n"
            f"Network: {network_name}\n"
            f"Token: {token_note}\n"
            f"Amount: ${price} USD\n\n"
            f"Wallet Address:\n{wallet}\n\n"
            "After payment, send your transaction hash here.\n\n"
            "⚠️ Check the network and token carefully."
        )

    # ADMIN APPROVAL / REJECTION
    elif data.startswith("approve_") or data.startswith("reject_"):
        if uid != ADMIN_ID:
            await q.message.reply_text("Admin only!")
            return

        action, oid = data.split("_", 1)
        order = orders.get(oid)

        if not order or order["status"] != "pending":
            await q.message.reply_text(
                "Order not found or already processed."
            )
            return

        if action == "approve":
            try:
                channel = order["channel"]

                sent = await context.bot.send_message(
                    chat_id=channel,
                    text="📢 ADVERTISEMENT\n\n" + order["ad"]
                )

                await context.bot.pin_chat_message(
                    chat_id=channel,
                    message_id=sent.message_id
                )

                order["status"] = "approved"
                order["post_id"] = sent.message_id

                days = PACKAGES[order["package"]]["days"]

                if days > 0:
                    if context.job_queue is not None:
                        context.job_queue.run_once(
                            unpin_post,
                            when=timedelta(days=days),
                            data={
                                "channel": channel,
                                "message_id": sent.message_id,
                                "order_id": oid
                            },
                            name=f"unpin_{oid}"
                        )
                    else:
                        logger.error("Job queue unavailable; auto-unpin not scheduled.")

                await context.bot.send_message(
                    chat_id=order["user"],
                    text=(
                        "✅ PAYMENT APPROVED!\n\n"
                        "Your advertisement is published and pinned."
                    )
                )

                await q.message.reply_text(
                    f"✅ Order #{oid} published and pinned."
                )

            except Exception:
                logger.exception("Publishing failed")
                await q.message.reply_text(
                    "Publishing failed. Check bot admin permissions."
                )

        elif action == "reject":
            order["status"] = "rejected"

            await context.bot.send_message(
                chat_id=order["user"],
                text=(
                    "❌ Your order was rejected.\n"
                    "Please contact support."
                )
            )

            await q.message.reply_text(
                f"Order #{oid} rejected."
            )


# ==============================
# AUTOMATIC UNPIN
# ==============================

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

        if oid in orders:
            orders[oid]["status"] = "expired"

        logger.info("Order %s automatically unpinned", oid)

    except Exception:
        logger.exception("Automatic unpin failed")


# ==============================
# CUSTOMER MESSAGES
# ==============================

async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global order_counter

    uid = update.effective_user.id
    msg = update.effective_message
    state = user_data.get(uid, {})

    if state.get("step") == "advertisement":
        state["ad"] = msg.text.strip()
        state["step"] = "network"

        await msg.reply_text(
            "✅ Advertisement received!\n\n"
            "Now choose your payment network:",
            reply_markup=network_keyboard()
        )

    elif state.get("step") == "hash":
        tx_hash = msg.text.strip()

        if len(tx_hash) < 20:
            await msg.reply_text(
                "Please send your transaction hash again."
            )
            return

        order_counter += 1
        oid = str(order_counter)

        key = state["package"]
        network = state["network"]

        orders[oid] = {
            "user": uid,
            "ad": state["ad"],
            "hash": tx_hash,
            "package": key,
            "network": network,
            "channel": state["channel"],
            "status": "pending"
        }

        network_name = (
            "BNB BEP20" if network == "bnb" else "Solana SPL"
        )

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "✅ Approve",
                    callback_data=f"approve_{oid}"
                ),
                InlineKeyboardButton(
                    "❌ Reject",
                    callback_data=f"reject_{oid}"
                )
            ]
        ])

        package = PACKAGES[key]
        duration = (
            "Lifetime" if package["days"] == 0
            else f"{package['days']} Days"
        )

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                "📢 NEW ADVERTISEMENT ORDER\n\n"
                f"Order: #{oid}\n"
                f"Customer ID: {uid}\n"
                f"Channel: {state['channel']}\n"
                f"Package: {duration}\n"
                f"Price: ${package['price']}\n"
                f"Network: {network_name}\n\n"
                f"Advertisement:\n{state['ad']}\n\n"
                f"Transaction Hash:\n{tx_hash}\n\n"
                "⚠️ Verify the transaction on the correct "
                "blockchain explorer. Check token, amount "
                "and receiving wallet before approval."
            ),
            reply_markup=keyboard
        )

        user_data.pop(uid, None)

        await msg.reply_text(
            "✅ Your order has been sent to the admin.\n\n"
            "Your payment will be checked manually.\n"
            "Your post will be published after approval.",
            reply_markup=main_keyboard()
        )

    else:
        await msg.reply_text(
            "Please type /start to begin.",
            reply_markup=main_keyboard()
        )


# ==============================
# MAIN
# ==============================

def main():
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN is missing.")

    if ADMIN_ID <= 0:
        raise ValueError("ADMIN_ID is missing or invalid.")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("prices", prices))
    app.add_handler(CommandHandler("stats", admin_stats))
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
