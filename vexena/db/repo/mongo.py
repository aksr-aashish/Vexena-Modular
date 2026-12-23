import time
from vexena.db import mongo as mongo_mod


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
