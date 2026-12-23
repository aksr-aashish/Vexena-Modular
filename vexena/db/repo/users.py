from vexena.db import postgres as pg_mod

_users_ready = False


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


async def ensure_users_table():
    global _users_ready
    if _users_ready or not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_users_username ON users (LOWER(username))"
        )
    _users_ready = True


async def upsert_user(user_id: int, username: str | None, first_name: str = ""):
    if not pg_mod.pg_pool:
        return
    await ensure_users_table()
    clean_username = (username or "").lstrip("@").lower() or None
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
    clean_username = username.lstrip("@").lower()
    if not clean_username:
        return None
    await ensure_users_table()
    async with pg_mod.pg_pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT user_id FROM users
            WHERE LOWER(username) = $1
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            clean_username,
        )
        return row["user_id"] if row else None


async def get_user_by_id(user_id: int):
    if not pg_mod.pg_pool:
        return None
    await ensure_users_table()
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT user_id, username, first_name FROM users WHERE user_id = $1",
            user_id,
        )


async def get_users_by_ids(user_ids: list[int]) -> dict[int, dict]:
    """Batch lookup: {user_id: {'username': str|None, 'first_name': str|None}}."""
    if not pg_mod.pg_pool or not user_ids:
        return {}
    clean_ids = list({uid for uid in user_ids if isinstance(uid, int) and not isinstance(uid, bool) and uid > 0})
    if not clean_ids:
        return {}
    await ensure_users_table()
    async with pg_mod.pg_pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT user_id, username, first_name FROM users WHERE user_id = ANY($1::bigint[])",
            clean_ids,
        )
        return {
            row["user_id"]: {
                "username": row["username"],
                "first_name": row["first_name"],
            }
            for row in rows
        }
