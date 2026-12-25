Python

import os
import logging
from datetime import datetime, timedelta, timezone

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# ==================================
# EVOLUTION PIN POST BOT
# ==================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "YOUR_ADMIN_ID"))
CHANNEL = "@cryptoevolution"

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

logging.basicConfig(level=logging.INFO)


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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("📢 Buy Advertisement", callback_data="buy")],
        [InlineKeyboardButton("💰 Prices", callback_data="prices")],
        [InlineKeyboardButton("📋 My Orders", callback_data="myorders")],
        [InlineKeyboardButton("📞 Contact Admin", url="https://t.me/cryptoevolution")]
    ]

    await update.message.reply_text(
        "Welcome to Evolution Pin Post Bot!\n\n"
        "Advertise your business on our Telegram channel.\n"
        "Choose an option below:",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "📢 ADVERTISEMENT PACKAGES\n\n"
        "6 Days  = $40\n"
        "10 Days = $60\n"
        "12 Days = $80\n"
        "Lifetime = $150\n\n"
        "Choose your package using Buy Advertisement."
    )
    await update.effective_message.reply_text(text)


async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global order_counter

    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    data = q.data

    if data == "buy":
        user_data[uid] = {}
        await q.message.reply_text(
            "Choose your advertisement package:",
            reply_markup=package_keyboard()
        )

    elif data == "prices":
        await prices(update, context)

    elif data == "myorders":
        found = [
            f"Order #{oid}: {o['status']}"
            for oid, o in orders.items()
            if o["user"] == uid
        ]
        await q.message.reply_text(
            "\n".join(found) if found else "You have no orders yet."
        )

    elif data.startswith("pkg_"):
        key = data[4:]
        if key not in PACKAGES:
            return

        user_data.setdefault(uid, {})
        user_data[uid]["package"] = key
        user_data[uid]["step"] = "advertisement"

        await q.message.reply_text(
            "Send your advertisement text now.\n\n"
            "Please include your business name, description and link."
        )

    elif data.startswith("net_"):
        network = data[4:]
        user_data[uid]["network"] = network

        if network == "bnb":
            wallet = BNB_WALLET
            network_name = "BNB Smart Chain (BEP20)"
            token_note = "Binance-Peg BSC-USD. Confirm the exact token before paying."
        else:
            wallet = SOL_WALLET
            network_name = "Solana (SPL)"
            token_note = "Native USDT SPL token."

        key = user_data[uid]["package"]
        price = PACKAGES[key]["price"]

        user_data[uid]["step"] = "hash"

        await q.message.reply_text(
            f"💳 PAYMENT DETAILS\n\n"
            f"Network: {network_name}\n"
            f"Amount: ${price} USD\n"
            f"Token: {token_note}\n\n"
            f"Wallet Address:\n{wallet}\n\n"
            "Send the payment and then send your transaction hash here.\n\n"
            "⚠️ Check the network and token carefully."
        )

    elif data.startswith("approve_") or data.startswith("reject_"):
        if uid != ADMIN_ID:
            await q.answer("Admin only!", show_alert=True)
            return

        action, oid = data.split("_", 1)
        order = orders.get(oid)

        if not order or order["status"] != "pending":
            await q.message.reply_text("Order already processed.")
            return

        if action == "approve":
            try:
                sent = await context.bot.send_message(
                    chat_id=CHANNEL,
                    text=(
                        "📢 ADVERTISEMENT\n\n"
                        + order["ad"]
                    )
                )

                await context.bot.pin_chat_message(
                    chat_id=CHANNEL,
                    message_id=sent.message_id
                )

                order["status"] = "approved"
                order["post_id"] = sent.message_id

                days = PACKAGES[order["package"]]["days"]

                if days > 0:
                    context.job_queue.run_once(
                        unpin_post,
                        when=timedelta(days=days),
                        data={
                            "message_id": sent.message_id,
                            "order_id": oid
                        },
                        name=f"unpin_{oid}"
                    )

                await context.bot.send_message(
                    chat_id=order["user"],
                    text="✅ Your advertisement is approved and published!"
                )

                await q.message.reply_text(
                    f"✅ Order #{oid} published and pinned."
                )

            except Exception:
                logging.exception("Publishing failed")
                await q.message.reply_text(
                    "Publishing failed. Check bot admin permissions."
                )

        else:
            order["status"] = "rejected"

            await context.bot.send_message(
                order["user"],
                "❌ Your advertisement was rejected. Contact admin."
            )

            await q.message.reply_text(
                f"Order #{oid} rejected."
            )


async def unpin_post(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    message_id = job.data["message_id"]
    oid = job.data["order_id"]

    try:
        await context.bot.unpin_chat_message(
            chat_id=CHANNEL,
            message_id=message_id
        )
        orders[oid]["status"] = "expired"

    except Exception:
        logging.exception("Automatic unpin failed")


async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global order_counter

    uid = update.effective_user.id
    msg = update.message
    state = user_data.get(uid, {})

    if state.get("step") == "advertisement":
        state["ad"] = msg.text
        state["step"] = "network"

        await msg.reply_text(
            "Choose your payment network:",
            reply_markup=network_keyboard()
        )

    elif state.get("step") == "hash":
        tx_hash = msg.text.strip()

        if len(tx_hash) < 20:
            await msg.reply_text("Please send a valid transaction hash.")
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
            "status": "pending"
        }

        user_data.pop(uid, None)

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

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=(
                f"📢 NEW ADVERTISEMENT\n\n"
                f"Order: #{oid}\n"
                f"Customer ID: {uid}\n"
                f"Package: {PACKAGES[key]['days'] or 'Lifetime'} Days\n"
                f"Price: ${PACKAGES[key]['price']}\n"
                f"Network: {network_name}\n\n"
                f"Advertisement:\n{orders[oid]['ad']}\n\n"
                f"Transaction Hash:\n{tx_hash}\n\n"
                "⚠️ Verify payment on the correct blockchain explorer before approving."
            ),
            reply_markup=keyboard
        )

        await msg.reply_text(
            "✅ Your order has been sent to admin.\n"
            "Please wait for payment verification and approval."
        )

    else:
        await msg.reply_text("Type /start to begin.")


async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    total = len(orders)
    pending = sum(o["status"] == "pending" for o in orders.values())
    approved = sum(o["status"] == "approved" for o in orders.values())

    await update.message.reply_text(
        f"📊 ADMIN STATISTICS\n\n"
        f"Total orders: {total}\n"
        f"Pending: {pending}\n"
        f"Approved: {approved}"
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_data.pop(update.effective_user.id, None)
    await update.message.reply_text("Order cancelled.")


def main():
    if BOT_TOKEN == "YOUR_BOT_TOKEN":
        raise ValueError("Set BOT_TOKEN securely first.")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("prices", prices))
    app.add_handler(CommandHandler("stats", admin_stats))
    app.add_handler(CommandHandler("cancel", cancel))

    app.add_handler(CallbackQueryHandler(buttons))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text)
    )

    print("Evolution Pin Post Bot started!")
    app.run_polling()


if __name__ == "__main__":
    main()
