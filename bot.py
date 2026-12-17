
import os
import sqlite3
import random
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
logger = logging.getLogger(__name__)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
PAYMENT_NUMBER = os.getenv("TELEBIRR_NUMBER", "0983845289")

WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET") or (
    TOKEN.replace(":", "_") if TOKEN else ""
)

BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")

if not TOKEN or not ADMIN_ID:
    raise RuntimeError("Set TELEGRAM_BOT_TOKEN and ADMIN_ID")

if not BASE_URL:
    raise RuntimeError("RENDER_EXTERNAL_URL is missing")

TZ = ZoneInfo("Africa/Addis_Ababa")

GAMES = {
    "monthly": {
        "name": "ወርሃዊ",
        "price": 10,
        "prizes": [10000, 5000, 2500],
    },
    "weekly": {
        "name": "ሳምንታዊ",
        "price": 5,
        "prizes": [2500, 1500, 700],
    },
    "quick": {
        "name": "ፈጣን",
        "price": 5,
        "prizes": [2000],
    },
}

db = sqlite3.connect("tickets.db", check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL")

db.executescript("""
CREATE TABLE IF NOT EXISTS ticket_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT,
    draw_type TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    payment_ref TEXT,
    status TEXT DEFAULT 'pending',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS issued_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT,
    draw_type TEXT NOT NULL,
    ticket_no INTEGER UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS draw_rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draw_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(draw_type, period_key)
);

CREATE TABLE IF NOT EXISTS draw_winners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    ticket_no INTEGER NOT NULL,
    prize INTEGER NOT NULL,
    place INTEGER NOT NULL
);
""")
db.commit()

bot_app = Application.builder().token(TOKEN).updater(None).build()


def is_admin(update):
    return update.effective_user.id == ADMIN_ID


def get_period(draw_type):
    now = datetime.now(TZ)

    if draw_type == "quick":
        return now.strftime("%Y-%m-%d")

    if draw_type == "weekly":
        iso = now.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"

    return now.strftime("%Y-%m")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎉 እንኳን ወደ ዕድል Bot 💰 በደህና መጡ!\n\n"
        "🎉 /games - የዕጣ አይነቶች\n"
        "🎟️ /ticket monthly 1 - ትኬት ይግዙ\n"
        "📋 /myticket - ትኬቶችዎን ይመልከቱ\n"
        "❓ /help - እገዛ"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📌 የቦቱ ትዕዛዞች\n\n"
        "/games - የዕጣ አይነቶች\n"
        "/ticket monthly 1 - ወርሃዊ ትኬት\n"
        "/ticket weekly 1 - ሳምንታዊ ትኬት\n"
        "/ticket quick 1 - ፈጣን ትኬት\n"
        "/paid ABC123 - የክፍያ ማረጋገጫ\n"
        "/myticket - ትኬቶችዎን ይመልከቱ\n\n"
        "Admin:\n"
        "/approve 1 - ክፍያ አረጋግጥ\n"
        "/participants - ተሳታፊዎች\n"
        "/draw monthly - ወርሃዊ ዕጣ\n"
        "/draw weekly - ሳምንታዊ ዕጣ\n"
        "/draw quick - ፈጣን ዕጣ\n"
        "/winners - የዕጣ ውጤቶች"
    )


async def games(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎉 1. ወርሃዊ\n"
        "🎟️ 1 ትኬት = 10 ብር\n"
        "🥇 10,000 ብር\n"
        "🥈 5,000 ብር\n"
        "🥉 2,500 ብር\n\n"
        "🎉 2. ሳምንታዊ\n"
        "🎟️ 1 ትኬት = 5 ብር\n"
        "🥇 2,500 ብር\n"
        "🥈 1,500 ብር\n"
        "🥉 700 ብር\n\n"
        "⚡ 3. ፈጣን\n"
        "🎟️ 1 ትኬት = 5 ብር\n"
        "🏆 2,000 ብር\n"
        "📅 በየቀኑ ማታ 2:00-3:30\n\n"
        "አንድ ሰው በእያንዳንዱ ዕጣ "
        "እስከ 5 ትኬት መያዝ ይችላል።"
    )


async def ticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if len(context.args) < 1:
        await update.message.reply_text(
            "ምሳሌ:\n"
            "/ticket monthly 2\n"
            "/ticket weekly 1\n"
            "/ticket quick 3"
        )
        return

    draw_type = context.args[0].lower()

    if draw_type not in GAMES:
        await update.message.reply_text(
            "የዕጣ አይነቱን በትክክል ያስገቡ:\n"
            "monthly, weekly, quick"
        )
        return

    try:
        quantity = int(context.args[1]) if len(context.args) > 1 else 1
    except ValueError:
        await update.message.reply_text("የትኬት ብዛት ቁጥር መሆን አለበት።")
        return

    if quantity < 1 or quantity > 5:
        await update.message.reply_text(
            "ከ1 እስከ 5 ትኬት ብቻ መጠየቅ ይችላሉ።"
        )
        return

    current = db.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM ticket_orders "
        "WHERE user_id=? AND draw_type=? "
        "AND status IN ('pending','paid','approved')",
        (user.id, draw_type)
    ).fetchone()[0]

    if current + quantity > 5:
        await update.message.reply_text(
            f"በዚህ ዕጣ እስከ 5 ትኬት ብቻ ይፈቀዳል።\n"
            f"አሁን የያዙት: {current}"
        )
        return

    game = GAMES[draw_type]
    amount = game["price"] * quantity

    cursor = db.execute(
        "INSERT INTO ticket_orders "
        "(user_id, username, draw_type, quantity, amount) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            user.id,
            user.username or user.first_name,
            draw_type,
            quantity,
            amount
        )
    )
    db.commit()

    order_id = cursor.lastrowid

    await update.message.reply_text(
        f"🎟️ {game['name']} ዕጣ\n"
        f"የትኬት ብዛት: {quantity}\n"
        f"የሚከፈለው: {amount} ብር\n"
        f"💳 Telebirr: {PAYMENT_NUMBER}\n\n"
        f"የጥያቄ ቁጥር: {order_id}\n\n"
        "ክፍያ ከፈጸሙ በኋላ የግብይት ቁጥሩን ይላኩ:\n"
        "/paid ABC123"
    )


async def paid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not context.args:
        await update.message.reply_text("ምሳሌ: /paid ABC123")
        return

    ref = " ".join(context.args).strip()

    duplicate = db.execute(
        "SELECT id FROM ticket_orders WHERE payment_ref=?",
        (ref,)
    ).fetchone()

    if duplicate:
        await update.message.reply_text(
            "ይህ የግብይት ቁጥር አስቀድሞ ተጠቅሟል።"
        )
        return

    row = db.execute(
        "SELECT id, draw_type, amount, quantity "
        "FROM ticket_orders WHERE user_id=? AND status='pending' "
        "ORDER BY id DESC LIMIT 1",
        (user.id,)
    ).fetchone()

    if not row:
        await update.message.reply_text(
            "የክፍያ ጥያቄ አልተገኘም። /ticket ይጠቀሙ።"
        )
        return

    order_id, draw_type, amount, quantity = row

    db.execute(
        "UPDATE ticket_orders SET payment_ref=?, status='paid' WHERE id=?",
        (ref, order_id)
    )
    db.commit()

    await update.message.reply_text(
        "✅ የክፍያ መረጃዎ ደርሶናል።\n"
        "አስተዳዳሪው ክፍያውን ካረጋገጠ በኋላ "
        "የዕጣ ቁጥሮችዎ ይላካሉ።"
    )

    await context.bot.send_message(
        ADMIN_ID,
        f"💰 አዲስ ክፍያ!\n"
        f"Order: {order_id}\n"
        f"User: {user.id}\n"
        f"ዕጣ: {GAMES[draw_type]['name']}\n"
        f"ትኬት: {quantity}\n"
        f"መጠን: {amount} ብር\n"
        f"Payment ref: {ref}\n\n"
        f"ክፍያውን ካረጋገጡ በኋላ:\n"
        f"/approve {order_id}"
    )


async def approve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return

    if not context.args:
        await update.message.reply_text("ምሳሌ: /approve 1")
        return

    try:
        order_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("ትክክለኛ ቁጥር ያስገቡ።")
        return

    row = db.execute(
        "SELECT user_id, username, draw_type, quantity, amount, status "
        "FROM ticket_orders WHERE id=?",
        (order_id,)
    ).fetchone()

    if not row or row[5] != "paid":
        await update.message.reply_text(
            "ጥያቄው አልተገኘም ወይም ክፍያው አልተላከም።"
        )
        return

    user_id, username, draw_type, quantity, amount, status = row

    numbers = []

    try:
        db.execute("BEGIN IMMEDIATE")

        last = db.execute(
            "SELECT COALESCE(MAX(ticket_no), 0) FROM issued_tickets"
        ).fetchone()[0]

        for i in range(quantity):
            ticket_no = last + i + 1
            db.execute(
                "INSERT INTO issued_tickets "
                "(order_id, user_id, username, draw_type, ticket_no) "
                "VALUES (?, ?, ?, ?, ?)",
                (order_id, user_id, username, draw_type, ticket_no)
            )
            numbers.append(ticket_no)

        db.execute(
            "UPDATE ticket_orders SET status='approved' WHERE id=?",
            (order_id,)
        )
        db.commit()

    except Exception:
        db.rollback()
        await update.message.reply_text("ስህተት ተፈጥሯል። እንደገና ይሞክሩ።")
        raise

    ticket_list = "\n".join(f"🎟️ #{n:04d}" for n in numbers)

    await context.bot.send_message(
        user_id,
        f"🎉 ክፍያዎ ተረጋግጧል!\n"
        f"ዕጣ: {GAMES[draw_type]['name']}\n"
        f"የትኬት ቁጥሮችዎ:\n{ticket_list}\n"
        f"💰 የተከፈለ: {amount} ብር\n"
        "🍀 መልካም ዕድል!"
    )

    await update.message.reply_text("✅ ክፍያው ተረጋግጦ ትኬቶቹ ተልከዋል።")


async def myticket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute(
        "SELECT draw_type, ticket_no FROM issued_tickets "
        "WHERE user_id=? ORDER BY id DESC",
        (update.effective_user.id,)
    ).fetchall()

    if not rows:
        await update.message.reply_text("እስካሁን የተረጋገጠ ትኬት የለዎትም።")
        return

    result = []

    for draw_type, number in rows:
        result.append(
            f"{GAMES[draw_type]['name']}: 🎟️ #{number:04d}"
        )

    await update.message.reply_text(
        "📋 የእርስዎ ትኬቶች:\n\n" + "\n".join(result)
    )


async def participants(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return

    rows = db.execute(
        "SELECT username, draw_type, quantity, status, id "
        "FROM ticket_orders ORDER BY id DESC LIMIT 50"
    ).fetchall()

    if not rows:
        await update.message.reply_text("ተሳታፊ የለም።")
        return

    result = []

    for name, draw_type, quantity, status, order_id in rows:
        result.append(
            f"#{order_id} {name or 'User'} - "
            f"{GAMES[draw_type]['name']} - "
            f"{quantity} ትኬት - {status}"
        )

    await update.message.reply_text(
        "📋 የተሳታፊዎች ዝርዝር:\n\n" + "\n".join(result)
    )


async def draw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return

    if not context.args or context.args[0] not in GAMES:
        await update.message.reply_text(
            "የዕጣ አይነት ያስገቡ:\n"
            "/draw monthly\n"
            "/draw weekly\n"
            "/draw quick"
        )
        return

    draw_type = context.args[0]
    game = GAMES[draw_type]
    period = get_period(draw_type)

    previous = db.execute(
        "SELECT id FROM draw_rounds WHERE draw_type=? AND period_key=?",
        (draw_type, period)
    ).fetchone()

    if previous:
        await update.message.reply_text(
            "የዚህ ጊዜ ዕጣ አስቀድሞ ወጥቷል።"
        )
        return

    rows = db.execute(
        "SELECT user_id, ticket_no FROM issued_tickets "
        "WHERE draw_type=?",
        (draw_type,)
    ).fetchall()

    if len(rows) < len(game["prizes"]):
        await update.message.reply_text(
            f"ለዚህ ዕጣ {len(game['prizes'])} ትኬቶች ያስፈልጋሉ። "
            f"አሁን {len(rows)} ብቻ አሉ።"
        )
        return

    winners = random.SystemRandom().sample(rows, len(game["prizes"]))

    cursor = db.execute(
        "INSERT INTO draw_rounds (draw_type, period_key) VALUES (?, ?)",
        (draw_type, period)
    )
    round_id = cursor.lastrowid

    for place, ((user_id, ticket_no), prize) in enumerate(
        zip(winners, game["prizes"]), start=1
    ):
        db.execute(
            "INSERT INTO draw_winners "
            "(round_id, user_id, ticket_no, prize, place) "
            "VALUES (?, ?, ?, ?, ?)",
            (round_id, user_id, ticket_no, prize, place)
        )

    db.commit()

    messages = [
        f"🏆 {game['name']} ዕጣ ውጤት!",
        ""
    ]

    for place, ((user_id, ticket_no), prize) in enumerate(
        zip(winners, game["prizes"]), start=1
    ):
        messages.append(
            f"{place}ኛ ደረጃ: 🎟️ #{ticket_no:04d} - {prize} ብር"
        )

        try:
            await context.bot.send_message(
                user_id,
                f"🎉 እንኳን ደስ አለዎት!\n"
                f"በ{game['name']} ዕጣ አሸንፈዋል!\n"
                f"የትኬት ቁጥር: #{ticket_no:04d}\n"
                f"ሽልማት: {prize} ብር"
            )
        except Exception:
            logger.exception("Winner notification failed")

    await update.message.reply_text("\n".join(messages))


async def winners_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute(
        "SELECT r.draw_type, r.period_key, w.ticket_no, "
        "w.prize, w.place FROM draw_winners w "
        "JOIN draw_rounds r ON r.id=w.round_id "
        "ORDER BY w.id DESC LIMIT 30"
    ).fetchall()

    if not rows:
        await update.message.reply_text("እስካሁን የዕጣ ውጤት የለም።")
        return

    result = []

    for draw_type, period, ticket_no, prize, place in rows:
        result.append(
            f"{GAMES[draw_type]['name']} ({period})\n"
            f"{place}ኛ - #{ticket_no:04d} - {prize} ብር"
        )

    await update.message.reply_text(
        "🏆 የዕጣ ውጤቶች:\n\n" + "\n\n".join(result)
    )


# Register commands
bot_app.add_handler(CommandHandler("start", start))
bot_app.add_handler(CommandHandler("help", help_command))
bot_app.add_handler(CommandHandler("games", games))
bot_app.add_handler(CommandHandler("ticket", ticket))
bot_app.add_handler(CommandHandler("paid", paid))
bot_app.add_handler(CommandHandler("approve", approve))
bot_app.add_handler(CommandHandler("myticket", myticket))
bot_app.add_handler(CommandHandler("participants", participants))
bot_app.add_handler(CommandHandler("draw", draw))
bot_app.add_handler(CommandHandler("winners", winners_command))


# Error handler
async def error_handler(update, context):
    logger.exception(
        "BOT ERROR",
        exc_info=context.error
    )


bot_app.add_error_handler(error_handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bot_app.initialize()
    await bot_app.start()

    await bot_app.bot.set_webhook(
        url=f"{BASE_URL}/webhook",
        secret_token=WEBHOOK_SECRET
    )

    logger.info("Telegram bot started and webhook configured")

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
    secret = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token"
    )

    if secret != WEBHOOK_SECRET:
        logger.warning("Webhook secret mismatch")
        raise HTTPException(status_code=403, detail="Forbidden")

    data = await request.json()
    update = Update.de_json(data, bot_app.bot)

    logger.info(
        "Telegram update received: %s",
        update.update_id
    )

    await bot_app.process_update(update)

    return {"ok": True}
