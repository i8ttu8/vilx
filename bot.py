import os
import sqlite3
import logging
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
CHANNEL = os.getenv("CHANNEL", "").strip()
DB = BASE_DIR / "vilx_bot.sqlite3"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vilx")


def db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT NOT NULL DEFAULT '',
        first_name TEXT NOT NULL DEFAULT '',
        joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        referrals INTEGER NOT NULL DEFAULT 0,
        referred_by INTEGER
    )""")
    con.commit()
    return con


def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and user_id == OWNER_ID


async def subscribed(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if is_owner(user_id):
        return True
    if not CHANNEL:
        return False
    try:
        member = await context.bot.get_chat_member(CHANNEL, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        log.exception("تعذر التحقق من اشتراك المستخدم")
        return False


def home_keyboard(owner=False):
    rows = [
        [InlineKeyboardButton("👤 حسابي", callback_data="profile"),
         InlineKeyboardButton("ℹ️ حول البوت", callback_data="about")],
        [InlineKeyboardButton("👥 دعوة صديق", callback_data="invite")]
    ]
    if owner:
        rows.append([InlineKeyboardButton("⚙️ لوحة المالك", callback_data="admin")])
    return InlineKeyboardMarkup(rows)


def join_keyboard():
    url = "https://t.me/" + CHANNEL.lstrip("@") if CHANNEL.startswith("@") else "https://t.me/"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 اشترك في القناة", url=url)],
        [InlineKeyboardButton("✅ تحققت من الاشتراك", callback_data="check_join")]
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global OWNER_ID
    user = update.effective_user
    if not user or not update.message:
        return

    # أول شخص يفتح البوت بعد تشغيل نسخة جديدة يصبح المالك.
    # بعد ذلك احفظ رقمه في OWNER_ID داخل .env لحماية الملكية عند إعادة التشغيل.
    if OWNER_ID == 0:
        OWNER_ID = user.id
        env_path = BASE_DIR / ".env"
        current = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
        lines = [line for line in current.splitlines() if not line.startswith("OWNER_ID=")]
        lines.append(f"OWNER_ID={OWNER_ID}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        await update.message.reply_text(
            f"👑 تم تعيينك مالكًا للبوت.\nرقم المالك: {OWNER_ID}\nاحتفظ بهذا الرقم ولا تشارك ملف .env."
        )

    ref = None
    if context.args:
        try:
            candidate = int(context.args[0])
            if candidate != user.id:
                ref = candidate
        except ValueError:
            pass

    con = db()
    cur = con.cursor()
    exists = cur.execute("SELECT user_id FROM users WHERE user_id=?", (user.id,)).fetchone()
    cur.execute(
        "INSERT OR IGNORE INTO users(user_id, username, first_name, referred_by) VALUES(?,?,?,?)",
        (user.id, user.username or "", user.first_name or "", ref)
    )
    if not exists and ref:
        cur.execute("UPDATE users SET referrals=referrals+1 WHERE user_id=?", (ref,))
    con.commit()
    con.close()

    if not await subscribed(user.id, context):
        await update.message.reply_text(
            "أهلاً بك في VILX BOT 👋\n\nللاستخدام، اشترك في قناة البوت ثم اضغط «تحققت من الاشتراك».",
            reply_markup=join_keyboard()
        )
        return

    await update.message.reply_text(
        f"أهلاً {user.first_name or 'بك'} في VILX BOT 🤖\n\nاختر من القائمة:",
        reply_markup=home_keyboard(is_owner(user.id))
    )


async def setchannel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global CHANNEL
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("هذا الأمر للمالك فقط.")
        return
    if not context.args:
        await update.message.reply_text("استخدم الأمر هكذا:\n/setchannel @YourChannel")
        return
    channel = context.args[0].strip()
    if not channel.startswith("@"):
        await update.message.reply_text("أرسل اسم القناة العام ويبدأ بـ @.")
        return
    CHANNEL = channel
    env_path = BASE_DIR / ".env"
    current = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
    lines = [line for line in current.splitlines() if not line.startswith("CHANNEL=")]
    lines.append(f"CHANNEL={CHANNEL}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    await update.message.reply_text(
        f"✅ تم ضبط قناة الاشتراك: {CHANNEL}\n\nأضف البوت مشرفًا في القناة حتى يستطيع التحقق من الاشتراك."
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"رقم حسابك في تيليجرام هو:\n{update.effective_user.id}")


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("هذا الأمر للمالك فقط.")
        return
    con = db()
    count = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    con.close()
    await update.message.reply_text(f"📊 عدد المستخدمين المسجلين: {count}")


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    data = q.data

    if data == "check_join":
        if await subscribed(uid, context):
            await q.edit_message_text(
                "✅ تم التحقق من اشتراكك. أهلاً بك!",
                reply_markup=home_keyboard(is_owner(uid))
            )
        else:
            await q.answer("لم يظهر اشتراكك بعد. اشترك ثم أعد المحاولة.", show_alert=True)
        return

    if not await subscribed(uid, context):
        await q.edit_message_text("يجب الاشتراك في القناة أولاً.", reply_markup=join_keyboard())
        return

    if data == "profile":
        con = db()
        row = con.execute("SELECT referrals FROM users WHERE user_id=?", (uid,)).fetchone()
        con.close()
        referrals = row[0] if row else 0
        await q.edit_message_text(
            f"👤 حسابك في VILX BOT\n\n🆔 رقمك: {uid}\n👥 دعواتك: {referrals}\n\nلا توجد نقاط أو مدفوعات.",
            reply_markup=home_keyboard(is_owner(uid))
        )
    elif data == "about":
        await q.edit_message_text(
            "🤖 VILX BOT\nبوت عربي لإدارة المستخدمين والتحقق من اشتراك القناة.\nلا يجمع كلمات المرور أو رموز التحقق.",
            reply_markup=home_keyboard(is_owner(uid))
        )
    elif data == "invite":
        me = await context.bot.get_me()
        link = f"https://t.me/{me.username}?start={uid}"
        await q.edit_message_text(f"👥 رابط دعوتك:\n{link}", reply_markup=home_keyboard(is_owner(uid)))
    elif data == "admin":
        if not is_owner(uid):
            await q.answer("هذه القائمة للمالك فقط.", show_alert=True)
            return
        con = db()
        count = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        con.close()
        await q.edit_message_text(
            f"⚙️ لوحة المالك\n\n👥 المستخدمون: {count}\n📢 قناة الاشتراك: {CHANNEL or 'غير مضبوطة'}\n\nالأوامر:\n/setchannel @YourChannel\n/stats",
            reply_markup=home_keyboard(True)
        )


def main():
    if not TOKEN or TOKEN == "ضع_توكن_البوت_هنا":
        raise SystemExit("أضف توكن BotFather في BOT_TOKEN داخل ملف .env ثم أعد التشغيل.")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("setchannel", setchannel))
    app.add_handler(CommandHandler("myid", myid))
    app.add_handler(CallbackQueryHandler(callback))
    log.info("VILX BOT يعمل الآن")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
