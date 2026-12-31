"""Route /token : génération de JWT LiveKit pour les participants d'un convoi Waykoo."""
from datetime import UTC, datetime, timedelta
import json
import logging

from fastapi import APIRouter, Depends, HTTPException

from auth_firebase import Account, can_join_room, current_account
from core_config import LK_KEY, LK_PUB_URL, LK_SECRET
import db as db_mod
from routers.live_rooms import _parse_utc_dt, is_room_joinable

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-livekit-token"])


@router.post("/token")
async def generate_token(body: dict, account: Account = Depends(current_account)):
    from livekit import api as lkapi

    room = body.get("room")
    if not isinstance(room, str) or not room.strip() or len(room) > 128:
        raise HTTPException(status_code=422, detail="A valid room is required.")
    room = room.strip()
    room_doc = await db_mod.rooms.find_one({"room_name": room}, {"_id": 0})
    if not room_doc or room_doc.get("finished"):
        raise HTTPException(status_code=404, detail="Convoy room not found.")

    joinable, reason = is_room_joinable(room_doc)
    if not joinable:
        raise HTTPException(status_code=410, detail=reason or "Salon expiré.")

    if not can_join_room(account, room_doc):
        raise HTTPException(
            status_code=403,
            detail="Vous n'êtes pas autorisé à rejoindre ce salon.",
        )

    now = datetime.now(UTC)
    end_dt = _parse_utc_dt(room_doc.get("scheduled_end_at"))
    if end_dt and end_dt > now:
        ttl_s = max(600, int((end_dt - now).total_seconds()) + 1800)
    else:
        ttl_s = max(600, int(room_doc.get("duration_s") or 8 * 3600))

    uid = account.uid
    is_leader = uid == room_doc.get("owner_uid")
    v_map = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    v_entry = v_map.get(uid) if isinstance(v_map.get(uid), dict) else {}
    requested_role = str(body.get("role") or "").strip().lower()
    entry_role = str(v_entry.get("role") or "").strip().lower()
    if is_leader:
        lk_role = "leader"
    elif entry_role == "observer" or requested_role == "observer":
        lk_role = "observer"
    else:
        lk_role = "member"
    is_observer = lk_role == "observer"
    vehicle_name = v_entry.get("vehicle_name") or account.vehicle_name

    from routers.billing import can_publish_spotter_video

    allow_video = (not is_observer) and await can_publish_spotter_video(
        uid,
        room_doc.get("owner_uid"),
    )
    publish_sources = (
        []
        if is_observer
        else (["microphone", "camera"] if allow_video else ["microphone"])
    )

    identity = f"{uid}:web" if body.get("client") == "web" else uid
    try:
        token = (
            lkapi.AccessToken(LK_KEY, LK_SECRET)
            .with_identity(identity)
            .with_name(account.display_name)
            .with_metadata(
                json.dumps(
                    {
                        "role": lk_role,
                        "mode": "convoy",
                        "vehicle_name": vehicle_name,
                        "access_code": room_doc.get("access_code") or "",
                    }
                )
            )
            .with_ttl(timedelta(seconds=ttl_s))
            .with_grants(
                lkapi.VideoGrants(
                    room_join=True,
                    room=room,
                    can_publish=not is_observer,
                    can_publish_data=not is_observer,
                    can_publish_sources=publish_sources,
                    can_subscribe=True,
                )
            )
            .to_jwt()
        )
        return {"token": token, "room": room, "identity": identity, "url": LK_PUB_URL}
    except Exception as error:
        log.exception("Failed to issue LiveKit token for Waykoo user %s", uid)
        raise HTTPException(
            status_code=502, detail="Unable to issue a LiveKit token."
        ) from error
