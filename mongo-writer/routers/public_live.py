"""Lien public d'une session solo : autorisé par le sportif, lecture seule, sans compte."""
from datetime import timedelta
import json
import logging
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query

from auth_firebase import Account, can_control_recording, current_account, identity_uid
from core_config import LK_KEY, LK_PUB_URL, LK_SECRET, LK_URL, get_authorized_room
import db as db_mod
from routers.live_rooms import is_room_joinable

log = logging.getLogger(__name__)
router = APIRouter(tags=["public-live"])

# Les identités de ce préfixe sont ignorées par le suivi des participants (egress/webhook.py).
VIEWER_PREFIX = "viewer-"


async def solo_athlete_uid(room: dict) -> str | None:
    """Le sportif de la session s'il est le seul, sinon None (le partage est réservé aux sessions solo)."""
    athletes = await db_mod.memberships_col.find(
        {
            "org_id": room.get("org_id"),
            "uid": {"$in": room.get("participant_uids") or []},
            "role": "athlete",
            "status": "active",
        },
        {"uid": 1},
    ).to_list(length=2)
    return athletes[0]["uid"] if len(athletes) == 1 else None


async def remove_viewers(room_name: str) -> None:
    from livekit import api as lkapi

    try:
        async with lkapi.LiveKitAPI(LK_URL, LK_KEY, LK_SECRET) as lk:
            found = await lk.room.list_participants(lkapi.ListParticipantsRequest(room=room_name))
            for p in found.participants:
                if p.identity.startswith(VIEWER_PREFIX):
                    await lk.room.remove_participant(
                        lkapi.RoomParticipantIdentity(room=room_name, identity=p.identity)
                    )
    except Exception:
        log.debug("Aucun visiteur à retirer de %s", room_name, exc_info=True)


def _share_url(token: str) -> str:
    base = os.environ.get("APP_PUBLIC_URL", "https://app.videolog.app").rstrip("/")
    return f"{base}/watch/{token}"


async def _share_state(room: dict, account: Account) -> dict:
    athlete = await solo_athlete_uid(room)
    token = room.get("share_token") if athlete else None
    return {
        "available": bool(athlete),
        "athlete_uid": athlete,
        "enabled": bool(token),
        "url": _share_url(token) if token else None,
    }


@router.get("/mobile/rooms/{room_name}/share")
async def share_status(room_name: str, account: Account = Depends(current_account)):
    room = await get_authorized_room(room_name, account, allow_finished=True, require_control=False)
    return await _share_state(room, account)


@router.post("/mobile/rooms/{room_name}/share")
async def enable_share(room_name: str, account: Account = Depends(current_account)):
    """Le sportif autorise le partage de sa session. Le coach ne peut pas le faire à sa place."""
    room = await get_authorized_room(room_name, account, require_control=False)
    athlete = await solo_athlete_uid(room)
    if not athlete:
        raise HTTPException(status_code=422, detail="Le partage est réservé aux sessions avec un seul sportif.")
    if account.uid != athlete:
        raise HTTPException(status_code=403, detail="Seul le sportif peut autoriser le partage.")
    await db_mod.rooms.update_one(
        {"room_name": room_name, "share_token": None},
        {"$set": {"share_token": secrets.token_urlsafe(24)}},
    )
    room = await db_mod.rooms.find_one({"room_name": room_name}, {"_id": 0})
    return await _share_state(room, account)


@router.delete("/mobile/rooms/{room_name}/share")
async def revoke_share(room_name: str, account: Account = Depends(current_account)):
    room = await get_authorized_room(room_name, account, allow_finished=True, require_control=False)
    if account.uid != await solo_athlete_uid(room) and not can_control_recording(account, room):
        raise HTTPException(status_code=403, detail="Vous ne pouvez pas retirer ce partage.")
    await db_mod.rooms.update_one({"room_name": room_name}, {"$unset": {"share_token": ""}})
    await remove_viewers(room_name)
    return {"enabled": False}


async def _shared_room(token: str) -> tuple[dict, str, str]:
    """Room partagée par ce jeton, son sportif et l'état : waiting, live ou ended."""
    room = await db_mod.rooms.find_one({"share_token": token}, {"_id": 0})
    athlete = await solo_athlete_uid(room) if room else None
    if not room or not athlete:
        raise HTTPException(status_code=404, detail="Ce lien n'est plus valide.")
    if room.get("finished") or not is_room_joinable(room)[0]:
        return room, athlete, "ended"
    connected = {identity_uid(str(i)) for i in room.get("participants") or []}
    return room, athlete, "live" if athlete in connected else "waiting"


async def _live_room(token: str) -> tuple[dict, str]:
    room, athlete, state = await _shared_room(token)
    if state != "live":
        raise HTTPException(status_code=409, detail="La session n'est pas en direct.")
    return room, athlete


@router.get("/public/live/{token}")
async def public_session(token: str):
    room, athlete, state = await _shared_room(token)
    if state != "live":
        return {"state": state}
    workout = room.get("planned_workout_snapshot") or None
    return {
        "state": state,
        "title": room.get("title") or "Session en direct",
        "athlete_uid": athlete,
        "workout": {"title": workout.get("title"), "steps": workout.get("steps") or []} if workout else None,
    }


@router.post("/public/live/{token}/token")
async def public_viewer_token(token: str):
    """Jeton LiveKit d'un visiteur : invisible, reçoit seulement, ne publie rien."""
    from livekit import api as lkapi

    room, _ = await _live_room(token)
    jwt = (
        lkapi.AccessToken(LK_KEY, LK_SECRET)
        .with_identity(f"{VIEWER_PREFIX}{secrets.token_hex(8)}")
        .with_metadata(json.dumps({"role": "viewer"}))
        .with_ttl(timedelta(minutes=10))
        .with_grants(
            lkapi.VideoGrants(
                room_join=True,
                room=room["room_name"],
                can_publish=False,
                can_publish_data=False,
                can_subscribe=True,
                hidden=True,
            )
        )
        .to_jwt()
    )
    return {"url": LK_PUB_URL, "token": jwt}


@router.get("/public/live/{token}/telemetry")
async def public_telemetry(token: str, after: float = Query(0, ge=0)):
    """Mesures du sportif depuis le début de la session, puis les nouvelles (`after` = dernier server_ts reçu)."""
    room, athlete = await _live_room(token)
    docs = await db_mod.col.find(
        {
            "room_name": room["room_name"],
            "participant": {"$in": [athlete, f"{athlete}:web"]},
            "server_ts": {"$gt": after},
        },
        {"_id": 0},
    ).sort("server_ts", 1).to_list(length=20_000)
    out = []
    for d in docs:
        t = d.get("telemetry") or {}
        gps = t.get("gps") if isinstance(t.get("gps"), dict) else {}

        def pick(key: str, source: dict = t):
            return d[key] if d.get(key) is not None else source.get(key)

        out.append({
            "server_ts": d["server_ts"],
            "speed": pick("speed"),
            "heart_rate": pick("heart_rate"),
            "cadence": pick("cadence"),
            "altitude": pick("altitude", gps),
            "lat": pick("lat", gps),
            "lng": pick("lng", gps),
        })
    return out
