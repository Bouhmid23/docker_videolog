"""Connexion MongoDB partagée et création idempotente des index Waykoo."""
import logging
import os

from motor.motor_asyncio import AsyncIOMotorClient

log = logging.getLogger(__name__)

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://mongo:27017/videolog")
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "videolog")

mongo = AsyncIOMotorClient(MONGO_URL)
db = mongo[MONGO_DB_NAME]

# Collections Waykoo Convoy
col = db.telemetry
recs = db.recordings
sess = db.sessions
alerts = db.alerts
rooms = db.room_state
users_col = db.users


async def ensure_indexes() -> None:
    """Crée les index requis par Waykoo au démarrage (idempotent)."""
    try:
        await users_col.create_index("email", unique=True, sparse=True)
        await rooms.create_index("room_name", unique=True)
        await rooms.create_index("access_code", sparse=True)
        await rooms.create_index("owner_uid")
        await rooms.create_index("participant_uids")
        await rooms.create_index("history_participant_uids")
        await rooms.create_index([("updated_at", -1)])
        await col.create_index([("room_name", 1), ("pts_ms", 1)])
        await col.create_index([("room_name", 1), ("capture_ts", 1)])
        await col.create_index(
            [("room_name", 1), ("participant", 1), ("capture_ts", -1)]
        )
        try:
            ttl_s = int(os.environ.get("TELEMETRY_TTL_SECONDS", "0") or "0")
        except (TypeError, ValueError):
            ttl_s = 0
        if ttl_s > 0:
            await col.create_index([("inserted_at", 1)], expireAfterSeconds=ttl_s)
        await alerts.create_index([("room_name", 1), ("ts", -1)])
    except Exception:
        log.exception("Failed to ensure Waykoo MongoDB indexes")
