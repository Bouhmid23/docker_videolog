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
pings = db.quick_pings
rooms = db.room_state
users_col = db.users
token_revocations = db.token_revocations
idempotency_keys = db.idempotency_keys
account_deletion_requests = db.account_deletion_requests
pinpoint_media = db.pinpoint_media
clubs = db.clubs
roadbooks = db.roadbooks
user_subscriptions = db.user_subscriptions
billing_webhook_events = db.billing_webhook_events


async def ensure_indexes() -> None:
    """Crée les index requis par Waykoo au démarrage (idempotent)."""
    try:
        await users_col.create_index("email", unique=True, sparse=True)
        await rooms.create_index("room_name", unique=True)
        await rooms.create_index("access_code", sparse=True)
        await rooms.create_index("live_share_token", unique=True, sparse=True)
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
            ttl_s = int(os.environ.get("TELEMETRY_TTL_SECONDS", "7776000") or "7776000")
        except (TypeError, ValueError):
            ttl_s = 7776000
        if ttl_s > 0:
            try:
                await col.create_index([("inserted_at", 1)], expireAfterSeconds=ttl_s)
            except Exception:
                try:
                    await col.drop_index("inserted_at_1")
                    await col.create_index([("inserted_at", 1)], expireAfterSeconds=ttl_s)
                except Exception:
                    log.warning("Could not reconcile telemetry TTL index", exc_info=True)
        await alerts.create_index([("room_name", 1), ("ts", -1)])
        await alerts.create_index([("participant_uid", 1), ("ts", -1)])
        await pings.create_index([("room_name", 1), ("ts", -1)])
        await pings.create_index([("sender_uid", 1), ("ts", -1)])
        await idempotency_keys.create_index(
            [("created_at", 1)],
            expireAfterSeconds=86400,
        )
        await account_deletion_requests.create_index([("created_at", -1)])
        await pinpoint_media.create_index(
            [("room_name", 1), ("pin_id", 1)],
            unique=True,
        )
        await pinpoint_media.create_index("created_by_uid")
        await clubs.create_index("club_code", unique=True)
        await clubs.create_index("owner_uid")
        await clubs.create_index("members.uid")
        await clubs.create_index("active_room_code", sparse=True)
        await roadbooks.create_index("owner_uid")
        await roadbooks.create_index("club_id", sparse=True)
        await roadbooks.create_index(
            [("is_public", 1), ("category", 1), ("created_at_ms", -1)]
        )
        await user_subscriptions.create_index("store_transaction_id", sparse=True)
        await user_subscriptions.create_index("expires_at_ms")
        await billing_webhook_events.create_index([("uid", 1), ("received_at", -1)])
        try:
            existing_alert_indexes = await alerts.index_information()
            for idx_name, idx_meta in existing_alert_indexes.items():
                if isinstance(idx_meta, dict) and "expireAfterSeconds" in idx_meta:
                    await alerts.drop_index(idx_name)
                    log.info(
                        "Dropped legacy TTL index '%s' on alerts collection to preserve full convoy history",
                        idx_name,
                    )
        except Exception:
            log.warning("Could not inspect/drop legacy TTL index on alerts", exc_info=True)
        await alerts.create_index([("inserted_at", -1)])
    except Exception:
        log.exception("Failed to ensure Waykoo MongoDB indexes")
