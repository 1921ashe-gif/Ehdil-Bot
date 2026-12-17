
import os
import sqlite3
import random
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
PAYMENT_NUMBER = os.getenv("TELEBIRR_NUMBER", "0983845289")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET") or (
    TOKEN.replace(":", "_") if TOKEN else ""
)
PRICE = 10

if not TOKEN or not ADMIN_ID:
    raise RuntimeError("Set TELEGRAM_BOT_TOKEN and ADMIN_ID")

BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
if not BASE_URL:
    raise RuntimeError("RENDER_EXTERNAL_URL is missing")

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

bot_app = Application.builder().token(TOKEN).updater(None).build()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎉 እንኳን ወደ ዕድል Bot 💰 በደህና መጡ!\n\n"
        "🎟️ ትኬት ለመያዝ /ticket ይጫኑ።\n"
        "📋 ትኬቶችዎን ለማየት /myticket ይጫኑ።\n"
        "❓ እገዛ: /help"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "/ticket - ትኬት ይጠይቁ\n"
        "/paid ቁጥር - የክፍያ ማረጋገጫ ይላኩ\n"
        "/myticket - ትኬትዎን ይመልከቱ\n"
        "/participants - ተሳታፊዎችን ይመልከቱ (Admin)\n"
        "/draw - ዕጣ ያውጡ (Admin)"
    )


async def ticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    existing = db.execute(
        "SELECT id FROM tickets WHERE user_id=? "
        "AND status IN ('pending','paid','approved')",
        (user.id,)
    ).fetchone()

    if existing:
        await update.message.reply_text(
            "⏳ ቀድሞ የትኬት ጥያቄ አለዎት። /myticket ይመልከቱ።"
        )
        return

    db.execute(
        "INSERT INTO tickets (user_id, username) VALUES (?, ?)",
        (user.id, user.username or user.first_name)
    )
    db.commit()

    await update.message.reply_text(
        f"🎟️ የትኬት ዋጋ: {PRICE} ብር\n"
        f"💳 Telebirr: {PAYMENT_NUMBER}\n\n"
        "ክፍያ ከፈጸሙ በኋላ የግብይት ቁጥሩን ይላኩ፦\n"
        "/paid ABC123"
    )


async def paid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not context.args:
        await update.message.reply_text("ምሳሌ: /paid ABC123")
        return

    ref = " ".join(context.args)
    row = db.execute(
        "SELECT id FROM tickets WHERE user_id=? AND status='pending' "
        "ORDER BY id DESC LIMIT 1",
        (user.id,)
    ).fetchone()

    if not row:
        await update.message.reply_text(
            "የትኬት ጥያቄ አልተገኘም። /ticket ይጫኑ።"
        )
        return

    request_id = row[0]
    db.execute(
        "UPDATE tickets SET payment_ref=?, status='paid' WHERE id=?",
        (ref, request_id)
    )
    db.commit()

    await update.message.reply_text(
        "✅ የክፍያ መረጃዎ ደርሶናል።\n"
        "አስተዳዳሪው ክፍያውን ካረጋገጠ በኋላ ትኬት ይላክልዎታል።"
    )

    await context.bot.send_message(
        ADMIN_ID,
        f"💰 አዲስ የክፍያ ጥያቄ!\n"
        f"Request: {request_id}\n"
        f"User ID: {user.id}\n"
        f"Payment ref: {ref}\n\n"
        f"ክፍያውን በእጅ ካረጋገጡ በኋላ: /approve {request_id}"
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
        await update.message.reply_text("ትክክለኛ ቁጥር ያስገቡ።")
        return

    row = db.execute(
        "SELECT user_id, status FROM tickets WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row or row[1] != "paid":
        await update.message.reply_text(
            "ጥያቄው አልተገኘም ወይም አልተረጋገጠም።"
        )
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
        f"🎉 ክፍያዎ ተረጋግጧል!\n"
        f"🎟️ የትኬት ቁጥርዎ: #{ticket_no:04d}\n"
        f"💰 ዋጋ: {PRICE} ብር\n🍀 መልካም ዕድል!"
    )
    await update.message.reply_text("✅ ትኬቱ ተልኳል።")


async def myticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute(
        "SELECT ticket_no FROM tickets "
        "WHERE user_id=? AND status='approved'",
        (update.effective_user.id,)
    ).fetchall()

    if not rows:
        await update.message.reply_text("እስካሁን የተረጋገጠ ትኬት የለዎትም።")
        return

    numbers = "\n".join(f"🎟️ #{r[0]:04d}" for r in rows)
    await update.message.reply_text("የእርስዎ ትኬቶች:\n" + numbers)


async def participants(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return

    rows = db.execute(
        "SELECT username, status, ticket_no FROM tickets ORDER BY id"
    ).fetchall()

    if not rows:
        await update.message.reply_text("ተሳታፊ የለም።")
        return

    result = "\n".join(
        f"{name or 'User'} - {status} - {ticket_no or '-'}"
        for name, status, ticket_no in rows
    )
    await update.message.reply_text("📋 ተሳታፊዎች:\n" + result[:4000])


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
        "🎉 እንኳን ደስ አለው!"
    )


bot_app.add_handler(CommandHandler("start", start))
bot_app.add_handler(CommandHandler("help", help_command))
bot_app.add_handler(CommandHandler("ticket", ticket))
bot_app.add_handler(CommandHandler("paid", paid))
bot_app.add_handler(CommandHandler("approve", approve))
bot_app.add_handler(CommandHandler("myticket", myticket))
bot_app.add_handler(CommandHandler("participants", participants))
bot_app.add_handler(CommandHandler("draw", draw))


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bot_app.initialize()
    await bot_app.start()
    await bot_app.bot.set_webhook(
        url=f"{BASE_URL}/webhook",
        secret_token=WEBHOOK_SECRET
    )
    yield
    await bot_app.bot.delete_webhook()
    await bot_app.stop()
    await bot_app.shutdown()
    db.close()


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def home():
    return {"status": "Ehdil Bot is running"}


@app.post("/webhook")
async def webhook(request: Request):
    secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if secret != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Forbidden")

    data = await request.json()
    update = Update.de_json(data, bot_app.bot)
    await bot_app.process_update(update)
    return {"ok": True}
