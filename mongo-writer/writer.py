"""
MongoDB Writer — Waykoo Convoy
Consomme Redis Streams (telemetry:stream + telemetry:alerts) → insère en batch dans MongoDB.
Inclut : dead letter queue (DLQ) et synchronisation de l'état des sessions LiveKit.
"""
import asyncio
from datetime import UTC, datetime
import json
import logging
import os
import time

from motor.motor_asyncio import AsyncIOMotorClient
import redis.asyncio as aioredis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [WRITER] %(levelname)s %(message)s",
)
log = logging.getLogger(__name__)

MONGO_URL = os.environ["MONGO_URL"]
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "videolog")
REDIS_URL = os.environ["REDIS_URL"]
BATCH_SIZE = int(os.environ.get("BATCH_SIZE", "50"))
FLUSH_INTERVAL = float(os.environ.get("FLUSH_INTERVAL", "0.5"))
STREAM_KEY = "telemetry:stream"
ALERTS_STREAM = "telemetry:alerts"
CONSUMER_GROUP = "mongo-writers"
CONSUMER_NAME = "writer-1"
DLQ_TIMEOUT_MS = 30_000
DLQ_STREAM = "telemetry:dlq"


def number_or_none(value, cast=float, default=0):
    if value is None or value == "":
        return None
    try:
        return cast(value)
    except (TypeError, ValueError, OverflowError):
        return default


async def ensure_groups(r: aioredis.Redis):
    for stream in (STREAM_KEY, ALERTS_STREAM):
        try:
            await r.xgroup_create(stream, CONSUMER_GROUP, id="0", mkstream=True)
            log.info("Group '%s' créé sur %s", CONSUMER_GROUP, stream)
        except Exception as e:
            if "BUSYGROUP" not in str(e):
                raise


def parse_telemetry(msg_id: str, data: dict) -> dict:
    payload = {}
    try:
        payload = json.loads(data.get("raw", "{}"))
    except json.JSONDecodeError:
        pass
    if not isinstance(payload, dict):
        payload = {}

    payload_gps = payload.get("gps") if isinstance(payload.get("gps"), dict) else {}
    raw_bearing = (
        data.get("bearing")
        if data.get("bearing") not in (None, "")
        else (
            payload.get("bearing")
            if payload.get("bearing") is not None
            else payload_gps.get("bearing")
        )
    )
    extra_payload = {
        k: v
        for k, v in payload.items()
        if k not in {"gps", "lat", "lng", "altitude", "bearing"}
    }
    gps_doc = {
        **payload_gps,
        "lat": number_or_none(data.get("lat", payload_gps.get("lat", 0))),
        "lng": number_or_none(data.get("lng", payload_gps.get("lng", 0))),
        "altitude": number_or_none(
            data.get("altitude", payload_gps.get("altitude", 0))
        ),
    }
    if raw_bearing is not None and raw_bearing != "":
        gps_doc["bearing"] = number_or_none(raw_bearing, float, None)

    telemetry_doc = {
        "role": data.get("role") or payload.get("role") or "member",
        "speed": number_or_none(data.get("speed", payload.get("speed", 0))),
        **extra_payload,
        "gps": gps_doc,
    }
    if telemetry_doc.get("battery_v") is None and data.get("battery_v") not in (None, ""):
        batt = number_or_none(data.get("battery_v"), float, None)
        if batt is not None:
            telemetry_doc["battery_v"] = batt
    if telemetry_doc.get("temp_c") is None and data.get("temp_c") not in (None, ""):
        tmp = number_or_none(data.get("temp_c"), float, None)
        if tmp is not None:
            telemetry_doc["temp_c"] = int(tmp) if float(tmp).is_integer() else tmp
    if str(data.get("sos", "")).lower() == "true" or payload.get("sos") is True:
        telemetry_doc["sos"] = True

    return_doc = {
        "_id_redis": msg_id,
        "room_name": data.get("room_name", "unknown"),
        "participant": data.get("participant", "unknown"),
        "ts": number_or_none(data.get("ts", 0)),
        "capture_ts": number_or_none(data.get("capture_ts", data.get("ts", 0))),
        "pts_ms": number_or_none(data.get("pts_ms", 0)),
        "server_ts": number_or_none(data.get("server_ts", 0)),
        "telemetry": telemetry_doc,
        "inserted_at": datetime.now(UTC),
    }
    if data.get("packet_b64"):
        return_doc["packet_b64"] = data["packet_b64"]
        return_doc["packet_encoding"] = data.get("packet_encoding", "base64")
        return_doc["telemetry_decoded"] = data.get("telemetry_decoded") == "true"
    return return_doc


def parse_alert(msg_id: str, data: dict) -> dict:
    return {
        "_id_redis": msg_id,
        "room_name": data.get("room_name", "unknown"),
        "participant": data.get("participant", "unknown"),
        "type": data.get("type", "unknown"),
        "value": float(data.get("value", 0)),
        "message": data.get("message", ""),
        "pts_ms": float(data.get("pts_ms", 0)),
        "ts": float(data.get("ts", 0)),
        "inserted_at": datetime.now(UTC),
    }


async def reclaim_pending(r: aioredis.Redis, col):
    """Récupère les messages PEL non ACK depuis > DLQ_TIMEOUT_MS."""
    try:
        result = await r.xautoclaim(
            STREAM_KEY,
            CONSUMER_GROUP,
            CONSUMER_NAME,
            min_idle_time=DLQ_TIMEOUT_MS,
            start_id="0-0",
            count=10,
        )
        messages = result[1] if len(result) > 1 else []
        if not messages:
            return

        log.warning("PEL réclamés : %d messages", len(messages))
        buf, acks = [], []
        for msg_id, data in messages:
            try:
                buf.append(parse_telemetry(msg_id, data))
                acks.append(msg_id)
            except Exception as e:
                await r.xadd(
                    DLQ_STREAM,
                    {"msg_id": msg_id, "error": str(e)},
                    maxlen=10000,
                    approximate=True,
                )
                await r.xack(STREAM_KEY, CONSUMER_GROUP, msg_id)
                log.error("DLQ: %s — %s", msg_id, e)
        if buf:
            await col.insert_many(buf, ordered=False)
            await r.xack(STREAM_KEY, CONSUMER_GROUP, *acks)
    except Exception as e:
        log.debug("xautoclaim: %s", e)


async def writer():
    r = aioredis.from_url(REDIS_URL, decode_responses=True)
    mongo = AsyncIOMotorClient(MONGO_URL)
    db = mongo[MONGO_DB_NAME]
    col = db.telemetry
    alerts = db.alerts
    sessions = db.sessions

    await r.ping()
    log.info("Redis OK")
    await mongo.admin.command("ping")
    log.info("MongoDB OK")
    await ensure_groups(r)

    # Politique de rétention alignée sur db.py :
    # - `alerts` est TOUJOURS conservée de façon permanente (aucun TTL)
    # - `telemetry` ne reçoit un TTL que si TELEMETRY_TTL_SECONDS > 0 (0 = conservation permanente)
    try:
        existing_alert_indexes = await alerts.index_information()
        for idx_name, idx_meta in existing_alert_indexes.items():
            if isinstance(idx_meta, dict) and "expireAfterSeconds" in idx_meta:
                await alerts.drop_index(idx_name)
                log.info("Dropped legacy TTL index '%s' on alerts collection", idx_name)
    except Exception:
        pass
    try:
        await alerts.create_index([("inserted_at", -1)])
    except Exception:
        pass

    try:
        ttl_seconds = int(os.environ.get("TELEMETRY_TTL_SECONDS", "7776000") or "7776000")
    except (TypeError, ValueError):
        ttl_seconds = 7776000
    if ttl_seconds > 0:
        try:
            await col.create_index("inserted_at", expireAfterSeconds=ttl_seconds)
        except Exception:
            try:
                await col.drop_index("inserted_at_1")
                await col.create_index("inserted_at", expireAfterSeconds=ttl_seconds)
            except Exception:
                pass
    else:
        try:
            existing_tel_indexes = await col.index_information()
            for idx_name, idx_meta in existing_tel_indexes.items():
                if isinstance(idx_meta, dict) and "expireAfterSeconds" in idx_meta:
                    await col.drop_index(idx_name)
                    log.info("Dropped TTL index '%s' on telemetry (TELEMETRY_TTL_SECONDS=0)", idx_name)
        except Exception:
            pass

    try:
        await col.create_index([("room_name", 1), ("server_ts", 1)])
        await col.create_index([("room_name", 1), ("pts_ms", 1)])
        await col.create_index(
            [("room_name", 1), ("participant", 1), ("capture_ts", -1)]
        )
    except Exception:
        pass

    buf_tel, buf_alt = [], []
    acks_tel, acks_alt = [], []
    total = 0
    reclaim_counter = 0
    session_sync_at = 0.0
    heartbeat_at = 0.0

    log.info(
        "Waykoo Writer démarré | batch=%d flush=%.1fs telemetry_ttl=%ds",
        BATCH_SIZE,
        FLUSH_INTERVAL,
        ttl_seconds,
    )

    while True:
        try:
            loop_now = asyncio.get_event_loop().time()
            if loop_now - heartbeat_at >= 10.0:
                try:
                    await r.set("waykoo:health:mongo-writer", str(int(time.time())), ex=45)
                except Exception:
                    pass
                heartbeat_at = loop_now
            results = await r.xreadgroup(
                CONSUMER_GROUP,
                CONSUMER_NAME,
                {STREAM_KEY: ">", ALERTS_STREAM: ">"},
                count=BATCH_SIZE,
                block=int(FLUSH_INTERVAL * 1000),
            )

            if results:
                for stream_name, messages in results:
                    for msg_id, data in messages:
                        if stream_name == STREAM_KEY:
                            buf_tel.append(parse_telemetry(msg_id, data))
                            acks_tel.append(msg_id)
                        else:
                            buf_alt.append(parse_alert(msg_id, data))
                            acks_alt.append(msg_id)

            if buf_tel:
                await col.insert_many(buf_tel, ordered=False)
                await r.xack(STREAM_KEY, CONSUMER_GROUP, *acks_tel)
                total += len(buf_tel)
                log.info(
                    "+%d points GPS/télémétrie | total=%d pts=%.0fms",
                    len(buf_tel),
                    total,
                    buf_tel[-1]["pts_ms"],
                )
                buf_tel.clear()
                acks_tel.clear()

            if buf_alt:
                await alerts.insert_many(buf_alt, ordered=False)
                await r.xack(ALERTS_STREAM, CONSUMER_GROUP, *acks_alt)
                log.warning("%d alerte(s) convoi persistée(s)", len(buf_alt))
                buf_alt.clear()
                acks_alt.clear()

            reclaim_counter += 1
            if reclaim_counter >= 100:
                await reclaim_pending(r, col)
                reclaim_counter = 0

            now = asyncio.get_event_loop().time()
            if now - session_sync_at > 30:
                try:
                    async for key in r.scan_iter(match="session:*", count=200):
                        d = await r.hgetall(key)
                        if d and d.get("room_name"):
                            await sessions.update_one(
                                {"room_name": d["room_name"]},
                                {"$set": {**d, "updated_at": datetime.now(UTC)}},
                                upsert=True,
                            )
                except Exception as e:
                    log.debug("sync_sessions: %s", e)
                session_sync_at = now

        except Exception as e:
            log.error("Writer error: %s", e)
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(writer())
