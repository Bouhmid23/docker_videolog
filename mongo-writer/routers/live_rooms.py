"""Routes /mobile/rooms et /rooms/{room_name}/lobby dédiées aux salons Waykoo."""
from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from auth_firebase import Account, can_control_recording, can_join_room, current_account
import db as db_mod

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-live-rooms"])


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


def is_room_joinable(
    room_doc: dict[str, Any], now: datetime | None = None
) -> tuple[bool, str | None]:
    """Vérifie si un salon Convoi est accessible : pendant sa durée prévue OU tant que des véhicules sont connectés."""
    if room_doc.get("finished"):
        return False, "Ce salon d'expédition est terminé."
    if int(room_doc.get("count") or 0) > 0:
        return True, None
    end_dt = _parse_utc_dt(room_doc.get("end_date")) or _parse_utc_dt(
        room_doc.get("scheduled_end_at")
    )
    if end_dt is not None:
        ref = now or datetime.now(UTC)
        # Tolérance de 24h après la date de fin planifiée tant que le Leader n'a pas clôturé le convoi
        if ref > (end_dt + timedelta(hours=24)):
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
        if uid
        and uid.casefold()
        not in {"telemetry-agent", "telemetry_agent", "egress", "livekit-egress"}
        and not uid.upper().startswith("EG_")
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
    query: dict[str, Any] = {"finished": {"$ne": True}}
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
