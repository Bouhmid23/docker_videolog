"""
Telemetry Agent — Waykoo Convoy
Se connecte dynamiquement aux salons LiveKit actifs, écoute les DataTracks `topic="telemetry"`,
décode les trames binaires GPS/LoRa v4 (26 octets), gère le relais inter-véhicules LoRa Mesh
(`source_participant`) et publie les télémétries et alertes Convoi (SOS, Survitesse, Batterie 12V)
dans Redis Streams.
"""
import asyncio
import base64
from datetime import UTC, datetime
import json
import logging
import os
import struct
import time

from livekit import api, rtc
import redis.asyncio as aioredis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [WAYKOO-AGENT] %(levelname)s %(message)s",
)
log = logging.getLogger(__name__)

LIVEKIT_URL = os.environ.get("LIVEKIT_URL", "ws://livekit:7880")
API_KEY = os.environ.get("LIVEKIT_API_KEY", "devkey")
API_SECRET = os.environ.get("LIVEKIT_API_SECRET", "secret")
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379")
ROOM_NAME = os.environ.get("ROOM_NAME", "")
ROOM_NAMES = [
    name.strip()
    for name in os.environ.get("ROOM_NAMES", ROOM_NAME).split(",")
    if name.strip()
]
STREAM_KEY = "telemetry:stream"

PACKET_VERSION = 2
PACKET_SIZE = 21
PACKET_VERSION_V3 = 3
PACKET_SIZE_V3 = 25
PACKET_VERSION_V4 = 4
PACKET_SIZE_V4 = 26
UINT32_MODULUS = 1 << 32

ALERT_CONVOY_SPEED_MAX = float(os.environ.get("ALERT_CONVOY_SPEED_MAX", "110"))
ALERT_BATTERY_MIN_V = float(os.environ.get("ALERT_BATTERY_MIN_V", "11.5"))
ALERT_COOLDOWN_SECONDS = float(os.environ.get("ALERT_COOLDOWN_SECONDS", "30"))
RECONCILE_INTERVAL_SECONDS = max(15.0, float(os.environ.get("RECONCILE_INTERVAL_SECONDS", "60")))

redis_client: aioredis.Redis | None = None
session_starts: dict[str, float] = {}
participant_counts: dict[str, dict[str, int]] = {}
active_rooms: dict[str, asyncio.Task] = {}


def get_http_livekit_url(url: str) -> str:
    """Convert ws:// or wss:// URL to http:// or https:// for LiveKitAPI."""
    if url.startswith("ws://"):
        return "http://" + url[5:]
    if url.startswith("wss://"):
        return "https://" + url[6:]
    return url


def stream_value(value) -> str:
    return "" if value is None else str(value)


async def connect_redis():
    global redis_client
    for attempt in range(15):
        try:
            redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
            await redis_client.ping()
            log.info("Redis connecté (%s)", REDIS_URL)
            return
        except Exception as e:
            log.warning("Redis non prêt (%d/15): %s", attempt + 1, e)
            await asyncio.sleep(2)
    raise RuntimeError("Impossible de joindre Redis après 15 tentatives")


async def register_session(room_name: str):
    key = f"session:{room_name}"
    now_ms = time.time() * 1000
    session_starts.setdefault(room_name, now_ms)
    if redis_client:
        try:
            existing_start = await redis_client.hget(key, "start_unix_ms")
            if existing_start is not None:
                session_starts[room_name] = float(existing_start)
            else:
                await redis_client.hset(
                    key,
                    mapping={
                        "room_name": room_name,
                        "started_at": datetime.now(UTC).isoformat(),
                        "start_unix_ms": str(session_starts[room_name]),
                        "status": "active",
                    },
                )
            log.info(
                "Salon Convoi enregistré : %s (reprise=%s)",
                room_name,
                existing_start is not None,
            )
        except Exception as e:
            log.warning("Impossible d'enregistrer la session dans Redis: %s", e)


def compute_pts(room_name: str, client_ts_ms: float) -> float:
    session_start_unix = session_starts.get(room_name)
    if session_start_unix is None:
        return 0.0
    return max(0.0, client_ts_ms - session_start_unix)


def decode_binary_packet(packet_bytes: bytes, received_ms: float) -> dict | None:
    """Décode une trame binaire Waykoo v4 (26 octets, big-endian `>BBHBbiihHHIBb`), ou v2/v3 de compatibilité."""
    if not packet_bytes:
        return None
    version = packet_bytes[0]
    battery_v = None
    temp_c = None
    seq_num = None
    transport = None
    sos = None
    ttl_hops = None
    rssi_dbm = None

    role_map = {0: "leader", 1: "member", 2: "observer"}

    if version == PACKET_VERSION_V4:
        if len(packet_bytes) < PACKET_SIZE_V4:
            return None
        try:
            (
                _,
                role_code,
                speed_raw,
                battery_raw,
                temp_raw,
                lat_raw,
                lng_raw,
                altitude_raw,
                bearing_raw,
                seq_raw,
                timestamp_raw,
                flags,
                rssi_raw,
            ) = struct.unpack_from(">BBHBbiihHHIBb", packet_bytes)
        except struct.error:
            return None
        bearing = None if bearing_raw == 65535 else bearing_raw
        altitude = None if altitude_raw == 0x7FFF else float(altitude_raw)
        battery_v = None if battery_raw == 255 else round(battery_raw / 10.0, 1)
        temp_c = None if temp_raw == 127 else temp_raw
        seq_num = None if seq_raw == 65535 else seq_raw
        transport = "lora_mesh" if (flags & 0x01) else "4g"
        sos = bool(flags & 0x02)
        ttl_hops = (flags >> 4) & 0x0F
        rssi_dbm = None if rssi_raw == 127 else rssi_raw
        role = role_map.get(role_code)
    elif version == PACKET_VERSION_V3:
        if len(packet_bytes) < PACKET_SIZE_V3:
            return None
        try:
            (
                _,
                role_code,
                speed_raw,
                _unused1,
                _unused2,
                lat_raw,
                lng_raw,
                altitude_raw,
                bearing_raw,
                _unused3,
                timestamp_raw,
                flags,
            ) = struct.unpack_from(">BBHBBiihHHIB", packet_bytes)
        except struct.error:
            return None
        bearing = None if bearing_raw == 65535 else bearing_raw
        altitude = None if altitude_raw == 0x7FFF else altitude_raw / 100.0
        transport = "lora_mesh" if (flags & 0x01) else "4g"
        sos = bool(flags & 0x02)
        ttl_hops = (flags >> 4) & 0x0F
        role = role_map.get(role_code)
    elif version == PACKET_VERSION:
        if len(packet_bytes) < PACKET_SIZE:
            return None
        try:
            (
                _,
                role_code,
                speed_raw,
                _unused1,
                _unused2,
                lat_raw,
                lng_raw,
                altitude_raw,
                bearing_raw,
                timestamp_raw,
            ) = struct.unpack_from(">BBHBBiihBI", packet_bytes)
        except struct.error:
            return None
        bearing = None if bearing_raw == 255 else bearing_raw
        altitude = None if altitude_raw == 0x7FFF else altitude_raw / 100.0
        role = role_map.get(role_code)
    else:
        return None

    if role is None:
        return None

    received_mod = int(received_ms) % UINT32_MODULUS
    delta_ms = (
        (timestamp_raw - received_mod + UINT32_MODULUS // 2) % UINT32_MODULUS
    ) - UINT32_MODULUS // 2
    capture_ts_ms = received_ms + delta_ms

    decoded = {
        "role": role,
        "speed": None if speed_raw == 65535 else speed_raw / 100.0,
        "lat": None if lat_raw == 0x7FFFFFFF else lat_raw / 10_000_000.0,
        "lng": None if lng_raw == 0x7FFFFFFF else lng_raw / 10_000_000.0,
        "altitude": altitude,
        "bearing": bearing,
        "capture_ts_ms": capture_ts_ms,
    }
    if battery_v is not None:
        decoded["battery_v"] = battery_v
    if temp_c is not None:
        decoded["temp_c"] = temp_c
    if seq_num is not None:
        decoded["seq_num"] = seq_num
    if transport is not None:
        decoded["transport"] = transport
    if sos is not None:
        decoded["sos"] = sos
    if ttl_hops is not None:
        decoded["ttl_hops"] = ttl_hops
    if rssi_dbm is not None:
        decoded["rssi_dbm"] = rssi_dbm
    return decoded


async def on_data_received(room_name: str, packet: rtc.DataPacket):
    if getattr(packet, "topic", None) != "telemetry":
        return

    identity = packet.participant.identity if packet.participant else "unknown"
    server_ts = time.time() * 1000
    packet_bytes = bytes(packet.data)
    try:
        raw = json.loads(packet_bytes.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raw = None

    binary_telemetry = None
    if raw is not None and not isinstance(raw, dict):
        raw = None

    if raw is None:
        binary_telemetry = decode_binary_packet(packet_bytes, server_ts)
    elif raw.get("type") != "telemetry":
        return

    client_ts = (
        raw.get("ts", server_ts)
        if raw is not None
        else binary_telemetry["capture_ts_ms"]
        if binary_telemetry
        else server_ts
    )
    pts_ms = compute_pts(room_name, client_ts)
    payload = raw.get("payload", {}) if raw is not None else (binary_telemetry or {})
    if not isinstance(payload, dict):
        payload = {}
    payload = {key: value for key, value in payload.items() if key != "capture_ts_ms"}
    gps = payload.get("gps", {}) if isinstance(payload.get("gps"), dict) else {}
    lat = payload.get("lat", gps.get("lat", 0))
    lng = payload.get("lng", gps.get("lng", 0))
    altitude = payload.get("altitude", gps.get("altitude", 0))
    bearing = payload.get("bearing", gps.get("bearing"))

    raw_source = payload.get("source_participant")
    if isinstance(raw_source, str) and raw_source.strip():
        effective_identity = raw_source.strip()
        relayed_by = payload.get("relayed_by") or identity
        payload["relayed_by"] = relayed_by
        payload.setdefault("transport", "lora_mesh")
    else:
        effective_identity = identity

    room_counts = participant_counts.setdefault(room_name, {})
    room_counts[effective_identity] = room_counts.get(effective_identity, 0) + 1

    event = {
        "room_name": room_name,
        "participant": effective_identity,
        "ts": str(client_ts),
        "pts_ms": str(pts_ms),
        "server_ts": str(server_ts),
        "capture_ts": str(client_ts),
        "role": str(payload.get("role", "member")),
        "speed": stream_value(payload.get("speed", 0)),
        "battery_v": stream_value(payload.get("battery_v")),
        "temp_c": stream_value(payload.get("temp_c")),
        "lat": stream_value(lat),
        "lng": stream_value(lng),
        "altitude": stream_value(altitude),
        "bearing": stream_value(bearing),
        "raw": json.dumps(payload),
    }
    if payload.get("sos"):
        event["sos"] = "true"
    if raw is None:
        event.update(
            {
                "packet_encoding": "base64",
                "packet_b64": base64.b64encode(packet_bytes).decode("ascii"),
                "telemetry_decoded": "true" if binary_telemetry else "false",
            }
        )

    if redis_client:
        await redis_client.xadd(STREAM_KEY, event, maxlen=100000, approximate=True)
    if raw is not None or binary_telemetry:
        await maybe_emit_alerts(room_name, effective_identity, event, pts_ms, client_ts)

    count = room_counts[effective_identity]
    if count % 20 == 0:
        log.info(
            "[%s] [%s] %s speed=%skm/h alt=%sm pts=%.0fms",
            room_name,
            event["role"],
            effective_identity,
            event["speed"],
            event["altitude"],
            pts_ms,
        )


def _can_emit_alert(room_name: str, identity: str, alert_type: str) -> bool:
    if ALERT_COOLDOWN_SECONDS <= 0:
        return True
    cooldowns = participant_counts.setdefault(f"__cooldown__:{room_name}", {})
    key = f"{identity}:{alert_type}"
    now = time.monotonic()
    last_ts = cooldowns.get(key)
    if last_ts is not None and (now - last_ts) < ALERT_COOLDOWN_SECONDS:
        return False
    cooldowns[key] = now
    return True


async def maybe_emit_alerts(
    room_name: str, identity: str, event: dict, pts_ms: float, client_ts: float
):
    try:
        speed = float(event["speed"]) if event.get("speed") else 0.0
    except (ValueError, TypeError):
        speed = 0.0

    try:
        battery_v = float(event["battery_v"]) if event.get("battery_v") else None
    except (ValueError, TypeError):
        battery_v = None

    if speed > ALERT_CONVOY_SPEED_MAX:
        if _can_emit_alert(room_name, identity, "speed_max"):
            await emit_alert(
                room_name,
                identity,
                pts_ms,
                client_ts,
                "speed_max",
                speed,
                f"Survitesse véhicule {speed:.1f} km/h > {ALERT_CONVOY_SPEED_MAX:.0f} km/h",
                threshold=ALERT_CONVOY_SPEED_MAX,
            )

    if battery_v is not None and 0.0 < battery_v < ALERT_BATTERY_MIN_V:
        if _can_emit_alert(room_name, identity, "battery_low"):
            await emit_alert(
                room_name,
                identity,
                pts_ms,
                client_ts,
                "BATTERY_LOW",
                battery_v,
                f"Batterie faible {battery_v:.1f}V < {ALERT_BATTERY_MIN_V:.1f}V",
                threshold=ALERT_BATTERY_MIN_V,
            )

    if str(event.get("sos", "")).lower() == "true":
        if _can_emit_alert(room_name, identity, "sos_convoy"):
            id_lower = str(identity or "").strip().lower()
            is_tech_id = not id_lower or id_lower.startswith(("google_", "guest_", "firebase_", "deleted_"))
            sos_msg = (
                "Alerte SOS émise par un véhicule du convoi"
                if is_tech_id
                else f"Alerte SOS émise par {identity}"
            )
            await emit_alert(
                room_name,
                identity,
                pts_ms,
                client_ts,
                "SOS_CONVOY",
                1,
                sos_msg,
                threshold=1,
            )


async def emit_alert(
    room_name: str,
    identity: str,
    pts_ms: float,
    ts: float,
    alert_type: str,
    value,
    message: str,
    threshold=None,
):
    alert = {
        "room_name": room_name,
        "participant": identity,
        "pts_ms": str(pts_ms),
        "type": alert_type,
        "value": str(value),
        "message": message,
        "ts": str(ts),
    }
    if threshold is not None:
        alert["threshold"] = str(threshold)
    if redis_client:
        try:
            await redis_client.xadd(
                "telemetry:alerts", alert, maxlen=10000, approximate=True
            )
            await redis_client.publish("alerts", json.dumps(alert))
        except Exception as e:
            log.warning("Could not publish alert to Redis: %s", e)
    log.warning("[%s] %s | %s | %s", room_name, alert_type.upper(), identity, message)


async def connect_room(room_name: str) -> rtc.Room:
    token = (
        api.AccessToken(API_KEY, API_SECRET)
        .with_identity("telemetry-agent")
        .with_name(f"Waykoo Telemetry Agent ({room_name})")
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room_name,
                can_subscribe=True,
                can_publish=False,
            )
        )
        .to_jwt()
    )

    room = rtc.Room()

    @room.on("data_received")
    def _on_data(packet: rtc.DataPacket):
        asyncio.create_task(on_data_received(room_name, packet))

    @room.on("participant_connected")
    def _on_join(p: rtc.RemoteParticipant):
        log.info("[%s] Véhicule connecté : %s", room_name, p.identity)

    @room.on("participant_disconnected")
    def _on_left(p: rtc.RemoteParticipant):
        log.info("[%s] Véhicule déconnecté : %s", room_name, p.identity)
        participant_counts.setdefault(room_name, {}).pop(p.identity, None)

    await room.connect(LIVEKIT_URL, token)
    log.info("Agent connecté au salon '%s'", room_name)
    return room


def start_watching_room(room_name: str) -> asyncio.Task | None:
    clean_name = room_name.strip()
    if not clean_name:
        return None
    existing = active_rooms.get(clean_name)
    if existing and not existing.done():
        return existing

    task = asyncio.create_task(run_room(clean_name), name=f"room:{clean_name}")
    active_rooms[clean_name] = task

    def _cleanup(t: asyncio.Task):
        if not t.cancelled() and t.exception():
            log.error("[%s] Room watcher task crashed: %s", clean_name, t.exception())
        if active_rooms.get(clean_name) is t:
            active_rooms.pop(clean_name, None)

    task.add_done_callback(_cleanup)
    log.info("Surveillance démarrée pour le salon '%s'", clean_name)
    return task


start_room_task = start_watching_room


async def stop_watching_room(room_name: str):
    clean_name = room_name.strip()
    task = active_rooms.pop(clean_name, None)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.warning("[%s] Error during room task cleanup: %s", clean_name, e)

    if clean_name not in active_rooms:
        session_starts.pop(clean_name, None)
        participant_counts.pop(clean_name, None)
        participant_counts.pop(f"__cooldown__:{clean_name}", None)
    log.info("État nettoyé pour le salon '%s'", clean_name)


stop_room_task = stop_watching_room


async def run_room(room_name: str):
    await register_session(room_name)

    backoff = 1
    room: rtc.Room | None = None
    try:
        while True:
            try:
                room = await connect_room(room_name)
                backoff = 1
                disconnected = asyncio.Event()

                @room.on("disconnected")
                def _on_disc(*args):
                    reason = args[0] if args else "no reason provided"
                    log.warning("[%s] Déconnecté : %s", room_name, reason)
                    disconnected.set()

                await disconnected.wait()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.error("[%s] Erreur de connexion : %s", room_name, e)
            finally:
                if room:
                    try:
                        await room.disconnect()
                    except Exception:
                        pass
                    room = None

            log.info("[%s] Reconnexion dans %ss...", room_name, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)
    except asyncio.CancelledError:
        if room:
            try:
                await room.disconnect()
            except Exception:
                pass
        raise


async def reconcile_active_rooms():
    """Réconcilie les salons actifs au démarrage via ROOM_NAMES et LiveKitAPI.room.list_rooms()."""
    for name in ROOM_NAMES:
        if name:
            start_watching_room(name)

    http_url = get_http_livekit_url(LIVEKIT_URL)
    lk: api.LiveKitAPI | None = None
    try:
        lk = api.LiveKitAPI(http_url, API_KEY, API_SECRET)
        res = await lk.room.list_rooms(api.ListRoomsRequest())
        count = 0
        for r in res.rooms:
            if r.name and r.name not in active_rooms:
                start_watching_room(r.name)
                count += 1
        log.info("Réconciliation initiale : %d salon(s) actif(s) découvert(s)", count)
    except Exception as e:
        log.warning("Impossible de lister les salons LiveKit (%s): %s", http_url, e)
    finally:
        if lk:
            try:
                await lk.aclose()
            except Exception:
                pass


async def listen_room_events():
    """Écoute le cycle de vie des salons sur le canal Redis PubSub 'room:events'."""
    while True:
        pubsub = None
        try:
            if not redis_client:
                await asyncio.sleep(1)
                continue
            pubsub = redis_client.pubsub()
            await pubsub.subscribe("room:events")
            log.info("Abonné au canal Redis 'room:events'")

            async for msg in pubsub.listen():
                if msg.get("type") != "message":
                    continue
                raw_data = msg.get("data")
                if not raw_data:
                    continue

                try:
                    payload = json.loads(raw_data)
                except (json.JSONDecodeError, TypeError):
                    continue

                event_type = payload.get("event") or payload.get("type")
                room_name = payload.get("room_name")
                if not room_name:
                    continue

                if event_type == "room_started":
                    start_watching_room(room_name)
                elif event_type == "room_finished":
                    await stop_watching_room(room_name)

        except asyncio.CancelledError:
            if pubsub:
                try:
                    await pubsub.unsubscribe("room:events")
                    await pubsub.close()
                except Exception:
                    pass
            raise
        except Exception as e:
            log.error("Erreur listen_room_events: %s. Reconnexion dans 3s...", e)
            await asyncio.sleep(3)
        finally:
            if pubsub:
                try:
                    await pubsub.close()
                except Exception:
                    pass


async def periodic_maintenance_loop():
    """Maintient le heartbeat Redis (healthcheck Docker) et réconcilie périodiquement les salons LiveKit."""
    last_reconcile = time.monotonic()
    while True:
        try:
            if redis_client is not None:
                await redis_client.set(
                    "waykoo:health:telemetry-agent",
                    str(int(time.time())),
                    ex=60,
                )
            now_mono = time.monotonic()
            if (now_mono - last_reconcile) >= RECONCILE_INTERVAL_SECONDS:
                await reconcile_active_rooms()
                last_reconcile = now_mono
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.debug("periodic_maintenance_loop: %s", exc)
        await asyncio.sleep(15)


async def main():
    await connect_redis()
    await reconcile_active_rooms()
    listener_task = asyncio.create_task(listen_room_events(), name="redis:room:events")
    maint_task = asyncio.create_task(periodic_maintenance_loop(), name="maintenance")
    log.info("Waykoo Telemetry Agent actif. Salons suivis : %s", list(active_rooms.keys()))
    try:
        await asyncio.gather(listener_task, maint_task)
    finally:
        for t in (listener_task, maint_task):
            if not t.done():
                t.cancel()
        for room_name in list(active_rooms.keys()):
            await stop_watching_room(room_name)
        if redis_client:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
