from vexena.db import postgres as pg_mod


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
