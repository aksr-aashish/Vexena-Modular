from motor.motor_asyncio import AsyncIOMotorClient
from config import MONGO_URI

mongo_client: AsyncIOMotorClient | None = None
mongo_db = None


async def connect_mongo():
    """MongoDB Atlas se async connection banata hai aur indexes ready karta hai."""
    global mongo_client, mongo_db
    if not MONGO_URI:
        raise ValueError("MONGO_URI config.py mein set nahi hai!")

    mongo_client = AsyncIOMotorClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    await mongo_client.admin.command("ping")

    mongo_db = mongo_client["vexena_db"]

    await mongo_db.spam_keywords.create_index("keyword", unique=True)
    await mongo_db.learned_spam.create_index("created_at")
    await mongo_db.action_logs.create_index([("chat_id", 1), ("timestamp", -1)])

    print("✦ MongoDB Atlas connected & indexes ready!")
    return mongo_db


async def close_mongo():
    global mongo_client
    if mongo_client:
        mongo_client.close()
        mongo_client = None
