"""Routes /mobile/rooms, /rooms/{room_name}/lobby et /webhook/livekit dédiées aux salons Waykoo."""
import asyncio
from datetime import UTC, datetime, timedelta
import json
import logging
import os
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from auth_firebase import Account, can_control_recording, can_join_room, current_account
from core_config import LK_KEY, LK_SECRET
import db as db_mod

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-live-rooms"])
_INTERNAL_IDENTITIES = {"telemetry-agent", "telemetry_agent", "egress", "livekit-egress"}


def _is_internal_identity(identity: str) -> bool:
    """Retourne True pour les identités système LiveKit/Waykoo exclues du comptage véhicules."""
    norm = str(identity or "").strip().casefold()
    return not norm or norm in _INTERNAL_IDENTITIES or norm.startswith("eg_")


async def _publish_room_event(redis_client: Any, payload: dict[str, Any]) -> None:
    """Publie en best-effort un événement de cycle de vie de salon sur Redis `room:events`."""
    if redis_client is None:
        return
    try:
        await redis_client.publish("room:events", json.dumps(payload))
    except Exception as exc:
        log.warning("Publication Redis room:events échouée : %s", exc)


def _parse_utc_dt(val: Any) -> datetime | None:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=UTC)
    if isinstance(val, str) and val:
        try:
            dt = datetime.fromisoformat(val)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def _convoy_expire_grace_hours() -> float:
    try:
        return max(0.0, float(os.environ.get("CONVOY_EXPIRE_GRACE_HOURS", "2")))
    except (TypeError, ValueError):
        return 2.0


def _has_ended_at(room_doc: dict[str, Any]) -> bool:
    ended_at = room_doc.get("ended_at")
    if isinstance(ended_at, str):
        return bool(ended_at.strip())
    return ended_at is not None


def is_room_joinable(
    room_doc: dict[str, Any], now: datetime | None = None
) -> tuple[bool, str | None]:
    """Vérifie si un salon Convoi est accessible : pendant sa durée prévue OU tant que des véhicules sont connectés."""
    if room_doc.get("finished") or _has_ended_at(room_doc):
        return False, "Ce salon d'expédition est terminé."
    if int(room_doc.get("count") or 0) > 0:
        return True, None
    end_dt = _parse_utc_dt(room_doc.get("end_date")) or _parse_utc_dt(
        room_doc.get("scheduled_end_at")
    )
    if end_dt is not None:
        ref = now or datetime.now(UTC)
        grace = timedelta(hours=_convoy_expire_grace_hours())
        if ref > (end_dt + grace):
            return (
                False,
                "La durée prévue du convoi est expirée et aucun participant n'est connecté.",
            )
    return True, None


@router.get("/rooms/{room_name}/lobby")
async def get_room_lobby(
    room_name: str,
    account: Account = Depends(current_account),
):
    """Informations de lobby pour un salon Convoi Waykoo."""
    room_doc = await db_mod.rooms.find_one({"room_name": room_name}, {"_id": 0})
    if not room_doc:
        raise HTTPException(status_code=404, detail="Salon introuvable.")
    if not can_join_room(account, room_doc):
        raise HTTPException(
            status_code=403,
            detail="Vous devez rejoindre ce salon avec son code d'accès.",
        )

    vehicle_map = room_doc.get("vehicle_map")
    if not isinstance(vehicle_map, dict):
        vehicle_map = {}
    participant_uids = list(room_doc.get("participant_uids") or [])
    connected_raw = list(room_doc.get("participants") or [])
    connected_uids = {
        uid
        for uid in (
            (
                str(p.get("identity") or "")
                if isinstance(p, dict)
                else str(p or "")
            ).split(":", 1)[0]
            for p in connected_raw
            if isinstance(p, (dict, str)) and p
        )
        if uid and not _is_internal_identity(uid)
    }

    participants = []
    for idx, uid in enumerate(participant_uids, start=1):
        v_info = vehicle_map.get(uid) if isinstance(vehicle_map.get(uid), dict) else {}
        is_leader = uid == room_doc.get("owner_uid")
        participants.append(
            {
                "uid": uid,
                "slot": f"V{idx}",
                "name": v_info.get("name") or uid,
                "vehicle_name": v_info.get("vehicle_name") or "",
                "is_leader": is_leader,
                "connected": uid in connected_uids,
            }
        )

    accessible, reason = is_room_joinable(room_doc)
    sched_at = _parse_utc_dt(room_doc.get("scheduled_at"))
    sched_end = _parse_utc_dt(room_doc.get("scheduled_end_at"))

    return {
        "room_name": room_name,
        "access_code": room_doc.get("access_code"),
        "title": room_doc.get("title") or room_name,
        "duration_s": room_doc.get("duration_s") or 8 * 3600,
        "scheduled_at": sched_at.isoformat() if sched_at else None,
        "scheduled_end_at": sched_end.isoformat() if sched_end else None,
        "active_count": int(room_doc.get("count") or 0),
        "finished": bool(room_doc.get("finished")),
        "participants": participants,
        "accessible": accessible,
        "reason": reason,
    }


@router.get("/mobile/rooms")
async def list_mobile_rooms(
    limit: int = Query(default=50, ge=1, le=100),
    account: Account = Depends(current_account),
):
    """Liste les salons Convoi actifs auxquels le pilote courant participe."""
    query: dict[str, Any] = {
        "finished": {"$ne": True},
        "$or": [
            {"ended_at": {"$exists": False}},
            {"ended_at": None},
            {"ended_at": ""},
        ],
    }
    projection = {
        "_id": 0,
        "room_name": 1,
        "access_code": 1,
        "owner_uid": 1,
        "title": 1,
        "participant_uids": 1,
        "recording_operator_uids": 1,
        "count": 1,
        "recording": 1,
        "finished": 1,
        "ended_at": 1,
        "end_date": 1,
        "scheduled_at": 1,
        "scheduled_end_at": 1,
        "duration_s": 1,
        "created_at": 1,
        "updated_at": 1,
        "mobile_recording.status": 1,
    }
    room_docs = (
        await db_mod.rooms.find(query, projection)
        .sort("updated_at", -1)
        .limit(200)
        .to_list(length=200)
    )

    result = []
    for room in room_docs:
        if not can_join_room(account, room):
            continue
        joinable, _ = is_room_joinable(room)
        if not joinable:
            continue
        for field in ("created_at", "updated_at"):
            if isinstance(room.get(field), datetime):
                room[field] = room[field].isoformat()
        result.append(
            {
                "room_name": room["room_name"],
                "access_code": room.get("access_code"),
                "title": room.get("title"),
                "is_leader": account.uid == room.get("owner_uid"),
                "count": room.get("count", 0),
                "recording": room.get("recording", False),
                "recording_status": (room.get("mobile_recording") or {}).get(
                    "status", "not_started"
                ),
                "created_at": room.get("created_at"),
                "updated_at": room.get("updated_at"),
                "can_control_recording": can_control_recording(account, room),
            }
        )
        if len(result) >= limit:
            break
    return {"rooms": result, "count": len(result)}


@router.post("/webhook/livekit")
async def livekit_webhook(request: Request):
    """Reçoit les webhooks LiveKit (cycle de vie des salons) et notifie telemetry-agent via Redis."""
    from livekit import api as lkapi

    raw_body = await request.body()
    auth_header = request.headers.get("authorization")
    if not auth_header:
        raise HTTPException(status_code=401, detail="Missing LiveKit webhook authorization.")

    try:
        receiver = lkapi.WebhookReceiver(lkapi.TokenVerifier(LK_KEY, LK_SECRET))
        await asyncio.to_thread(receiver.receive, raw_body.decode("utf-8"), auth_header)
    except Exception as error:
        log.warning("Rejected invalid LiveKit webhook: %s", error)
        raise HTTPException(status_code=401, detail="Invalid LiveKit webhook signature.") from error

    try:
        body = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(status_code=400, detail="Invalid JSON") from error

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    event_type = str(body.get("event") or "").strip()
    room_name = str((body.get("room") or {}).get("name") or "").strip()
    participant = body.get("participant") or {}
    identity = str(participant.get("identity") or "").strip()
    redis_client = getattr(request.app.state, "redis", None)
    now = datetime.now(UTC)

    if event_type == "room_started":
        if room_name:
            await db_mod.rooms.update_one(
                {"room_name": room_name, "finished": {"$ne": True}},
                {"$set": {"participants": [], "count": 0, "updated_at": now}},
            )
            await _publish_room_event(
                redis_client,
                {
                    "event": "room_started",
                    "type": "room_started",
                    "room_name": room_name,
                    "timestamp": time.time(),
                },
            )
        return {"ok": True, "event": event_type}

    if event_type == "room_finished":
        if room_name:
            # Conserve `finished` tel quel sur un convoi Waykoo actif :
            # seul POST /v1/convoy/rooms/{code}/end (ou le départ du dernier pilote) clôture la session.
            await db_mod.rooms.update_one(
                {"room_name": room_name, "finished": {"$ne": True}},
                {"$set": {"participants": [], "count": 0, "updated_at": now}},
            )
            await _publish_room_event(
                redis_client,
                {
                    "event": "room_finished",
                    "type": "room_finished",
                    "room_name": room_name,
                    "timestamp": time.time(),
                },
            )
        return {"ok": True, "event": event_type}

    if event_type == "participant_joined":
        if room_name and identity:
            existing = await db_mod.rooms.find_one(
                {"room_name": room_name, "finished": {"$ne": True}},
                {"_id": 0, "participants": 1},
            )
            if existing is not None:
                participants = list(existing.get("participants") or [])
                if identity not in participants:
                    participants.append(identity)
                count = sum(1 for p in participants if not _is_internal_identity(str(p)))
                await db_mod.rooms.update_one(
                    {"room_name": room_name, "finished": {"$ne": True}},
                    {"$set": {"participants": participants, "count": count, "updated_at": now}},
                )
            else:
                count = 0 if _is_internal_identity(identity) else 1
            await _publish_room_event(
                redis_client,
                {
                    "event": "participant_joined",
                    "type": "participant_joined",
                    "room_name": room_name,
                    "identity": identity,
                    "count": count,
                },
            )
        return {"ok": True, "event": event_type}

    if event_type == "participant_left":
        if room_name and identity:
            existing = await db_mod.rooms.find_one(
                {"room_name": room_name, "finished": {"$ne": True}},
                {"_id": 0, "participants": 1},
            )
            if existing is not None:
                participants = [
                    p for p in (existing.get("participants") or []) if p != identity
                ]
                count = sum(1 for p in participants if not _is_internal_identity(str(p)))
                await db_mod.rooms.update_one(
                    {"room_name": room_name, "finished": {"$ne": True}},
                    {"$set": {"participants": participants, "count": count, "updated_at": now}},
                )
            else:
                count = 0
            await _publish_room_event(
                redis_client,
                {
                    "event": "participant_left",
                    "type": "participant_left",
                    "room_name": room_name,
                    "identity": identity,
                    "count": count,
                },
            )
        return {"ok": True, "event": event_type}

    return {"ok": True, "event": event_type, "ignored": True}
