from vexena.db import postgres as pg_mod

_approved_col_ready = False
_ai_col_ready = False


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


async def ensure_approved_column():
    global _approved_col_ready
    if _approved_col_ready or not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            ALTER TABLE groups
            ADD COLUMN IF NOT EXISTS approved_users BIGINT[] DEFAULT '{}'
            """
        )
    _approved_col_ready = True


async def ensure_ai_column():
    global _ai_col_ready
    if _ai_col_ready or not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            ALTER TABLE groups
            ADD COLUMN IF NOT EXISTS ai_enabled BOOLEAN DEFAULT FALSE
            """
        )
    _ai_col_ready = True


async def fetch_all_ai_enabled():
    if not pg_mod.pg_pool:
        return []
    await ensure_ai_column()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT chat_id, ai_enabled FROM groups")


async def save_ai_enabled(chat_id: int, enabled: bool):
    if not pg_mod.pg_pool:
        return
    await ensure_ai_column()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, ai_enabled)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET ai_enabled = EXCLUDED.ai_enabled
            """,
            chat_id,
            enabled,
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


async def fetch_all_approved():
    if not pg_mod.pg_pool:
        return []
    await ensure_approved_column()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch("SELECT chat_id, approved_users FROM groups")


async def save_approved_users(chat_id: int, user_ids: list[int]):
    if not pg_mod.pg_pool:
        return
    await ensure_approved_column()
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, approved_users)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE
            SET approved_users = EXCLUDED.approved_users
            """,
            chat_id,
            user_ids,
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
