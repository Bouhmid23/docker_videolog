"""Routes publiques Live Track Waykoo : API JSON sans données privées + page Web temps réel (/live/{token})."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
import os
from pathlib import Path
import re
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from auth_firebase import clean_vehicle_name
import db as db_mod
from rate_limit import enforce_rate_limit, get_client_ip
from routers.convoy_rooms import (
    _compute_route_distance_km,
    _ensure_created_at_iso,
    _is_convoy_finished,
    _normalize_cohesion_profile,
    _reconcile_convoy_lifecycle,
    _safe_human_name,
    _sanitize_alert_text,
    _to_iso_utc,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-live-track"])

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{12,64}$")
_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_WEB_TEMPLATE_PATH = _WEB_DIR / "live_track.html"
_WEB_LOGO_PATH = _WEB_DIR / "waykoo-logo.png"


def _public_live_rate_limit() -> int:
    try:
        return int(os.environ.get("RATE_LIMIT_PUBLIC_LIVE_PER_MIN", "60"))
    except (TypeError, ValueError):
        return 60


def _live_track_post_end_ttl_hours() -> float:
    try:
        return max(0.0, float(os.environ.get("LIVE_TRACK_POST_END_TTL_HOURS", "24")))
    except (TypeError, ValueError):
        return 24.0


def _parse_utc_dt(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


def _to_unix_seconds(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, datetime):
        dt = raw if raw.tzinfo else raw.replace(tzinfo=UTC)
        return int(dt.timestamp())
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val <= 0:
            return None
        if val > 1e11:
            val /= 1000.0
        return int(val)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return int(dt.timestamp())
        except ValueError:
            return None
    return None


def _opt_float(val: Any, digits: int | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if not isinstance(val, (int, float)):
        return None
    f = float(val)
    return round(f, digits) if digits is not None else f


@router.get("/v1/convoy/public/live/{token}")
@router.get("/convoy/public/live/{token}", include_in_schema=False)
async def get_public_live_convoy(token: str, request: Request):
    """Retourne un instantané temps réel public d'un convoi (zéro donnée privée / identifiant technique)."""
    await enforce_rate_limit(
        request,
        "public_live",
        get_client_ip(request),
        _public_live_rate_limit(),
    )

    clean_token = (token or "").strip()
    if not _TOKEN_RE.match(clean_token):
        raise HTTPException(status_code=404, detail="Lien de suivi introuvable ou expiré.")

    room_doc = await db_mod.rooms.find_one(
        {"live_share_token": clean_token},
        {"_id": 0},
    )
    if not room_doc:
        raise HTTPException(status_code=404, detail="Lien de suivi introuvable ou expiré.")

    room_doc = await _reconcile_convoy_lifecycle(room_doc)
    room_name = str(room_doc.get("room_name") or "")
    finished = _is_convoy_finished(room_doc)
    created_at_iso = _ensure_created_at_iso(room_doc)
    ended_at_iso = _to_iso_utc(room_doc.get("ended_at"))
    cohesion_profile = _normalize_cohesion_profile(room_doc.get("cohesion_profile"))

    # Expiration automatique du lien public Live Track (24 h après clôture par défaut)
    expires_at_iso: str | None = None
    if finished:
        ttl_hours = _live_track_post_end_ttl_hours()
        ended_dt = _parse_utc_dt(room_doc.get("ended_at")) or _parse_utc_dt(room_doc.get("updated_at"))
        if ttl_hours > 0 and ended_dt is not None:
            exp_dt = ended_dt + timedelta(hours=ttl_hours)
            expires_at_iso = exp_dt.isoformat().replace("+00:00", "Z")
            if datetime.now(UTC) > exp_dt:
                raise HTTPException(
                    status_code=410,
                    detail="Ce lien de suivi public a expiré (convoi clôturé depuis plus de 24 h).",
                )

    # Tracé planifié nettoyé (sans méta privées)
    raw_route = room_doc.get("planned_route") if isinstance(room_doc.get("planned_route"), list) else []
    planned_route: list[dict[str, Any]] = []
    for idx, wp in enumerate(raw_route, start=1):
        if not isinstance(wp, dict):
            continue
        lat = _opt_float(wp.get("lat"), 6)
        lng = _opt_float(wp.get("lng"), 6)
        if lat is None or lng is None:
            continue
        planned_route.append(
            {
                "name": str(wp.get("name") or f"Étape {idx}").strip()[:80],
                "lat": lat,
                "lng": lng,
                "order": int(wp.get("order") or idx),
                "is_substep": bool(wp.get("is_substep", False)),
            }
        )

    planned_distance_km = float(
        room_doc.get("planned_distance_km")
        or _compute_route_distance_km(planned_route)
    )

    # Repères tactiques publics (aucun created_by_uid / created_by_name technique)
    raw_pins = room_doc.get("pinpoints") if isinstance(room_doc.get("pinpoints"), list) else []
    pinpoints: list[dict[str, Any]] = []
    for pin in raw_pins:
        if not isinstance(pin, dict):
            continue
        lat = _opt_float(pin.get("lat"), 6)
        lng = _opt_float(pin.get("lng"), 6)
        if lat is None or lng is None:
            continue
        pinpoints.append(
            {
                "kind": str(pin.get("kind") or "info").strip().lower(),
                "label": str(pin.get("label") or "Repère").strip()[:80],
                "lat": lat,
                "lng": lng,
            }
        )

    # Dernières positions GPS par participant
    latest_by_uid: dict[str, dict[str, Any]] = {}
    if room_name:
        pipeline = [
            {"$match": {"room_name": room_name}},
            {"$sort": {"capture_ts": -1, "ts": -1}},
            {
                "$group": {
                    "_id": "$participant",
                    "doc": {"$first": "$$ROOT"},
                }
            },
        ]
        async for entry in db_mod.col.aggregate(pipeline):
            raw_p = str(entry.get("_id") or "")
            base_uid = raw_p.split(":", 1)[0]
            doc = entry.get("doc") or {}
            tele = doc.get("telemetry") if isinstance(doc.get("telemetry"), dict) else {}
            gps = tele.get("gps") if isinstance(tele.get("gps"), dict) else {}
            latest_by_uid[base_uid] = {
                "lat": _opt_float(gps.get("lat"), 6),
                "lng": _opt_float(gps.get("lng"), 6),
                "speed_kmh": _opt_float(tele.get("speed"), 1),
                "bearing_deg": _opt_float(
                    gps.get("bearing") if gps.get("bearing") is not None else tele.get("bearing"),
                    1,
                ),
                "altitude_m": _opt_float(gps.get("altitude"), 1),
                "sos": bool(tele.get("sos")),
                "updated_at": _to_unix_seconds(
                    doc.get("capture_ts") or doc.get("ts") or doc.get("inserted_at")
                ),
            }

    owner_uid = str(room_doc.get("owner_uid") or "")
    vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    hist_vmap = (
        room_doc.get("history_vehicle_map")
        if isinstance(room_doc.get("history_vehicle_map"), dict)
        else {}
    )
    participant_uids = list(
        (room_doc.get("history_participant_uids") if finished else None)
        or room_doc.get("participant_uids")
        or []
    )
    connected_raw = list(room_doc.get("participants") or [])
    connected_uids = (
        set()
        if finished
        else {
            (
                str(p.get("identity") or "")
                if isinstance(p, dict)
                else str(p or "")
            ).split(":", 1)[0]
            for p in connected_raw
            if isinstance(p, (dict, str)) and p
        }
    )

    now_sec = int(time.time())
    vehicles: list[dict[str, Any]] = []
    active_sos_count = 0

    for idx, uid in enumerate(participant_uids, start=1):
        uid_str = str(uid or "").strip()
        if not uid_str:
            continue
        v_info = vmap.get(uid_str) if isinstance(vmap.get(uid_str), dict) else {}
        if not v_info and isinstance(hist_vmap.get(uid_str), dict):
            v_info = hist_vmap[uid_str]

        # Exclure les observateurs lecture seule de la flotte affichée
        role = str(v_info.get("role") or ("leader" if uid_str == owner_uid else "member")).lower()
        if role == "observer" and uid_str != owner_uid:
            continue

        slot = f"V{idx}"
        human_name = _safe_human_name(v_info.get("name"), fallback=slot)
        vehicle_name = clean_vehicle_name(v_info.get("vehicle_name"))
        tele = latest_by_uid.get(uid_str) or {}
        updated_at = tele.get("updated_at")
        recently_active = (
            not finished
            and updated_at is not None
            and (now_sec - int(updated_at)) <= 120
        )
        connected = (not finished) and ((uid_str in connected_uids) or recently_active)

        active_alert = v_info.get("active_alert") if isinstance(v_info.get("active_alert"), dict) else None
        alert_type = str((active_alert or {}).get("type") or "").strip().upper()
        has_active_alert = (not finished) and bool(active_alert) and alert_type != "CLEAR"
        is_sos = (not finished) and (has_active_alert or bool(tele.get("sos")))
        sos_message: str | None = None
        sos_source: str | None = None

        if is_sos:
            active_sos_count += 1
            if has_active_alert and active_alert:
                raw_msg = str(active_alert.get("message") or "").strip()
                sos_message = (
                    _sanitize_alert_text(raw_msg, uid=uid_str, replacement=human_name)
                    if raw_msg
                    else f"SOS — {human_name}"
                )
                sos_source = str(active_alert.get("source") or "manual").strip().lower()
            else:
                sos_message = f"SOS — {human_name}"
                sos_source = "manual"

        # Vie privée : une fois le convoi clôturé, masquer les positions GPS exactes
        # individuelles pour ne pas révéler le domicile ou lieu de stationnement final.
        if finished:
            lat = None
            lng = None
            speed_kmh = None
            bearing_deg = None
            altitude_m = None
        else:
            lat = tele.get("lat")
            lng = tele.get("lng")
            if (lat is None or lng is None) and has_active_alert and active_alert:
                lat = _opt_float(active_alert.get("lat"), 6)
                lng = _opt_float(active_alert.get("lng"), 6)
            speed_kmh = tele.get("speed_kmh")
            bearing_deg = tele.get("bearing_deg")
            altitude_m = tele.get("altitude_m")

        vehicles.append(
            {
                "slot": slot,
                "name": human_name,
                "vehicle_name": vehicle_name,
                "is_leader": uid_str == owner_uid,
                "connected": connected,
                "lat": lat,
                "lng": lng,
                "speed_kmh": speed_kmh,
                "bearing_deg": bearing_deg,
                "altitude_m": altitude_m,
                "is_sos": is_sos,
                "sos_message": sos_message,
                "sos_source": sos_source,
                "updated_at": updated_at,
            }
        )

    return {
        "title": str(room_doc.get("title") or "Convoi Waykoo"),
        "finished": finished,
        "positions_redacted": finished,
        "expires_at": expires_at_iso,
        "cohesion_profile": cohesion_profile,
        "created_at": created_at_iso,
        "ended_at": ended_at_iso,
        "planned_distance_km": round(planned_distance_km, 2),
        "planned_route": planned_route,
        "pinpoints": pinpoints,
        "vehicles": vehicles,
        "active_sos_count": active_sos_count,
        "server_time_ms": int(time.time() * 1000),
    }


@router.get("/live/assets/waykoo-logo.png", include_in_schema=False)
async def serve_live_track_logo():
    """Sert le logo officiel Waykoo pour la page publique Live Track."""
    if not _WEB_LOGO_PATH.is_file():
        raise HTTPException(status_code=404, detail="Logo introuvable.")
    return FileResponse(
        path=_WEB_LOGO_PATH,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/live/{token}", response_class=HTMLResponse, include_in_schema=False)
@router.get("/live", response_class=HTMLResponse, include_in_schema=False)
async def serve_live_track_page(token: str = ""):
    """Sert la page web publique temps réel Waykoo Live Track (MapLibre GL JS + Dark Tactical Glassmorphism)."""
    if not _WEB_TEMPLATE_PATH.is_file():
        raise HTTPException(status_code=503, detail="Interface Live Track indisponible.")
    html = _WEB_TEMPLATE_PATH.read_text(encoding="utf-8")
    return HTMLResponse(
        content=html,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Content-Type-Options": "nosniff",
        },
    )
