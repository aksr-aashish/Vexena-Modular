import dns.resolver
from motor.motor_asyncio import AsyncIOMotorClient
from config import MONGO_URI

# Termux/Android fix: /etc/resolv.conf missing hone par Google & Cloudflare DNS use karo
try:
    dns.resolver.default_resolver = dns.resolver.Resolver(configure=False)
    dns.resolver.default_resolver.nameservers = ["8.8.8.8", "1.1.1.1"]
except Exception:
    pass

mongo_client: AsyncIOMotorClient | None = None
mongo_db = None


async def connect_mongo():
    """MongoDB Atlas se async connection banata hai aur indexes ready karta hai."""
    global mongo_client, mongo_db
    if not MONGO_URI:
        raise ValueError("MONGO_URI config.py mein set nahi hai!")

    mongo_client = AsyncIOMotorClient(MONGO_URI, serverSelectionTimeoutMS=10000)
    await mongo_client.admin.command("ping")

    mongo_db = mongo_client["vexena_db"]

    await mongo_db.spam_keywords.create_index("keyword", unique=True)
    await mongo_db.learned_spam.create_index([("timestamp", -1)])
    await mongo_db.action_logs.create_index([("chat_id", 1), ("timestamp", -1)])
    await mongo_db.pending_spam_reports.create_index("report_id", unique=True)
    await mongo_db.pending_spam_reports.create_index(
        [("chat_id", 1), ("message_id", 1)], unique=True
    )
    await mongo_db.pending_spam_reports.create_index([("status", 1), ("created_at", -1)])

    print("✦ MongoDB Atlas connected & indexes ready!")
    return mongo_db


async def close_mongo():
    global mongo_client
    if mongo_client:
        mongo_client.close()
        mongo_client = None
