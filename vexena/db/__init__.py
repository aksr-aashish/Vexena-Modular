from .postgres import connect_postgres, close_postgres, pg_pool
from .mongo import connect_mongo, close_mongo, mongo_db


async def init_databases():
    await connect_postgres()
    await connect_mongo()


async def close_databases():
    await close_postgres()
    await close_mongo()
  
