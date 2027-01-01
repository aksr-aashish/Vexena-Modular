import time
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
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


async def delete_mongo_keyword(phrase: str) -> bool:
    if mongo_mod.mongo_db is None:
        return False
    res = await mongo_mod.mongo_db.spam_keywords.delete_one({"keyword": phrase})
    return res.deleted_count > 0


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


async def fetch_user_history(
    chat_id: int,
    target_id: int,
    limit: int = 10,
) -> list[dict] | None:
    if mongo_mod.mongo_db is None:
        return None
    cursor = (
        mongo_mod.mongo_db.action_logs.find(
            {"chat_id": chat_id, "target_id": target_id},
            {"_id": 0, "admin_id": 1, "target_id": 1, "action": 1, "reason": 1, "timestamp": 1},
        )
        .sort("timestamp", -1)
        .limit(limit)
    )
    return [doc async for doc in cursor]


async def fetch_recent_logs(
    chat_id: int,
    limit: int = 15,
    action_filter: str | None = None,
) -> list[dict] | None:
    if mongo_mod.mongo_db is None:
        return None
    query: dict = {"chat_id": chat_id}
    if action_filter:
        query["action"] = action_filter.strip().lstrip("#").lower()
    cursor = (
        mongo_mod.mongo_db.action_logs.find(
            query,
            {"_id": 0, "admin_id": 1, "target_id": 1, "action": 1, "reason": 1, "timestamp": 1},
        )
        .sort("timestamp", -1)
        .limit(limit)
    )
    return [doc async for doc in cursor]


async def is_message_reported(chat_id: int, message_id: int) -> bool:
    if mongo_mod.mongo_db is None:
        return False
    doc = await mongo_mod.mongo_db.pending_spam_reports.find_one(
        {"chat_id": chat_id, "message_id": message_id},
        {"_id": 1},
    )
    return doc is not None


async def create_spam_report(doc: dict) -> str:
    if mongo_mod.mongo_db is None:
        return "no_db"
    try:
        await mongo_mod.mongo_db.pending_spam_reports.insert_one(doc)
        return "ok"
    except DuplicateKeyError:
        return "duplicate"


async def delete_spam_report(report_id: str) -> bool:
    """Owner Log Group mein send fail hone par report rollback karta hai taaki retry ho sake."""
    if mongo_mod.mongo_db is None:
        return False
    res = await mongo_mod.mongo_db.pending_spam_reports.delete_one({"report_id": report_id})
    return res.deleted_count > 0


async def update_spam_report_review(report_id: str, fields: dict) -> bool:
    if mongo_mod.mongo_db is None or not fields:
        return False
    await mongo_mod.mongo_db.pending_spam_reports.update_one(
        {"report_id": report_id},
        {"$set": fields},
    )
    return True


async def get_spam_report(report_id: str) -> dict | None:
    if mongo_mod.mongo_db is None:
        return None
    return await mongo_mod.mongo_db.pending_spam_reports.find_one(
        {"report_id": report_id},
        {"_id": 0},
    )


async def resolve_spam_report(
    report_id: str,
    status: str,
    decided_by: int,
    final_phrase: str = "",
) -> dict | None:
    if mongo_mod.mongo_db is None:
        return None
    return await mongo_mod.mongo_db.pending_spam_reports.find_one_and_update(
        {"report_id": report_id, "status": "pending"},
        {
            "$set": {
                "status": status,
                "decided_by": decided_by,
                "decided_at": time.time(),
                "final_phrase": final_phrase,
            }
        },
        projection={"_id": 0},
        return_document=ReturnDocument.AFTER,
    )
