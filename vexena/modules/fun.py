import random
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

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
        await update.message.reply_text("Kisi ke message par reply karke `/ship` likho!", parse_mode="Markdown")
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


async def coin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    result = random.choice(["Heads", "Tails"])
    await update.message.reply_text(f"Coin toss: *{result}*", parse_mode="Markdown")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("roast", roast_cmd))
    app.add_handler(CommandHandler("vibe", vibe_cmd))
    app.add_handler(CommandHandler("ship", ship_cmd))
    app.add_handler(CommandHandler("coin", coin_cmd))
    
