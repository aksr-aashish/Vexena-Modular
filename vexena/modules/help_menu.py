from html import escape
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

ADMIN_PERMS = (
    "delete_messages+restrict_members+pin_messages"
    "+invite_users+manage_chat+promote_members+change_info"
)


def pm_start_text(user_name: str, bot_name: str) -> str:
    return (
        f"✦ <b>Hey {escape(user_name)}, welcome to {escape(bot_name)}</b>\n\n"
        f"<i>Smart. Silent. Unstoppable.</i>\n\n"
        f"Group sambhalne ke liye ab 4 alag bots ki zaroorat nahi — "
        f"spam rokna ho, late chat ki 2-second summary chahiye ho, "
        f"ya bas group ko clean aur active rakhna ho, <b>{escape(bot_name)}</b> "
        f"parde ke peeche silently sab handle karti hai.\n\n"
        f"<i>Neeche se shuru karo — saare commands Help Menu mein hain:</i>"
    )


def setup_guide_text() -> str:
    return (
        "🚀 <b>Vexena Quick Setup (2 min)</b>\n\n"
        "<b>1.</b> Neeche <b>Add Me to Your Group</b> dabakar group select kijiye.\n"
        "<b>2.</b> Mujhe <b>Admin</b> permissions dijiye (Delete, Restrict, Pin, Add Admins).\n"
        "<b>3.</b> Group mein <code>/setlog</code> se apna log channel connect kijiye.\n"
        "<b>4.</b> Protection chalu kijiye: <code>/antispam on</code> aur <code>/lock url</code>.\n"
        "<b>5.</b> Greeting &amp; rules set kijiye: <code>/setwelcome</code> aur <code>/setrules</code>.\n\n"
        "<i>Saare commands dekhne ke liye Help Menu kholein.</i>"
    )


def get_pm_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    rows = []
    if bot_username:
        rows.append([
            InlineKeyboardButton(
                "➕ Add Me to Your Group",
                url=f"https://t.me/{bot_username}?startgroup=true&admin={ADMIN_PERMS}",
            )
        ])
    rows.extend([
        [
            InlineKeyboardButton("📚 Commands & Help", callback_data="help_main"),
            InlineKeyboardButton("🚀 Quick Setup", callback_data="start_setup"),
        ],
        [
            InlineKeyboardButton("📊 Bot Status", callback_data="start_stats"),
            InlineKeyboardButton("✖️ Close", callback_data="help_close"),
        ],
    ])
    return InlineKeyboardMarkup(rows)


def get_group_start_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    if bot_username:
        return InlineKeyboardMarkup([[
            InlineKeyboardButton("💬 Open in PM", url=f"https://t.me/{bot_username}?start=help")
        ]])
    return InlineKeyboardMarkup([[InlineKeyboardButton("📚 Commands", callback_data="help_main")]])


def get_help_keyboard(is_pm: bool = True) -> InlineKeyboardMarkup:
    bottom = [InlineKeyboardButton("✖️ Close", callback_data="help_close")]
    if is_pm:
        bottom.insert(0, InlineKeyboardButton("🏠 Home", callback_data="start_home"))
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔨 Moderation", callback_data="help_mod"),
            InlineKeyboardButton("🎲 Fun & Utility", callback_data="help_fun"),
        ],
        [
            InlineKeyboardButton("🛡 Anti-Spam", callback_data="help_as_menu"),
            InlineKeyboardButton("👋 Welcome", callback_data="help_welcome"),
        ],
        [
            InlineKeyboardButton("📝 Notes & Filters", callback_data="help_notes"),
            InlineKeyboardButton("🔒 Rules & Locks", callback_data="help_locks"),
        ],
        [
            InlineKeyboardButton("👑 Admin Tools", callback_data="help_admin"),
            InlineKeyboardButton("📋 Logs & History", callback_data="help_logs"),
        ],
        [
            InlineKeyboardButton("🚫 Blacklist", callback_data="help_blacklist"),
            InlineKeyboardButton("✅ Approved Users", callback_data="help_approved"),
        ],
        [
            InlineKeyboardButton("🤖 AI Lock & Summary", callback_data="help_ai"),
            InlineKeyboardButton("📝 Study Quiz", callback_data="help_ai"),
        ],
        bottom,
    ])


def _back_to_help_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main"),
        InlineKeyboardButton("✖️ Close", callback_data="help_close"),
    ]])


def _antispam_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📜 Commands", callback_data="help_as_cmds"),
            InlineKeyboardButton("⚙️ Features", callback_data="help_as_feat"),
        ],
        [InlineKeyboardButton("ℹ️ Limits (Kya Nahi)", callback_data="help_as_lim")],
        [InlineKeyboardButton("⬅️ Back to Help", callback_data="help_main")],
    ])


def _back_to_as_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Anti-Spam", callback_data="help_as_menu")]])


HELP_PAGES = {
    "help_mod": (
        "🔨 <b>Moderation Commands (Admins)</b>\n"
        "• <code>/ban</code> <code>/unban</code> — Reply, <code>@username</code> ya User ID\n"
        "• <code>/kick</code> — Group se remove (rejoin allowed)\n"
        "• <code>/mute [time]</code> — Default 30m (e.g. <code>10m</code>, <code>2h</code>, <code>1d</code>)\n"
        "• <code>/unmute</code> — Permissions wapas do\n"
        "• <code>/warn</code> — 3/3 par 1h auto-mute + Ban/Unmute buttons\n"
        "• <code>/warns</code> <code>/resetwarns</code> — Warnings dekhein/clear karein\n"
        "• <code>/del</code> <code>/purge</code> — Single ya bulk delete\n"
        "• <code>/pin [silent]</code> <code>/unpin [all]</code> — Pin/Unpin"
    ),
    "help_fun": (
        "🎲 <b>Fun &amp; Utility</b>\n"
        "• <code>/remind &lt;time&gt; &lt;msg&gt;</code> — Persistent reminder (e.g. <code>10m</code>, <code>2h</code>)\n"
        "• <code>/afk [reason]</code> — AFK mode ON/auto-OFF (DB synced)\n"
        "• <code>/poll Q | Opt1 | Opt2</code> — Quick poll\n"
        "• <code>/rps</code> <code>/truth</code> <code>/dare</code> — Party games\n"
        "• <code>/admins</code> <code>/id</code> <code>/info</code> <code>/stats</code>\n"
        "• <code>/vibe</code> <code>/roast</code> <code>/ship</code> <code>/decide</code>\n"
        "• <code>/dice</code> <code>/dart</code> <code>/football</code> <code>/slot</code> <code>/coin</code>"
    ),
    "help_welcome": (
        "👋 <b>Welcome &amp; Goodbye (Admins)</b>\n"
        "• <code>/welcome</code> — Current settings\n"
        "• <code>/welcome on</code> | <code>off</code>\n"
        "• <code>/goodbye on</code> | <code>off</code>\n"
        "• <code>/setwelcome &lt;text&gt;</code> (reply bhi chalega)\n"
        "• <code>/setgoodbye &lt;text&gt;</code> (reply bhi chalega)\n\n"
        "<b>Placeholders:</b> <code>{name}</code>, <code>{mention}</code>, <code>{chat}</code>"
    ),
    "help_notes": (
        "📝 <b>Notes &amp; Filters (DB Synced)</b>\n\n"
        "<b>Notes:</b>\n"
        "• <code>/save &lt;name&gt; &lt;text&gt;</code> — Save (Admin, reply bhi chalega)\n"
        "• <code>/get &lt;name&gt;</code> ya <code>#name</code> — Dekhein\n"
        "• <code>/clear &lt;name&gt;</code> — Delete (Admin)\n"
        "• <code>/notes</code> — Saare notes ki list\n\n"
        "<b>Filters:</b>\n"
        "• <code>/filter &lt;word&gt; &lt;reply&gt;</code> — Auto-reply lagayein (Admin)\n"
        "• <code>/stop &lt;word&gt;</code> — Filter hatayein (Admin)\n"
        "• <code>/filters</code> — Active filters list"
    ),
    "help_locks": (
        "🔒 <b>Rules &amp; Locks (DB Synced)</b>\n\n"
        "<b>Group Rules:</b>\n"
        "• <code>/setrules &lt;text&gt;</code> | <code>/rules</code> | <code>/clearrules</code>\n\n"
        "<b>Locks (Admins):</b>\n"
        "• <code>/lock &lt;type&gt;</code> (e.g. <code>/lock sticker gif</code>)\n"
        "• <code>/unlock &lt;type&gt;</code> | <code>all</code>\n"
        "• <code>/locks</code> | <code>/locktypes</code>\n"
        "<i>Approved users &amp; admins locks se exempt rehte hain.</i>"
    ),
    "help_admin": (
        "👑 <b>Admin Tools (Admins Only)</b>\n"
        "• <code>/promote [title]</code> — Admin banayein (reply, <code>@username</code> ya ID)\n"
        "• <code>/demote</code> — Admin se hatayein\n"
        "• <code>/invitelink [new]</code> — Group invite link\n"
        "• <code>/settitle &lt;name&gt;</code> — Group title badlein\n"
        "• <code>/setdesc &lt;text&gt;</code> — Group description badlein\n"
        "• <code>/zombies</code> — Deleted accounts check/remove"
    ),
    "help_logs": (
        "📋 <b>Logs &amp; Moderation History</b>\n\n"
        "<b>Log Channel (PostgreSQL):</b>\n"
        "• <code>/setlog</code> — Channel post reply ya <code>/setlog -100...</code>\n"
        "• <code>/unsetlog</code> — Disconnect karein\n"
        "• <code>/logchannel</code> — Connected channel ID\n\n"
        "<b>History (MongoDB, Admins Only):</b>\n"
        "• <code>/history [limit]</code> — Reply, <code>@username</code> ya User ID ka record\n"
        "• <code>/recentlogs [action] [limit]</code> — Group ke recent logs\n\n"
        "<i>Log channel ke liye bot ko Admin (Post Messages) hona chahiye.</i>"
    ),
    "help_blacklist": (
        "🚫 <b>Group Blacklist (DB Synced)</b>\n"
        "• <code>/addblock &lt;word&gt;</code> — Word/phrase blocklist mein add\n"
        "• <code>/rmblock &lt;word&gt;</code> — Remove karein\n"
        "• <code>/blacklist</code> — List dekhein\n"
        "• <code>/clearblacklist</code> — Poori blacklist clear\n"
        "<i>Approved users &amp; admins blacklist se exempt rehte hain.</i>"
    ),
    "help_approved": (
        "✅ <b>Approved Users (DB Synced)</b>\n"
        "• <code>/approve</code> — Reply, <code>@username</code> ya User ID (Admin)\n"
        "• <code>/unapprove</code> — Approval hatayein (Admin)\n"
        "• <code>/approved</code> — Group ke approved users ki list\n"
        "• <code>/approval</code> — Check karein user approved hai ya nahi\n"
        "• <code>/unapproveall</code> — Sabhi approvals clear karein (Admin)"
    ),
    "help_ai": (
        "🤖 <b>Group AI Lock, Summary &amp; Study Quiz</b>\n"
        "• <code>/ai on</code> | <code>off</code> | <code>status</code> — Group AI lock (default OFF)\n"
        "• <code>/ai &lt;query&gt;</code> — Hinglish command/chat (ON hone par)\n"
        "• <code>/summary [limit|stats|refresh|clear]</code> — 10-min cached chat summary\n"
        "• <code>/quiz &lt;topic&gt; [1-5]</code> — Topic se 4-option MCQ poll\n"
        "• <code>/quizfile [1-5]</code> — <code>.pdf</code> / <code>.txt</code> se quiz poll\n"
        "• <code>/addq Q | O1 | O2 | O3 | O4 | 1-4</code> — Manual question jodein\n"
        "• <code>/startquiz</code> | <code>/quiznext</code> | <code>/quizstop</code> — Quiz control &amp; rank"
    ),
}


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat:
        return

    if chat.type != "private":
        bot_username = context.bot.username or ""
        kb = (
            InlineKeyboardMarkup([[
                InlineKeyboardButton("📚 Open Help in PM", url=f"https://t.me/{bot_username}?start=help")
            ]])
            if bot_username
            else get_help_keyboard(is_pm=False)
        )
        await msg.reply_text(
            "Group chat clean rakhne ke liye neeche button dabakar <b>PM mein Help Menu</b> kholein:",
            parse_mode="HTML",
            reply_markup=kb,
        )
        return

    await msg.reply_text(
        "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
        parse_mode="HTML",
        reply_markup=get_help_keyboard(is_pm=True),
    )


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
                await query.edit_message_text(
                    pm_start_text(user_name, bot_name),
                    parse_mode="HTML",
                    reply_markup=get_pm_start_keyboard(bot_username),
                )
            else:
                await query.edit_message_text(
                    "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
                    parse_mode="HTML",
                    reply_markup=get_help_keyboard(is_pm=False),
                )
        elif data == "start_setup":
            kb = []
            if bot_username:
                kb.append([InlineKeyboardButton(
                    "➕ Add Me to Your Group",
                    url=f"https://t.me/{bot_username}?startgroup=true&admin={ADMIN_PERMS}",
                )])
            kb.append([
                InlineKeyboardButton("📚 Help Menu", callback_data="help_main"),
                InlineKeyboardButton("⬅️ Home", callback_data="start_home"),
            ])
            await query.edit_message_text(
                setup_guide_text(), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)
            )
        elif data == "start_stats":
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🔄 Refresh", callback_data="start_stats"),
                InlineKeyboardButton("⬅️ Home", callback_data="start_home"),
            ]])
            await query.edit_message_text(get_system_stats(), parse_mode="HTML", reply_markup=kb)
        elif data == "help_main":
            await query.edit_message_text(
                "✦ <b>Vexena Help Menu</b>\nNeeche se category select kijiye:",
                parse_mode="HTML",
                reply_markup=get_help_keyboard(is_pm=is_pm),
            )
        elif data in HELP_PAGES:
            await query.edit_message_text(HELP_PAGES[data], parse_mode="HTML", reply_markup=_back_to_help_kb())
        elif data == "help_as_menu":
            await query.edit_message_text(
                "🛡 <b>Anti-Spam Module</b>\nGlobal Trust (<code>-10..+10</code>), Raid Shield aur AI-reviewed spam queue.\nNeeche se chunein:",
                parse_mode="HTML",
                reply_markup=_antispam_kb(),
            )
        elif data == "help_as_cmds":
            await query.edit_message_text(
                "🛡 <b>Anti-Spam Commands</b>\n\n"
                "• <code>/antispam [on|off|unlock|reload]</code> — Admin\n"
                "• <code>/allow &lt;domain&gt;</code> — Domain whitelist (Admin)\n"
                "• <code>/reportspam</code> — Reply (<b>koi bhi</b>); match = delete+alert, naya = AI+Owner review\n"
                "• <code>/spamwords [page|search]</code> — Global keywords (Admin)\n"
                "• <code>/rmspamword &lt;phrase&gt;</code> — Owner / Bot Mods only\n"
                "• <code>/trust</code> — Global + is group ka temp override dekhein\n"
                "• <code>/settrust &lt;0..10&gt; [time]</code> — Group temp override (default <code>7d</code>)\n"
                "• <code>/resettrust</code> — Group temp override hatayein\n"
                "• <code>/setglobaltrust &lt;-10..10&gt;</code> | <code>/resetglobaltrust</code> — Owner/Mods",
                parse_mode="HTML",
                reply_markup=_back_to_as_kb(),
            )
        elif data == "help_as_feat":
            await query.edit_message_text(
                "⚙️ <b>Anti-Spam Features</b>\n\n"
                "• <b>Flood, Link &amp; Dup Guard:</b> 5s/5+ msgs, hidden links, Hindi/emoji-safe 3x dup\n"
                "• <b>Caps, Emoji &amp; Keywords:</b> 75%+ CAPS, 10+ emoji bombs, Local + MongoDB regex\n"
                "• <b>Global Trust (-10..+10):</b> 1 group/din max <code>-3</code> penalty; clean chat <code>+1</code> every 6h\n"
                "• <b>Watchlist (&lt;= -6):</b> Join &amp; spam par Mute (30m) / Ban / Ignore (24h local temp 0)\n"
                "• <b>Moderated /reportspam:</b> Known word turant delete+admin tag; naya word AI review ke saath Owner Log Group mein",
                parse_mode="HTML",
                reply_markup=_back_to_as_kb(),
            )
        elif data == "help_as_lim":
            await query.edit_message_text(
                "ℹ️ <b>Anti-Spam Limits</b>\n\n"
                "• Group <b>Admins/Owner</b>, admin bots aur <b>Approved Users</b> bypass rehte hain\n"
                "• Photo/Video ke andar likha text (OCR) nahi padhta\n"
                "• Voice/Audio scan nahi karta\n"
                "• Auto permanent ban nahi karta (delete + Mute/Ban/Ignore buttons)\n"
                "• Sirf <b>Groups</b> mein active rehta hai",
                parse_mode="HTML",
                reply_markup=_back_to_as_kb(),
            )
        elif data == "help_close":
            await query.message.delete()
    except TelegramError:
        pass


def register_handlers(app: Application):
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(help_callback, pattern="^(help_|start_)"))
