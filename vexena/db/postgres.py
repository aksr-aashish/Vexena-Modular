cat << 'EOF' > vexena/db/postgres.py
import ssl
import asyncpg
from config import POSTGRES_URL

pg_pool: asyncpg.Pool | None = None


async def connect_postgres():
    """Aiven PostgreSQL se SSL pool connect karta hai aur tables auto-create karta hai."""
    global pg_pool
    if not POSTGRES_URL:
        raise ValueError("POSTGRES_URL config.py mein set nahi hai!")

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    pg_pool = await asyncpg.create_pool(
        dsn=POSTGRES_URL,
        ssl=ssl_ctx,
        min_size=1,
        max_size=5,
        command_timeout=30,
    )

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

    print("✦ Aiven PostgreSQL connected & tables ready!")
    return pg_pool


async def close_postgres():
    global pg_pool
    if pg_pool:
        await pg_pool.close()
        pg_pool = None
EOF
