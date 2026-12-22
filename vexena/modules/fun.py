import random
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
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


async def roast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        target = update.message.reply_to_message.from_user.first_name
        await update.message.reply_text(f"{target}, {random.choice(ROASTS)}")
    else:
        await update.message.reply_text(random.choice(ROASTS))


async def vibe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target = (
        update.message.reply_to_message.from_user.first_name
        if update.message.reply_to_message
        else update.effective_user.first_name
    )
    score = random.randint(40, 100)
    await update.message.reply_text(
        f"*{target} ka Vibe Check:* {score}%\n{random.choice(VIBES)}",
        parse_mode="Markdown",
    )


async def ship_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user1 = update.effective_user.first_name
    if update.message.reply_to_message:
        user2 = update.message.reply_to_message.from_user.first_name
    elif context.args:
        user2 = " ".join(context.args)
    else:
        await update.message.reply_text(
            "Kisi ke message par reply karke `/ship` likho!", parse_mode="Markdown"
        )
        return

    score = random.randint(10, 100)
    if score >= 80:
        verdict = "Perfect match!"
    elif score >= 50:
        verdict = "Thoda aur time do, ban jayegi baat."
    else:
        verdict = "Sirf acche dost hi sahi hain."

    await update.message.reply_text(
        f"*{user1} x {user2}*\nCompatibility: *{score}%*\n_{verdict}_",
        parse_mode="Markdown",
    )


async def decide_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2:
        await update.message.reply_text(
            "Kam se kam 2 options do! Example: `/decide chai coffee`",
            parse_mode="Markdown",
        )
        return
    choice = random.choice(context.args)
    await update.message.reply_text(
        f"Mera faisla: *{choice}*", parse_mode="Markdown"
    )


async def truth_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"🤔 *Truth:* {random.choice(TRUTHS)}", parse_mode="Markdown"
    )


async def dare_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"🔥 *Dare:* {random.choice(DARES)}", parse_mode="Markdown"
    )


async def rps_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("🪨 Rock", callback_data="rps_rock"),
        InlineKeyboardButton("📄 Paper", callback_data="rps_paper"),
        InlineKeyboardButton("✂️ Scissors", callback_data="rps_scissors"),
    ]])
    await update.message.reply_text(
        "Apna move chuno:", reply_markup=keyboard
    )


async def rps_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_choice = query.data.replace("rps_", "")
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

    await query.edit_message_text(
        f"*Rock Paper Scissors*\n"
        f"• Tumne chuna: {RPS_CHOICES[user_choice]}\n"
        f"• Maine chuna: {RPS_CHOICES[bot_choice]}\n\n"
        f"Result: *{result}*",
        parse_mode="Markdown",
    )


async def coin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    result = random.choice(["Heads", "Tails"])
    await update.message.reply_text(f"Coin toss: *{result}*", parse_mode="Markdown")


async def dice_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_dice(emoji="🎲")


async def dart_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_dice(emoji="🎯")


async def football_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_dice(emoji="⚽")


async def slot_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_dice(emoji="🎰")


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
