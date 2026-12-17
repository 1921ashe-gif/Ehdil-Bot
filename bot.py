
import os
import sqlite3
import random
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, ContextTypes
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
PAYMENT_NUMBER = os.getenv("TELEBIRR_NUMBER", "የክፍያ ቁጥር")
PRICE = 10

db = sqlite3.connect("tickets.db", check_same_thread=False)
db.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    username TEXT,
    payment_ref TEXT,
    status TEXT DEFAULT 'pending',
    ticket_no INTEGER
)
""")
db.commit()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎉 እንኳን ወደ ዕድል Bot 💰 በደህና መጡ!\n\n"
        "🎟️ ትኬት ለመግዛት /ticket ይጫኑ።\n"
        "📋 የእኔን ትኬት ለማየት /myticket ይጫኑ።"
    )


async def ticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    existing = db.execute(
        "SELECT id FROM tickets WHERE user_id=? AND status IN ('pending','paid')",
        (user.id,)
    ).fetchone()

    if existing:
        await update.message.reply_text(
            "⏳ የትኬት ጥያቄዎ እየተሰራ ነው።"
        )
        return

    cursor = db.execute(
        "INSERT INTO tickets (user_id, username) VALUES (?, ?)",
        (user.id, user.username or user.first_name)
    )
    db.commit()
    request_id = cursor.lastrowid

    await update.message.reply_text(
        f"🎟️ የትኬት ዋጋ: {PRICE} ብር\n"
        f"💳 Telebirr: {PAYMENT_NUMBER}\n\n"
        "ክፍያውን ከፈጸሙ በኋላ የግብይት ማረጋገጫ ቁጥሩን እንዲህ ይላኩ፦\n"
        "/paid የግብይት_ቁጥር"
    )


async def paid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not context.args:
        await update.message.reply_text(
            "እባክዎ የግብይት ቁጥሩን ያስገቡ።\n"
            "ምሳሌ: /paid ABC123"
        )
        return

    ref = " ".join(context.args)
    row = db.execute(
        "SELECT id FROM tickets WHERE user_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
        (user.id,)
    ).fetchone()

    if not row:
        await update.message.reply_text("የትኬት ጥያቄ አልተገኘም። /ticket ይጫኑ።")
        return

    request_id = row[0]
    db.execute(
        "UPDATE tickets SET payment_ref=?, status='paid' WHERE id=?",
        (ref, request_id)
    )
    db.commit()

    await update.message.reply_text(
        "✅ የክፍያ መረጃዎ ተቀብሏል።\n"
        "አስተዳዳሪው ክፍያውን ካረጋገጠ በኋላ የእጣ ቁጥርዎ ይላካል።"
    )

    await context.bot.send_message(
        ADMIN_ID,
        f"💰 አዲስ የክፍያ ጥያቄ!\n"
        f"Request: {request_id}\n"
        f"User ID: {user.id}\n"
        f"Payment ref: {ref}\n\n"
        f"ለማጽደቅ: /approve {request_id}"
    )


async def approve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text("ምሳሌ: /approve 1")
        return

    try:
        request_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ትክክለኛ የጥያቄ ቁጥር ያስገቡ።")
        return

    row = db.execute(
        "SELECT user_id, status FROM tickets WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row or row[1] != "paid":
        await update.message.reply_text("ጥያቄው አልተገኘም ወይም ክፍያው አልተረጋገጠም።")
        return

    user_id = row[0]
    last = db.execute(
        "SELECT COALESCE(MAX(ticket_no), 0) FROM tickets"
    ).fetchone()[0]
    ticket_no = last + 1

    db.execute(
        "UPDATE tickets SET status='approved', ticket_no=? WHERE id=?",
        (ticket_no, request_id)
    )
    db.commit()

    await context.bot.send_message(
        user_id,
        f"🎉 ክፍያዎ ተረጋግጧል!\n\n"
        f"🎟️ የእጣ ቁጥርዎ: #{ticket_no:04d}\n"
        f"💰 ዋጋ: {PRICE} ብር\n"
        "🍀 መልካም ዕድል!"
    )
    await update.message.reply_text("✅ ክፍያው ተረጋግጧል። ቁጥሩ ተልኳል።")


async def myticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute(
        "SELECT ticket_no FROM tickets WHERE user_id=? AND status='approved'",
        (update.effective_user.id,)
    ).fetchall()

    if not rows:
        await update.message.reply_text("እስካሁን የተረጋገጠ ትኬት የለዎትም።")
        return

    numbers = "\n".join(f"🎟️ #{r[0]:04d}" for r in rows)
    await update.message.reply_text("የእርስዎ ትኬቶች:\n" + numbers)


async def draw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    rows = db.execute(
        "SELECT user_id, ticket_no FROM tickets WHERE status='approved'"
    ).fetchall()

    if not rows:
        await update.message.reply_text("ተሳታፊ የለም።")
        return

    winner = random.SystemRandom().choice(rows)
    await update.message.reply_text(
        f"🏆 የዕጣ ውጤት!\n\n"
        f"🎟️ አሸናፊ ቁጥር: #{winner[1]:04d}\n"
        f"🎉 መልካም እድል!"
    )


def main():
    if not TOKEN or not ADMIN_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and ADMIN_ID are required")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ticket", ticket))
    app.add_handler(CommandHandler("paid", paid))
    app.add_handler(CommandHandler("approve", approve))
    app.add_handler(CommandHandler("myticket", myticket))
    app.add_handler(CommandHandler("draw", draw))

    print("Ehdil Bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
