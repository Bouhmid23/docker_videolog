"""
MongoDB Writer — Videolog POC
Consomme Redis Streams → insère en batch dans MongoDB.
Inclut: alerts stream, dead letter queue, session sync.
"""
import asyncio, base64, binascii, json, os, logging
from datetime import datetime, UTC

import redis.asyncio as aioredis
from bson import Binary
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import UpdateOne

logging.basicConfig(level=logging.INFO,
    format="%(asctime)s [WRITER] %(levelname)s %(message)s")
log = logging.getLogger(__name__)

MONGO_URL      = os.environ["MONGO_URL"]
REDIS_URL      = os.environ["REDIS_URL"]
BATCH_SIZE     = int(os.environ.get("BATCH_SIZE", "50"))
FLUSH_INTERVAL = float(os.environ.get("FLUSH_INTERVAL", "0.5"))
STREAM_KEY     = "telemetry:stream"
ALERTS_STREAM  = "telemetry:alerts"
CONSUMER_GROUP = "mongo-writers"
CONSUMER_NAME  = "writer-1"
DLQ_TIMEOUT_MS = 30_000
DLQ_STREAM     = "telemetry:dlq"
POSTURE_STREAM = "posture:stream"
POSTURE_BUCKET_MS = 2000          # un document Mongo = 2 s de paquets d'un sportif
POSTURE_BATCH_SIZE = int(os.environ.get("POSTURE_BATCH_SIZE", "500"))
POSTURE_TTL_DAYS = max(1, int(os.environ.get("POSTURE_TTL_DAYS", "30")))


def without_posture(value):
    """Remove posture keys at every nesting level before persisting telemetry."""
    if isinstance(value, dict):
        return {key: without_posture(item) for key, item in value.items()
                if str(key).casefold() != "posture"}
    if isinstance(value, list):
        return [without_posture(item) for item in value]
    return value


def number_or_none(value, cast=float, default=0):
    if value is None or value == "":
        return None
    try:
        return cast(value)
    except (TypeError, ValueError, OverflowError):
        return default


async def ensure_groups(r: aioredis.Redis):
    for stream in (STREAM_KEY, ALERTS_STREAM, POSTURE_STREAM):
        try:
            await r.xgroup_create(stream, CONSUMER_GROUP, id="0", mkstream=True)
            log.info(f"📌 Group '{CONSUMER_GROUP}' créé sur {stream}")
        except Exception as e:
            if "BUSYGROUP" not in str(e): raise


def parse_telemetry(msg_id: str, data: dict) -> dict:
    payload = {}
    try: payload = json.loads(data.get("raw", "{}"))
    except json.JSONDecodeError: pass
    payload = without_posture(payload)
    payload_gps = payload.get("gps") if isinstance(payload.get("gps"), dict) else {}
    raw_bearing = (
        data.get("bearing")
        if data.get("bearing") not in (None, "")
        else (payload.get("bearing") if payload.get("bearing") is not None else payload_gps.get("bearing"))
    )
    raw_power = (
        data.get("power_w")
        if data.get("power_w") not in (None, "")
        else payload.get("power_w")
    )
    extra_payload = {k: v for k, v in payload.items() if k != "gps"}
    gps_doc = {
        **payload_gps,
        "lat":      number_or_none(data.get("lat", payload_gps.get("lat", 0))),
        "lng":      number_or_none(data.get("lng", payload_gps.get("lng", 0))),
        "altitude": number_or_none(data.get("altitude", payload_gps.get("altitude")), default=None),
    }
    if raw_bearing is not None and raw_bearing != "":
        gps_doc["bearing"] = number_or_none(raw_bearing, float, None)
    telemetry_doc = {
        "role":        data.get("role", "trainee"),
        "speed":       number_or_none(data.get("speed", 0)),
        "heart_rate":  number_or_none(data.get("heart_rate", 0), int),
        "cadence":     number_or_none(data.get("cadence", 0), int),
        **extra_payload,
        "gps":         gps_doc,
    }
    if raw_power is not None and raw_power != "":
        telemetry_doc["power_w"] = number_or_none(raw_power, float, None)
    document = {
        "_id_redis":   msg_id,
        "room_name":   data.get("room_name", "unknown"),
        "participant": data.get("participant", "unknown"),
        "ts":          number_or_none(data.get("ts", 0)),
        "capture_ts":  number_or_none(data.get("capture_ts", data.get("ts", 0))),
        "pts_ms":      number_or_none(data.get("pts_ms", 0)),
        "server_ts":   number_or_none(data.get("server_ts", 0)),
        "telemetry":   telemetry_doc,
        "inserted_at": datetime.now(UTC),
    }
    if data.get("packet_b64"):
        document["packet_b64"] = data["packet_b64"]
        document["packet_encoding"] = data.get("packet_encoding", "base64")
        document["telemetry_decoded"] = data.get("telemetry_decoded") == "true"
    return document


def parse_alert(msg_id: str, data: dict) -> dict:
    return {
        "threshold":   number_or_none(data.get("threshold"), float, None),
        "_id_redis":   msg_id,
        "room_name":   data.get("room_name", "unknown"),
        "participant": data.get("participant", "unknown"),
        "type":        data.get("type", "unknown"),
        "value":       float(data.get("value", 0)),
        "message":     data.get("message", ""),
        "pts_ms":      float(data.get("pts_ms", 0)),
        "ts":          float(data.get("ts", 0)),
        "inserted_at": datetime.now(UTC),
    }


def parse_posture(msg_id: str, data: dict) -> dict | None:
    """Entrée du stream posture -> paquet à ranger, ou None si illisible."""
    try:
        packet = base64.b64decode(data["packet_b64"], validate=True)
        server_ts = float(data["server_ts"])
        room_name = data["room_name"]
        participant = data["participant"]
    except (KeyError, ValueError, TypeError, binascii.Error):
        return None
    if not packet or not room_name or not participant:
        return None
    return {"id": msg_id, "room_name": room_name, "participant": participant,
            "server_ts": server_ts, "packet": packet}


def build_posture_ops(entries: list[dict]) -> list[UpdateOne]:
    """Regroupe les paquets par (salle, sportif, tranche de 2 s) : une opération par document."""
    buckets: dict[tuple, list[dict]] = {}
    for e in entries:
        key = (e["room_name"], e["participant"], int(e["server_ts"] // POSTURE_BUCKET_MS))
        buckets.setdefault(key, []).append({"id": e["id"], "ts": e["server_ts"], "b": Binary(e["packet"])})
    now = datetime.now(UTC)
    return [
        UpdateOne(
            {"room_name": room, "participant": who, "bucket": bucket},
            {"$push": {"packets": {"$each": packets}}, "$setOnInsert": {"inserted_at": now}},
            upsert=True,
        )
        for (room, who, bucket), packets in buckets.items()
    ]


async def flush_postures(postures_col, entries: list[dict]):
    if entries:
        await postures_col.bulk_write(build_posture_ops(entries), ordered=False)


async def ensure_posture_indexes(postures_col):
    await postures_col.create_index(
        [("room_name", 1), ("participant", 1), ("bucket", 1)], unique=True)
    await postures_col.create_index("inserted_at", expireAfterSeconds=POSTURE_TTL_DAYS * 24 * 3600)


async def process_posture_messages(r: aioredis.Redis, postures_col, messages):
    """Parse, écrit puis acquitte. Les messages illisibles sont acquittés et ignorés."""
    entries, bad = [], []
    for msg_id, data in messages:
        entry = parse_posture(msg_id, data)
        (entries if entry else bad).append(entry or msg_id)
    await flush_postures(postures_col, entries)
    acks = [e["id"] for e in entries] + bad
    if acks:
        await r.xack(POSTURE_STREAM, CONSUMER_GROUP, *acks)
    if bad:
        log.warning(f"posture: {len(bad)} paquets illisibles ignorés")
    return len(entries)


async def reclaim_posture(r: aioredis.Redis, postures_col):
    try:
        result = await r.xautoclaim(
            POSTURE_STREAM, CONSUMER_GROUP, CONSUMER_NAME,
            min_idle_time=DLQ_TIMEOUT_MS, start_id="0-0", count=POSTURE_BATCH_SIZE,
        )
        messages = result[1] if len(result) > 1 else []
        if messages:
            log.warning(f"♻️  {len(messages)} paquets posture réclamés")
            await process_posture_messages(r, postures_col, messages)
    except Exception as e:
        log.debug(f"xautoclaim posture: {e}")


async def reclaim_pending(r: aioredis.Redis, col):
    """Récupère les messages PEL non ACK depuis > DLQ_TIMEOUT_MS."""
    try:
        result = await r.xautoclaim(
            STREAM_KEY, CONSUMER_GROUP, CONSUMER_NAME,
            min_idle_time=DLQ_TIMEOUT_MS, start_id="0-0", count=10,
        )
        # xautoclaim → (next_id, [(id, fields), ...], [deleted_ids])
        messages = result[1] if len(result) > 1 else []
        if not messages: return

        log.warning(f"♻️  {len(messages)} messages PEL réclamés")
        buf, acks = [], []
        for msg_id, data in messages:
            try:
                buf.append(parse_telemetry(msg_id, data))
                acks.append(msg_id)
            except Exception as e:
                await r.xadd(DLQ_STREAM, {"msg_id": msg_id, "error": str(e)},
                             maxlen=10000, approximate=True)
                await r.xack(STREAM_KEY, CONSUMER_GROUP, msg_id)
                log.error(f"💀 DLQ: {msg_id} — {e}")
        if buf:
            await col.insert_many(buf, ordered=False)
            await r.xack(STREAM_KEY, CONSUMER_GROUP, *acks)
    except Exception as e:
        log.debug(f"xautoclaim: {e}")


async def writer():
    r        = aioredis.from_url(REDIS_URL, decode_responses=True)
    mongo    = AsyncIOMotorClient(MONGO_URL)
    col      = mongo.videolog.telemetry
    alerts   = mongo.videolog.alerts
    postures = mongo.videolog.postures
    sessions = mongo.videolog.sessions

    await r.ping(); log.info("✅ Redis OK")
    await mongo.admin.command("ping"); log.info("✅ MongoDB OK")
    await ensure_groups(r)

    # Index TTL (90 jours par défaut, configurable via TELEMETRY_TTL_DAYS)
    ttl_days = max(1, int(os.environ.get("TELEMETRY_TTL_DAYS", "90")))
    ttl_seconds = ttl_days * 24 * 3600
    for target_col in (col, alerts):
        try:
            await target_col.create_index("inserted_at", expireAfterSeconds=ttl_seconds)
        except Exception:
            try:
                await target_col.drop_index("inserted_at_1")
                await target_col.create_index("inserted_at", expireAfterSeconds=ttl_seconds)
            except Exception:
                pass
    try:
        await col.create_index([("room_name", 1), ("server_ts", 1)])
        await col.create_index([("room_name", 1), ("pts_ms", 1)])
    except Exception:
        pass

    try:
        await col.create_index([
            ("room_name", 1), ("participant", 1), ("server_ts", -1),
            ("_id_redis", -1),
        ])
    except Exception:
        log.exception("Failed to create telemetry history index")

    try:
        await ensure_posture_indexes(postures)
    except Exception:
        log.exception("Failed to create postures indexes")

    buf_tel, buf_alt = [], []
    acks_tel, acks_alt = [], []
    total = 0
    reclaim_counter = 0
    session_sync_at = 0.0

    log.info(f"🚀 Writer | batch={BATCH_SIZE} flush={FLUSH_INTERVAL}s")

    while True:
        try:
            # Lire télémétrie + alertes en même appel
            results = await r.xreadgroup(
                CONSUMER_GROUP, CONSUMER_NAME,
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

            # Flush télémétrie
            if buf_tel:
                await col.insert_many(buf_tel, ordered=False)
                await r.xack(STREAM_KEY, CONSUMER_GROUP, *acks_tel)
                total += len(buf_tel)
                log.info(f"💾 +{len(buf_tel)} telemetry | total={total} "
                         f"pts={buf_tel[-1]['pts_ms']:.0f}ms")
                buf_tel.clear(); acks_tel.clear()

            # Flush alertes
            if buf_alt:
                await alerts.insert_many(buf_alt, ordered=False)
                await r.xack(ALERTS_STREAM, CONSUMER_GROUP, *acks_alt)
                log.warning(f"🚨 {len(buf_alt)} alertes persistées")
                buf_alt.clear(); acks_alt.clear()

            # Postures : lecture sans blocage, un lot par itération
            posture_res = await r.xreadgroup(
                CONSUMER_GROUP, CONSUMER_NAME, {POSTURE_STREAM: ">"},
                count=POSTURE_BATCH_SIZE,
            )
            for _stream, messages in posture_res or []:
                await process_posture_messages(r, postures, messages)

            # Reclaim PEL toutes les 100 itérations
            reclaim_counter += 1
            if reclaim_counter >= 100:
                await reclaim_pending(r, col)
                await reclaim_posture(r, postures)
                reclaim_counter = 0

            # Sync sessions toutes les 30s (SCAN non bloquant au lieu de KEYS)
            now = asyncio.get_event_loop().time()
            if now - session_sync_at > 30:
                try:
                    async for key in r.scan_iter(match="session:*", count=200):
                        d = await r.hgetall(key)
                        if d:
                            await sessions.update_one(
                                {"room_name": d["room_name"]},
                                {"$set": {**d, "updated_at": datetime.now(UTC)}},
                                upsert=True,
                            )
                except Exception as e:
                    log.debug(f"sync_sessions: {e}")
                session_sync_at = now

        except Exception as e:
            log.error(f"Writer error: {e}")
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(writer())
