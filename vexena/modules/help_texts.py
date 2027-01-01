from html import escape

ADMIN_PERMS = (
    "delete_messages+restrict_members+pin_messages"
    "+invite_users+manage_chat+promote_members+change_info"
)


def pm_start_text(user_name: str, bot_name: str) -> str:
    return (
        f"✦ <b>{escape(bot_name)} Command Deck</b> · Hey {escape(user_name)}\n"
        "<i>Smart. Silent. Unstoppable.</i>\n\n"
        "Ek hi bot — Classic Moderation, 3-Layer Anti-Spam, Hinglish AI, "
        "10-Min Summaries, aur Study MCQ Polls.\n"
        "Neeche se <b>Deck</b> chunein ya <b>Quick Setup</b> open karein."
    )


def setup_guide_text() -> str:
    return (
        "🚀 <b>Vexena Quick Setup (2 min)</b>\n"
        "1. <b>Add Me to Your Group</b> se bot add karein.\n"
        "2. Admin rights dein (Delete, Restrict, Pin, Invite, Promote).\n"
        "3. <code>/setlog</code> se log channel connect karein.\n"
        "4. <code>/antispam on</code> aur <code>/lock url</code> chalayein.\n"
        "5. <code>/setwelcome</code>, <code>/setrules</code> aur (optional) <code>/ai on</code>."
    )


def deck_header_text(deck: str) -> str:
    headers = {
        "core": "⚡ <b>Deck 1 · Core Ops</b> — Group management, logs &amp; fun:",
        "shield": "🛡 <b>Deck 2 · Shield &amp; Trust</b> — Anti-spam, blacklist &amp; trust:",
        "ai": "🧠 <b>Deck 3 · AI &amp; Study</b> — Hinglish AI, summary &amp; quiz polls:",
        "main": "✦ <b>Vexena Command Deck</b> — Switch a deck below:",
    }
    return headers.get(deck, headers["main"])


HELP_PAGES: dict[str, str] = {
    "help_mod": (
        "🔨 <b>Moderation (Admins)</b>\n"
        "• <code>/ban [reason]</code> <code>/unban</code> — Reply, <code>@user</code> ya ID\n"
        "• <code>/kick [reason]</code> — Remove (rejoin allowed)\n"
        "• <code>/mute [time] [reason]</code> — Default 30m (<code>10m</code>, <code>2h</code>, <code>1d</code>)\n"
        "• <code>/unmute</code> — Permissions restore\n"
        "• <code>/warn [reason]</code> — 3/3 par 1h auto-mute + Ban/Unmute buttons\n"
        "• <code>/warns</code> <code>/resetwarns</code> — Warnings check/clear\n"
        "• <code>/del</code> <code>/purge</code> — Single ya bulk delete (max 500)\n"
        "• <code>/pin [silent]</code> <code>/unpin [all]</code> — Pin / Unpin"
    ),
    "help_admin": (
        "👑 <b>Admin Tools (Admins)</b>\n"
        "• <code>/promote [title]</code> — Admin banayein (max 16-char title)\n"
        "• <code>/demote</code> — Admin se hatayein\n"
        "• <code>/invitelink [new|revoke|reset]</code> — Invite link / rotate\n"
        "• <code>/settitle &lt;name&gt;</code> — Group title (max 128)\n"
        "• <code>/setdesc &lt;text&gt;</code> — Description (max 255)\n"
        "• <code>/zombies</code> — Reply se deleted account kick / admin check"
    ),
    "help_welcome": (
        "👋 <b>Welcome &amp; Goodbye (Admins)</b>\n"
        "• <code>/welcome</code> | <code>/welcome on|off</code>\n"
        "• <code>/goodbye on|off</code>\n"
        "• <code>/setwelcome &lt;text&gt;</code> (reply supported)\n"
        "• <code>/setgoodbye &lt;text&gt;</code> (reply supported)\n"
        "• Placeholders: <code>{name}</code>, <code>{mention}</code>, <code>{chat}</code>\n"
        "• Auto bot-added greeting in groups &amp; channels"
    ),
    "help_notes": (
        "📝 <b>Notes &amp; Filters (DB Synced)</b>\n"
        "• <code>/save &lt;name&gt; &lt;text&gt;</code> | <code>/get &lt;name&gt;</code> | <code>#name</code>\n"
        "• <code>/clear &lt;name&gt;</code> | <code>/notes</code>\n"
        "• <code>/filter &lt;word&gt; &lt;reply&gt;</code> | <code>/stop &lt;word&gt;</code> | <code>/filters</code>"
    ),
    "help_locks": (
        "🔒 <b>Rules &amp; Locks (DB Synced)</b>\n"
        "• <code>/setrules &lt;text&gt;</code> | <code>/rules</code> | <code>/clearrules</code>\n"
        "• <code>/lock &lt;type...&gt;</code> | <code>/unlock &lt;type...|all&gt;</code>\n"
        "• <code>/locks</code> | <code>/locktypes</code>\n"
        "• Types: <code>sticker</code>, <code>gif</code>, <code>photo</code>, <code>video</code>, <code>document</code>, "
        "<code>audio</code>, <code>voice</code>, <code>forward</code>, <code>url</code>, <code>media</code>, <code>all</code>"
    ),
    "help_logs": (
        "📋 <b>Logs &amp; History</b>\n"
        "• <code>/setlog [id|reply]</code> | <code>/unsetlog</code> | <code>/logchannel</code> (PG)\n"
        "• <code>/history [limit]</code> — User action history (Mongo)\n"
        "• <code>/recentlogs [action] [limit]</code> — Group logs (Mongo)"
    ),
    "help_fun": (
        "🎲 <b>Fun &amp; Utility</b>\n"
        "• <code>/start</code> | <code>/help</code> | <code>/stats</code> | <code>/admins</code> | <code>/id</code> | <code>/info</code>\n"
        "• <code>/remind &lt;time&gt; &lt;msg&gt;</code> — 1m–7d persistent reminder\n"
        "• <code>/afk [reason]</code> — Auto-off on return (DB synced)\n"
        "• <code>/poll Q | Opt1 | Opt2...</code> — Quick poll\n"
        "• <code>/rps</code> | <code>/truth</code> | <code>/dare</code> | <code>/coin</code> | <code>/vibe</code> | <code>/roast</code> | <code>/ship</code> | <code>/decide</code>\n"
        "• <code>/dice</code> | <code>/dart</code> | <code>/football</code> | <code>/slot</code>"
    ),
    "help_blacklist": (
        "🚫 <b>Group Blacklist (DB Synced)</b>\n"
        "• <code>/addblock &lt;word/phrase&gt;</code> — Regex boundary match delete\n"
        "• <code>/rmblock &lt;word/phrase&gt;</code> | <code>/blacklist</code> | <code>/clearblacklist</code>\n"
        "• Admins &amp; Approved users exempt"
    ),
    "help_approved": (
        "✅ <b>Approved Users (DB Synced)</b>\n"
        "• <code>/approve</code> | <code>/unapprove</code> | <code>/approved</code>\n"
        "• <code>/approval</code> | <code>/unapproveall</code>\n"
        "• Bypasses Anti-Spam, Locks &amp; Blacklist"
    ),
    "help_as_menu": (
        "🛡 <b>Anti-Spam Shield</b>\n"
        "Global Trust (<code>-10..+10</code>, alert <code>&lt;= -6</code>), Raid Shield, "
        "pattern-based Spam filter, separate Severe Abuse shield &amp; moderated <code>/reportspam</code> queue."
    ),
    "help_as_cmds": (
        "📜 <b>Anti-Spam &amp; Trust Commands</b>\n"
        "• <code>/antispam [on|off|unlock|reload]</code> (Admin)\n"
        "• <code>/allow [domain]</code> — Domain whitelist (Admin)\n"
        "• <code>/reportspam</code> — Reply (any member): match = delete+alert, new = AI+Owner queue\n"
        "• <code>/spamwords [page|search]</code> (Admin) | <code>/rmspamword &lt;phrase&gt;</code> (Staff)\n"
        "• <code>/trust</code> | <code>/settrust &lt;0..10&gt; [time]</code> | <code>/resettrust</code> (Admin)\n"
        "• <code>/setglobaltrust &lt;-10..10&gt;</code> | <code>/resetglobaltrust</code> (Staff)"
    ),
    "help_as_feat": (
        "⚙️ <b>Anti-Spam &amp; Abuse Features</b>\n"
        "• Flood (5/5s), link/entity check, CAPS 75%+, 10+ emoji bomb\n"
        "• Smart duplicate: short msg <code>10x</code>, medium <code>5x</code>, long/link <code>3x</code>\n"
        "• Separate Severe Abuse: mild words ignored; 1st warn + delete, 24h repeat = <code>-1</code> global trust\n"
        "• AI fallback verdict on suspicious text (<code>Likely Scam</code> / <code>Likely Spam</code> / <code>Severe Abuse</code>)\n"
        "• Anonymous Admin violation: 1st warn + <code>Confirm Identity</code> button, repeat = delete\n"
        "• Daily group penalty cap <code>-3</code> (IST), 24h recovery pause, <code>+1</code> every 6h\n"
        "• Watchlist buttons: Mute (30m), Ban, Ignore (24h local temp 0)\n"
        "• Owner Log Group review: Approve Word, Approve + Penalty (-3), Deny"
    ),
    "help_as_lim": (
        "ℹ️ <b>Anti-Spam Limits</b>\n"
        "• Admins, Bot Staff (Owner/Mods), admin bots, linked auto-forwards &amp; Approved users bypass\n"
        "• Anonymous Admin violation par pehle identity warn, bina verify kiye repeat par delete\n"
        "• No OCR on images/video; no voice/audio scan\n"
        "• No auto permanent ban; active in groups only"
    ),
    "help_ai": (
        "🤖 <b>Group AI &amp; Hinglish Control</b>\n"
        "• <code>/ai</code> | <code>/ai on|off|status</code> (default OFF, DB synced)\n"
        "• <code>/ai &lt;cmd&gt; [args]</code> — Fast-path command execution\n"
        "• <code>/ai &lt;query&gt;</code> | Tag/reply <code>Vexena</code> — Batched Gemini intent/chat\n"
        "• <code>/ai test</code> | <code>/ai model [name]</code> — Diagnostics &amp; runtime model"
    ),
    "help_summary": (
        "📝 <b>Chat Summary (10m Cache)</b>\n"
        "• <code>/summary [limit]</code> — 15–200 msgs summary (20s cooldown)\n"
        "• <code>/summary stats</code> | <code>/summary refresh</code> | <code>/summary clear</code>"
    ),
    "help_quiz": (
        "📚 <b>Study Quiz Polls</b>\n"
        "• <code>/quiz &lt;topic&gt; [1-5]</code> — 4-option MCQ quiz poll\n"
        "• <code>/quizfile [1-5]</code> — Upload <code>.pdf</code> / <code>.txt</code> (max 2 MB)\n"
        "• <code>/addq Q | O1 | O2 | O3 | O4 | 1-4 | note</code>\n"
        "• <code>/startquiz</code> | <code>/quiznext</code> | <code>/quizstop</code> + Leaderboard"
    ),
    "help_index": (
        "🗺 <b>All Commands &amp; Features Index</b>\n"
        "• <b>Core:</b> <code>/start</code> <code>/help</code> <code>/stats</code> <code>/admins</code> <code>/id</code> <code>/info</code> "
        "<code>/remind</code> <code>/afk</code> <code>/poll</code>\n"
        "• <b>Fun:</b> <code>/rps</code> <code>/truth</code> <code>/dare</code> <code>/coin</code> <code>/vibe</code> <code>/roast</code> "
        "<code>/ship</code> <code>/decide</code> <code>/dice</code> <code>/dart</code> <code>/football</code> <code>/slot</code>\n"
        "• <b>Mod:</b> <code>/ban</code> <code>/unban</code> <code>/kick</code> <code>/mute</code> <code>/unmute</code> <code>/warn</code> "
        "<code>/warns</code> <code>/resetwarns</code> <code>/del</code> <code>/purge</code> <code>/pin</code> <code>/unpin</code>\n"
        "• <b>Admin:</b> <code>/promote</code> <code>/demote</code> <code>/invitelink</code> <code>/settitle</code> "
        "<code>/setdesc</code> <code>/zombies</code>\n"
        "• <b>Config:</b> <code>/welcome</code> <code>/goodbye</code> <code>/setwelcome</code> <code>/setgoodbye</code> "
        "<code>/save</code> <code>/get</code> <code>#note</code> <code>/clear</code> <code>/notes</code> <code>/filter</code> <code>/stop</code> <code>/filters</code> "
        "<code>/setrules</code> <code>/rules</code> <code>/clearrules</code> <code>/lock</code> <code>/unlock</code> <code>/locks</code> <code>/locktypes</code>\n"
        "• <b>Logs:</b> <code>/setlog</code> <code>/unsetlog</code> <code>/logchannel</code> <code>/history</code> <code>/recentlogs</code>\n"
        "• <b>Shield:</b> <code>/addblock</code> <code>/rmblock</code> <code>/blacklist</code> <code>/clearblacklist</code> "
        "<code>/approve</code> <code>/unapprove</code> <code>/approved</code> <code>/approval</code> <code>/unapproveall</code> "
        "<code>/antispam</code> <code>/allow</code> <code>/reportspam</code> <code>/spamwords</code> <code>/rmspamword</code> "
        "<code>/trust</code> <code>/settrust</code> <code>/resettrust</code> <code>/setglobaltrust</code> <code>/resetglobaltrust</code>\n"
        "• <b>AI &amp; Study:</b> <code>/ai</code> <code>/summary</code> <code>/quiz</code> <code>/quizfile</code> "
        "<code>/addq</code> <code>/startquiz</code> <code>/quiznext</code> <code>/quizstop</code>"
    ),
}
