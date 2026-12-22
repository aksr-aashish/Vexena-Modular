import time
import vexena.db.postgres as pg_mod
import vexena.db.mongo as mongo_mod


# ---------------- POSTGRES HELPERS ----------------

async def fetch_all_groups():
    if not pg_mod.pg_pool:
        return []
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            "SELECT chat_id, antispam_enabled, raid_lock_until, raid_cooldown_until, whitelist FROM groups"
        )


async def fetch_all_trust():
    if not pg_mod.pg_pool:
        return []
    async with pg_mod.pg_pool.acquire() as conn:
        return await conn.fetch(
            "SELECT chat_id, user_id, trust_score, watchlist_cooldown_until FROM user_trust"
        )


async def save_group_setting(chat_id: int, antispam_enabled: bool):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, antispam_enabled)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE SET antispam_enabled = EXCLUDED.antispam_enabled
            """,
            chat_id,
            antispam_enabled,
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


async def save_whitelist(chat_id: int, items: list[str]):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO groups (chat_id, whitelist)
            VALUES ($1, $2)
            ON CONFLICT (chat_id) DO UPDATE SET whitelist = EXCLUDED.whitelist
            """,
            chat_id,
            items,
        )


async def save_user_trust(chat_id: int, user_id: int, score: int, cooldown_until: float = 0.0):
    if not pg_mod.pg_pool:
        return
    async with pg_mod.pg_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO user_trust (chat_id, user_id, trust_score, watchlist_cooldown_until)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (chat_id, user_id) DO UPDATE
            SET trust_score = EXCLUDED.trust_score,
                watchlist_cooldown_until = GREATEST(user_trust.watchlist_cooldown_until, EXCLUDED.watchlist_cooldown_until)
            """,
            chat_id,
            user_id,
            score,
            cooldown_until,
        )


# ---------------- MONGO HELPERS ----------------

async def fetch_mongo_keywords() -> list[str]:
    if mongo_mod.mongo_db is None:
        return []
    docs = await mongo_mod.mongo_db.spam_keywords.find({}, {"keyword": 1, "_id": 0}).to_list(length=2000)
    return [d["keyword"] for d in docs if d.get("keyword")]


async def save_mongo_keyword(keyword: str):
    if mongo_mod.mongo_db is None:
        return
    await mongo_mod.mongo_db.spam_keywords.update_one(
        {"keyword": keyword},
        {"$setOnInsert": {"keyword": keyword, "created_at": time.time()}},
        upsert=True,
    )


async def fetch_learned_patterns(limit: int = 100) -> list[set[str]]:
    if mongo_mod.mongo_db is None:
        return []
    docs = (
        await mongo_mod.mongo_db.learned_spam.find({}, {"words": 1, "_id": 0})
        .sort("created_at", -1)
        .limit(limit)
        .to_list(length=limit)
    )
    return [set(d["words"]) for d in docs if d.get("words")]


async def save_learned_pattern(words: set[str]):
    if mongo_mod.mongo_db is None or not words:
        return
    await mongo_mod.mongo_db.learned_spam.insert_one(
        {"words": sorted(words), "created_at": time.time()}
    )
