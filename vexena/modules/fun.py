import random
from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

ROASTS = [
    "Itna slow reply to sarkari office bhi nahi deta.",
    "Tera Wi-Fi nahi, dimaag ka ping high chal raha hai.",
    "Group mein aate hi silence ho jaata hai — aura hai ya network issue?",
    "Tujhse zyada active to mera error log rehta hai.",
    "Tu phone silent pe rakhta hai, par log tujhe ignore bina silent ke hi karte hain.",
]

VIBES = [
    "100% Chill Mode — aaj koi tension nahi.",
    "Slightly Chaotic — dhyan se baat karna.",
    "Main Character Energy — aaj iska din hai.",
    "Low Battery — chai/coffee ki sakht zaroorat.",
    "Legend Vibe — sab sahi jaa raha hai.",
]

TRUTHS = [
    "Apni phone gallery ki sabse ajeeb photo kaunsi hai?",
    "Group mein sabse zyada dramabaaz kaun lagta hai?",
    "Aaj tak ka sabse bada jhooth jo tumne ghar pe bola ho?",
    "Last baar Google par kya search kiya tha?",
    "Agar is group se kisi ek ko 1 din ke liye block karna pade, to kisse karoge?",
]

DARES = [
    "Group mein apne favorite gaane ki 2 lines voice note mein bhejo.",
    "Apna last copied text bina edit kiye yahan paste karo.",
    "Agle 5 minute tak har message sirf emojis mein bhejo.",
    "Apne phone ki battery percentage ka screenshot bhejo.",
    "Group mein kisi ek member ki tarif mein 3 lines likho.",
]

RPS_CHOICES = {"rock": "🪨 Rock", "paper": "📄 Paper", "scissors": "✂️ Scissors"}


def _reply_target_name(msg, fallback_name: str = "Dost") -> str:
    rep = msg.reply_to_message
    if not rep:
        return fallback_name
    if rep.sender_chat:
        return rep.sender_chat.title or "Channel"
    if rep.from_user:
        return rep.from_user.first_name or "User"
    return fallback_name


async def roast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return
    if msg.reply_to_message:
        target = _reply_target_name(msg, "Dost")
        await msg.reply_text(f"<b>{escape(target)}</b>, {escape(random.choice(ROASTS))}", parse_mode="HTML")
    else:
        await msg.reply_text(random.choice(ROASTS))


async def vibe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return
    user_name = update.effective_user.first_name if update.effective_user else "User"
    target = _reply_target_name(msg, user_name)
    score = random.randint(40, 100)
    await msg.reply_text(
        f"<b>{escape(target)} ka Vibe Check:</b> <code>{score}%</code>\n{escape(random.choice(VIBES))}",
        parse_mode="HTML",
    )


async def ship_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return
    user1 = update.effective_user.first_name if update.effective_user else "User"
    if msg.reply_to_message:
        user2 = _reply_target_name(msg, "Someone")
    elif context.args:
        user2 = " ".join(context.args).strip()[:60]
    else:
        await msg.reply_text(
            "Kisi ke message par reply karke <code>/ship</code> likho (ya <code>/ship naam</code>)!",
            parse_mode="HTML",
        )
        return

    score = random.randint(10, 100)
    if score >= 80:
        verdict = "Perfect match!"
    elif score >= 50:
        verdict = "Thoda aur time do, ban jayegi baat."
    else:
        verdict = "Sirf acche dost hi sahi hain."

    await msg.reply_text(
        f"<b>{escape(user1)} x {escape(user2)}</b>\n"
        f"Compatibility: <b>{score}%</b>\n<i>{escape(verdict)}</i>",
        parse_mode="HTML",
    )


async def decide_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if not msg:
        return
    raw = " ".join(context.args).strip()
    if "|" in raw:
        options = [o.strip()[:60] for o in raw.split("|") if o.strip()]
    else:
        options = [a.strip()[:60] for a in context.args if a.strip()]

    if len(options) < 2:
        await msg.reply_text(
            "Kam se kam 2 options do!\nExample: <code>/decide chai coffee</code> ya <code>/decide masala chai | cold coffee</code>",
            parse_mode="HTML",
        )
        return

    choice = random.choice(options)
    await msg.reply_text(f"Mera faisla: <b>{escape(choice)}</b>", parse_mode="HTML")


async def truth_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg:
        await msg.reply_text(f"🤔 <b>Truth:</b> {escape(random.choice(TRUTHS))}", parse_mode="HTML")


async def dare_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg:
        await msg.reply_text(f"🔥 <b>Dare:</b> {escape(random.choice(DARES))}", parse_mode="HTML")


async def rps_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg:
        return
    is_anon = bool(chat and msg.sender_chat and msg.sender_chat.id == chat.id)
    owner_id = user.id if user and not is_anon else 0
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("🪨 Rock", callback_data=f"rps_{owner_id}_rock"),
        InlineKeyboardButton("📄 Paper", callback_data=f"rps_{owner_id}_paper"),
        InlineKeyboardButton("✂️ Scissors", callback_data=f"rps_{owner_id}_scissors"),
    ]])
    await msg.reply_text("Apna move chuno:", reply_markup=keyboard)


async def rps_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.data:
        return

    parts = query.data.split("_")
    if len(parts) == 3 and parts[1].isascii() and parts[1].isdigit():
        owner_id = int(parts[1])
        user_choice = parts[2]
        if owner_id != 0 and query.from_user.id != owner_id:
            await query.answer("Yeh game kisi aur ka hai! Apna /rps start karo.", show_alert=True)
            return
    elif len(parts) == 2:
        user_choice = parts[1]
    else:
        await query.answer("Invalid move.", show_alert=True)
        return

    if user_choice not in RPS_CHOICES:
        await query.answer("Invalid move.", show_alert=True)
        return

    await query.answer()
    bot_choice = random.choice(list(RPS_CHOICES.keys()))

    if user_choice == bot_choice:
        result = "Draw ho gaya!"
    elif (
        (user_choice == "rock" and bot_choice == "scissors")
        or (user_choice == "paper" and bot_choice == "rock")
        or (user_choice == "scissors" and bot_choice == "paper")
    ):
        result = "Tum jeet gaye!"
    else:
        result = "Main jeet gaya!"

    try:
        await query.edit_message_text(
            f"<b>Rock Paper Scissors</b>\n"
            f"• Tumne chuna: {RPS_CHOICES[user_choice]}\n"
            f"• Maine chuna: {RPS_CHOICES[bot_choice]}\n\n"
            f"Result: <b>{result}</b>",
            parse_mode="HTML",
        )
    except TelegramError:
        pass


async def coin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg:
        result = random.choice(["Heads", "Tails"])
        await msg.reply_text(f"Coin toss: <b>{result}</b>", parse_mode="HTML")


async def dice_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_message:
        await update.effective_message.reply_dice(emoji="🎲")


async def dart_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_message:
        await update.effective_message.reply_dice(emoji="🎯")


async def football_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_message:
        await update.effective_message.reply_dice(emoji="⚽")


async def slot_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_message:
        await update.effective_message.reply_dice(emoji="🎰")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("roast", roast_cmd))
    app.add_handler(CommandHandler("vibe", vibe_cmd))
    app.add_handler(CommandHandler("ship", ship_cmd))
    app.add_handler(CommandHandler("decide", decide_cmd))
    app.add_handler(CommandHandler("truth", truth_cmd))
    app.add_handler(CommandHandler("dare", dare_cmd))
    app.add_handler(CommandHandler("rps", rps_cmd))
    app.add_handler(CallbackQueryHandler(rps_callback, pattern="^rps_"))
    app.add_handler(CommandHandler("coin", coin_cmd))
    app.add_handler(CommandHandler("dice", dice_cmd))
    app.add_handler(CommandHandler("dart", dart_cmd))
    app.add_handler(CommandHandler("football", football_cmd))
    app.add_handler(CommandHandler("slot", slot_cmd))
