"""Routes d'enregistrement Egress (mobile, opérateur et webhook LiveKit)."""
import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
import os
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request

from auth_firebase import (
    Account,
    can_control_recording,
    can_record_participant,
    current_account,
    identity_uid,
)
from core_config import (
    LK_KEY,
    LK_SECRET,
    LK_URL,
    MINIO_AK,
    MINIO_EP,
    MINIO_PUBLIC_URL,
    MINIO_SK,
    REC_BUCKET,
    egress_status,
    get_authorized_room,
    get_max_recording_seconds,
    livekit_timestamp_iso,
    require_manual_recording_mode,
    sign_recording_files,
)
import db as db_mod

log = logging.getLogger(__name__)
router = APIRouter(tags=["recordings"])


ACTIVE_STATUSES = ["starting", "recording", "EGRESS_STARTING", "EGRESS_ACTIVE", "EGRESS_ENDING"]
TERMINAL_STATUSES = ["completed", "failed", "stopped", "EGRESS_COMPLETE", "EGRESS_FAILED", "EGRESS_ABORTED"]


def _lock_key(identity: str) -> str:
    """Nom de champ MongoDB sûr pour verrouiller l'enregistrement d'un participant."""
    return "recording_locks." + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:16]


# Page que l'enregistreur ouvre pour filmer sportif et coach côte à côte (réseau Docker interne).
EGRESS_TEMPLATE_URL = os.environ.get("EGRESS_TEMPLATE_URL", "http://backoffice/egress-template")
# Délai laissé au sportif pour accepter (le portail abandonne au bout de 60 s).
DUO_REQUEST_TTL_S = 90


async def _pending_duo_coach(lk, room: dict, identity: str) -> str | None:
    """Le coach qui a demandé à être filmé avec ce sportif, si sa caméra diffuse bien."""
    from livekit import api as lkapi
    from livekit.protocol import models as proto_models

    request = (room.get("duo_requests") or {}).get(identity_uid(identity))
    if not request or request["expires_at"] < time.time():
        return None
    coach = request["coach_identity"]
    try:
        info = await lk.room.get_participant(
            lkapi.RoomParticipantIdentity(room=room["room_name"], identity=coach)
        )
    except Exception:
        log.warning("Coach %s absent : le sportif est filmé seul.", coach, exc_info=True)
        return None
    has_camera = any(t.type == proto_models.TrackType.VIDEO and not t.muted for t in info.tracks)
    return coach if has_camera else None


async def _authorize_participant_recording(
    room_name: str, account: Account, identity: str, *, starting: bool = False
) -> dict:
    room = await get_authorized_room(room_name, account, require_control=False)
    if not can_record_participant(account, room, identity, starting=starting):
        raise HTTPException(
            status_code=403,
            detail=(
                "Seule la personne filmée peut démarrer son enregistrement."
                if starting
                else "Vous ne pouvez pas arrêter cet enregistrement."
            ),
        )
    allowed = set(room.get("participant_uids") or []) | {room.get("owner_uid")}
    if identity_uid(identity) not in allowed:
        raise HTTPException(status_code=422, detail="Ce participant ne fait pas partie de la session.")
    return room


@router.post("/mobile/rooms/{room_name}/recording/duo")
async def request_duo_recording(
    room_name: str,
    athlete: str,
    coach: str,
    account: Account = Depends(current_account),
):
    """Le coach veut figurer sur la vidéo qu'il demande : retenu jusqu'à l'accord du sportif."""
    room = await get_authorized_room(room_name, account, require_control=False)
    if not can_control_recording(account, room) or identity_uid(coach) != account.uid:
        raise HTTPException(status_code=403, detail="Réservé au coach.")
    uid = identity_uid(athlete)
    if uid not in (room.get("participant_uids") or []) or uid == account.uid:
        raise HTTPException(status_code=422, detail="Ce sportif ne fait pas partie de la session.")
    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {"$set": {f"duo_requests.{uid}": {"coach_identity": coach, "expires_at": time.time() + DUO_REQUEST_TTL_S}}},
    )
    return {"ok": True}


@router.delete("/mobile/rooms/{room_name}/recording/duo")
async def cancel_duo_recording(room_name: str, athlete: str, account: Account = Depends(current_account)):
    room = await get_authorized_room(room_name, account, require_control=False)
    if not can_control_recording(account, room):
        raise HTTPException(status_code=403, detail="Réservé au coach.")
    await db_mod.rooms.update_one({"room_name": room_name}, {"$unset": {f"duo_requests.{identity_uid(athlete)}": ""}})
    return {"ok": True}


@router.post("/mobile/rooms/{room_name}/recording/start")
async def mobile_start_recording(
    room_name: str,
    participant: str,
    account: Account = Depends(current_account),
):
    """Démarre l'enregistrement de la caméra et du micro d'un participant (identité LiveKit).

    Si son coach a demandé à y figurer, une seule vidéo les montre côte à côte.
    """
    from livekit import api as lkapi
    from livekit.protocol import egress as proto_egress

    require_manual_recording_mode()
    identity = participant.strip()
    if not identity:
        raise HTTPException(status_code=422, detail="Le participant à enregistrer est requis.")
    room = await _authorize_participant_recording(room_name, account, identity, starting=True)
    max_duration_s = await get_max_recording_seconds(room)

    request_id = uuid.uuid4().hex
    requested_at = datetime.now(UTC)
    lock = _lock_key(identity)
    reservation = await db_mod.rooms.update_one(
        {
            "room_name": room_name,
            "finished": {"$ne": True},
            "$or": [
                {lock: {"$exists": False}},
                {f"{lock}.requested_at": {"$lt": requested_at - timedelta(seconds=max_duration_s + 600)}},
            ],
        },
        {"$set": {lock: {"request_id": request_id, "requested_at": requested_at}}},
    )
    if reservation.modified_count != 1:
        raise HTTPException(
            status_code=409,
            detail="Un enregistrement est déjà en cours pour ce participant.",
        )

    timestamp = requested_at.strftime("%Y%m%d_%H%M%S")
    safe_identity = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:10]
    lk = None
    egress_id = None
    try:
        lk = lkapi.LiveKitAPI(LK_URL, LK_KEY, LK_SECRET)
        outputs = [
            proto_egress.EncodedFileOutput(
                file_type=1,
                filepath=f"{room_name}/{safe_identity}/{timestamp}/recording",
                s3=proto_egress.S3Upload(
                    access_key=MINIO_AK,
                    secret=MINIO_SK,
                    bucket=REC_BUCKET,
                    endpoint=MINIO_EP,
                    region="us-east-1",
                    force_path_style=True,
                ),
            )
        ]
        encoding = proto_egress.EncodingOptions(
            width=1280,
            height=720,
            depth=24,
            framerate=24,
            audio_codec=2,
            audio_bitrate=128,
            audio_frequency=44100,
            video_codec=1,
            video_bitrate=2500,
            key_frame_interval=4,
        )
        coach = await _pending_duo_coach(lk, room, identity)
        if coach:
            info = await lk.egress.start_room_composite_egress(
                proto_egress.RoomCompositeEgressRequest(
                    room_name=room_name,
                    custom_base_url=EGRESS_TEMPLATE_URL,
                    layout=f"duo|{identity}|{coach}",
                    file_outputs=outputs,
                    advanced=encoding,
                )
            )
        else:
            info = await lk.egress.start_participant_egress(
                proto_egress.ParticipantEgressRequest(
                    room_name=room_name,
                    identity=identity,
                    screen_share=False,
                    file_outputs=outputs,
                    advanced=encoding,
                )
            )
        egress_id = info.egress_id
        status = egress_status(info.status)
        stop_deadline_at = datetime.now(UTC) + timedelta(seconds=max_duration_s)
        await db_mod.recs.update_one(
            {"egress_id": info.egress_id},
            {
                "$set": {
                    "room_name": room_name,
                    "participant_identity": identity,
                    "participant_uid": identity_uid(identity),
                    "requested_by": account.uid,
                    "source": "participant",
                    "requested_at": requested_at.isoformat(),
                    "stop_deadline_at": stop_deadline_at,
                    "max_duration_seconds": max_duration_s,
                    **({"with_coach_identity": coach} if coach else {}),
                },
                "$setOnInsert": {"egress_id": info.egress_id, "status": status, "files": []},
            },
            upsert=True,
        )
        await db_mod.rooms.update_one(
            {"room_name": room_name, f"{lock}.request_id": request_id},
            {"$set": {f"{lock}.egress_id": info.egress_id}},
        )
        await db_mod.rooms.update_one(
            {"room_name": room_name}, {"$unset": {f"duo_requests.{identity_uid(identity)}": ""}}
        )
        return {
            "room_name": room_name,
            "participant": identity,
            "egress_id": info.egress_id,
            "status": status,
            "max_duration_seconds": max_duration_s,
            "stop_deadline_at": stop_deadline_at,
        }
    except Exception as error:
        if egress_id and lk:
            try:
                await lk.egress.stop_egress(proto_egress.StopEgressRequest(egress_id=egress_id))
            except Exception:
                log.exception("Failed to roll back Egress %s after persistence error", egress_id)
        await db_mod.rooms.update_one(
            {"room_name": room_name, f"{lock}.request_id": request_id},
            {"$unset": {lock: ""}},
        )
        log.exception("Egress start failed for %s in room %s", identity, room_name)
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(
            status_code=502,
            detail="LiveKit n'a pas pu démarrer l'enregistrement (la caméra est-elle active ?).",
        ) from error
    finally:
        if lk:
            await lk.aclose()


@router.post("/mobile/rooms/{room_name}/recording/stop")
async def mobile_stop_recording(
    room_name: str,
    participant: str,
    account: Account = Depends(current_account),
):
    """Arrête l'enregistrement d'un participant."""
    from livekit import api as lkapi
    from livekit.protocol import egress as proto_egress

    require_manual_recording_mode()
    identity = participant.strip()
    await _authorize_participant_recording(room_name, account, identity)

    recording = await db_mod.recs.find_one(
        {
            "room_name": room_name,
            "participant_identity": identity,
            "status": {"$nin": TERMINAL_STATUSES},
        },
        {"_id": 0, "egress_id": 1, "mobile_stop_requested_at": 1},
        sort=[("requested_at", -1)],
    )
    if not recording:
        raise HTTPException(status_code=409, detail="Aucun enregistrement actif pour ce participant.")
    if recording.get("mobile_stop_requested_at"):
        raise HTTPException(status_code=409, detail="L'enregistrement est déjà en cours d'arrêt.")
    egress_id = recording["egress_id"]

    lk = None
    try:
        await db_mod.recs.update_one(
            {"egress_id": egress_id},
            {"$set": {"mobile_stop_requested_at": datetime.now(UTC), "stop_reason": "participant"}},
        )
        lk = lkapi.LiveKitAPI(LK_URL, LK_KEY, LK_SECRET)
        info = await lk.egress.stop_egress(proto_egress.StopEgressRequest(egress_id=egress_id))
        return {
            "room_name": room_name,
            "participant": identity,
            "egress_id": info.egress_id,
            "status": egress_status(info.status),
        }
    except Exception as error:
        await db_mod.recs.update_one(
            {"egress_id": egress_id},
            {"$unset": {"mobile_stop_requested_at": "", "stop_reason": ""}},
        )
        log.exception("Egress stop failed for %s in room %s", identity, room_name)
        raise HTTPException(status_code=502, detail="LiveKit n'a pas pu arrêter l'enregistrement.") from error
    finally:
        if lk:
            await lk.aclose()


@router.get("/mobile/rooms/{room_name}/recordings")
async def room_recordings_status(room_name: str, account: Account = Depends(current_account)):
    """État des enregistrements d'une room, un par participant (le plus récent) ; un athlète ne voit que le sien."""
    room = await get_authorized_room(room_name, account, allow_finished=True, require_control=False)
    staff = can_control_recording(account, room)
    docs = await db_mod.recs.find(
        {"room_name": room_name, "participant_identity": {"$exists": True}}, {"_id": 0}
    ).sort("requested_at", -1).to_list(length=200)
    latest: dict[str, dict] = {}
    for d in docs:
        ident = d["participant_identity"]
        if not staff and identity_uid(ident) != account.uid:
            continue
        latest.setdefault(ident, d)
    out = []
    for d in latest.values():
        sign_recording_files(d)
        for k in ("stop_deadline_at", "mobile_stop_requested_at", "duration_stop_retry_after"):
            if isinstance(d.get(k), datetime):
                d[k] = d[k].isoformat()
        out.append(d)
    return {"room_name": room_name, "recordings": out}


@router.post("/webhook/livekit")
async def livekit_webhook(request: Request):
    from livekit import api as lkapi

    raw_body = await request.body()
    auth_header = request.headers.get("authorization")
    if not auth_header:
        raise HTTPException(
            status_code=401, detail="Missing LiveKit webhook authorization."
        )
    try:
        receiver = lkapi.WebhookReceiver(lkapi.TokenVerifier(LK_KEY, LK_SECRET))
        await asyncio.to_thread(
            receiver.receive, raw_body.decode("utf-8"), auth_header
        )
        body = json.loads(raw_body)
    except Exception as error:
        log.warning("Rejected invalid LiveKit webhook: %s", error)
        raise HTTPException(
            status_code=401, detail="Invalid LiveKit webhook signature."
        ) from error

    r = getattr(request.app.state, "redis", None)
    event = body.get("event", "")
    egress_info = body.get("egressInfo", {})
    if not egress_info:
        return {"ok": True}
    egress_id = egress_info.get("egressId", "")
    room_name = egress_info.get("roomName", "")
    if event == "egress_started":
        await db_mod.recs.update_one(
            {"egress_id": egress_id},
            {
                "$set": {
                    "egress_id": egress_id,
                    "room_name": room_name,
                    "status": "recording",
                    "started_at": livekit_timestamp_iso(egress_info.get("startedAt")),
                    "files": [],
                }
            },
            upsert=True,
        )
        if r:
            await r.publish(
                "egress:events",
                json.dumps(
                    {"event": "started", "egress_id": egress_id, "room": room_name}
                ),
            )
    elif event == "egress_ended":
        file_results = egress_info.get("fileResults") or []
        files = []
        for f in file_results:
            fname = f.get("filename", "")
            try:
                fsize = int(f.get("size", 0) or 0)
            except (TypeError, ValueError):
                fsize = 0
            raw_dur = f.get("duration", 0) or 0
            try:
                dur_s = float(raw_dur)
                if dur_s > 100_000_000:
                    dur_s = round(dur_s / 1_000_000_000, 2)
            except (TypeError, ValueError):
                dur_s = 0.0
            furl = f"{MINIO_PUBLIC_URL}/{REC_BUCKET}/{str(fname).lstrip('/')}"
            files.append(
                {
                    "filename": fname,
                    "size": fsize,
                    "size_bytes": fsize,
                    "size_mb": round(fsize / (1024 * 1024), 2),
                    "duration": dur_s,
                    "duration_s": dur_s,
                    "url": furl,
                    "minio_url": furl,
                }
            )
        duration_s = max((f["duration_s"] for f in files), default=None)
        error = egress_info.get("error", "")
        update = {
            "status": "failed" if error else "completed",
            "ended_at": livekit_timestamp_iso(egress_info.get("endedAt")),
            "duration_s": duration_s,
            "files": files,
            "error": error or None,
        }
        if file_results:
            update["video_started_at"] = livekit_timestamp_iso(
                file_results[0].get("startedAt")
            )
            update["video_ended_at"] = livekit_timestamp_iso(
                file_results[0].get("endedAt")
            )
        await db_mod.recs.update_one({"egress_id": egress_id}, {"$set": update}, upsert=True)
        rec = await db_mod.recs.find_one(
            {"egress_id": egress_id}, {"participant_identity": 1}
        )
        if rec and rec.get("participant_identity"):
            lock = _lock_key(rec["participant_identity"])
            await db_mod.rooms.update_one({"room_name": room_name}, {"$unset": {lock: ""}})
        if r:
            await r.publish(
                "egress:events",
                json.dumps(
                    {
                        "event": "ended",
                        "egress_id": egress_id,
                        "status": "failed" if error else "completed",
                        "files": files,
                    }
                ),
            )
    elif event == "egress_updated":
        status = egress_info.get("status", "")
        await db_mod.recs.update_one(
            {"egress_id": egress_id},
            {"$set": {"status": status, "updated_at": datetime.now(UTC).isoformat()}},
            upsert=True,
        )
    return {"ok": True}
