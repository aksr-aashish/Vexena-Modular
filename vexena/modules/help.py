from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

START_TEXT = (
    "✦ *Vexena* mein aapka swagat hai!\n\n"
    "Main ek fast, database-backed Telegram group protection aur utility bot hoon.\n"
    "Saare commands aur features dekhne ke liye neeche buttons use karein:"
)

HELP_MAIN_TEXT = (
    "✦ *Vexena Help Menu*\n\n"
    "Category choose karein aur uske andar ke saare commands & features dekhein:"
)

ANTISPAM_MENU_TEXT = (
    "🛡 *Anti-Spam Module*\n\n"
    "Apne group ko flood, links, scam keywords, aur raids se bachane ke liye.\n"
    "Neeche se dekhein:"
)

HELP_ANTISPAM_CMDS = (
    "🛡 *Anti-Spam Commands (Admin Only)*\n\n"
    "• `/antispam` — Status, Raid Shield & DB stats\n"
    "• `/antispam on` — Anti-Spam chalu karo\n"
    "• `/antispam off` — Anti-Spam band karo\n"
    "• `/antispam unlock` — Raid lockdown hatao\n"
    "• `/antispam reload` — Keywords reload karo (Local + MongoDB)\n"
    "• `/allow <word>` — Word/domain whitelist karo\n"
    "• `/reportspam` — Reply karke spam sikhao + delete karo\n"
    "• `/trust` — User ka Trust Score & Watchlist status dekho"
)

HELP_ANTISPAM_FEATURES = (
    "⚙️ *Anti-Spam Kya Kar Sakta Hai*\n\n"
    "• *Flood Guard:* 5s mein 5+ messages delete karta hai\n"
    "• *Duplicate Filter:* 3x same message delete karta hai\n"
    "• *Link Blocker:* Normal + hidden links block karta hai\n"
    "• *Caps & Emoji Shield:* 75%+ CAPS aur 10+ emoji bombs rokta hai\n"
    "• *Scam Keywords:* `spam_words.txt` + MongoDB regex filter\n"
    "• *Self-Learning:* `/reportspam` se seekhe patterns (60%+ match) rokta hai\n"
    "• *Raid Shield:* 10s mein 5+ joins par admin alert (5m lock)\n"
    "• *Trust & Watchlist:* Score `-6` hone par admin Mute/Ignore alert\n"
    "• *DB Sync:* Restart ke baad bhi settings aur trust safe rehta hai"
)

HELP_ANTISPAM_LIMITS = (
    "ℹ️ *Anti-Spam Ki Limits (Kya Nahi Karta)*\n\n"
    "• Group *Admins/Owner* par action nahi leta\n"
    "• Photo/Video ke *andar likha text (OCR)* nahi padhta (sirf caption)\n"
    "• Voice/Audio ka content scan nahi karta\n"
    "• Auto *permanent ban* nahi karta (sirf delete + 30m mute alert)\n"
    "• Sirf *Groups* mein kaam karta hai, DM mein nahi"
)

HELP_AFK_TEXT = (
    "💤 *AFK Commands*\n\n"
    "• `/afk [reason]` — Khud ko AFK set karo (DB mein saved)\n"
    "• Wapas message bhejte hi AFK auto-remove ho jata hai.\n"
    "• Koi AFK user ko reply kare to bot reason & duration bata deta hai."
)


def _start_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📚 Help & Commands", callback_data="help_main")],
        [InlineKeyboardButton("🛡 Anti-Spam", callback_data="help_as_menu")],
    ])


def _main_help_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🛡 Anti-Spam", callback_data="help_as_menu"),
            InlineKeyboardButton("💤 AFK", callback_data="help_afk"),
        ],
    ])


def _antispam_menu_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📜 Commands", callback_data="help_as_cmds"),
            InlineKeyboardButton("⚙️ Features", callback_data="help_as_feat"),
        ],
        [
            InlineKeyboardButton("ℹ️ Limits (Kya Nahi)", callback_data="help_as_lim"),
        ],
        [
            InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main"),
        ],
    ])


def _back_to_as_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back to Anti-Spam", callback_data="help_as_menu")],
    ])


def _back_to_main_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main")],
    ])


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        START_TEXT,
        parse_mode="Markdown",
        reply_markup=_start_keyboard(),
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        HELP_MAIN_TEXT,
        parse_mode="Markdown",
        reply_markup=_main_help_keyboard(),
    )


async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "help_main":
        await query.edit_message_text(
            HELP_MAIN_TEXT,
            parse_mode="Markdown",
            reply_markup=_main_help_keyboard(),
        )
    elif data == "help_as_menu":
        await query.edit_message_text(
            ANTISPAM_MENU_TEXT,
            parse_mode="Markdown",
            reply_markup=_antispam_menu_keyboard(),
        )
    elif data == "help_as_cmds":
        await query.edit_message_text(
            HELP_ANTISPAM_CMDS,
            parse_mode="Markdown",
            reply_markup=_back_to_as_keyboard(),
        )
    elif data == "help_as_feat":
        await query.edit_message_text(
            HELP_ANTISPAM_FEATURES,
            parse_mode="Markdown",
            reply_markup=_back_to_as_keyboard(),
        )
    elif data == "help_as_lim":
        await query.edit_message_text(
            HELP_ANTISPAM_LIMITS,
            parse_mode="Markdown",
            reply_markup=_back_to_as_keyboard(),
        )
    elif data == "help_afk":
        await query.edit_message_text(
            HELP_AFK_TEXT,
            parse_mode="Markdown",
            reply_markup=_back_to_main_keyboard(),
        )


def register_handlers(app: Application):
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^help_"))
