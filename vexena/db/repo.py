import time
from vexena.db import postgres as pg_mod
from vexena.db import mongo as mongo_mod


# ---------------- GROUPS (POSTGRES) ----------------

async def ensure_welcome_columns():
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            ALTER TABLE groups
            ADD COLUMN IF NOT EXISTS welcome_enabled BOOLEAN DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS welcome_text TEXT,
            ADD COLUMN IF NOT EXISTS goodbye_enabled BOOLEAN DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS goodbye_text TEXT
            """
        )


async def ensure_rules_locks_columns():
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            ALTER TABLE groups
            ADD COLUMN IF NOT EXISTS rules TEXT,
            ADD COLUMN IF NOT EXISTS locks TEXT[] DEFAULT '{}'
            """
        )


async def ensure_logs_blacklist_columns():
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            ALTER TABLE groups
            ADD COLUMN IF NOT EXISTS log_channel_id BIGINT,
            ADD COLUMN IF NOT EXISTS blacklist TEXT[] DEFAULT '{}'
            """
        )


async def fetch_all_groups():
    if not pg_mod.pg_pool:
        return []
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            "SELECT chat_id, antispam_enabled, whitelist, raid_lock_until, raid_cooldown_until FROM groups"
        )


async def fetch_all_welcomes():
    if not pg_mod.pg_pool:
        return []
    await ensure_welcome_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            """
            SELECT chat_id, welcome_enabled, welcome_text, goodbye_enabled, goodbye_text
            FROM groups
            """
        )


async def save_welcome_settings(
    chat_id: int,
    welcome_enabled: bool,
    welcome_text: str | None,
    goodbye_enabled: bool,
    goodbye_text: str | None,
):
    if not pg_mod.pg_pool:
        return
    await ensure_welcome_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, welcome_enabled, welcome_text, goodbye_enabled, goodbye_text)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (chat_id) DO UPDATE
            SET welcome_enabled = EXCLUDED.welcome_enabled,
                welcome_text = EXCLUDED.welcome_text,
                goodbye_enabled = EXCLUDED.goodbye_enabled,
                goodbye_text = EXCLUDED.goodbye_text
            """,
            chat_id,
            welcome_enabled,
            welcome_text,
            goodbye_enabled,
            goodbye_text,
        )


async def fetch_all_rules_locks():
    if not pg_mod.pg_pool:
        return []
    await ensure_rules_locks_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT chat_id, rules, locks FROM groups")


async def save_rules(chat_id: int, rules: str | None):
    if not pg_mod.pg_pool:
        return
    await ensure_rules_locks_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, rules)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET rules = EXCLUDED.rules
            """,
            chat_id,
            rules,
        )


async def save_locks(chat_id: int, locks: list[str]):
    if not pg_mod.pg_pool:
        return
    await ensure_rules_locks_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, locks)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET locks = EXCLUDED.locks
            """,
            chat_id,
            locks,
        )


async def fetch_all_log_channels():
    if not pg_mod.pg_pool:
        return []
    await ensure_logs_blacklist_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            "SELECT chat_id, log_channel_id FROM groups WHERE log_channel_id IS NOT NULL"
        )


async def save_log_channel(chat_id: int, channel_id: int | None):
    if not pg_mod.pg_pool:
        return
    await ensure_logs_blacklist_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, log_channel_id)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET log_channel_id = EXCLUDED.log_channel_id
            """,
            chat_id,
            channel_id,
        )


async def fetch_all_blacklists():
    if not pg_mod.pg_pool:
        return []
    await ensure_logs_blacklist_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT chat_id, blacklist FROM groups")


async def save_blacklist(chat_id: int, words: list[str]):
    if not pg_mod.pg_pool:
        return
    await ensure_logs_blacklist_columns()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, blacklist)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET blacklist = EXCLUDED.blacklist
            """,
            chat_id,
            words,
        )


async def save_group_setting(chat_id: int, enabled: bool):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, antispam_enabled)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET antispam_enabled = EXCLUDED.antispam_enabled
            """,
            chat_id,
            enabled,
        )


async def save_whitelist(chat_id: int, whitelist: list[str]):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, whitelist)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET whitelist = EXCLUDED.whitelist
            """,
            chat_id,
            whitelist,
        )


async def save_raid_state(chat_id: int, lock_until: float, cooldown_until: float):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, raid_lock_until, raid_cooldown_until)
            VALUES ($1, $2, $3)
            ON CONFLICT (chat_id) DO UPDATE
            SET raid_lock_until = EXCLUDED.raid_lock_until,
                raid_cooldown_until = EXCLUDED.raid_cooldown_until
            """,
            chat_id,
            lock_until,
            cooldown_until,
        )


# ---------------- USER TRUST (POSTGRES) ----------------

async def fetch_all_trust():
    if not pg_mod.pg_pool:
        return []
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            "SELECT chat_id, user_id, trust_score, watchlist_cooldown_until FROM user_trust"
        )


async def save_user_trust(
    chat_id: int,
    user_id: int,
    trust_score: int,
    watchlist_cooldown_until: float | None = None,
):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        if watchlist_cooldown_until is None:
            await conn.execute(
                """
                INSERT INTO user_trust (chat_id, user_id, trust_score)
                VALUES ($1, $2, $3)
                ON CONFLICT (chat_id, user_id) DO UPDATE
                SET trust_score = EXCLUDED.trust_score
                """,
                chat_id,
                user_id,
                trust_score,
            )
        else:
            await conn.execute(
                """
                INSERT INTO user_trust (chat_id, user_id, trust_score, watchlist_cooldown_until)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (chat_id, user_id) DO UPDATE
                SET trust_score = EXCLUDED.trust_score,
                    watchlist_cooldown_until = EXCLUDED.watchlist_cooldown_until
                """,
                chat_id,
                user_id,
                trust_score,
                watchlist_cooldown_until,
            )


# ---------------- WARNS & AFK (POSTGRES) ----------------

async def get_warns(chat_id: int, user_id: int) -> int:
    if not pg_mod.pg_pool:
        return 0
    async with pg_mod.pg_pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT warn_count FROM warns WHERE chat_id = $1 AND user_id = $2",
            chat_id,
            user_id,
        )
        return row["warn_count"] if row else 0


async def add_warn(chat_id: int, user_id: int, amount: int = 1) -> int:
    if not pg_mod.pg_pool:
        return 0
    async with pg_mod.pg_pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO warns (chat_id, user_id, warn_count, updated_at)
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (chat_id, user_id) DO UPDATE
            SET warn_count = warns.warn_count + $3, updated_at = NOW()
            RETURNING warn_count
            """,
            chat_id,
            user_id,
            amount,
        )
        return row["warn_count"]


async def reset_warns(chat_id: int, user_id: int):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM warns WHERE chat_id = $1 AND user_id = $2",
            chat_id,
            user_id,
        )


async def set_afk(user_id: int, name: str, reason: str = "Busy hoon"):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO afk_users (user_id, name, reason, afk_since)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id) DO UPDATE
            SET name = EXCLUDED.name, reason = EXCLUDED.reason, afk_since = EXCLUDED.afk_since
            """,
            user_id,
            name,
            reason,
            time.time(),
        )


async def remove_afk(user_id: int):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute("DELETE FROM afk_users WHERE user_id = $1", user_id)


async def get_all_afk():
    if not pg_mod.pg_pool:
        return []
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT user_id, name, reason, afk_since FROM afk_users")


# ---------------- NOTES & FILTERS (POSTGRES) ----------------

async def ensure_notes_filters_tables():
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                chat_id BIGINT NOT NULL,
                note_name TEXT NOT NULL,
                content TEXT NOT NULL,
                PRIMARY KEY (chat_id, note_name)
            );
            """
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS filters (
                chat_id BIGINT NOT NULL,
                keyword TEXT NOT NULL,
                reply_text TEXT NOT NULL,
                PRIMARY KEY (chat_id, keyword)
            );
            """
        )


async def fetch_all_notes():
    if not pg_mod.pg_pool:
        return []
    await ensure_notes_filters_tables()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT chat_id, note_name, content FROM notes")


async def save_note(chat_id: int, note_name: str, content: str):
    if not pg_mod.pg_pool:
        return
    await ensure_notes_filters_tables()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO notes (chat_id, note_name, content)
            VALUES ($1, $2, $3)
            ON CONFLICT (chat_id, note_name) DO UPDATE
            SET content = EXCLUDED.content
            """,
            chat_id,
            note_name,
            content,
        )


async def delete_note(chat_id: int, note_name: str):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM notes WHERE chat_id = $1 AND note_name = $2",
            chat_id,
            note_name,
        )


async def fetch_all_filters():
    if not pg_mod.pg_pool:
        return []
    await ensure_notes_filters_tables()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT chat_id, keyword, reply_text FROM filters")


async def save_filter(chat_id: int, keyword: str, reply_text: str):
    if not pg_mod.pg_pool:
        return
    await ensure_notes_filters_tables()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO filters (chat_id, keyword, reply_text)
            VALUES ($1, $2, $3)
            ON CONFLICT (chat_id, keyword) DO UPDATE
            SET reply_text = EXCLUDED.reply_text
            """,
            chat_id,
            keyword,
            reply_text,
        )


async def delete_filter(chat_id: int, keyword: str):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM filters WHERE chat_id = $1 AND keyword = $2",
            chat_id,
            keyword,
        )


# ---------------- SPAM KEYWORDS, PATTERNS & LOGS (MONGO) ----------------

async def fetch_mongo_keywords() -> list[str]:
    if mongo_mod.mongo_db is None:
        return []
    cursor = mongo_mod.mongo_db.spam_keywords.find({}, {"keyword": 1, "_id": 0})
    return [doc["keyword"] async for doc in cursor if "keyword" in doc]


async def save_mongo_keyword(phrase: str):
    if mongo_mod.mongo_db is None:
        return
    await mongo_mod.mongo_db.spam_keywords.update_one(
        {"keyword": phrase},
        {"$set": {"keyword": phrase, "updated_at": time.time()}},
        upsert=True,
    )


async def fetch_learned_patterns(limit: int = 100) -> list[set[str]]:
    if mongo_mod.mongo_db is None:
        return []
    cursor = (
        mongo_mod.mongo_db.learned_spam.find({}, {"words": 1, "_id": 0})
        .sort("timestamp", -1)
        .limit(limit)
    )
    return [set(doc["words"]) async for doc in cursor if doc.get("words")]


async def save_learned_pattern(words: set[str]):
    if mongo_mod.mongo_db is None or not words:
        return
    await mongo_mod.mongo_db.learned_spam.insert_one({
        "words": sorted(words),
        "timestamp": time.time(),
    })


async def log_action(
    chat_id: int,
    admin_id: int,
    target_id: int | None,
    action: str,
    reason: str = "",
):
    if mongo_mod.mongo_db is None:
        return
    await mongo_mod.mongo_db.action_logs.insert_one({
        "chat_id": chat_id,
        "admin_id": admin_id,
        "target_id": target_id,
        "action": action,
        "reason": reason,
        "timestamp": time.time(),
    })


# ---------------- USERS (POSTGRES) ----------------

async def ensure_users_table():
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
            CREATE INDEX IF NOT EXISTS idx_users_username ON users (LOWER(username));
            """
        )


async def upsert_user(user_id: int, username: str | None, first_name: str = ""):
    if not pg_mod.pg_pool:
        return
    await ensure_users_table()
    clean_username = username.lstrip("@").lower() if username else None
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO users (user_id, username, first_name, updated_at)
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (user_id) DO UPDATE
            SET username = EXCLUDED.username,
                first_name = EXCLUDED.first_name,
                updated_at = NOW()
            """,
            user_id,
            clean_username,
            first_name,
        )


async def get_user_id_by_username(username: str) -> int | None:
    if not pg_mod.pg_pool:
        return None
    await ensure_users_table()
    clean_username = username.lstrip("@").lower()
    async with pg_mod.pg_pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT user_id FROM users WHERE LOWER(username) = $1",
            clean_username,
        )
        return row["user_id"] if row else None
