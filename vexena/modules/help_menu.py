import os
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Update,
)
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from vexena.modules.help_texts import (
    ADMIN_PERMS,
    HELP_PAGES,
    deck_header_text,
    pm_start_text,
    setup_guide_text,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_BANNER_PATH = os.path.join(REPO_ROOT, "vexena", "assets", "vexena_banner.png")


def _get_pm_banner_source() -> str | None:
    env_url = (os.getenv("PM_BANNER_URL") or "").strip()
    if env_url:
        return env_url

    env_path = (os.getenv("PM_BANNER_PATH") or "").strip()
    if env_path and os.path.isfile(env_path):
        return env_path

    if os.path.isfile(DEFAULT_BANNER_PATH):
        return DEFAULT_BANNER_PATH
    return None


def get_pm_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    rows = []
    if bot_username:
        rows.append([
            InlineKeyboardButton(
                "➕ Add Vexena to Group",
                url=f"https://t.me/{bot_username}?startgroup=true&admin={ADMIN_PERMS}",
            )
        ])
    rows.extend([
        [
            InlineKeyboardButton("⚡ Core Ops Deck", callback_data="deck_core"),
            InlineKeyboardButton("🛡 Shield & Trust", callback_data="deck_shield"),
        ],
        [
            InlineKeyboardButton("🧠 AI & Study Deck", callback_data="deck_ai"),
            InlineKeyboardButton("🗺 All Commands", callback_data="help_index"),
        ],
        [
            InlineKeyboardButton("🚀 Quick Setup", callback_data="start_setup"),
            InlineKeyboardButton("📊 System Stats", callback_data="start_stats"),
        ],
        [InlineKeyboardButton("✖️ Close Menu", callback_data="help_close")],
    ])
    return InlineKeyboardMarkup(rows)


def get_group_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    if bot_username:
        return InlineKeyboardMarkup([[
            InlineKeyboardButton("💬 Open Command Deck (PM)", url=f"https://t.me/{bot_username}?start=help")
        ]])
    return InlineKeyboardMarkup([[InlineKeyboardButton("🗺 All Commands", callback_data="help_index")]])


def get_deck_keyboard(deck: str = "main", is_pm: bool = True) -> InlineKeyboardMarkup:
    deck_switch_rows = [
        [
            InlineKeyboardButton("⚡ Core Ops Deck", callback_data="deck_core"),
            InlineKeyboardButton("🛡 Shield & Trust", callback_data="deck_shield"),
        ],
        [
            InlineKeyboardButton("🧠 AI & Study Deck", callback_data="deck_ai"),
            InlineKeyboardButton("🗺 All Commands", callback_data="help_index"),
        ],
    ]

    if deck == "core":
        rows = [
            [
                InlineKeyboardButton("🔨 Moderation", callback_data="help_mod"),
                InlineKeyboardButton("👑 Admin Tools", callback_data="help_admin"),
            ],
            [
                InlineKeyboardButton("👋 Welcome & Bye", callback_data="help_welcome"),
                InlineKeyboardButton("📝 Notes & Filters", callback_data="help_notes"),
            ],
            [
                InlineKeyboardButton("🔒 Rules & Locks", callback_data="help_locks"),
                InlineKeyboardButton("📋 Logs & History", callback_data="help_logs"),
            ],
            [
                InlineKeyboardButton("🎲 Fun & Utility", callback_data="help_fun"),
                InlineKeyboardButton("🗺 All Commands", callback_data="help_index"),
            ],
            [
                InlineKeyboardButton("🛡 Shield & Trust", callback_data="deck_shield"),
                InlineKeyboardButton("🧠 AI & Study Deck", callback_data="deck_ai"),
            ],
        ]
    elif deck == "shield":
        rows = [
            [
                InlineKeyboardButton("🛡 Anti-Spam Menu", callback_data="help_as_menu"),
                InlineKeyboardButton("📜 AS Commands", callback_data="help_as_cmds"),
            ],
            [
                InlineKeyboardButton("⚙️ AS Features", callback_data="help_as_feat"),
                InlineKeyboardButton("ℹ️ AS Limits", callback_data="help_as_lim"),
            ],
            [
                InlineKeyboardButton("🚫 Group Blacklist", callback_data="help_blacklist"),
                InlineKeyboardButton("✅ Approved Users", callback_data="help_approved"),
            ],
            [
                InlineKeyboardButton("⚡ Core Ops Deck", callback_data="deck_core"),
                InlineKeyboardButton("🧠 AI & Study Deck", callback_data="deck_ai"),
            ],
        ]
    elif deck == "ai":
        rows = [
            [
                InlineKeyboardButton("🤖 Group AI Lock", callback_data="help_ai"),
                InlineKeyboardButton("📝 Chat Summary", callback_data="help_summary"),
            ],
            [
                InlineKeyboardButton("📚 Study Quiz Polls", callback_data="help_quiz"),
                InlineKeyboardButton("🗺 All Commands", callback_data="help_index"),
            ],
            [
                InlineKeyboardButton("⚡ Core Ops Deck", callback_data="deck_core"),
                InlineKeyboardButton("🛡 Shield & Trust", callback_data="deck_shield"),
            ],
        ]
    else:
        rows = list(deck_switch_rows)

    if is_pm:
        rows.append([
            InlineKeyboardButton("🏠 Home Deck", callback_data="start_home"),
            InlineKeyboardButton("✖️ Close Menu", callback_data="help_close"),
        ])
    else:
        rows.append([InlineKeyboardButton("✖️ Close Menu", callback_data="help_close")])

    return InlineKeyboardMarkup(rows)


def _back_kb(deck: str, is_pm: bool) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("⬅️ Back to Deck", callback_data=f"deck_{deck}"),
            InlineKeyboardButton("🗺 All Commands", callback_data="help_index"),
        ]
    ]
    if is_pm:
        rows.append([
            InlineKeyboardButton("🏠 Home Deck", callback_data="start_home"),
            InlineKeyboardButton("✖️ Close Menu", callback_data="help_close"),
        ])
    else:
        rows.append([InlineKeyboardButton("✖️ Close Menu", callback_data="help_close")])
    return InlineKeyboardMarkup(rows)


def _deck_for_page(page_key: str) -> str:
    if page_key in {"help_mod", "help_admin", "help_welcome", "help_notes", "help_locks", "help_logs", "help_fun"}:
        return "core"
    if page_key in {"help_as_menu", "help_as_cmds", "help_as_feat", "help_as_lim", "help_blacklist", "help_approved"}:
        return "shield"
    if page_key in {"help_ai", "help_summary", "help_quiz"}:
        return "ai"
    return "main"


async def _render_message(query, text: str, markup: InlineKeyboardMarkup) -> None:
    msg = query.message
    if not msg:
        return
    if msg.photo:
        try:
            await query.edit_message_caption(caption=text, parse_mode="HTML", reply_markup=markup)
            return
        except TelegramError:
            pass
    await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=markup)


async def send_pm_deck_photo(msg, text: str, markup: InlineKeyboardMarkup) -> bool:
    banner = _get_pm_banner_source()
    if not banner:
        return False
    try:
        if banner.startswith(("http://", "https://")):
            await msg.reply_photo(photo=banner, caption=text, parse_mode="HTML", reply_markup=markup)
        else:
            with open(banner, "rb") as fh:
                await msg.reply_photo(photo=fh, caption=text, parse_mode="HTML", reply_markup=markup)
        return True
    except (OSError, TelegramError):
        return False


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return

    if chat.type != "private":
        bot_username = context.bot.username or ""
        kb = (
            InlineKeyboardMarkup([[
                InlineKeyboardButton("💬 Open Command Deck (PM)", url=f"https://t.me/{bot_username}?start=help")
            ]])
            if bot_username
            else get_deck_keyboard("main", is_pm=False)
        )
        await msg.reply_text(
            "Group clean rakhne ke liye <b>PM Command Deck</b> kholein:",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    text = deck_header_text("main")
    kb = get_deck_keyboard("main", is_pm=True)
    if not await send_pm_deck_photo(msg, text, kb):
        await msg.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from vexena.modules.basic import get_system_stats

    query = update.callback_query
    if not query or not query.message or not query.data:
        return
    await query.answer()

    chat = query.message.chat
    is_pm = chat.type == "private"
    bot_username = context.bot.username or ""
    bot_name = context.bot.first_name or "Vexena"
    user_name = query.from_user.first_name if query.from_user else "Dost"
    data = query.data

    try:
        if data == "start_home":
            if is_pm:
                home_text = pm_start_text(user_name, bot_name)
                home_kb = get_pm_start_keyboard(bot_username)
                banner = _get_pm_banner_source()
                if query.message.photo and banner and not banner.startswith(("http://", "https://")):
                    try:
                        with open(banner, "rb") as fh:
                            await query.edit_message_media(
                                media=InputMediaPhoto(media=fh, caption=home_text, parse_mode="HTML"),
                                reply_markup=home_kb,
                            )
                        return
                    except (OSError, TelegramError):
                        pass
                await _render_message(query, home_text, home_kb)
            else:
                await _render_message(query, deck_header_text("main"), get_deck_keyboard("main", is_pm=False))
        elif data == "start_setup":
            kb_rows = []
            if bot_username:
                kb_rows.append([
                    InlineKeyboardButton(
                        "➕ Add Vexena to Group",
                        url=f"https://t.me/{bot_username}?startgroup=true&admin={ADMIN_PERMS}",
                    )
                ])
            kb_rows.append([
                InlineKeyboardButton("⚡ Core Ops Deck", callback_data="deck_core"),
                InlineKeyboardButton("🏠 Home Deck", callback_data="start_home"),
            ])
            await _render_message(query, setup_guide_text(), InlineKeyboardMarkup(kb_rows))
        elif data == "start_stats":
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔄 Refresh Stats", callback_data="start_stats"),
                InlineKeyboardButton("🏠 Home Deck", callback_data="start_home"),
            ]])
            await _render_message(query, get_system_stats(), kb)
        elif data.startswith("deck_"):
            deck = data.split("_", 1)[1]
            await _render_message(query, deck_header_text(deck), get_deck_keyboard(deck, is_pm=is_pm))
        elif data == "help_main":
            await _render_message(query, deck_header_text("main"), get_deck_keyboard("main", is_pm=is_pm))
        elif data in HELP_PAGES:
            deck = _deck_for_page(data)
            await _render_message(query, HELP_PAGES[data], _back_kb(deck, is_pm))
        elif data == "help_close":
            await query.message.delete()
    except TelegramError:
        pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^(help_|deck_|start_)"))
