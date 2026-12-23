import time
from vexena.db import postgres as pg_mod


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


async def add_reminder(
    chat_id: int,
    message_id: int,
    user_name: str,
    note: str,
    remind_at: float,
) -> int | None:
    if not pg_mod.pg_pool:
        return None
    async with pg_mod.pg_pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO reminders (chat_id, message_id, user_name, note, remind_at)
            VALUES ($1, $2, $3, $4, $5)
            RETURNING id
            """,
            chat_id,
            message_id,
            user_name,
            note,
            remind_at,
        )
        return row["id"] if row else None


async def get_pending_reminders():
    if not pg_mod.pg_pool:
        return []
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            "SELECT id, chat_id, message_id, user_name, note, remind_at "
            "FROM reminders ORDER BY remind_at ASC"
        )


async def delete_reminder(reminder_id: int):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute("DELETE FROM reminders WHERE id = $1", reminder_id)
