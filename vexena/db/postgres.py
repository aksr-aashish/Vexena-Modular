import asyncio
import logging
import ssl
import asyncpg
from config import POSTGRES_URL

logger = logging.getLogger(__name__)
pg_pool: asyncpg.Pool | None = None


async def connect_postgres():
    """PostgreSQL se SSL pool connect karta hai aur saari tables auto-create karta hai."""
    global pg_pool
    if not POSTGRES_URL:
        raise ValueError("POSTGRES_URL set nahi hai!")

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            pg_pool = await asyncpg.create_pool(
                dsn=POSTGRES_URL,
                ssl=ssl_ctx,
                min_size=0,
                max_size=5,
                command_timeout=30,
                max_inactive_connection_lifetime=120.0,
            )
            break
        except Exception as exc:
            last_err = exc
            logger.warning("PostgreSQL connect attempt %d/3 failed: %s", attempt, exc)
            await asyncio.sleep(min(5.0, attempt * 1.5))

    if pg_pool is None:
        raise RuntimeError(f"PostgreSQL pool connect nahi ho paya: {last_err}")

    async with pg_pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS groups (
                chat_id BIGINT PRIMARY KEY,
                antispam_enabled BOOLEAN DEFAULT TRUE,
                raid_lock_until DOUBLE PRECISION DEFAULT 0,
                raid_cooldown_until DOUBLE PRECISION DEFAULT 0,
                whitelist TEXT[] DEFAULT '{}'
            );
        """)
        await conn.execute("""
            ALTER TABLE groups
            ADD COLUMN IF NOT EXISTS welcome_enabled BOOLEAN DEFAULT TRUE,
            ADD COLUMN IF NOT EXISTS welcome_text TEXT,
            ADD COLUMN IF NOT EXISTS goodbye_enabled BOOLEAN DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS goodbye_text TEXT,
            ADD COLUMN IF NOT EXISTS rules TEXT,
            ADD COLUMN IF NOT EXISTS locks TEXT[] DEFAULT '{}',
            ADD COLUMN IF NOT EXISTS log_channel_id BIGINT,
            ADD COLUMN IF NOT EXISTS blacklist TEXT[] DEFAULT '{}',
            ADD COLUMN IF NOT EXISTS approved_users BIGINT[] DEFAULT '{}',
            ADD COLUMN IF NOT EXISTS ai_enabled BOOLEAN DEFAULT FALSE;
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS warns (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                warn_count INTEGER DEFAULT 0,
                updated_at TIMESTAMPTZ DEFAULT NOW(),
                PRIMARY KEY (chat_id, user_id)
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS user_trust (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                trust_score INTEGER DEFAULT 0,
                watchlist_cooldown_until DOUBLE PRECISION DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS global_user_trust (
                user_id BIGINT PRIMARY KEY,
                trust_score INTEGER DEFAULT 0,
                last_recovery_at DOUBLE PRECISION DEFAULT 0,
                recovery_paused_until DOUBLE PRECISION DEFAULT 0,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS group_trust_overrides (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                override_score INTEGER NOT NULL,
                expires_at DOUBLE PRECISION NOT NULL,
                set_by BIGINT DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS trust_penalty_daily (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                penalty_date TEXT NOT NULL,
                used_penalty INTEGER DEFAULT 0,
                PRIMARY KEY (chat_id, user_id, penalty_date)
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS afk_users (
                user_id BIGINT PRIMARY KEY,
                name TEXT NOT NULL,
                reason TEXT DEFAULT 'Busy hoon',
                afk_since DOUBLE PRECISION NOT NULL
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id SERIAL PRIMARY KEY,
                chat_id BIGINT NOT NULL,
                message_id BIGINT NOT NULL,
                user_name TEXT NOT NULL,
                note TEXT NOT NULL,
                remind_at DOUBLE PRECISION NOT NULL
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                chat_id BIGINT NOT NULL,
                note_name TEXT NOT NULL,
                content TEXT NOT NULL,
                PRIMARY KEY (chat_id, note_name)
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS filters (
                chat_id BIGINT NOT NULL,
                keyword TEXT NOT NULL,
                reply_text TEXT NOT NULL,
                PRIMARY KEY (chat_id, keyword)
            );
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_users_username ON users (LOWER(username))"
        )

    print("✦ PostgreSQL connected & all tables ready!")
    return pg_pool


async def close_postgres():
    global pg_pool
    if pg_pool:
        await pg_pool.close()
        pg_pool = None
