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


async def coin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    result = random.choice(["Heads", "Tails"])
    await update.message.reply_text(f"Coin toss: *{result}*", parse_mode="Markdown")


def register_handlers(app: Application):
    app.add_handler(CommandHandler("roast", roast_cmd))
    app.add_handler(CommandHandler("vibe", vibe_cmd))
    app.add_handler(CommandHandler("coin", coin_cmd))
  
