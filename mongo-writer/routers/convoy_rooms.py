"""Routes /v1/convoy/* : authentification rapide, salons par code d'accès unique, suivi GPS et bascule LoRa Mesh."""
import base64
import binascii
from datetime import UTC, datetime, timedelta
import hashlib
from html import escape as xml_escape
import json
import logging
import math
import os
import re
import secrets
import time
from typing import Any
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from pymongo import UpdateOne

from auth_firebase import (
    Account,
    bearer_scheme,
    can_join_room,
    clean_vehicle_name,
    current_account,
    get_next_token_version,
    issue_waykoo_guest_token,
    issue_waykoo_room_qr_token,
    revoke_account_tokens,
    verify_google_or_firebase_id_token,
    verify_waykoo_guest_token,
    verify_waykoo_room_qr_token,
)
from core_config import LK_KEY, LK_PUB_URL, LK_SECRET, LK_URL
import db as db_mod
from idempotency import (
    extract_idempotency_key,
    get_idempotent_replay,
    save_idempotent_response,
)
from push_fcm import notify_convoy_participants
from rate_limit import enforce_rate_limit, get_client_ip
from routers.live_rooms import is_room_joinable

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-convoy"])

ACCESS_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ACCESS_CODE_LENGTH = 6
DEFAULT_CONVOY_DURATION_S = 8 * 3600  # 8 heures par défaut pour une expédition
MAX_CONVOY_DURATION_S = 30 * 86400  # Jusqu'à 30 jours pour un raid multi-étapes
JOIN_RATE_LIMIT_WINDOW_S = 60.0
JOIN_RATE_LIMIT_MAX_FAILURES = 8
_join_failures: dict[str, list[float]] = {}


def _rate_limit_int(env_name: str, default: int) -> int:
    try:
        return int(os.environ.get(env_name, str(default)))
    except (TypeError, ValueError):
        return default


ALLOWED_COHESION_PROFILES = ("urban", "touring", "raid")
DEFAULT_COHESION_PROFILE = "raid"
ALLOWED_SOS_SOURCES = ("manual", "auto_crash", "inactivity")
MAX_PINPOINT_PHOTO_BYTES = 150 * 1024  # 150 Ko max après décodage
MAX_PINPOINT_PHOTO_B64_CHARS = 260_000
JPEG_SOI_MAGIC = b"\xff\xd8\xff"


def _decode_and_validate_pinpoint_jpeg(raw_b64: Any) -> tuple[bytes, str] | None:
    """Valide un champ optionnel `photo_base64` (JPEG `FF D8 FF`, <= 150 Ko décodé) et renvoie `(bytes, base64_canonique)`."""
    if raw_b64 is None:
        return None
    if not isinstance(raw_b64, str):
        raise HTTPException(
            status_code=422,
            detail="photo_base64 doit être une chaîne Base64.",
        )
    cleaned = raw_b64.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_PINPOINT_PHOTO_B64_CHARS:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 dépasse la taille maximale autorisée de 150 Ko après décodage.",
        )
    if cleaned[:5].lower() == "data:":
        cleaned = re.sub(r"^data:[^;]+;base64,", "", cleaned, count=1, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", "", cleaned)
    if not cleaned:
        return None

    # Tolérer les variantes Base64 URL-safe tout en ré-encodant en RFC 4648 standard
    std_b64 = cleaned.replace("-", "+").replace("_", "/")
    rem = len(std_b64) % 4
    if rem == 1:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 invalide (encodage Base64 corrompu).",
        )
    if rem:
        std_b64 += "=" * (4 - rem)

    try:
        raw_bytes = base64.b64decode(std_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 invalide (encodage Base64 corrompu).",
        ) from exc

    if len(raw_bytes) > MAX_PINPOINT_PHOTO_BYTES:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 dépasse la taille maximale autorisée de 150 Ko après décodage.",
        )
    if len(raw_bytes) < 4 or not raw_bytes.startswith(JPEG_SOI_MAGIC):
        raise HTTPException(
            status_code=422,
            detail="photo_base64 doit être une image JPEG valide (en-tête FF D8 FF requis).",
        )

    canonical_b64 = base64.b64encode(raw_bytes).decode("ascii")
    return raw_bytes, canonical_b64


def _build_pinpoint_photo_url(
    room_name: str,
    pin_id: str,
    request: Request | None = None,
) -> str:
    path = f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg"
    public_base = str(os.environ.get("WAYKOO_PUBLIC_API_URL") or "").strip().rstrip("/")
    if public_base:
        return f"{public_base}{path}"
    if request is not None:
        fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip()
        fwd_host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or ""
        ).split(",", 1)[0].strip()
        if fwd_proto and fwd_host:
            return f"{fwd_proto}://{fwd_host}{path}"
        base = str(request.base_url).rstrip("/")
        if base:
            return f"{base}{path}"
    return path


def _serialize_pinpoint_dto(
    pin: dict[str, Any],
    *,
    room_name: str,
    photo_b64: str = "",
    request: Request | None = None,
) -> dict[str, Any]:
    out = {k: v for k, v in pin.items() if k != "has_photo"}
    pin_id = str(out.get("id") or "").strip()
    resolved_b64 = str(photo_b64 or out.get("photo_base64") or "").strip()
    raw_url = str(out.get("photo_url") or "").strip()
    has_photo = bool(resolved_b64 or raw_url or pin.get("has_photo"))
    if has_photo and not raw_url and room_name and pin_id:
        raw_url = _build_pinpoint_photo_url(room_name, pin_id, request)
    out["photo_url"] = raw_url if has_photo else ""
    out["photo_base64"] = resolved_b64
    return out


async def _hydrate_room_pinpoints(
    room_doc: dict[str, Any],
    request: Request | None = None,
) -> list[dict[str, Any]]:
    """Hydrate les repères tactiques d'un salon avec `photo_base64` et `photo_url` pour TacticalPinpointDto."""
    raw_pins = room_doc.get("pinpoints")
    if not isinstance(raw_pins, list) or not raw_pins:
        return []
    room_name = str(room_doc.get("room_name") or "").strip()
    media_by_pin_id: dict[str, str] = {}
    if room_name:
        media_docs = await db_mod.pinpoint_media.find(
            {"room_name": room_name},
            {"_id": 0, "pin_id": 1, "photo_base64": 1},
        ).to_list(length=200)
        for m in media_docs:
            if isinstance(m, dict) and m.get("pin_id") and m.get("photo_base64"):
                media_by_pin_id[str(m["pin_id"])] = str(m["photo_base64"])

    hydrated: list[dict[str, Any]] = []
    for p in raw_pins:
        if not isinstance(p, dict):
            continue
        pin_id = str(p.get("id") or "").strip()
        hydrated.append(
            _serialize_pinpoint_dto(
                p,
                room_name=room_name,
                photo_b64=media_by_pin_id.get(pin_id, ""),
                request=request,
            )
        )
    return hydrated
QUICK_PING_PRESETS: dict[str, tuple[str, bool]] = {
    "all_ok": ("Tout va bien, prêt à rouler.", False),
    "pause_5": ("Demande une courte pause (5 min).", False),
    "obstacle_slow": ("Zone cassante / obstacle devant, ralentissez.", True),
    "sand_strap": ("Enlisé dans le sable, besoin d'un coup de sangle.", True),
    "fuel_check": ("Demande un point carburant / autonomie.", False),
    "regroup": ("Regroupons le convoi à vue.", False),
}
_TECHNICAL_ID_RE = re.compile(
    r"(?:\b(?:google|apple|guest|firebase|deleted)_[A-Za-z0-9_.-]{3,}\b|\b\d{6}\.[0-9a-f]{16,40}\.\d{4}\b)",
    re.IGNORECASE,
)
_APPLE_RAW_SUB_RE = re.compile(r"^\d{6}\.[0-9a-f]{16,40}\.\d{4}$", re.IGNORECASE)


def _live_track_base_url() -> str:
    raw = os.environ.get("WAYKOO_LIVE_TRACK_BASE_URL", "https://track.waykoo.app/live")
    cleaned = str(raw or "").strip().rstrip("/")
    return cleaned or "https://track.waykoo.app/live"


def _normalize_cohesion_profile(raw: Any, *, strict: bool = False) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return DEFAULT_COHESION_PROFILE
    val = str(raw).strip().lower()
    if val in ALLOWED_COHESION_PROFILES:
        return val
    if strict:
        raise HTTPException(
            status_code=422,
            detail="cohesion_profile invalide (valeurs autorisées : urban, touring, raid).",
        )
    return DEFAULT_COHESION_PROFILE


def _normalize_sos_source(raw: Any) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "manual"
    val = str(raw).strip().lower()
    if val in ALLOWED_SOS_SOURCES:
        return val
    raise HTTPException(
        status_code=422,
        detail="source SOS invalide (valeurs autorisées : manual, auto_crash, inactivity).",
    )


def _is_technical_identifier(value: str | None) -> bool:
    s = str(value or "").strip()
    if not s:
        return True
    lower = s.lower()
    if "@" in lower:
        return True
    if lower.startswith(("google_", "apple_", "guest_", "firebase_", "deleted_")):
        return True
    if _APPLE_RAW_SUB_RE.match(s):
        return True
    return False


def _safe_human_name(raw_name: Any, fallback: str = "Pilote") -> str:
    s = str(raw_name or "").strip()
    if not s or _is_technical_identifier(s):
        return fallback
    return s[:64]


def _resolve_pilot_human_name(account: Account, room_doc: dict[str, Any]) -> str:
    vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    v_entry = vmap.get(account.uid) if isinstance(vmap.get(account.uid), dict) else {}
    for candidate in (v_entry.get("name"), account.display_name):
        name = _safe_human_name(candidate, fallback="")
        if name:
            return name
    return "Pilote"


def _sanitize_alert_text(text: str, *, uid: str | None = None, replacement: str = "Pilote") -> str:
    cleaned = str(text or "").strip()
    if uid and len(uid) >= 5:
        cleaned = cleaned.replace(uid, replacement)
    cleaned = _TECHNICAL_ID_RE.sub(replacement, cleaned)
    return cleaned[:200]


def _sanitize_alert_doc_for_api(raw: dict[str, Any]) -> dict[str, Any]:
    item = dict(raw)
    item.pop("_id", None)
    item.pop("participant_uid", None)
    raw_participant = str(item.get("participant") or "").strip()
    if raw_participant.lower().startswith("deleted_"):
        item["participant"] = DELETED_PILOT_LABEL
    elif _is_technical_identifier(raw_participant):
        item["participant"] = "Pilote"
    if isinstance(item.get("message"), str):
        item["message"] = _sanitize_alert_text(
            item["message"],
            replacement=item["participant"] or "Pilote",
        )
    if item.get("inserted_at") is not None:
        item["inserted_at"] = _to_iso_utc(item.get("inserted_at")) or str(item.get("inserted_at"))
    return item

DESERT_4X4_CHECKLIST_PRESET: list[dict[str, str]] = [
    {"label": "Plaques de désensablage (x2 min.)", "category": "recovery"},
    {"label": "Sangle kinétique 8T + manilles souples", "category": "recovery"},
    {"label": "Compresseur d'air 12V & manomètre", "category": "mechanics"},
    {"label": "Pelle de désensablage & gants", "category": "recovery"},
    {"label": "Jerrycan d'eau potable (20L / véhicule)", "category": "water_food"},
    {"label": "Jerrycan carburant de réserve (20L)", "category": "mechanics"},
    {"label": "Trousse de premiers secours & couverture survie", "category": "safety"},
    {"label": "Boîtier LoRa Mesh Waykoo / Radio VHF chargée", "category": "navigation"},
]

DESERT_ROUTE_PRESETS: dict[str, list[dict[str, Any]]] = {
    "chott_ong_jemel": [
        {"id": "wp1", "name": "Départ Tozeur", "lat": 33.9197, "lng": 8.1335, "order": 1, "note": "Dégonflage pneus 1.2 bar"},
        {"id": "wp2", "name": "Traversée Chott El Jerid", "lat": 33.9450, "lng": 8.0420, "order": 2, "note": "Piste saline"},
        {"id": "wp3", "name": "Dunes d'Ong Jemel", "lat": 33.9942, "lng": 7.8431, "order": 3, "note": "Franchissement cordons"},
        {"id": "wp4", "name": "Bivouac Mos Espa", "lat": 33.9925, "lng": 7.8422, "order": 4, "note": "Campement coucher de soleil"},
    ],
    "douz_ksar_ghilane": [
        {"id": "wp1", "name": "Porte du Désert Douz", "lat": 33.4663, "lng": 9.0203, "order": 1, "note": "Ravitaillement complet"},
        {"id": "wp2", "name": "Dunes de Sabria", "lat": 33.3480, "lng": 8.9410, "order": 2, "note": "Zone sable mou"},
        {"id": "wp3", "name": "Montagne Tembaine", "lat": 32.8931, "lng": 9.1314, "order": 3, "note": "Étape bivouac Erg Oriental"},
        {"id": "wp4", "name": "Oasis Ksar Ghilane", "lat": 32.9822, "lng": 9.6381, "order": 4, "note": "Arrivée source chaude"},
    ],
}


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _normalize_planned_route(raw_route: Any, preset_key: Any = None) -> list[dict[str, Any]]:
    source = raw_route
    if (not isinstance(source, list) or not source) and isinstance(preset_key, str):
        source = DESERT_ROUTE_PRESETS.get(preset_key.strip().lower(), [])
    if not isinstance(source, list):
        return []
    waypoints: list[dict[str, Any]] = []
    for idx, wp in enumerate(source[:60], start=1):
        if not isinstance(wp, dict):
            continue
        lat = wp.get("lat")
        lng = wp.get("lng")
        if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
            continue
        name = str(wp.get("name") or f"Étape {idx}").strip()[:80]
        note = str(wp.get("note") or "").strip()[:160]
        wp_id = str(wp.get("id") or f"wp_{idx}_{uuid.uuid4().hex[:6]}").strip()[:32]
        waypoints.append(
            {
                "id": wp_id,
                "name": name,
                "lat": round(float(lat), 6),
                "lng": round(float(lng), 6),
                "order": idx,
                "is_substep": bool(wp.get("is_substep", False)),
                "note": note,
            }
        )
    return waypoints


def _compute_route_distance_km(waypoints: list[dict[str, Any]]) -> float:
    if len(waypoints) < 2:
        return 0.0
    total = 0.0
    for i in range(1, len(waypoints)):
        prev = waypoints[i - 1]
        curr = waypoints[i]
        total += _haversine_km(
            float(prev["lat"]),
            float(prev["lng"]),
            float(curr["lat"]),
            float(curr["lng"]),
        )
    return round(total, 2)


def _to_iso_utc(raw: Any, fallback: datetime | None = None) -> str | None:
    """Convertit un datetime, une chaîne ISO ou un epoch en ISO-8601 UTC uniforme (`...Z`)."""
    dt: datetime | None = None
    if isinstance(raw, datetime):
        dt = raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        ts_val = float(raw)
        if abs(ts_val) > 1e11:
            ts_val /= 1000.0
        try:
            dt = datetime.fromtimestamp(ts_val, UTC)
        except (OSError, OverflowError, ValueError):
            dt = None
    elif isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        try:
            if len(cleaned) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
                dt = datetime.fromisoformat(f"{cleaned}T08:00:00+00:00")
            else:
                dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            dt = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            dt = None
    if dt is None and fallback is not None:
        dt = fallback if fallback.tzinfo else fallback.replace(tzinfo=UTC)
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _extract_access_code(room_doc: dict[str, Any]) -> str:
    code = _normalize_access_code(room_doc.get("access_code"))
    if len(code) == ACCESS_CODE_LENGTH:
        return code
    room_name = str(room_doc.get("room_name") or "").strip()
    m = re.match(r"^waykoo-([a-z0-9]{6})-\d+$", room_name, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return code


def _ensure_created_at_iso(room_doc: dict[str, Any]) -> str:
    """Garantit une date `created_at` en ISO-8601 UTC toujours renseignée, même pour les anciens documents."""
    iso = _to_iso_utc(room_doc.get("created_at"))
    if iso:
        return iso
    room_name = str(room_doc.get("room_name") or "").strip()
    m = re.search(r"-(\d{9,13})$", room_name)
    if m:
        epoch_iso = _to_iso_utc(int(m.group(1)))
        if epoch_iso:
            return epoch_iso
    for key in ("start_date", "scheduled_at", "updated_at", "ended_at"):
        candidate = _to_iso_utc(room_doc.get(key))
        if candidate:
            return candidate
    return "1970-01-01T00:00:00.000Z"


def _is_convoy_finished(room_doc: dict[str, Any], now: datetime | None = None) -> bool:
    """Indique si le convoi est terminé (`finished` vrai, `ended_at` renseigné ou durée expirée sans participants connectés)."""
    if bool(room_doc.get("finished")):
        return True
    ended_at = room_doc.get("ended_at")
    if isinstance(ended_at, str) and ended_at.strip():
        return True
    if ended_at is not None and not isinstance(ended_at, str):
        return True
    joinable, _ = is_room_joinable(room_doc, now=now)
    return not joinable


async def _reconcile_convoy_lifecycle(
    room_doc: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Clôture et archive automatiquement en base tout convoi expiré ou ayant `ended_at` sans `finished=True`."""
    if not isinstance(room_doc, dict) or not room_doc.get("room_name"):
        return room_doc

    has_ended_at = (
        bool(room_doc["ended_at"].strip())
        if isinstance(room_doc.get("ended_at"), str)
        else room_doc.get("ended_at") is not None
    )
    if bool(room_doc.get("finished")) and has_ended_at:
        return room_doc

    ref = now or datetime.now(UTC)
    joinable, _ = is_room_joinable(room_doc, now=ref)
    if not bool(room_doc.get("finished")) and not has_ended_at and joinable:
        return room_doc

    room_name = str(room_doc["room_name"])
    if has_ended_at:
        ended_at_val = room_doc.get("ended_at")
        ended_reason = room_doc.get("ended_reason") or "closed"
    else:
        end_dt = _parse_iso_or_date(
            room_doc.get("end_date") or room_doc.get("scheduled_end_at"),
            ref,
        )
        ended_at_val = end_dt if end_dt <= ref else ref
        ended_reason = "expired" if not bool(room_doc.get("finished")) else (
            room_doc.get("ended_reason") or "closed"
        )

    set_fields: dict[str, Any] = {
        "finished": True,
        "ended_at": ended_at_val,
        "ended_reason": ended_reason,
        "count": 0,
        "participants": [],
        "recording": False,
        "updated_at": ref,
    }

    if not isinstance(room_doc.get("summary"), dict):
        summary, archived_tracks = await _compute_convoy_summary_and_tracks(
            room_doc,
            include_tracks=True,
            simplify_for_archive=True,
        )
        db_alerts = (
            await db_mod.alerts.find({"room_name": room_name}, {"_id": 0})
            .sort("ts", -1)
            .limit(200)
            .to_list(length=200)
        )
        merged_alerts = _merge_convoy_alerts(
            db_alerts,
            room_doc.get("alerts_history"),
            limit=200,
            keep_internal_uid=True,
        )
        summary["alerts_count"] = max(int(summary.get("alerts_count") or 0), len(merged_alerts))
        set_fields["summary"] = summary
        set_fields["alerts_history"] = merged_alerts
        if archived_tracks:
            set_fields["archived_tracks"] = archived_tracks

    await db_mod.rooms.update_one({"room_name": room_name}, {"$set": set_fields})
    from routers.clubs_roadbooks import clear_club_active_convoy_if_matching

    await clear_club_active_convoy_if_matching(room_doc)
    updated = dict(room_doc)
    updated.update(set_fields)
    return updated


async def sweep_expired_convoys(limit: int = 200) -> int:
    """Clôture et archive en tâche de fond les convois expirés ou incohérents non encore fermés."""
    cursor = db_mod.rooms.find(
        {"mode": "convoy", "finished": {"$ne": True}},
        {"_id": 0},
    ).limit(limit)
    docs = await cursor.to_list(length=limit)
    closed_count = 0
    now = datetime.now(UTC)
    for doc in docs:
        updated = await _reconcile_convoy_lifecycle(doc, now=now)
        if bool(updated.get("finished")):
            closed_count += 1
    if closed_count:
        log.info("Sweep convois expirés : %d convoi(s) clôturé(s) et archivé(s)", closed_count)
    return closed_count


def _assert_convoy_editable(room_doc: dict[str, Any]) -> None:
    """Refuse toute écriture sur un convoi déjà clôturé avec HTTP 409 `convoy_finished`."""
    if _is_convoy_finished(room_doc):
        raise HTTPException(status_code=409, detail="convoy_finished")


def _is_checklist_item_ready(item: dict[str, Any]) -> bool:
    if bool(item.get("checked")):
        return True
    checked_by = item.get("checked_by")
    if isinstance(checked_by, list):
        return any(isinstance(c, dict) and str(c.get("uid") or "").strip() for c in checked_by)
    return False


def _normalize_checklist(raw_checklist: Any, fallback_created_at: str = "") -> list[dict[str, Any]]:
    """Normalise la checklist complète pour garantir tous les champs attendus par le client mobile."""
    if not isinstance(raw_checklist, list):
        return []
    normalized: list[dict[str, Any]] = []
    for idx, raw_item in enumerate(raw_checklist):
        if not isinstance(raw_item, dict):
            continue
        raw_checkers = raw_item.get("checked_by")
        checked_by: list[dict[str, Any]] = []
        if isinstance(raw_checkers, list):
            for checker in raw_checkers:
                if not isinstance(checker, dict):
                    continue
                c_uid = str(checker.get("uid") or "").strip()
                if not c_uid:
                    continue
                checked_by.append(
                    {
                        "uid": c_uid,
                        "name": str(checker.get("name") or c_uid),
                        "photo_url": str(checker.get("photo_url") or "").strip(),
                        "checked_at": _to_iso_utc(checker.get("checked_at"))
                        or fallback_created_at
                        or "",
                    }
                )
        is_checked = bool(raw_item.get("checked")) or len(checked_by) > 0
        normalized.append(
            {
                "id": str(raw_item.get("id") or f"chk_{idx}"),
                "label": str(raw_item.get("label") or "").strip(),
                "category": str(raw_item.get("category") or "custom").strip() or "custom",
                "checked": is_checked,
                "checked_by": checked_by,
                "created_by_uid": str(raw_item.get("created_by_uid") or "").strip(),
                "created_by_name": str(raw_item.get("created_by_name") or "").strip(),
                "created_at": _to_iso_utc(raw_item.get("created_at"))
                or fallback_created_at
                or "",
            }
        )
    return normalized


def _parse_iso_or_date(raw: Any, default_dt: datetime) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        try:
            if len(cleaned) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
                dt = datetime.fromisoformat(f"{cleaned}T08:00:00+00:00")
            else:
                dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return default_dt


def _build_initial_checklist(
    raw_items: Any,
    use_default_preset: bool,
    account: Account,
    now_iso: str,
) -> list[dict[str, Any]]:
    source_list: list[dict[str, Any]] = []
    if isinstance(raw_items, list) and raw_items:
        for entry in raw_items[:50]:
            if isinstance(entry, str) and entry.strip():
                source_list.append({"label": entry.strip()[:120], "category": "custom"})
            elif isinstance(entry, dict) and str(entry.get("label") or "").strip():
                source_list.append(
                    {
                        "label": str(entry["label"]).strip()[:120],
                        "category": str(entry.get("category") or "custom").strip()[:32],
                    }
                )
    elif use_default_preset:
        source_list = list(DESERT_4X4_CHECKLIST_PRESET)

    items: list[dict[str, Any]] = []
    for entry in source_list:
        items.append(
            {
                "id": f"chk_{uuid.uuid4().hex[:8]}",
                "label": entry["label"],
                "category": entry.get("category", "custom"),
                "created_by_uid": account.uid,
                "created_by_name": account.display_name,
                "created_at": now_iso,
                "checked": False,
                "checked_by": [],
            }
        )
    return items


def clear_join_rate_limits() -> None:
    _join_failures.clear()


def _check_join_rate_limit(uid: str) -> None:
    now = time.monotonic()
    bucket = [ts for ts in _join_failures.get(uid, []) if (now - ts) < JOIN_RATE_LIMIT_WINDOW_S]
    if bucket:
        _join_failures[uid] = bucket
    else:
        _join_failures.pop(uid, None)
    if len(bucket) >= JOIN_RATE_LIMIT_MAX_FAILURES:
        raise HTTPException(
            status_code=429,
            detail="Trop de tentatives d'adhésion échouées. Réessayez dans une minute.",
        )


def _record_join_failure(uid: str) -> None:
    now = time.monotonic()
    bucket = [ts for ts in _join_failures.get(uid, []) if (now - ts) < JOIN_RATE_LIMIT_WINDOW_S]
    bucket.append(now)
    _join_failures[uid] = bucket


def _normalize_access_code(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    return cleaned


async def _generate_unique_access_code() -> str:
    for _ in range(25):
        code = "".join(secrets.choice(ACCESS_CODE_ALPHABET) for _ in range(ACCESS_CODE_LENGTH))
        existing = await db_mod.rooms.find_one(
            {"access_code": code, "finished": {"$ne": True}},
            {"_id": 1},
        )
        if not existing:
            return code
    raise HTTPException(
        status_code=503,
        detail="Impossible de générer un code d'accès unique pour le salon.",
    )


def _issue_livekit_jwt(
    *,
    room_name: str,
    identity: str,
    display_name: str,
    role: str,
    vehicle_name: str | None,
    access_code: str,
    ttl_s: int = DEFAULT_CONVOY_DURATION_S,
    can_publish_video: bool = True,
) -> str:
    from livekit import api as lkapi

    normalized_role = (role or "member").strip().lower() or "member"
    is_observer = normalized_role == "observer"
    publish_sources = (
        []
        if is_observer
        else (["microphone", "camera"] if can_publish_video else ["microphone"])
    )
    metadata = json.dumps(
        {
            "role": normalized_role,
            "mode": "convoy",
            "vehicle_name": vehicle_name or "",
            "access_code": access_code,
        }
    )
    return (
        lkapi.AccessToken(LK_KEY, LK_SECRET)
        .with_identity(identity)
        .with_name(display_name)
        .with_metadata(metadata)
        .with_ttl(timedelta(seconds=max(600, ttl_s)))
        .with_grants(
            lkapi.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=not is_observer,
                can_publish_data=not is_observer,
                can_publish_sources=publish_sources,
                can_subscribe=True,
            )
        )
        .to_jwt()
    )


def _serialize_participants(
    room_doc: dict[str, Any],
    *,
    use_history: bool = False,
) -> list[dict[str, Any]]:
    raw_vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    hist_vmap = (
        room_doc.get("history_vehicle_map")
        if isinstance(room_doc.get("history_vehicle_map"), dict)
        else {}
    )
    vehicle_map = {**hist_vmap, **raw_vmap} if use_history else raw_vmap

    owner_uid = room_doc.get("owner_uid")
    active_uids = list(room_doc.get("participant_uids") or [])
    if use_history:
        hist_uids = list(room_doc.get("history_participant_uids") or [])
        seen: set[str] = set()
        participant_uids: list[str] = []
        for u in [*active_uids, *hist_uids]:
            if isinstance(u, str) and u and u not in seen:
                seen.add(u)
                participant_uids.append(u)
    else:
        participant_uids = active_uids

    connected_raw = list(room_doc.get("participants") or [])
    connected_uids = {
        (
            str(p.get("identity") or "")
            if isinstance(p, dict)
            else str(p or "")
        ).split(":", 1)[0]
        for p in connected_raw
        if isinstance(p, (dict, str)) and p
    }
    items: list[dict[str, Any]] = []
    for idx, uid in enumerate(participant_uids, start=1):
        v_info = vehicle_map.get(uid) if isinstance(vehicle_map.get(uid), dict) else {}
        if not v_info and isinstance(hist_vmap.get(uid), dict):
            v_info = hist_vmap[uid]
        is_leader = uid == owner_uid
        photo_url = str(v_info.get("photo_url") or "").strip()
        auth_provider = str(
            v_info.get("auth_provider")
            or ("waykoo_guest" if uid.startswith("guest_") else "google")
        )
        items.append(
            {
                "uid": uid,
                "slot": f"V{idx}",
                "name": v_info.get("name") or uid,
                "vehicle_name": clean_vehicle_name(v_info.get("vehicle_name")),
                "photo_url": photo_url,
                "auth_provider": auth_provider,
                "role": "leader" if is_leader else (v_info.get("role") or "member"),
                "is_leader": is_leader,
                "connected": uid in connected_uids,
                "joined_at": v_info.get("joined_at"),
                "active_alert": v_info.get("active_alert"),
            }
        )
    return items


async def _find_convoy_room(code_or_room_name: str, include_finished: bool = False) -> dict[str, Any]:
    key = (code_or_room_name or "").strip()
    if not key:
        raise HTTPException(status_code=422, detail="Identifiant ou code de salon requis.")
    norm_code = _normalize_access_code(key)
    target_clauses: list[dict[str, Any]] = [{"room_name": key}]
    if key.lower() != key:
        target_clauses.append({"room_name": key.lower()})
    if len(norm_code) == ACCESS_CODE_LENGTH:
        target_clauses.append({"access_code": norm_code})

    if include_finished:
        query: dict[str, Any] = {"$or": target_clauses}
    else:
        query = {
            "$and": [
                {"$or": target_clauses},
                {"finished": {"$ne": True}},
                {"$or": [{"ended_at": {"$exists": False}}, {"ended_at": None}, {"ended_at": ""}]},
            ]
        }

    room_doc = await db_mod.rooms.find_one(
        query,
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    if not room_doc:
        raise HTTPException(
            status_code=404,
            detail=(
                "Aucun convoi trouvé pour cet identifiant."
                if include_finished
                else "Aucun salon actif trouvé pour ce code d'accès."
            ),
        )
    return room_doc


async def _close_livekit_room(room_name: str, redis_client: Any = None) -> None:
    """Ferme la room sur le serveur LiveKit SFU (déconnecte tous les participants avec ROOM_DELETED) et notifie Redis."""
    from livekit import api as lkapi
    from livekit.protocol import room as proto_room

    lk = None
    try:
        lk = lkapi.LiveKitAPI(LK_URL, LK_KEY, LK_SECRET)
        await lk.room.delete_room(proto_room.DeleteRoomRequest(room=room_name))
    except Exception as exc:
        log.debug("LiveKit delete_room(%s) ignoré ou déjà fermée : %s", room_name, exc)
    finally:
        if lk:
            try:
                await lk.aclose()
            except Exception:
                pass

    if redis_client is not None:
        try:
            await redis_client.publish(
                "room:events",
                json.dumps(
                    {
                        "event": "room_finished",
                        "type": "room_finished",
                        "room_name": room_name,
                        "timestamp": time.time(),
                    }
                ),
            )
        except Exception as exc:
            log.debug("Redis publish room_finished(%s) ignoré : %s", room_name, exc)


async def _remove_livekit_participant(room_name: str, identity: str) -> None:
    """Déconnecte proprement un participant donné de la room LiveKit sans fermer le salon pour les autres."""
    from livekit import api as lkapi
    from livekit.protocol import room as proto_room

    lk = None
    try:
        lk = lkapi.LiveKitAPI(LK_URL, LK_KEY, LK_SECRET)
        await lk.room.remove_participant(
            proto_room.RoomParticipantIdentity(room=room_name, identity=identity)
        )
    except Exception as exc:
        log.debug(
            "LiveKit remove_participant(%s, %s) ignoré : %s",
            room_name,
            identity,
            exc,
        )
    finally:
        if lk:
            try:
                await lk.aclose()
            except Exception:
                pass


def _normalize_garage_vehicles(raw_vehicles: Any, primary_vehicle: str = "") -> list[str]:
    result: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        cleaned = clean_vehicle_name(val)
        if not cleaned:
            return
        key = cleaned.casefold()
        if key not in seen and len(result) < 10:
            seen.add(key)
            result.append(cleaned)

    _add(primary_vehicle)
    if isinstance(raw_vehicles, list):
        for entry in raw_vehicles[:20]:
            _add(entry)
    return result


def _normalize_language_code(raw_lang: Any, default: str = "fr") -> str:
    if not isinstance(raw_lang, str):
        return default
    cleaned = raw_lang.strip().lower()[:12]
    if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})?", cleaned):
        return cleaned
    return default


def _normalize_equipment_packs(raw_packs: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_packs, list):
        return []
    packs: list[dict[str, Any]] = []
    for p_idx, raw_pack in enumerate(raw_packs[:25]):
        if not isinstance(raw_pack, dict):
            continue
        name = str(raw_pack.get("name") or "").strip()[:80]
        if not name:
            continue
        pack_id = str(raw_pack.get("id") or f"pack_{p_idx + 1}").strip()[:48]
        theme = str(raw_pack.get("theme") or "custom").strip()[:32] or "custom"
        raw_items = raw_pack.get("items") if isinstance(raw_pack.get("items"), list) else []
        items: list[dict[str, Any]] = []
        for i_idx, raw_it in enumerate(raw_items[:60]):
            if isinstance(raw_it, str) and raw_it.strip():
                items.append(
                    {
                        "id": f"item_{i_idx + 1}",
                        "label": raw_it.strip()[:120],
                        "category": "custom",
                        "checked": False,
                    }
                )
            elif isinstance(raw_it, dict) and str(raw_it.get("label") or "").strip():
                items.append(
                    {
                        "id": str(raw_it.get("id") or f"item_{i_idx + 1}").strip()[:48],
                        "label": str(raw_it["label"]).strip()[:120],
                        "category": str(raw_it.get("category") or "custom").strip()[:32] or "custom",
                        "checked": bool(raw_it.get("checked", False)),
                    }
                )
        packs.append({"id": pack_id, "name": name, "theme": theme, "items": items})
    return packs


@router.get("/v1/convoy/me")
@router.get("/convoy/me", include_in_schema=False)
async def get_convoy_pilot_profile(account: Account = Depends(current_account)):
    """Retourne le profil pilote courant (compatible jeton rapide wk1.* et compte Google Firebase)."""
    user_doc = account.user_doc
    if user_doc is None:
        user_doc = await db_mod.users_col.find_one({"_id": account.uid})
    doc = user_doc or {}
    vehicle_name = clean_vehicle_name(account.vehicle_name)
    return {
        "uid": account.uid,
        "username": account.display_name,
        "email": account.email,
        "photo_url": account.photo_url,
        "vehicle_name": vehicle_name,
        "garage_vehicles": _normalize_garage_vehicles(doc.get("garage_vehicles"), vehicle_name),
        "language": _normalize_language_code(doc.get("language")),
        "equipment_packs": _normalize_equipment_packs(doc.get("equipment_packs")),
        "auth_type": account.auth_provider,
        "is_guest": account.uid.startswith("guest_"),
        "has_fcm_token": bool(doc.get("fcm_token")),
    }


@router.patch("/v1/convoy/me")
@router.patch("/convoy/me", include_in_schema=False)
async def update_convoy_pilot_profile(
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Met à jour le nom de pilote, la photo de profil, le véhicule, le garage, la langue, les lots ou le jeton FCM."""
    now = datetime.now(UTC)
    updates: dict[str, Any] = {"updated_at": now}
    unsets: dict[str, Any] = {}
    raw_name = body.get("username") or body.get("display_name")
    if isinstance(raw_name, str) and len(raw_name.strip()) >= 2:
        clean_name = raw_name.strip()[:40]
        updates["display_name"] = clean_name
        updates["first_name"] = clean_name
    if "vehicle_name" in body:
        updates["vehicle_name"] = clean_vehicle_name(body.get("vehicle_name"))
    if "garage_vehicles" in body and isinstance(body.get("garage_vehicles"), list):
        eff_v = updates.get("vehicle_name", clean_vehicle_name(account.vehicle_name))
        updates["garage_vehicles"] = _normalize_garage_vehicles(body.get("garage_vehicles"), eff_v)
    if "language" in body and isinstance(body.get("language"), str):
        updates["language"] = _normalize_language_code(body.get("language"))
    if "equipment_packs" in body and isinstance(body.get("equipment_packs"), list):
        updates["equipment_packs"] = _normalize_equipment_packs(body.get("equipment_packs"))
    if "photo_url" in body and isinstance(body.get("photo_url"), str):
        updates["photo_url"] = body["photo_url"].strip()[:500]
    if "fcm_token" in body:
        raw_fcm = body.get("fcm_token")
        if isinstance(raw_fcm, str) and raw_fcm.strip():
            updates["fcm_token"] = raw_fcm.strip()[:512]
        else:
            unsets["fcm_token"] = ""

    set_on_insert: dict[str, Any] = {
        "email": account.email,
        "email_verified": account.email_verified,
        "auth_provider": account.auth_provider,
        "created_at": now,
    }
    if "vehicle_name" not in updates:
        set_on_insert["vehicle_name"] = clean_vehicle_name(account.vehicle_name)

    mongo_update: dict[str, Any] = {
        "$set": updates,
        "$setOnInsert": set_on_insert,
    }
    if unsets:
        mongo_update["$unset"] = unsets

    await db_mod.users_col.update_one(
        {"_id": account.uid},
        mongo_update,
        upsert=True,
    )
    saved = await db_mod.users_col.find_one({"_id": account.uid}) or {}
    saved_vehicle = clean_vehicle_name(saved.get("vehicle_name"))
    return {
        "uid": account.uid,
        "username": saved.get("display_name") or account.display_name,
        "email": account.email,
        "photo_url": saved.get("photo_url") or account.photo_url,
        "vehicle_name": saved_vehicle,
        "garage_vehicles": _normalize_garage_vehicles(saved.get("garage_vehicles"), saved_vehicle),
        "language": _normalize_language_code(saved.get("language")),
        "equipment_packs": _normalize_equipment_packs(saved.get("equipment_packs")),
        "auth_type": saved.get("auth_provider") or account.auth_provider,
        "has_fcm_token": bool(saved.get("fcm_token")),
    }


DELETED_PILOT_LABEL = "Pilote supprimé"


def _anonymize_uid_list(raw_list: Any, target_uid: str, anon_uid: str) -> tuple[list[str], bool]:
    if not isinstance(raw_list, list):
        return [], False
    changed = False
    out: list[str] = []
    for item in raw_list:
        val = anon_uid if item == target_uid else item
        if item == target_uid:
            changed = True
        if isinstance(val, str) and val not in out:
            out.append(val)
    return out, changed


def _anonymize_vehicle_map(raw_map: Any, target_uid: str, anon_uid: str) -> tuple[dict[str, Any], bool]:
    if not isinstance(raw_map, dict) or target_uid not in raw_map:
        return (dict(raw_map) if isinstance(raw_map, dict) else {}), False
    new_map: dict[str, Any] = {
        k: (dict(v) if isinstance(v, dict) else v)
        for k, v in raw_map.items()
        if k != target_uid
    }
    old_entry = raw_map.get(target_uid)
    old_dict = old_entry if isinstance(old_entry, dict) else {}
    new_map[anon_uid] = {
        "name": DELETED_PILOT_LABEL,
        "vehicle_name": "",
        "photo_url": "",
        "auth_provider": "deleted",
        "role": old_dict.get("role") or "member",
        "joined_at": old_dict.get("joined_at"),
    }
    return new_map, True


async def _anonymize_user_history(uid: str, anon_uid: str, display_name: str) -> int:
    """Anonymise les données partagées d'un pilote supprimé dans les convois et alertes."""
    room_query = {
        "$or": [
            {"history_participant_uids": uid},
            {"participant_uids": uid},
            {"owner_uid": uid},
            {"ended_by_uid": uid},
            {f"history_vehicle_map.{uid}": {"$exists": True}},
            {f"vehicle_map.{uid}": {"$exists": True}},
            {"pinpoints.created_by_uid": uid},
            {"checklist.created_by_uid": uid},
            {"checklist.checked_by.uid": uid},
            {"alerts_history.participant_uid": uid},
            {"alerts_history.participant": uid},
            {"pings_history.sender_uid": uid},
        ]
    }
    cursor = db_mod.rooms.find(room_query)
    rooms_anonymized = 0
    now = datetime.now(UTC)

    async for room_doc in cursor:
        set_updates: dict[str, Any] = {}

        hist_uids, ch_hist = _anonymize_uid_list(room_doc.get("history_participant_uids"), uid, anon_uid)
        if ch_hist:
            set_updates["history_participant_uids"] = hist_uids

        part_uids, ch_part = _anonymize_uid_list(room_doc.get("participant_uids"), uid, anon_uid)
        if ch_part:
            set_updates["participant_uids"] = part_uids

        rec_ops, ch_rec = _anonymize_uid_list(room_doc.get("recording_operator_uids"), uid, anon_uid)
        if ch_rec:
            set_updates["recording_operator_uids"] = rec_ops

        hist_vmap, ch_hvmap = _anonymize_vehicle_map(room_doc.get("history_vehicle_map"), uid, anon_uid)
        if ch_hvmap:
            set_updates["history_vehicle_map"] = hist_vmap

        vmap, ch_vmap = _anonymize_vehicle_map(room_doc.get("vehicle_map"), uid, anon_uid)
        if ch_vmap:
            set_updates["vehicle_map"] = vmap

        if room_doc.get("owner_uid") == uid:
            set_updates["owner_uid"] = anon_uid
        if room_doc.get("ended_by_uid") == uid:
            set_updates["ended_by_uid"] = anon_uid

        raw_summary = room_doc.get("summary")
        if isinstance(raw_summary, dict):
            sum_copy = dict(raw_summary)
            sum_changed = False
            v_dists = sum_copy.get("vehicle_distances_km")
            if isinstance(v_dists, dict) and uid in v_dists:
                new_dists = {k: v for k, v in v_dists.items() if k != uid}
                new_dists[anon_uid] = v_dists[uid]
                sum_copy["vehicle_distances_km"] = new_dists
                sum_changed = True
            for obd_map_key in (
                "vehicle_max_engine_temp_c",
                "vehicle_min_battery_v",
                "vehicle_obd",
            ):
                obd_map = sum_copy.get(obd_map_key)
                if isinstance(obd_map, dict) and uid in obd_map:
                    cleaned_map = {k: v for k, v in obd_map.items() if k != uid}
                    if cleaned_map:
                        sum_copy[obd_map_key] = cleaned_map
                    else:
                        sum_copy.pop(obd_map_key, None)
                    sum_changed = True
            if sum_changed:
                if isinstance(sum_copy.get("vehicle_max_engine_temp_c"), dict) and sum_copy["vehicle_max_engine_temp_c"]:
                    sum_copy["max_engine_temp_c"] = max(sum_copy["vehicle_max_engine_temp_c"].values())
                else:
                    sum_copy.pop("max_engine_temp_c", None)
                if isinstance(sum_copy.get("vehicle_min_battery_v"), dict) and sum_copy["vehicle_min_battery_v"]:
                    sum_copy["min_battery_v"] = min(sum_copy["vehicle_min_battery_v"].values())
                else:
                    sum_copy.pop("min_battery_v", None)
                set_updates["summary"] = sum_copy

        raw_pins = room_doc.get("pinpoints")
        if isinstance(raw_pins, list):
            pins_changed = False
            new_pins = []
            for p in raw_pins:
                if isinstance(p, dict) and p.get("created_by_uid") == uid:
                    pc = dict(p)
                    pc["created_by_uid"] = anon_uid
                    pc["created_by_name"] = DELETED_PILOT_LABEL
                    new_pins.append(pc)
                    pins_changed = True
                else:
                    new_pins.append(p)
            if pins_changed:
                set_updates["pinpoints"] = new_pins

        raw_checklist = room_doc.get("checklist")
        if isinstance(raw_checklist, list):
            cl_changed = False
            new_cl = []
            for item in raw_checklist:
                if not isinstance(item, dict):
                    new_cl.append(item)
                    continue
                ic = dict(item)
                if ic.get("created_by_uid") == uid:
                    ic["created_by_uid"] = anon_uid
                    ic["created_by_name"] = DELETED_PILOT_LABEL
                    cl_changed = True
                cb_list = ic.get("checked_by")
                if isinstance(cb_list, list):
                    new_cb = []
                    for cb in cb_list:
                        if isinstance(cb, dict) and cb.get("uid") == uid:
                            cbc = dict(cb)
                            cbc["uid"] = anon_uid
                            cbc["name"] = DELETED_PILOT_LABEL
                            cbc["photo_url"] = ""
                            new_cb.append(cbc)
                            cl_changed = True
                        else:
                            new_cb.append(cb)
                    ic["checked_by"] = new_cb
                new_cl.append(ic)
            if cl_changed:
                set_updates["checklist"] = new_cl

        raw_alerts_hist = room_doc.get("alerts_history")
        if isinstance(raw_alerts_hist, list):
            ah_changed = False
            new_ah = []
            for al in raw_alerts_hist:
                if isinstance(al, dict) and (
                    al.get("participant_uid") == uid
                    or al.get("participant") == uid
                    or (display_name and al.get("participant") == display_name)
                ):
                    alc = dict(al)
                    alc["participant"] = DELETED_PILOT_LABEL
                    alc["participant_uid"] = anon_uid
                    msg = alc.get("message")
                    if display_name and isinstance(msg, str) and display_name in msg:
                        alc["message"] = msg.replace(display_name, DELETED_PILOT_LABEL)
                    new_ah.append(alc)
                    ah_changed = True
                else:
                    new_ah.append(al)
            if ah_changed:
                set_updates["alerts_history"] = new_ah

        raw_pings_hist = room_doc.get("pings_history")
        if isinstance(raw_pings_hist, list):
            ph_changed = False
            new_ph = []
            for pg in raw_pings_hist:
                if isinstance(pg, dict) and (
                    pg.get("sender_uid") == uid
                    or (display_name and pg.get("sender_name") == display_name)
                ):
                    pgc = dict(pg)
                    pgc["sender_uid"] = anon_uid
                    pgc["sender_name"] = DELETED_PILOT_LABEL
                    pgc["sender_vehicle"] = ""
                    msg = pgc.get("message")
                    if display_name and isinstance(msg, str) and display_name in msg:
                        pgc["message"] = msg.replace(display_name, DELETED_PILOT_LABEL)
                    new_ph.append(pgc)
                    ph_changed = True
                else:
                    new_ph.append(pg)
            if ph_changed:
                set_updates["pings_history"] = new_ph

        raw_archived_tracks = room_doc.get("archived_tracks")
        if isinstance(raw_archived_tracks, dict) and uid in raw_archived_tracks:
            cleaned_tracks = {
                k: v for k, v in raw_archived_tracks.items() if k != uid
            }
            set_updates["archived_tracks"] = cleaned_tracks

        if set_updates:
            set_updates["updated_at"] = now
            await db_mod.rooms.update_one(
                {"_id": room_doc["_id"]},
                {"$set": set_updates},
            )
            rooms_anonymized += 1

    alert_cursor = db_mod.alerts.find(
        {
            "$or": [
                {"participant_uid": uid},
                {"participant": uid},
                {"participant": {"$regex": f"^{re.escape(uid)}:"}},
            ]
        }
    )
    async for alert_doc in alert_cursor:
        alert_set: dict[str, Any] = {
            "participant": DELETED_PILOT_LABEL,
            "participant_uid": anon_uid,
        }
        msg = alert_doc.get("message")
        if display_name and isinstance(msg, str) and display_name in msg:
            alert_set["message"] = msg.replace(display_name, DELETED_PILOT_LABEL)
        await db_mod.alerts.update_one({"_id": alert_doc["_id"]}, {"$set": alert_set})

    ping_cursor = db_mod.pings.find({"sender_uid": uid})
    async for ping_doc in ping_cursor:
        ping_set: dict[str, Any] = {
            "sender_uid": anon_uid,
            "sender_name": DELETED_PILOT_LABEL,
            "sender_vehicle": "",
        }
        msg = ping_doc.get("message")
        if display_name and isinstance(msg, str) and display_name in msg:
            ping_set["message"] = msg.replace(display_name, DELETED_PILOT_LABEL)
        await db_mod.pings.update_one({"_id": ping_doc["_id"]}, {"$set": ping_set})

    await db_mod.pinpoint_media.update_many(
        {"created_by_uid": uid},
        {"$set": {"created_by_uid": anon_uid}},
    )

    return rooms_anonymized


async def _purge_redis_telemetry_and_keys(
    redis_client: Any,
    uid: str,
    uid_hash24: str,
    closed_room_names: list[str],
) -> int:
    """Purge les trames personnelles du pilote dans les streams/clés Redis lors d'une suppression de compte."""
    if redis_client is None:
        return 0
    deleted_entries = 0
    prefix = f"{uid}:"
    for stream_name in ("telemetry:stream", "telemetry:alerts"):
        try:
            entries = await redis_client.xrange(stream_name, min="-", max="+", count=10_000)
            ids_to_del = [
                entry_id
                for entry_id, fields in (entries or [])
                if isinstance(fields, dict)
                and (
                    fields.get("participant") == uid
                    or str(fields.get("participant") or "").startswith(prefix)
                )
            ]
            if ids_to_del:
                deleted_entries += int(await redis_client.xdel(stream_name, *ids_to_del))
        except Exception as exc:
            log.debug("Redis stream purge skipped on %s: %s", stream_name, exc)

    for room_name in closed_room_names:
        if room_name:
            try:
                await redis_client.delete(f"session:{room_name}")
            except Exception:
                pass

    if hasattr(redis_client, "scan_iter"):
        for pattern in (f"idem:v1:*:{uid_hash24}:*", f"rl:*:{uid}:*"):
            try:
                keys = [k async for k in redis_client.scan_iter(match=pattern, count=200)]
                if keys:
                    await redis_client.delete(*keys)
            except Exception as exc:
                log.debug("Redis key scan purge skipped (%s): %s", pattern, exc)

    return deleted_entries


async def purge_pilot_account_data(
    request: Request,
    account: Account,
    credentials: HTTPAuthorizationCredentials | None,
) -> dict[str, Any]:
    """Supprime intégralement les données personnelles du pilote (Mongo + Redis + liens live + FCM) et anonymise l'historique partagé."""
    uid = account.uid
    display_name = account.display_name
    now = datetime.now(UTC)
    uid_digest = hashlib.sha256(uid.encode("utf-8")).hexdigest()
    anon_uid = f"deleted_{uid_digest[:12]}"
    uid_hash24 = uid_digest[:24]
    redis_client = getattr(request.app.state, "redis", None)

    # 1. Révocation immédiate des liens publics Live Track créés ou détenus par ce pilote
    await db_mod.rooms.update_many(
        {
            "live_share_token": {"$exists": True},
            "$or": [
                {"owner_uid": {"$in": [uid, anon_uid]}},
                {"live_share_created_by_uid": {"$in": [uid, anon_uid]}},
            ],
        },
        {
            "$unset": {
                "live_share_token": "",
                "live_share_created_at": "",
                "live_share_expires_at": "",
                "live_share_created_by_uid": "",
            },
            "$set": {"updated_at": now},
        },
    )

    # 2. Sortie des salons actifs (passation leader -> V2 ou clôture si dernier participant + LiveKit)
    active_rooms = await db_mod.rooms.find(
        {
            "mode": "convoy",
            "finished": {"$ne": True},
            "$or": [
                {"owner_uid": uid},
                {"participant_uids": uid},
                {f"vehicle_map.{uid}": {"$exists": True}},
            ],
        },
        {"_id": 0},
    ).to_list(length=200)
    rooms_left = 0
    closed_room_names: list[str] = []
    for room_doc in active_rooms:
        leave_res = await _leave_convoy_room_internal(
            room_doc,
            uid,
            redis_client,
            keep_open=False,
        )
        rooms_left += 1
        if leave_res.get("finished"):
            closed_room_names.append(str(room_doc.get("room_name") or ""))

    # 3. Suppression profil, garage, lots d'équipement, abonnement & token FCM
    await db_mod.users_col.delete_one({"_id": uid})
    await db_mod.user_subscriptions.delete_one({"_id": uid})
    _join_failures.pop(uid, None)
    await db_mod.idempotency_keys.delete_many({"uid_hash": uid_hash24})

    # 4. Suppression des points de télémétrie personnels en MongoDB + Redis
    await db_mod.col.delete_many(
        {"$or": [{"participant": uid}, {"participant": {"$regex": f"^{re.escape(uid)}:"}}]}
    )
    await db_mod.col.update_many(
        {"telemetry.relayed_by": uid},
        {"$unset": {"telemetry.relayed_by": ""}},
    )
    redis_purged = await _purge_redis_telemetry_and_keys(
        redis_client,
        uid,
        uid_hash24,
        closed_room_names,
    )

    # 5. Anonymisation des convois passés et données partagées (-> « Pilote supprimé »)
    rooms_anonymized = await _anonymize_user_history(uid, anon_uid, display_name)

    # 5b. Nettoyage clubs & roadbooks du pilote supprimé
    member_clubs = await db_mod.clubs.find({"members.uid": uid}).to_list(length=200)
    for club_doc in member_clubs:
        remaining_members = [
            dict(m)
            for m in (club_doc.get("members") or [])
            if isinstance(m, dict) and m.get("uid") != uid
        ]
        if not remaining_members:
            await db_mod.clubs.delete_one({"_id": club_doc["_id"]})
        else:
            new_owner = club_doc.get("owner_uid")
            if new_owner == uid:
                new_owner = remaining_members[0]["uid"]
                remaining_members[0]["role"] = "owner"
            await db_mod.clubs.update_one(
                {"_id": club_doc["_id"]},
                {
                    "$set": {
                        "owner_uid": new_owner,
                        "members": remaining_members,
                        "updated_at": now,
                    }
                },
            )
    await db_mod.roadbooks.delete_many(
        {"owner_uid": uid, "is_public": {"$ne": True}, "club_id": None}
    )
    await db_mod.roadbooks.update_many(
        {"owner_uid": uid},
        {"$set": {"owner_uid": anon_uid, "author_name": DELETED_PILOT_LABEL, "updated_at": now}},
    )

    # 6. Révocation immédiate du jeton courant et de toute session antérieure
    raw_token = credentials.credentials if credentials else None
    current_tv: int | None = None
    if isinstance(raw_token, str) and raw_token.startswith("wk1."):
        try:
            wk_claims = verify_waykoo_guest_token(raw_token) or {}
            if wk_claims.get("tv") is not None:
                current_tv = int(wk_claims["tv"])
        except Exception:
            current_tv = None
    await revoke_account_tokens(uid, raw_token=raw_token, current_tv=current_tv)

    # 7. Journal d'audit sans donnée personnelle
    log.info(
        "Account deleted audit uid_hash=%s ts=%s rooms_left=%d rooms_anonymized=%d redis_purged=%d",
        uid_digest[:16],
        now.isoformat(),
        rooms_left,
        rooms_anonymized,
        redis_purged,
    )
    return {"deleted": True, "uid": uid}


@router.delete("/v1/convoy/me")
@router.delete("/convoy/me", include_in_schema=False)
async def delete_convoy_pilot_account(
    request: Request,
    account: Account = Depends(current_account),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
):
    """Supprime le compte Waykoo du pilote (contrat historique JSON 200 conservé pour compatibilité mobile)."""
    return await purge_pilot_account_data(request, account, credentials)


@router.post("/v1/convoy/auth/google")
@router.post("/convoy/auth/google", include_in_schema=False)
async def authenticate_convoy_google(
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
):
    """Authentifie un utilisateur mobile via Google Sign-In (projet Firebase `waykoo`), stocke sa photo Google et émet un jeton Waykoo 30j."""
    await enforce_rate_limit(
        request,
        "auth_google",
        get_client_ip(request),
        _rate_limit_int("RATE_LIMIT_AUTH_PER_MIN", 20),
    )
    raw_id_token = body.get("id_token") or body.get("firebase_id_token") or body.get("google_id_token")
    claims = await verify_google_or_firebase_id_token(raw_id_token)

    uid = str(claims["uid"]).strip()
    email = (str(claims.get("email") or "").strip().lower()) or None
    claim_name = str(claims.get("name") or "").strip()
    fallback_name = str(body.get("username") or body.get("display_name") or "").strip()
    username = (
        claim_name
        or fallback_name
        or (email.split("@", 1)[0] if email else "Pilote Google")
    )[:40]

    existing_doc = await db_mod.users_col.find_one({"_id": uid}) or {}
    claim_photo = str(claims.get("picture") or claims.get("photo_url") or "").strip()
    body_photo = str(body.get("photo_url") or "").strip()
    existing_photo = str(existing_doc.get("photo_url") or "").strip()
    photo_url = (claim_photo or body_photo or existing_photo)[:500]

    incoming_vehicle = clean_vehicle_name(body.get("vehicle_name"))
    existing_vehicle = clean_vehicle_name(existing_doc.get("vehicle_name"))
    vehicle_name = incoming_vehicle or existing_vehicle

    now = datetime.now(UTC)
    await db_mod.users_col.update_one(
        {"_id": uid},
        {
            "$set": {
                "first_name": username,
                "last_name": "",
                "display_name": username,
                "email": email,
                "photo_url": photo_url,
                "vehicle_name": vehicle_name,
                "email_verified": bool(claims.get("email_verified", True)),
                "is_waykoo_guest": False,
                "auth_provider": "google",
                "last_login_at": now,
                "updated_at": now,
            },
            "$setOnInsert": {
                "created_at": now,
            },
        },
        upsert=True,
    )

    token = issue_waykoo_guest_token(
        uid=uid,
        username=username,
        vehicle_name=vehicle_name,
        email=email,
        photo_url=photo_url,
        auth_provider="google",
        token_version=await get_next_token_version(uid),
    )
    return {
        "token": token,
        "uid": uid,
        "username": username,
        "email": email or "",
        "photo_url": photo_url,
        "vehicle_name": vehicle_name,
        "auth_type": "google",
    }


@router.post("/v1/convoy/auth/guest")
@router.post("/convoy/auth/guest", include_in_schema=False)
async def authenticate_convoy_guest(
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
):
    """Authentification rapide mobile par simple nom d'utilisateur (+ nom de véhicule optionnel)."""
    await enforce_rate_limit(
        request,
        "auth_guest",
        get_client_ip(request),
        _rate_limit_int("RATE_LIMIT_AUTH_PER_MIN", 20),
    )
    raw_username = body.get("username") or body.get("display_name")
    if not isinstance(raw_username, str) or len(raw_username.strip()) < 2:
        raise HTTPException(
            status_code=422,
            detail="Un nom d'utilisateur d'au moins 2 caractères est requis.",
        )
    username = raw_username.strip()[:40]

    requested_uid = body.get("uid")
    existing_doc: dict[str, Any] = {}
    if isinstance(requested_uid, str) and re.fullmatch(r"guest_[a-z0-9]{8,24}", requested_uid):
        found_doc = await db_mod.users_col.find_one({"_id": requested_uid})
        if found_doc is None:
            uid = requested_uid
        else:
            # Empêche l'usurpation d'un compte invité existant : la reprise d'un `guest_*`
            # déjà enregistré exige un jeton Bearer `wk1.*` valide et non révoqué pour ce même uid.
            caller_owns_uid = False
            if credentials and credentials.scheme.lower() == "bearer" and credentials.credentials:
                try:
                    caller_claims = verify_waykoo_guest_token(credentials.credentials)
                    if caller_claims and caller_claims.get("uid") == requested_uid:
                        uid_key = hashlib.sha256(requested_uid.encode("utf-8")).hexdigest()
                        rev_doc = await db_mod.token_revocations.find_one({"_id": uid_key})
                        token_digest = hashlib.sha256(
                            credentials.credentials.strip().encode("utf-8")
                        ).hexdigest()
                        revoked = bool(
                            rev_doc
                            and (
                                token_digest in (rev_doc.get("revoked_tokens") or [])
                                or int(caller_claims.get("tv") or 0)
                                <= int(rev_doc.get("min_token_version") or 0)
                            )
                        )
                        if not revoked:
                            caller_owns_uid = True
                except HTTPException:
                    caller_owns_uid = False

            if caller_owns_uid:
                uid = requested_uid
                existing_doc = found_doc
            else:
                log.warning(
                    "Tentative de reprise sans preuve d'un uid invité existant — création d'un nouvel uid."
                )
                uid = f"guest_{uuid.uuid4().hex[:12]}"
                existing_doc = {}
    else:
        uid = f"guest_{uuid.uuid4().hex[:12]}"
        existing_doc = {}

    incoming_vehicle = clean_vehicle_name(body.get("vehicle_name"))
    existing_vehicle = clean_vehicle_name(existing_doc.get("vehicle_name"))
    vehicle_name = incoming_vehicle or existing_vehicle
    photo_url = str(existing_doc.get("photo_url") or "").strip()
    email = str(existing_doc.get("email") or "").strip().lower()

    now = datetime.now(UTC)
    await db_mod.users_col.update_one(
        {"_id": uid},
        {
            "$set": {
                "first_name": username,
                "last_name": "",
                "display_name": username,
                "vehicle_name": vehicle_name,
                "email_verified": True,
                "is_waykoo_guest": True,
                "auth_provider": "waykoo_guest",
                "last_login_at": now,
                "updated_at": now,
            },
            "$setOnInsert": {
                "created_at": now,
            },
        },
        upsert=True,
    )

    token = issue_waykoo_guest_token(
        uid=uid,
        username=username,
        vehicle_name=vehicle_name,
        email=email or None,
        photo_url=photo_url or None,
        auth_provider="waykoo_guest",
        token_version=await get_next_token_version(uid),
    )
    return {
        "token": token,
        "uid": uid,
        "username": username,
        "email": email,
        "photo_url": photo_url,
        "vehicle_name": vehicle_name,
        "auth_type": "waykoo_guest",
    }


@router.post("/v1/convoy/rooms")
@router.post("/convoy/rooms", include_in_schema=False)
async def create_convoy_room(
    request: Request,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Crée un nouveau salon avec code à 6 caractères, dates de début/fin, tracé prévu et checklist collaborative."""
    await enforce_rate_limit(
        request,
        "rooms_create",
        account.uid,
        _rate_limit_int("RATE_LIMIT_ROOMS_PER_MIN", 10),
    )
    raw_title = body.get("title")
    title = (
        raw_title.strip()[:80]
        if isinstance(raw_title, str) and raw_title.strip()
        else f"Convoi de {account.display_name}"
    )
    raw_vehicle = body.get("vehicle_name")
    user_vehicle = (account.user_doc or {}).get("vehicle_name") if account.user_doc else ""
    vehicle_name = (
        clean_vehicle_name(raw_vehicle)
        or clean_vehicle_name(user_vehicle)
        or clean_vehicle_name(account.vehicle_name)
    )
    now = datetime.now(UTC)
    now_iso = _to_iso_utc(now) or now.isoformat()

    start_dt = _parse_iso_or_date(body.get("start_date") or body.get("scheduled_at"), now)
    raw_duration = body.get("duration_s")
    try:
        duration_s = (
            max(600, min(MAX_CONVOY_DURATION_S, int(raw_duration)))
            if raw_duration is not None
            else DEFAULT_CONVOY_DURATION_S
        )
    except (TypeError, ValueError):
        duration_s = DEFAULT_CONVOY_DURATION_S

    if body.get("end_date") or body.get("scheduled_end_at"):
        end_dt = _parse_iso_or_date(
            body.get("end_date") or body.get("scheduled_end_at"),
            start_dt + timedelta(seconds=duration_s),
        )
        if end_dt <= start_dt:
            end_dt = start_dt + timedelta(seconds=duration_s)
        else:
            duration_s = max(600, min(MAX_CONVOY_DURATION_S, int((end_dt - start_dt).total_seconds())))
    else:
        end_dt = start_dt + timedelta(seconds=duration_s)

    planned_route = _normalize_planned_route(
        body.get("planned_route"),
        body.get("route_preset"),
    )
    planned_distance_km = _compute_route_distance_km(planned_route)
    use_default_checklist = bool(body.get("use_default_checklist", False))
    checklist = _build_initial_checklist(
        body.get("checklist"),
        use_default_checklist,
        account,
        now_iso,
    )

    cohesion_profile = _normalize_cohesion_profile(
        body.get("cohesion_profile"),
        strict=("cohesion_profile" in body and body.get("cohesion_profile") is not None),
    )

    raw_club_id = body.get("club_id")
    club_doc: dict[str, Any] | None = None
    resolved_club_id: str | None = None
    if isinstance(raw_club_id, str) and raw_club_id.strip():
        clean_club_id = raw_club_id.strip()
        club_doc = await db_mod.clubs.find_one(
            {"$or": [{"_id": clean_club_id}, {"id": clean_club_id}]}
        )
        if not club_doc:
            raise HTTPException(status_code=404, detail="Club introuvable.")
        club_members = [m for m in (club_doc.get("members") or []) if isinstance(m, dict)]
        if not any(m.get("uid") == account.uid for m in club_members) and not account.platform_admin:
            raise HTTPException(
                status_code=403,
                detail="Vous devez être membre de ce club pour lancer une sortie club.",
            )
        resolved_club_id = str(club_doc.get("id") or club_doc["_id"])

    from routers.billing import can_publish_spotter_video, resolve_entitlement_for_uid

    leader_entitlement = await resolve_entitlement_for_uid(account.uid)
    max_vehicles = int(leader_entitlement.get("max_convoy_vehicles") or 4)
    can_publish_video = await can_publish_spotter_video(account.uid, account.uid)

    access_code = await _generate_unique_access_code()
    short_ts = int(now.timestamp())
    room_name = f"waykoo-{access_code.lower()}-{short_ts}"

    vehicle_entry = {
        "name": account.display_name,
        "vehicle_name": vehicle_name,
        "photo_url": account.photo_url,
        "auth_provider": account.auth_provider,
        "role": "leader",
        "joined_at": now_iso,
    }
    room_doc: dict[str, Any] = {
        "room_name": room_name,
        "access_code": access_code,
        "mode": "convoy",
        "title": title,
        "owner_uid": account.uid,
        "participant_uids": [account.uid],
        "history_participant_uids": [account.uid],
        "recording_operator_uids": [account.uid],
        "vehicle_map": {account.uid: vehicle_entry},
        "history_vehicle_map": {account.uid: vehicle_entry},
        "count": 0,
        "recording": False,
        "finished": False,
        "locked": False,
        "cohesion_profile": cohesion_profile,
        "qr_version": 1,
        "duration_s": duration_s,
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "scheduled_at": start_dt.isoformat(),
        "scheduled_end_at": end_dt.isoformat(),
        "planned_route": planned_route,
        "planned_distance_km": planned_distance_km,
        "checklist": checklist,
        "pinpoints": [],
        "club_id": resolved_club_id,
        "max_vehicles": max_vehicles,
        "created_at": now,
        "updated_at": now,
    }
    await db_mod.rooms.insert_one(room_doc)

    if club_doc is not None:
        from routers.clubs_roadbooks import activate_club_convoy_and_notify

        await activate_club_convoy_and_notify(
            club_doc=club_doc,
            room_name=room_name,
            access_code=access_code,
            title=title,
            starter=account,
        )

    lk_token = _issue_livekit_jwt(
        room_name=room_name,
        identity=account.uid,
        display_name=account.display_name,
        role="leader",
        vehicle_name=vehicle_name,
        access_code=access_code,
        ttl_s=duration_s,
        can_publish_video=can_publish_video,
    )
    qr_invite = issue_waykoo_room_qr_token(
        room_name=room_name,
        access_code=access_code,
        qr_version=1,
    )
    return {
        "room_name": room_name,
        "access_code": access_code,
        "title": title,
        "owner_uid": account.uid,
        "is_leader": True,
        "finished": False,
        "locked": False,
        "cohesion_profile": cohesion_profile,
        "qr_invite": qr_invite,
        "duration_s": duration_s,
        "created_at": now_iso,
        "start_date": _to_iso_utc(start_dt) or start_dt.isoformat(),
        "end_date": _to_iso_utc(end_dt) or end_dt.isoformat(),
        "planned_route": planned_route,
        "planned_distance_km": planned_distance_km,
        "checklist": checklist,
        "pinpoints": [],
        "livekit_url": LK_PUB_URL,
        "livekit_token": lk_token,
        "identity": account.uid,
        "club_id": resolved_club_id,
        "max_vehicles": max_vehicles,
        "participants": _serialize_participants(room_doc),
    }


@router.post("/v1/convoy/rooms/join")
@router.post("/convoy/rooms/join", include_in_schema=False)
async def join_convoy_room_by_code(
    request: Request,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Rejoint un salon existant soit par son code à 6 caractères (base), soit par un QR Code signé (`wkq1.*`)."""
    await enforce_rate_limit(
        request,
        "rooms_join",
        f"{account.uid}:{get_client_ip(request)}",
        _rate_limit_int("RATE_LIMIT_JOIN_PER_MIN", 15),
    )
    _check_join_rate_limit(account.uid)

    raw_qr = body.get("qr_token") or body.get("qr_uri")
    if isinstance(raw_qr, str) and raw_qr.strip():
        try:
            qr_claims = verify_waykoo_room_qr_token(raw_qr)
        except HTTPException:
            _record_join_failure(account.uid)
            raise

        qr_room_name = str(qr_claims["r"])
        code = _normalize_access_code(qr_claims["c"])
        token_qr_version = int(qr_claims["v"])

        room_doc = await db_mod.rooms.find_one(
            {
                "room_name": qr_room_name,
                "access_code": code,
                "finished": {"$ne": True},
            },
            {"_id": 0},
        )
        if not room_doc:
            _record_join_failure(account.uid)
            raise HTTPException(
                status_code=404,
                detail="Aucun salon actif ne correspond à ce QR Code.",
            )
        current_qr_version = int(room_doc.get("qr_version") or 1)
        if token_qr_version != current_qr_version:
            _record_join_failure(account.uid)
            raise HTTPException(
                status_code=410,
                detail="Ce QR Code a été révoqué par le Leader. Demandez le nouveau QR ou saisissez le code à 6 caractères.",
            )
    else:
        code = _normalize_access_code(body.get("access_code") or body.get("code"))
        if len(code) != ACCESS_CODE_LENGTH:
            _record_join_failure(account.uid)
            raise HTTPException(
                status_code=422,
                detail=f"Un code d'accès de {ACCESS_CODE_LENGTH} caractères (ou un QR Code valide) est requis.",
            )

        room_doc = await db_mod.rooms.find_one(
            {"access_code": code, "finished": {"$ne": True}},
            {"_id": 0},
        )
        if not room_doc:
            _record_join_failure(account.uid)
            raise HTTPException(
                status_code=404,
                detail="Aucun salon actif trouvé pour ce code d'accès.",
            )

    joinable, reason = is_room_joinable(room_doc)
    if not joinable:
        await _reconcile_convoy_lifecycle(room_doc)
        raise HTTPException(status_code=410, detail=reason or "Ce salon est expiré.")

    already_member = (
        account.uid == room_doc.get("owner_uid")
        or account.uid in (room_doc.get("participant_uids") or [])
        or account.uid in (room_doc.get("history_participant_uids") or [])
    )
    if room_doc.get("locked") and not already_member and not account.platform_admin:
        raise HTTPException(
            status_code=423,
            detail="Le Leader a verrouillé les nouvelles entrées de ce convoi.",
        )

    _join_failures.pop(account.uid, None)

    raw_vehicle = body.get("vehicle_name")
    user_vehicle = (account.user_doc or {}).get("vehicle_name") if account.user_doc else ""
    existing_vehicle = (
        ((room_doc.get("vehicle_map") or {}).get(account.uid) or {}).get("vehicle_name")
        if isinstance(room_doc.get("vehicle_map"), dict)
        else ""
    )
    vehicle_name = (
        clean_vehicle_name(raw_vehicle)
        or clean_vehicle_name(existing_vehicle)
        or clean_vehicle_name(user_vehicle)
        or clean_vehicle_name(account.vehicle_name)
    )

    is_leader = account.uid == room_doc.get("owner_uid")
    requested_role = str(body.get("role") or "").strip().lower()
    as_observer = bool(body.get("as_observer")) or requested_role == "observer"
    role = "leader" if is_leader else ("observer" if as_observer else "member")

    # Guardrail FinOps : capacité maximale déterminée par le tier du Leader (4 Free / 15 Pro / 60 Club)
    # Rejoindre en invité reste 100 % gratuit tant que le plafond du Leader n'est pas atteint.
    from routers.billing import can_publish_spotter_video, resolve_entitlement_for_uid

    leader_ent = await resolve_entitlement_for_uid(str(room_doc.get("owner_uid") or ""))
    max_vehicles = max(
        int(leader_ent.get("max_convoy_vehicles") or 4),
        int(room_doc.get("max_vehicles") or 4),
    )
    if not already_member and not as_observer and not account.platform_admin:
        vmap_existing = (
            room_doc.get("vehicle_map")
            if isinstance(room_doc.get("vehicle_map"), dict)
            else {}
        )
        active_vehicle_uids = [
            u
            for u in (room_doc.get("participant_uids") or [])
            if isinstance(u, str)
            and u.strip()
            and str((vmap_existing.get(u) or {}).get("role") or "member").strip().lower() != "observer"
        ]
        if len(active_vehicle_uids) >= max_vehicles:
            return JSONResponse(
                status_code=402,
                content={
                    "code": "CONVOY_CAPACITY_LIMIT",
                    "max_vehicles": max_vehicles,
                    "detail": f"Capacité maximale du convoi atteinte ({max_vehicles} véhicules).",
                },
            )

    now = datetime.now(UTC)

    vehicle_entry = {
        "name": account.display_name,
        "vehicle_name": vehicle_name,
        "photo_url": account.photo_url,
        "auth_provider": account.auth_provider,
        "role": role,
        "joined_at": now.isoformat(),
    }
    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {
            "$addToSet": {
                "participant_uids": account.uid,
                "history_participant_uids": account.uid,
            },
            "$set": {
                f"vehicle_map.{account.uid}": vehicle_entry,
                f"history_vehicle_map.{account.uid}": vehicle_entry,
                "updated_at": now,
            },
        },
    )

    updated_doc = await db_mod.rooms.find_one(
        {"room_name": room_doc["room_name"]},
        {"_id": 0},
    ) or room_doc

    duration_s = int(updated_doc.get("duration_s") or DEFAULT_CONVOY_DURATION_S)
    can_publish_video = await can_publish_spotter_video(
        account.uid,
        updated_doc.get("owner_uid"),
    )
    lk_token = _issue_livekit_jwt(
        room_name=updated_doc["room_name"],
        identity=account.uid,
        display_name=account.display_name,
        role=role,
        vehicle_name=vehicle_name,
        access_code=code,
        ttl_s=duration_s,
        can_publish_video=can_publish_video,
    )
    is_locked = bool(updated_doc.get("locked"))
    qr_invite = (
        None
        if is_locked
        else issue_waykoo_room_qr_token(
            room_name=updated_doc["room_name"],
            access_code=code,
            qr_version=int(updated_doc.get("qr_version") or 1),
        )
    )
    planned_route = list(updated_doc.get("planned_route") or [])
    return {
        "room_name": updated_doc["room_name"],
        "access_code": code,
        "title": updated_doc.get("title") or updated_doc["room_name"],
        "owner_uid": updated_doc.get("owner_uid"),
        "is_leader": is_leader,
        "locked": is_locked,
        "cohesion_profile": _normalize_cohesion_profile(updated_doc.get("cohesion_profile")),
        "qr_invite": qr_invite,
        "duration_s": duration_s,
        "start_date": updated_doc.get("start_date") or updated_doc.get("scheduled_at"),
        "end_date": updated_doc.get("end_date") or updated_doc.get("scheduled_end_at"),
        "planned_route": planned_route,
        "planned_distance_km": float(
            updated_doc.get("planned_distance_km")
            or _compute_route_distance_km(planned_route)
        ),
        "checklist": list(updated_doc.get("checklist") or []),
        "pinpoints": await _hydrate_room_pinpoints(updated_doc, request),
        "livekit_url": LK_PUB_URL,
        "livekit_token": lk_token,
        "identity": account.uid,
        "max_vehicles": max_vehicles,
        "participants": _serialize_participants(updated_doc),
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/join")
@router.post("/convoy/rooms/{code_or_room_name}/join", include_in_schema=False)
async def join_convoy_room_by_path_code(
    code_or_room_name: str,
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Alias REST `POST /v1/convoy/rooms/{code}/join` redirigeant vers la logique unifiée d'adhésion."""
    merged_body = dict(body or {})
    if not merged_body.get("access_code") and not merged_body.get("code") and not merged_body.get("qr_token"):
        merged_body["access_code"] = code_or_room_name
    return await join_convoy_room_by_code(
        request=request,
        body=merged_body,
        account=account,
    )


@router.post("/v1/convoy/rooms/{code_or_room_name}/livekit-token")
@router.post("/convoy/rooms/{code_or_room_name}/livekit-token", include_in_schema=False)
async def issue_convoy_room_livekit_token(
    code_or_room_name: str,
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Émet un JWT LiveKit avec guardrail FinOps vidéo (`microphone` toujours autorisé ; `camera` réservé Pro/Club/DEV_UNLOCK)."""
    room_doc = await _find_convoy_room(code_or_room_name)
    if not can_join_room(account, room_doc):
        raise HTTPException(
            status_code=403,
            detail="Vous devez d'abord rejoindre ce salon avec son code d'accès.",
        )
    joinable, reason = is_room_joinable(room_doc)
    if not joinable:
        await _reconcile_convoy_lifecycle(room_doc)
        raise HTTPException(status_code=410, detail=reason or "Ce salon est expiré.")

    room_name = room_doc["room_name"]
    access_code = _extract_access_code(room_doc)
    uid = account.uid
    is_leader = uid == room_doc.get("owner_uid")
    v_map = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    v_entry = v_map.get(uid) if isinstance(v_map.get(uid), dict) else {}
    requested_role = str((body or {}).get("role") or "").strip().lower()
    entry_role = str(v_entry.get("role") or "").strip().lower()
    if is_leader:
        lk_role = "leader"
    elif entry_role == "observer" or requested_role == "observer":
        lk_role = "observer"
    else:
        lk_role = "member"
    is_observer = lk_role == "observer"

    from routers.billing import can_publish_spotter_video

    can_publish_video = (not is_observer) and await can_publish_spotter_video(
        uid,
        room_doc.get("owner_uid"),
    )
    sources = (
        []
        if is_observer
        else (["microphone", "camera"] if can_publish_video else ["microphone"])
    )
    identity = f"{uid}:web" if (body or {}).get("client") == "web" else uid
    vehicle_name = clean_vehicle_name(v_entry.get("vehicle_name") or account.vehicle_name)
    duration_s = int(room_doc.get("duration_s") or DEFAULT_CONVOY_DURATION_S)

    lk_token = _issue_livekit_jwt(
        room_name=room_name,
        identity=identity,
        display_name=account.display_name,
        role=lk_role,
        vehicle_name=vehicle_name,
        access_code=access_code,
        ttl_s=duration_s,
        can_publish_video=can_publish_video,
    )
    return {
        "token": lk_token,
        "livekit_token": lk_token,
        "room": room_name,
        "room_name": room_name,
        "identity": identity,
        "url": LK_PUB_URL,
        "livekit_url": LK_PUB_URL,
        "can_publish_video": can_publish_video,
        "can_publish_sources": sources,
    }


@router.get("/v1/convoy/rooms/{code_or_room_name}/qr")
@router.get("/convoy/rooms/{code_or_room_name}/qr", include_in_schema=False)
async def get_convoy_room_qr_invite(
    code_or_room_name: str,
    account: Account = Depends(current_account),
):
    """Émet un jeton QR signé et éphémère (5 min) permettant aux coéquipiers à proximité de rejoindre sans saisie."""
    room_doc = await _find_convoy_room(code_or_room_name)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    joinable, reason = is_room_joinable(room_doc)
    if not joinable:
        await _reconcile_convoy_lifecycle(room_doc)
        raise HTTPException(status_code=410, detail=reason or "Ce salon est expiré.")
    if room_doc.get("locked"):
        raise HTTPException(
            status_code=423,
            detail="Le salon est verrouillé. Le Leader doit le déverrouiller pour inviter de nouveaux véhicules.",
        )

    qr_version = int(room_doc.get("qr_version") or 1)
    qr_data = issue_waykoo_room_qr_token(
        room_name=room_doc["room_name"],
        access_code=room_doc["access_code"],
        qr_version=qr_version,
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": room_doc["access_code"],
        "title": room_doc.get("title") or room_doc["room_name"],
        "locked": False,
        **qr_data,
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/qr/rotate")
@router.post("/convoy/rooms/{code_or_room_name}/qr/rotate", include_in_schema=False)
async def rotate_convoy_room_qr_invite(
    code_or_room_name: str,
    account: Account = Depends(current_account),
):
    """Révoque immédiatement tous les QR Codes précédents du salon et en génère un nouveau (réservé au Leader)."""
    room_doc = await _find_convoy_room(code_or_room_name)
    if account.uid != room_doc.get("owner_uid") and not account.platform_admin:
        raise HTTPException(
            status_code=403,
            detail="Seul le Leader du convoi peut révoquer et régénérer le QR Code.",
        )

    now = datetime.now(UTC)
    new_version = int(room_doc.get("qr_version") or 1) + 1
    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": {"qr_version": new_version, "updated_at": now}},
    )
    qr_data = issue_waykoo_room_qr_token(
        room_name=room_doc["room_name"],
        access_code=room_doc["access_code"],
        qr_version=new_version,
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": room_doc["access_code"],
        "revoked_previous": True,
        "locked": bool(room_doc.get("locked")),
        **qr_data,
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/lock")
@router.post("/convoy/rooms/{code_or_room_name}/lock", include_in_schema=False)
async def set_convoy_room_lock(
    code_or_room_name: str,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Verrouille ou déverrouille l'entrée de nouveaux véhicules dans le salon (réservé au Leader)."""
    room_doc = await _find_convoy_room(code_or_room_name)
    if account.uid != room_doc.get("owner_uid") and not account.platform_admin:
        raise HTTPException(
            status_code=403,
            detail="Seul le Leader du convoi peut verrouiller ou déverrouiller le salon.",
        )

    locked = bool(body.get("locked", True))
    now = datetime.now(UTC)
    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": {"locked": locked, "updated_at": now}},
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": room_doc["access_code"],
        "locked": locked,
    }


@router.get("/v1/convoy/rooms/{code_or_room_name}")
@router.get("/convoy/rooms/{code_or_room_name}", include_in_schema=False)
async def get_convoy_room_state(
    code_or_room_name: str,
    request: Request,
    account: Account = Depends(current_account),
):
    """Retourne l'état complet du convoi : participants, dernières positions GPS connues et alertes actives."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(
            status_code=403,
            detail="Vous devez d'abord rejoindre ce salon avec son code d'accès.",
        )

    room_doc = await _reconcile_convoy_lifecycle(room_doc)
    room_name = room_doc["room_name"]
    finished = _is_convoy_finished(room_doc)
    created_at_iso = _ensure_created_at_iso(room_doc)
    ended_at_iso = _to_iso_utc(room_doc.get("ended_at"))
    access_code = _extract_access_code(room_doc)
    participants = _serialize_participants(room_doc, use_history=finished)

    # Récupérer la dernière position GPS connue pour chaque participant du salon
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
    latest_positions: dict[str, dict[str, Any]] = {}
    async for entry in db_mod.col.aggregate(pipeline):
        raw_p = str(entry.get("_id") or "")
        base_uid = raw_p.split(":", 1)[0]
        doc = entry.get("doc") or {}
        tele = doc.get("telemetry") if isinstance(doc.get("telemetry"), dict) else {}
        gps = tele.get("gps") if isinstance(tele.get("gps"), dict) else {}
        latest_positions[base_uid] = {
            "participant": base_uid,
            "lat": gps.get("lat"),
            "lng": gps.get("lng"),
            "altitude": gps.get("altitude"),
            "bearing": gps.get("bearing") if gps.get("bearing") is not None else tele.get("bearing"),
            "speed": tele.get("speed"),
            "battery_v": tele.get("battery_v"),
            "temp_c": tele.get("temp_c"),
            "rssi_dbm": tele.get("rssi_dbm"),
            "snr_db": tele.get("snr_db"),
            "transport": tele.get("transport", "4g"),
            "relayed_by": tele.get("relayed_by"),
            "sos": bool(tele.get("sos")),
            "capture_ts": doc.get("capture_ts") or doc.get("ts"),
            "pts_ms": doc.get("pts_ms"),
        }

    for p in participants:
        p["last_telemetry"] = latest_positions.get(p["uid"])

    recent_alerts_raw = (
        await db_mod.alerts.find({"room_name": room_name}, {"_id": 0})
        .sort("ts", -1)
        .limit(20)
        .to_list(length=20)
    )
    recent_alerts = [_sanitize_alert_doc_for_api(a) for a in recent_alerts_raw]

    planned_route = list(room_doc.get("planned_route") or [])
    checklist = _normalize_checklist(room_doc.get("checklist"), created_at_iso)

    return {
        "room_name": room_name,
        "access_code": access_code,
        "title": room_doc.get("title") or room_name,
        "owner_uid": room_doc.get("owner_uid"),
        "is_leader": account.uid == room_doc.get("owner_uid"),
        "finished": finished,
        "locked": bool(room_doc.get("locked")),
        "cohesion_profile": _normalize_cohesion_profile(room_doc.get("cohesion_profile")),
        "qr_version": int(room_doc.get("qr_version") or 1),
        "created_at": created_at_iso,
        "start_date": _to_iso_utc(room_doc.get("start_date") or room_doc.get("scheduled_at"))
        or created_at_iso,
        "end_date": _to_iso_utc(room_doc.get("end_date") or room_doc.get("scheduled_end_at")),
        "ended_at": ended_at_iso,
        "planned_route": planned_route,
        "planned_distance_km": float(
            room_doc.get("planned_distance_km")
            or _compute_route_distance_km(planned_route)
        ),
        "checklist": checklist,
        "pinpoints": await _hydrate_room_pinpoints(room_doc, request),
        "summary": room_doc.get("summary"),
        "participants": participants,
        "latest_positions": latest_positions,
        "alerts": recent_alerts,
    }


@router.patch("/v1/convoy/rooms/{code_or_room_name}/plan")
@router.patch("/convoy/rooms/{code_or_room_name}/plan", include_in_schema=False)
async def update_convoy_room_plan(
    code_or_room_name: str,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Met à jour le titre, les dates de début/fin et le tracé prévu (waypoints) du convoi (réservé au Leader)."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if account.uid != room_doc.get("owner_uid") and not account.platform_admin:
        raise HTTPException(
            status_code=403,
            detail="Seul le Leader du convoi peut modifier les dates et le tracé.",
        )
    _assert_convoy_editable(room_doc)

    now = datetime.now(UTC)
    updates: dict[str, Any] = {"updated_at": now}

    if isinstance(body.get("title"), str) and body["title"].strip():
        updates["title"] = body["title"].strip()[:80]

    curr_start = _parse_iso_or_date(
        room_doc.get("start_date") or room_doc.get("scheduled_at"),
        now,
    )
    curr_end = _parse_iso_or_date(
        room_doc.get("end_date") or room_doc.get("scheduled_end_at"),
        curr_start + timedelta(seconds=DEFAULT_CONVOY_DURATION_S),
    )
    if "start_date" in body or "scheduled_at" in body:
        curr_start = _parse_iso_or_date(
            body.get("start_date") or body.get("scheduled_at"),
            curr_start,
        )
        updates["start_date"] = curr_start.isoformat()
        updates["scheduled_at"] = curr_start.isoformat()
    if "end_date" in body or "scheduled_end_at" in body:
        curr_end = _parse_iso_or_date(
            body.get("end_date") or body.get("scheduled_end_at"),
            curr_end,
        )
        if curr_end <= curr_start:
            curr_end = curr_start + timedelta(seconds=DEFAULT_CONVOY_DURATION_S)
        updates["end_date"] = curr_end.isoformat()
        updates["scheduled_end_at"] = curr_end.isoformat()
        updates["duration_s"] = max(
            600,
            min(MAX_CONVOY_DURATION_S, int((curr_end - curr_start).total_seconds())),
        )

    if "planned_route" in body or "route_preset" in body:
        planned_route = _normalize_planned_route(
            body.get("planned_route"),
            body.get("route_preset"),
        )
        updates["planned_route"] = planned_route
        updates["planned_distance_km"] = _compute_route_distance_km(planned_route)

    if "cohesion_profile" in body and body.get("cohesion_profile") is not None:
        updates["cohesion_profile"] = _normalize_cohesion_profile(
            body.get("cohesion_profile"),
            strict=True,
        )

    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": updates},
    )
    updated = await db_mod.rooms.find_one({"room_name": room_doc["room_name"]}, {"_id": 0}) or room_doc
    route = list(updated.get("planned_route") or [])
    return {
        "room_name": updated["room_name"],
        "access_code": updated.get("access_code"),
        "title": updated.get("title"),
        "start_date": updated.get("start_date") or updated.get("scheduled_at"),
        "end_date": updated.get("end_date") or updated.get("scheduled_end_at"),
        "planned_route": route,
        "planned_distance_km": float(
            updated.get("planned_distance_km") or _compute_route_distance_km(route)
        ),
        "cohesion_profile": _normalize_cohesion_profile(updated.get("cohesion_profile")),
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/checklist")
@router.post("/convoy/rooms/{code_or_room_name}/checklist", include_in_schema=False)
async def add_convoy_checklist_item(
    code_or_room_name: str,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Permet à tout participant du convoi d'ajouter un élément matériel/préparation ou de charger le Pack Désert 4x4."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    _assert_convoy_editable(room_doc)

    now = datetime.now(UTC)
    now_iso = _to_iso_utc(now) or now.isoformat()
    created_at_iso = _ensure_created_at_iso(room_doc)
    existing_items = _normalize_checklist(room_doc.get("checklist"), created_at_iso)
    existing_labels = {str(it.get("label") or "").strip().casefold() for it in existing_items}

    preset_name = str(body.get("preset") or "").strip().lower()
    raw_items_to_add: list[dict[str, str]] = []
    if preset_name in {"desert_4x4", "default", "desert"}:
        for entry in DESERT_4X4_CHECKLIST_PRESET:
            if entry["label"].casefold() not in existing_labels:
                raw_items_to_add.append(entry)
    else:
        raw_label = body.get("label") or body.get("title") or body.get("text")
        if not isinstance(raw_label, str) or len(raw_label.strip()) < 2:
            raise HTTPException(
                status_code=422,
                detail="Un intitulé d'élément d'au moins 2 caractères (ou preset='desert_4x4') est requis.",
            )
        clean_label = raw_label.strip()[:120]
        category = str(body.get("category") or "custom").strip()[:32]
        raw_items_to_add.append({"label": clean_label, "category": category})

    if len(existing_items) + len(raw_items_to_add) > 100:
        raise HTTPException(status_code=422, detail="Limite de 100 éléments par checklist atteinte.")

    added_items: list[dict[str, Any]] = []
    for entry in raw_items_to_add:
        new_item = {
            "id": f"chk_{uuid.uuid4().hex[:8]}",
            "label": entry["label"],
            "category": entry.get("category", "custom"),
            "checked": False,
            "checked_by": [],
            "created_by_uid": account.uid,
            "created_by_name": account.display_name,
            "created_at": now_iso,
        }
        existing_items.append(new_item)
        added_items.append(new_item)

    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": {"checklist": existing_items, "updated_at": now}},
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": _extract_access_code(room_doc),
        "added": added_items,
        "checklist": existing_items,
    }


@router.patch("/v1/convoy/rooms/{code_or_room_name}/checklist/{item_id}")
@router.patch("/convoy/rooms/{code_or_room_name}/checklist/{item_id}", include_in_schema=False)
async def update_convoy_checklist_item(
    code_or_room_name: str,
    item_id: str,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Permet à un participant de cocher/décocher ce qu'il a préparé (synchronisé avec nom et photo Google pour tout le convoi)."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    _assert_convoy_editable(room_doc)

    created_at_iso = _ensure_created_at_iso(room_doc)
    checklist = _normalize_checklist(room_doc.get("checklist"), created_at_iso)
    target_item: dict[str, Any] | None = None
    for it in checklist:
        if it.get("id") == item_id:
            target_item = it
            break

    if target_item is None:
        raise HTTPException(status_code=404, detail="Élément de checklist introuvable.")

    now = datetime.now(UTC)
    now_iso = _to_iso_utc(now) or now.isoformat()

    if isinstance(body.get("label"), str) and len(body["label"].strip()) >= 2:
        target_item["label"] = body["label"].strip()[:120]

    checked_by: list[dict[str, Any]] = [
        dict(c) for c in (target_item.get("checked_by") or []) if isinstance(c, dict)
    ]
    already_checked_by_me = any(c.get("uid") == account.uid for c in checked_by)

    if "checked" in body:
        want_checked = bool(body.get("checked"))
    else:
        want_checked = not already_checked_by_me

    if want_checked:
        checked_by = [c for c in checked_by if c.get("uid") != account.uid]
        checked_by.append(
            {
                "uid": account.uid,
                "name": account.display_name,
                "photo_url": account.photo_url,
                "checked_at": now_iso,
            }
        )
    else:
        if body.get("clear_all") and (
            account.uid == room_doc.get("owner_uid") or account.platform_admin
        ):
            checked_by = []
        else:
            checked_by = [c for c in checked_by if c.get("uid") != account.uid]

    target_item["checked_by"] = checked_by
    target_item["checked"] = len(checked_by) > 0

    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": {"checklist": checklist, "updated_at": now}},
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": _extract_access_code(room_doc),
        "item": target_item,
        "checklist": checklist,
    }


@router.delete("/v1/convoy/rooms/{code_or_room_name}/checklist/{item_id}")
@router.delete("/convoy/rooms/{code_or_room_name}/checklist/{item_id}", include_in_schema=False)
async def delete_convoy_checklist_item(
    code_or_room_name: str,
    item_id: str,
    account: Account = Depends(current_account),
):
    """Supprime un élément de la checklist (autorisé au créateur de l'élément ou au Leader du convoi)."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    _assert_convoy_editable(room_doc)

    created_at_iso = _ensure_created_at_iso(room_doc)
    checklist = _normalize_checklist(room_doc.get("checklist"), created_at_iso)
    target_item = next((it for it in checklist if it.get("id") == item_id), None)
    if target_item is None:
        raise HTTPException(status_code=404, detail="Élément de checklist introuvable.")

    is_leader = account.uid == room_doc.get("owner_uid") or account.platform_admin
    if not is_leader and target_item.get("created_by_uid") != account.uid:
        raise HTTPException(
            status_code=403,
            detail="Seul le Leader ou l'auteur de cet élément peut le supprimer.",
        )

    new_checklist = [it for it in checklist if it.get("id") != item_id]
    now = datetime.now(UTC)
    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": {"checklist": new_checklist, "updated_at": now}},
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": _extract_access_code(room_doc),
        "deleted_id": item_id,
        "checklist": new_checklist,
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/pinpoints")
@router.post("/convoy/rooms/{code_or_room_name}/pinpoints", include_in_schema=False)
async def add_convoy_pinpoint(
    code_or_room_name: str,
    request: Request,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Ajoute un point d'intérêt tactique partagé sur la carte (idempotent sur 24 h via Idempotency-Key)."""
    idem_key = extract_idempotency_key(request)
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    _assert_convoy_editable(room_doc)

    replay = await get_idempotent_replay(
        request,
        uid=account.uid,
        scope="convoy_pinpoint",
        target=room_doc["room_name"],
        idem_key=idem_key,
    )
    if replay is not None:
        return replay

    lat = body.get("lat")
    lng = body.get("lng")
    if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
        raise HTTPException(status_code=422, detail="Les coordonnées GPS lat et lng sont requises.")

    kind = str(body.get("kind") or "bivouac").strip().lower()
    if kind not in {"bivouac", "danger", "fuel", "photo", "waypoint"}:
        kind = "bivouac"
    default_labels = {
        "bivouac": "Zone Bivouac",
        "danger": "Passage technique / Sable mou",
        "fuel": "Ravitaillement / Eau",
        "photo": "Point de vue",
        "waypoint": "Point de repère",
    }
    label = str(body.get("label") or default_labels.get(kind, "Repère")).strip()[:80]
    validated_photo = _decode_and_validate_pinpoint_jpeg(body.get("photo_base64"))
    human_name = _resolve_pilot_human_name(account, room_doc)
    now = datetime.now(UTC)
    room_name = room_doc["room_name"]
    pin_id = f"pin_{uuid.uuid4().hex[:8]}"

    photo_b64 = ""
    photo_url = ""
    if validated_photo is not None:
        raw_jpeg_bytes, photo_b64 = validated_photo
        photo_url = _build_pinpoint_photo_url(room_name, pin_id, request)
        await db_mod.pinpoint_media.update_one(
            {"room_name": room_name, "pin_id": pin_id},
            {
                "$set": {
                    "room_name": room_name,
                    "pin_id": pin_id,
                    "mime_type": "image/jpeg",
                    "size_bytes": len(raw_jpeg_bytes),
                    "sha256": hashlib.sha256(raw_jpeg_bytes).hexdigest(),
                    "photo_base64": photo_b64,
                    "created_by_uid": account.uid,
                    "created_at": now,
                }
            },
            upsert=True,
        )

    pinpoints: list[dict[str, Any]] = [
        {k: v for k, v in p.items() if k != "photo_base64"}
        for p in (room_doc.get("pinpoints") or [])
        if isinstance(p, dict)
    ]
    stored_pin: dict[str, Any] = {
        "id": pin_id,
        "kind": kind,
        "label": label,
        "lat": round(float(lat), 6),
        "lng": round(float(lng), 6),
        "created_by_uid": account.uid,
        "created_by_name": human_name,
        "created_at": now.isoformat(),
        "photo_url": photo_url,
    }
    if photo_b64:
        stored_pin["has_photo"] = True

    pinpoints.append(stored_pin)
    if len(pinpoints) > 100:
        evicted_ids = [
            str(p.get("id"))
            for p in pinpoints[:-100]
            if isinstance(p, dict) and p.get("id")
        ]
        pinpoints = pinpoints[-100:]
        if evicted_ids:
            await db_mod.pinpoint_media.delete_many(
                {"room_name": room_name, "pin_id": {"$in": evicted_ids}}
            )

    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {"$set": {"pinpoints": pinpoints, "updated_at": now}},
    )
    if kind == "danger":
        await notify_convoy_participants(
            room_doc,
            exclude_uid=account.uid,
            title=f"Danger signalé — {human_name}",
            body=label,
            data={
                "event": "convoy_pinpoint_danger",
                "room_name": room_name,
                "access_code": str(_extract_access_code(room_doc) or ""),
                "pin_id": pin_id,
            },
            high_priority=True,
        )

    updated_room_view = {**room_doc, "pinpoints": pinpoints}
    hydrated_pinpoints = await _hydrate_room_pinpoints(updated_room_view, request)
    hydrated_new_pin = next(
        (p for p in hydrated_pinpoints if p.get("id") == pin_id),
        _serialize_pinpoint_dto(
            stored_pin,
            room_name=room_name,
            photo_b64=photo_b64,
            request=request,
        ),
    )
    response_body = {
        "room_name": room_name,
        "access_code": room_doc.get("access_code"),
        "pinpoint": hydrated_new_pin,
        "pinpoints": hydrated_pinpoints,
    }
    return await save_idempotent_response(
        request,
        uid=account.uid,
        scope="convoy_pinpoint",
        target=room_name,
        idem_key=idem_key,
        response_body=response_body,
    )


@router.get("/v1/convoy/rooms/{code_or_room_name}/pinpoints/{pin_id}/photo.jpg")
@router.get("/v1/convoy/rooms/{code_or_room_name}/pinpoints/{pin_id}/photo", include_in_schema=False)
@router.get("/convoy/rooms/{code_or_room_name}/pinpoints/{pin_id}/photo.jpg", include_in_schema=False)
@router.get("/convoy/rooms/{code_or_room_name}/pinpoints/{pin_id}/photo", include_in_schema=False)
async def get_convoy_pinpoint_photo(
    code_or_room_name: str,
    pin_id: str,
    request: Request,
    account: Account = Depends(current_account),
):
    """Sert la photo JPEG compressée d'un repère tactique aux participants du convoi (actif ou terminé)."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")

    room_name = room_doc["room_name"]
    media_doc = await db_mod.pinpoint_media.find_one(
        {"room_name": room_name, "pin_id": pin_id},
        {"_id": 0, "photo_base64": 1, "sha256": 1},
    )
    raw_b64 = str((media_doc or {}).get("photo_base64") or "").strip()
    if not raw_b64:
        inline_pin = next(
            (
                p
                for p in (room_doc.get("pinpoints") or [])
                if isinstance(p, dict) and p.get("id") == pin_id
            ),
            None,
        )
        raw_b64 = str((inline_pin or {}).get("photo_base64") or "").strip()
    if not raw_b64:
        raise HTTPException(status_code=404, detail="Aucune photo associée à ce repère.")

    try:
        jpeg_bytes = base64.b64decode(raw_b64)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Photo introuvable.") from exc

    digest = str((media_doc or {}).get("sha256") or hashlib.sha256(jpeg_bytes).hexdigest())
    etag = f'"{digest}"'
    if_none_match = (request.headers.get("if-none-match") or "").strip()
    if if_none_match and etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
        )
    return Response(
        content=jpeg_bytes,
        media_type="image/jpeg",
        headers={
            "ETag": etag,
            "Cache-Control": "private, max-age=86400",
        },
    )


@router.delete("/v1/convoy/rooms/{code_or_room_name}/pinpoints/{pin_id}")
@router.delete("/convoy/rooms/{code_or_room_name}/pinpoints/{pin_id}", include_in_schema=False)
async def delete_convoy_pinpoint(
    code_or_room_name: str,
    pin_id: str,
    request: Request,
    account: Account = Depends(current_account),
):
    """Supprime un point d'intérêt tactique de la carte."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    _assert_convoy_editable(room_doc)

    pinpoints: list[dict[str, Any]] = [
        dict(p) for p in (room_doc.get("pinpoints") or []) if isinstance(p, dict)
    ]
    target = next((p for p in pinpoints if p.get("id") == pin_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Point d'intérêt introuvable.")

    is_leader = account.uid == room_doc.get("owner_uid") or account.platform_admin
    if not is_leader and target.get("created_by_uid") != account.uid:
        raise HTTPException(status_code=403, detail="Seul le Leader ou l'auteur peut supprimer ce repère.")

    new_pins = [p for p in pinpoints if p.get("id") != pin_id]
    now = datetime.now(UTC)
    await db_mod.rooms.update_one(
        {"room_name": room_doc["room_name"]},
        {"$set": {"pinpoints": new_pins, "updated_at": now}},
    )
    await db_mod.pinpoint_media.delete_one(
        {"room_name": room_doc["room_name"], "pin_id": pin_id}
    )
    hydrated_pins = await _hydrate_room_pinpoints(
        {**room_doc, "pinpoints": new_pins},
        request,
    )
    return {
        "room_name": room_doc["room_name"],
        "access_code": room_doc.get("access_code"),
        "deleted_id": pin_id,
        "pinpoints": hydrated_pins,
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/telemetry/sync")
@router.post("/convoy/rooms/{code_or_room_name}/telemetry/sync", include_in_schema=False)
async def sync_convoy_telemetry_batch(
    code_or_room_name: str,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Synchronise un lot de positions GPS (stockées hors-ligne ou relayées via LoRa Mesh) avec déduplication."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")

    points = body.get("points")
    if not isinstance(points, list) or not points:
        raise HTTPException(status_code=422, detail="Une liste non vide 'points' est requise.")
    if len(points) > 1000:
        raise HTTPException(status_code=422, detail="Maximum 1000 points par lot de synchronisation.")

    room_name = room_doc["room_name"]
    allowed_uids = set(room_doc.get("participant_uids") or [])
    now = datetime.now(UTC)
    now_ms = now.timestamp() * 1000.0

    created_at = room_doc.get("created_at")
    if isinstance(created_at, datetime):
        start_ms = (created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)).timestamp() * 1000.0
    else:
        start_ms = now_ms

    ops: list[UpdateOne] = []
    sos_alerts: list[dict[str, Any]] = []

    for pt in points:
        if not isinstance(pt, dict):
            continue
        lat = pt.get("lat")
        lng = pt.get("lng")
        if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
            continue

        raw_source = pt.get("participant") or pt.get("source_uid")
        if isinstance(raw_source, str) and raw_source.strip() in allowed_uids:
            source_uid = raw_source.strip()
        else:
            source_uid = account.uid

        relayed_by = account.uid if source_uid != account.uid else pt.get("relayed_by")
        capture_ts = float(pt.get("capture_ts") or pt.get("ts") or now_ms)
        pts_ms = max(0.0, capture_ts - start_ms)
        seq_num = pt.get("seq_num")
        transport = str(pt.get("transport") or ("lora_mesh" if relayed_by else "offline_sync"))
        is_sos = bool(pt.get("sos"))

        gps_doc: dict[str, Any] = {
            "lat": float(lat),
            "lng": float(lng),
            "altitude": float(pt.get("altitude") or 0.0),
        }
        if pt.get("bearing") is not None:
            gps_doc["bearing"] = float(pt["bearing"])

        tele_doc: dict[str, Any] = {
            "role": "leader" if source_uid == room_doc.get("owner_uid") else "member",
            "speed": float(pt.get("speed") or 0.0),
            "transport": transport,
            "sos": is_sos,
            "gps": gps_doc,
        }
        for optional_key in ("battery_v", "temp_c", "rssi_dbm", "snr_db", "seq_num", "ttl_hops"):
            raw_opt = pt.get(optional_key)
            if raw_opt is None or isinstance(raw_opt, bool):
                continue
            if optional_key == "battery_v":
                try:
                    b_val = float(raw_opt)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(b_val):
                    tele_doc["battery_v"] = round(b_val, 2)
            elif optional_key == "temp_c":
                try:
                    t_val = float(raw_opt)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(t_val):
                    tele_doc["temp_c"] = int(t_val) if t_val.is_integer() else round(t_val, 1)
            else:
                tele_doc[optional_key] = raw_opt
        if relayed_by:
            tele_doc["relayed_by"] = relayed_by

        dedup_filter: dict[str, Any] = {
            "room_name": room_name,
            "participant": source_uid,
            "capture_ts": capture_ts,
        }
        if seq_num is not None:
            dedup_filter = {
                "room_name": room_name,
                "participant": source_uid,
                "telemetry.seq_num": int(seq_num),
                "capture_ts": capture_ts,
            }

        doc_to_set = {
            "room_name": room_name,
            "participant": source_uid,
            "ts": capture_ts,
            "capture_ts": capture_ts,
            "pts_ms": pts_ms,
            "server_ts": now_ms,
            "telemetry": tele_doc,
            "inserted_at": now,
        }
        ops.append(UpdateOne(dedup_filter, {"$setOnInsert": doc_to_set}, upsert=True))

        if is_sos:
            sos_alerts.append(
                {
                    "room_name": room_name,
                    "participant": source_uid,
                    "type": "SOS_CONVOY",
                    "value": 1.0,
                    "message": str(pt.get("message") or f"Alerte SOS émise par {source_uid}"),
                    "lat": float(lat),
                    "lng": float(lng),
                    "transport": transport,
                    "pts_ms": pts_ms,
                    "ts": capture_ts,
                    "inserted_at": now,
                }
            )

    inserted_count = 0
    if ops:
        res = await db_mod.col.bulk_write(ops, ordered=False)
        inserted_count = res.upserted_count

    if sos_alerts:
        await db_mod.alerts.insert_many(sos_alerts)

    return {
        "room_name": room_name,
        "received": len(points),
        "inserted": inserted_count,
        "deduplicated": len(ops) - inserted_count,
        "sos_alerts_recorded": len(sos_alerts),
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/pings")
@router.post("/v1/convoy/rooms/{code_or_room_name}/quick-pings", include_in_schema=False)
@router.post("/convoy/rooms/{code_or_room_name}/pings", include_in_schema=False)
@router.post("/convoy/rooms/{code_or_room_name}/quick-pings", include_in_schema=False)
async def send_convoy_quick_ping(
    code_or_room_name: str,
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Émet un quick-ping tactique au convoi avec déduplication 24 h via Idempotency-Key."""
    idem_key = extract_idempotency_key(request)
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")
    _assert_convoy_editable(room_doc)

    is_leader = account.uid == room_doc.get("owner_uid") or account.platform_admin
    vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    v_entry = vmap.get(account.uid) if isinstance(vmap.get(account.uid), dict) else {}
    role = str(v_entry.get("role") or ("leader" if is_leader else "member")).strip().lower()
    if role == "observer" and not is_leader:
        raise HTTPException(
            status_code=403,
            detail="Les observateurs en lecture seule ne peuvent pas émettre de quick-ping.",
        )

    room_name = room_doc["room_name"]
    replay = await get_idempotent_replay(
        request,
        uid=account.uid,
        scope="convoy_ping",
        target=room_name,
        idem_key=idem_key,
    )
    if replay is not None:
        return replay

    raw_code = str(body.get("code") or body.get("preset") or body.get("type") or "").strip().lower()
    if not raw_code or not re.fullmatch(r"[a-z0-9_-]{2,40}", raw_code):
        raise HTTPException(
            status_code=422,
            detail="Un code de quick-ping valide (ex: all_ok, pause_5, obstacle_slow, sand_strap, fuel_check, regroup) est requis.",
        )

    preset_msg, preset_warn = QUICK_PING_PRESETS.get(raw_code, ("", False))
    human_name = _resolve_pilot_human_name(account, room_doc)
    raw_msg = str(body.get("message") or "").strip()
    clean_msg = (
        _sanitize_alert_text(raw_msg, uid=account.uid, replacement=human_name)[:180]
        if raw_msg
        else (preset_msg or f"Ping {raw_code}")
    )

    lat = body.get("lat")
    lng = body.get("lng")
    valid_lat = (
        round(float(lat), 6)
        if isinstance(lat, (int, float)) and not isinstance(lat, bool) and -90.0 <= float(lat) <= 90.0
        else None
    )
    valid_lng = (
        round(float(lng), 6)
        if isinstance(lng, (int, float)) and not isinstance(lng, bool) and -180.0 <= float(lng) <= 180.0
        else None
    )
    if valid_lat is None or valid_lng is None:
        valid_lat, valid_lng = None, None

    now = datetime.now(UTC)
    now_iso = _to_iso_utc(now) or now.isoformat()
    now_ms = now.timestamp() * 1000.0
    raw_ping_id = str(body.get("id") or "").strip()
    ping_id = (
        raw_ping_id[:64]
        if raw_ping_id and re.fullmatch(r"[A-Za-z0-9_.:-]{4,64}", raw_ping_id)
        else f"ping_{uuid.uuid4().hex[:10]}"
    )
    is_warning = bool(body.get("is_warning", preset_warn))
    vehicle_name = clean_vehicle_name(v_entry.get("vehicle_name") or account.vehicle_name)

    ping_record = {
        "id": ping_id,
        "room_name": room_name,
        "access_code": _extract_access_code(room_doc),
        "code": raw_code,
        "message": clean_msg,
        "is_warning": is_warning,
        "sender_uid": account.uid,
        "sender_name": human_name,
        "sender_vehicle": vehicle_name,
        "lat": valid_lat,
        "lng": valid_lng,
        "ts": now_ms,
        "created_at": now_iso,
        "inserted_at": now,
    }
    archived_ping = {k: v for k, v in ping_record.items() if k != "inserted_at"}

    await db_mod.pings.insert_one(dict(ping_record))
    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {
            "$set": {"updated_at": now},
            "$push": {
                "pings_history": {
                    "$each": [archived_ping],
                    "$slice": -200,
                }
            },
        },
    )

    if is_warning:
        await notify_convoy_participants(
            room_doc,
            exclude_uid=account.uid,
            title=f"Message convoi — {human_name}",
            body=clean_msg,
            data={
                "event": "convoy_quick_ping",
                "room_name": room_name,
                "access_code": str(_extract_access_code(room_doc) or ""),
                "ping_code": raw_code,
                "ping_id": ping_id,
            },
            high_priority=True,
        )

    public_ping = {
        "id": ping_id,
        "code": raw_code,
        "message": clean_msg,
        "is_warning": is_warning,
        "sender_name": human_name,
        "sender_vehicle": vehicle_name,
        "lat": valid_lat,
        "lng": valid_lng,
        "created_at": now_iso,
    }
    response_body = {
        "room_name": room_name,
        "access_code": _extract_access_code(room_doc),
        "ping": public_ping,
    }
    return await save_idempotent_response(
        request,
        uid=account.uid,
        scope="convoy_ping",
        target=room_name,
        idem_key=idem_key,
        response_body=response_body,
    )


@router.post("/v1/convoy/rooms/{code_or_room_name}/sos")
@router.post("/convoy/rooms/{code_or_room_name}/sos", include_in_schema=False)
async def trigger_convoy_sos(
    code_or_room_name: str,
    request: Request,
    body: dict[str, Any],
    account: Account = Depends(current_account),
):
    """Déclenche ou lève une alerte SOS / incident pour un véhicule du convoi (idempotent sur 24 h via Idempotency-Key)."""
    idem_key = extract_idempotency_key(request)
    room_doc = await _find_convoy_room(code_or_room_name)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")

    room_name = room_doc["room_name"]
    replay = await get_idempotent_replay(
        request,
        uid=account.uid,
        scope="convoy_sos",
        target=room_name,
        idem_key=idem_key,
    )
    if replay is not None:
        return replay

    alert_type = str(body.get("type") or "sos").strip().lower()
    now = datetime.now(UTC)
    now_ms = now.timestamp() * 1000.0

    if alert_type == "clear":
        await db_mod.rooms.update_one(
            {"room_name": room_name},
            {
                "$unset": {f"vehicle_map.{account.uid}.active_alert": ""},
                "$set": {"updated_at": now},
            },
        )
        clear_body = {"room_name": room_name, "uid": account.uid, "active_alert": None}
        return await save_idempotent_response(
            request,
            uid=account.uid,
            scope="convoy_sos",
            target=room_name,
            idem_key=idem_key,
            response_body=clear_body,
        )

    source = _normalize_sos_source(body.get("source"))
    raw_g_force = body.get("g_force")
    g_force: float | None = None
    if raw_g_force is not None:
        if isinstance(raw_g_force, bool) or not isinstance(raw_g_force, (int, float)):
            raise HTTPException(status_code=422, detail="g_force doit être un nombre valide.")
        g_force = round(float(raw_g_force), 2)

    human_name = _resolve_pilot_human_name(account, room_doc)
    raw_msg = body.get("message")
    if raw_msg and str(raw_msg).strip():
        message = _sanitize_alert_text(str(raw_msg), uid=account.uid, replacement=human_name)
    elif source == "auto_crash":
        message = (
            f"Choc détecté automatiquement ({g_force:.1f}G) — {human_name}"
            if g_force is not None
            else f"Choc détecté automatiquement — {human_name}"
        )
    elif source == "inactivity":
        message = f"Alerte inactivité détectée — {human_name}"
    else:
        message = f"SOS déclenché par {human_name}"

    lat = body.get("lat")
    lng = body.get("lng")
    alert_payload = {
        "type": alert_type.upper(),
        "source": source,
        "g_force": g_force,
        "message": message,
        "lat": float(lat) if isinstance(lat, (int, float)) else None,
        "lng": float(lng) if isinstance(lng, (int, float)) else None,
        "triggered_at": now.isoformat(),
    }
    alert_doc = {
        "room_name": room_name,
        "participant": human_name,
        "participant_uid": account.uid,
        "type": f"CONVOY_{alert_type.upper()}",
        "source": source,
        "g_force": g_force,
        "value": 1.0,
        "message": message,
        "lat": alert_payload["lat"],
        "lng": alert_payload["lng"],
        "pts_ms": 0.0,
        "ts": now_ms,
        "inserted_at": now,
    }
    archived_alert = {
        **alert_doc,
        "inserted_at": _to_iso_utc(now) or now.isoformat(),
    }
    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {
            "$set": {
                f"vehicle_map.{account.uid}.active_alert": alert_payload,
                "updated_at": now,
            },
            "$push": {
                "alerts_history": {
                    "$each": [archived_alert],
                    "$slice": -200,
                }
            },
        },
    )
    await db_mod.alerts.insert_one(dict(alert_doc))

    is_auto_crash = alert_type == "sos" and source == "auto_crash"
    if is_auto_crash:
        push_title = f"🚨 CHOC DÉTECTÉ — {human_name}"
        push_body = (
            message
            if (g_force is None or f"{g_force:.1f}" in message or "g)" in message.lower())
            else f"{message} ({g_force:.1f}G)"
        )
    else:
        push_title = f"SOS — {human_name}"
        push_body = message

    push_data: dict[str, Any] = {
        "event": "convoy_sos",
        "source": source,
        "room_name": room_name,
        "access_code": str(_extract_access_code(room_doc) or ""),
        "alert_type": alert_type.upper(),
        "pilot_name": human_name,
    }
    if g_force is not None:
        push_data["g_force"] = str(g_force)

    await notify_convoy_participants(
        room_doc,
        exclude_uid=account.uid,
        title=push_title,
        body=push_body,
        data=push_data,
        high_priority=True,
    )
    sos_response = {"room_name": room_name, "uid": account.uid, "active_alert": alert_payload}
    return await save_idempotent_response(
        request,
        uid=account.uid,
        scope="convoy_sos",
        target=room_name,
        idem_key=idem_key,
        response_body=sos_response,
    )


@router.post("/v1/convoy/rooms/{code_or_room_name}/share-link")
@router.post("/convoy/rooms/{code_or_room_name}/share-link", include_in_schema=False)
async def create_convoy_live_share_link(
    code_or_room_name: str,
    account: Account = Depends(current_account),
):
    """Génère (ou réutilise) un lien public sécurisé de suivi temps réel (« Live Track ») pour la famille / l'assistance."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    _assert_convoy_editable(room_doc)

    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")

    is_leader = account.uid == room_doc.get("owner_uid") or account.platform_admin
    vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    v_entry = vmap.get(account.uid) if isinstance(vmap.get(account.uid), dict) else {}
    role = str(v_entry.get("role") or ("leader" if is_leader else "member")).strip().lower()

    if role == "observer" and not is_leader:
        raise HTTPException(
            status_code=403,
            detail="Les observateurs ne peuvent pas partager le lien de suivi live.",
        )
    if room_doc.get("locked") and not is_leader:
        raise HTTPException(
            status_code=403,
            detail="Le salon est verrouillé : seul le Leader peut générer le lien de suivi.",
        )

    now = datetime.now(UTC)
    end_dt = _parse_iso_or_date(
        room_doc.get("end_date") or room_doc.get("scheduled_end_at"),
        now + timedelta(hours=24),
    )
    default_expiry = max(now + timedelta(hours=24), end_dt + timedelta(hours=12))

    existing_token = str(room_doc.get("live_share_token") or "").strip()
    if existing_token:
        expires_iso = (
            _to_iso_utc(room_doc.get("live_share_expires_at"))
            or _to_iso_utc(default_expiry)
            or default_expiry.isoformat()
        )
        token = existing_token
    else:
        token = secrets.token_urlsafe(18)
        expires_iso = _to_iso_utc(default_expiry) or default_expiry.isoformat()
        await db_mod.rooms.update_one(
            {"room_name": room_doc["room_name"]},
            {
                "$set": {
                    "live_share_token": token,
                    "live_share_created_by_uid": account.uid,
                    "live_share_created_at": now,
                    "live_share_expires_at": default_expiry,
                    "updated_at": now,
                }
            },
        )

    base_url = _live_track_base_url()
    return {
        "token": token,
        "url": f"{base_url}/{token}",
        "expires_at": expires_iso,
    }


def _merge_convoy_alerts(
    db_alerts: list[dict[str, Any]],
    archived_alerts: Any,
    *,
    limit: int = 200,
    keep_internal_uid: bool = False,
) -> list[dict[str, Any]]:
    """Fusionne et déduplique les alertes de `db.alerts` et de `room_state.alerts_history`."""
    merged: list[dict[str, Any]] = []
    seen: set[tuple[str, str, float]] = set()
    sources: list[dict[str, Any]] = []
    for src in (db_alerts or [], archived_alerts or []):
        if isinstance(src, list):
            for item in src:
                if isinstance(item, dict):
                    sources.append(item)

    for raw in sources:
        internal_uid = raw.get("participant_uid")
        item = _sanitize_alert_doc_for_api(raw)
        if keep_internal_uid and internal_uid:
            item["participant_uid"] = internal_uid
        try:
            ts_val = float(item.get("ts") or 0.0)
        except (TypeError, ValueError):
            ts_val = 0.0
        item["ts"] = ts_val
        dedup_key = (
            str(item.get("participant") or ""),
            str(item.get("type") or ""),
            round(ts_val, 1),
        )
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        merged.append(item)

    merged.sort(key=lambda a: float(a.get("ts") or 0.0), reverse=True)
    return merged[:limit]


def _point_to_segment_distance_deg(
    pt: dict[str, Any],
    start: dict[str, Any],
    end: dict[str, Any],
) -> float:
    px, py = float(pt["lng"]), float(pt["lat"])
    x1, y1 = float(start["lng"]), float(start["lat"])
    x2, y2 = float(end["lng"]), float(end["lat"])
    dx, dy = x2 - x1, y2 - y1
    if dx == 0.0 and dy == 0.0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _simplify_track_douglas_peucker(
    pts: list[dict[str, Any]],
    *,
    epsilon_deg: float = 0.00015,
    max_points: int = 250,
) -> list[dict[str, Any]]:
    """Simplifie une trace GPS par Douglas-Peucker (itératif) et supprime les timestamps fins pour l'archivage > 90 j."""
    if not pts:
        return []
    n = len(pts)
    if n <= 2:
        selected = pts
    else:
        keep = [False] * n
        keep[0] = True
        keep[n - 1] = True
        stack: list[tuple[int, int]] = [(0, n - 1)]
        while stack:
            start_i, end_i = stack.pop()
            if end_i - start_i <= 1:
                continue
            max_dist = -1.0
            max_idx = -1
            for idx in range(start_i + 1, end_i):
                dist = _point_to_segment_distance_deg(pts[idx], pts[start_i], pts[end_i])
                if dist > max_dist:
                    max_dist = dist
                    max_idx = idx
            if max_dist > epsilon_deg and max_idx != -1:
                keep[max_idx] = True
                stack.append((start_i, max_idx))
                stack.append((max_idx, end_i))
        selected = [pts[i] for i in range(n) if keep[i]]

    if len(selected) > max_points:
        step = max(1, len(selected) // max_points)
        decimated = selected[::step]
        if decimated[-1] is not selected[-1]:
            decimated.append(selected[-1])
        selected = decimated[:max_points]

    return [
        {
            "lat": round(float(p["lat"]), 5),
            "lng": round(float(p["lng"]), 5),
            "altitude": round(float(p.get("altitude") or 0.0), 1),
        }
        for p in selected
    ]


async def _compute_convoy_summary_and_tracks(
    room_doc: dict[str, Any],
    *,
    include_tracks: bool = False,
    max_points_per_vehicle: int = 300,
    simplify_for_archive: bool = False,
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Calcule les statistiques globales d'un convoi et (optionnellement) les traces GPS réelles par véhicule.

    Lorsque les points bruts de `db.telemetry` ont expiré (TTL 90 jours), préserve automatiquement
    les statistiques figées (`room_doc["summary"]`) et les traces simplifiées (`room_doc["archived_tracks"]`).
    """
    room_name = room_doc["room_name"]
    cursor = (
        db_mod.col.find(
            {"room_name": room_name},
            {"_id": 0, "participant": 1, "capture_ts": 1, "ts": 1, "telemetry": 1},
        )
        .sort("capture_ts", 1)
        .limit(10_000)
    )
    raw_docs = await cursor.to_list(length=10_000)

    # Repli transparent après expiration TTL 90 j des points GPS bruts
    saved_summary = room_doc.get("summary") if isinstance(room_doc.get("summary"), dict) else None
    saved_archived_tracks = (
        room_doc.get("archived_tracks")
        if isinstance(room_doc.get("archived_tracks"), dict)
        else {}
    )
    if not raw_docs and (saved_summary or saved_archived_tracks):
        checklist = [it for it in (room_doc.get("checklist") or []) if isinstance(it, dict)]
        checklist_done = sum(1 for it in checklist if _is_checklist_item_ready(it))
        alerts_count = await db_mod.alerts.count_documents({"room_name": room_name})
        preserved = dict(saved_summary or {})
        preserved["checklist_completed_count"] = checklist_done
        preserved["checklist_total_count"] = len(checklist)
        preserved["alerts_count"] = max(int(preserved.get("alerts_count") or 0), int(alerts_count))
        tracks_out = (
            {str(k): list(v) for k, v in saved_archived_tracks.items() if isinstance(v, list)}
            if include_tracks
            else {}
        )
        return preserved, tracks_out

    by_vehicle: dict[str, list[dict[str, Any]]] = {}
    vehicle_max_temp_raw: dict[str, float] = {}
    vehicle_min_batt_raw: dict[str, float] = {}
    max_speed = 0.0
    max_alt: float | None = None
    min_alt: float | None = None

    for doc in raw_docs:
        raw_p = str(doc.get("participant") or "").split(":", 1)[0]
        if not raw_p:
            continue
        tele = doc.get("telemetry") if isinstance(doc.get("telemetry"), dict) else {}

        # Mesures OBD-II ELM327 (température liquide refroidissement °C et tension batterie V)
        raw_temp = tele.get("temp_c")
        if (
            isinstance(raw_temp, (int, float))
            and not isinstance(raw_temp, bool)
            and math.isfinite(float(raw_temp))
        ):
            t_val = float(raw_temp)
            if -60.0 <= t_val <= 215.0:
                prev_t = vehicle_max_temp_raw.get(raw_p)
                if prev_t is None or t_val > prev_t:
                    vehicle_max_temp_raw[raw_p] = t_val

        raw_batt = tele.get("battery_v")
        if (
            isinstance(raw_batt, (int, float))
            and not isinstance(raw_batt, bool)
            and math.isfinite(float(raw_batt))
        ):
            b_val = float(raw_batt)
            if 1.0 <= b_val <= 25.4:
                prev_b = vehicle_min_batt_raw.get(raw_p)
                if prev_b is None or b_val < prev_b:
                    vehicle_min_batt_raw[raw_p] = b_val

        gps = tele.get("gps") if isinstance(tele.get("gps"), dict) else {}
        lat = gps.get("lat")
        lng = gps.get("lng")
        if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
            continue
        speed = float(tele.get("speed") or 0.0)
        alt = float(gps.get("altitude") or 0.0)
        if speed > max_speed:
            max_speed = speed
        if max_alt is None or alt > max_alt:
            max_alt = alt
        if min_alt is None or alt < min_alt:
            min_alt = alt

        by_vehicle.setdefault(raw_p, []).append(
            {
                "lat": round(float(lat), 6),
                "lng": round(float(lng), 6),
                "altitude": round(alt, 1),
                "speed": round(speed, 1),
                "transport": str(tele.get("transport") or "4g"),
                "sos": bool(tele.get("sos")),
                "ts": float(doc.get("capture_ts") or doc.get("ts") or 0.0),
            }
        )

    vehicle_distances: dict[str, float] = {}
    sampled_tracks: dict[str, list[dict[str, Any]]] = {}
    for uid, pts in by_vehicle.items():
        dist = 0.0
        for i in range(1, len(pts)):
            d = _haversine_km(
                pts[i - 1]["lat"],
                pts[i - 1]["lng"],
                pts[i]["lat"],
                pts[i]["lng"],
            )
            # Ignorer les sauts GPS aberrants (> 25 km entre deux points consécutifs)
            if d <= 25.0:
                dist += d
        vehicle_distances[uid] = round(dist, 2)
        if include_tracks:
            if simplify_for_archive:
                sampled_tracks[uid] = _simplify_track_douglas_peucker(
                    pts,
                    max_points=min(250, max_points_per_vehicle),
                )
            elif len(pts) <= max_points_per_vehicle:
                sampled_tracks[uid] = pts
            else:
                step = max(1, len(pts) // max_points_per_vehicle)
                sampled = pts[::step]
                if sampled[-1] != pts[-1]:
                    sampled.append(pts[-1])
                sampled_tracks[uid] = sampled

    actual_distance_km = round(max(vehicle_distances.values(), default=0.0), 2)
    alerts_count = await db_mod.alerts.count_documents({"room_name": room_name})
    checklist = [it for it in (room_doc.get("checklist") or []) if isinstance(it, dict)]
    checklist_done = sum(1 for it in checklist if _is_checklist_item_ready(it))
    hist_participants = _serialize_participants(room_doc, use_history=True)
    planned_route = list(room_doc.get("planned_route") or [])

    summary: dict[str, Any] = {
        "total_participants": len(hist_participants),
        "total_telemetry_points": len(raw_docs),
        "planned_distance_km": float(
            room_doc.get("planned_distance_km")
            or _compute_route_distance_km(planned_route)
        ),
        "actual_distance_km": actual_distance_km,
        "vehicle_distances_km": vehicle_distances,
        "max_speed_kmh": round(max_speed, 1),
        "max_altitude_m": round(max_alt, 1) if max_alt is not None else 0.0,
        "min_altitude_m": round(min_alt, 1) if min_alt is not None else 0.0,
        "checklist_completed_count": checklist_done,
        "checklist_total_count": len(checklist),
        "alerts_count": int(alerts_count),
    }

    vehicle_max_engine_temp_c: dict[str, int | float] = {
        uid: (int(round(val)) if abs(val - round(val)) < 1e-6 else round(val, 1))
        for uid, val in vehicle_max_temp_raw.items()
    }
    vehicle_min_battery_v: dict[str, float] = {
        uid: round(val, 2)
        for uid, val in vehicle_min_batt_raw.items()
    }
    if vehicle_max_engine_temp_c:
        summary["vehicle_max_engine_temp_c"] = vehicle_max_engine_temp_c
        summary["max_engine_temp_c"] = max(vehicle_max_engine_temp_c.values())
    if vehicle_min_battery_v:
        summary["vehicle_min_battery_v"] = vehicle_min_battery_v
        summary["min_battery_v"] = min(vehicle_min_battery_v.values())
    obd_uids = sorted(set(vehicle_max_engine_temp_c) | set(vehicle_min_battery_v))
    if obd_uids:
        vehicle_obd: dict[str, dict[str, int | float]] = {}
        for uid in obd_uids:
            obd_entry: dict[str, int | float] = {}
            if uid in vehicle_max_engine_temp_c:
                obd_entry["max_engine_temp_c"] = vehicle_max_engine_temp_c[uid]
            if uid in vehicle_min_battery_v:
                obd_entry["min_battery_v"] = vehicle_min_battery_v[uid]
            if obd_entry:
                vehicle_obd[uid] = obd_entry
        if vehicle_obd:
            summary["vehicle_obd"] = vehicle_obd

    return summary, sampled_tracks


async def _leave_convoy_room_internal(
    room_doc: dict[str, Any],
    uid: str,
    redis_client: Any,
    *,
    keep_open: bool = False,
) -> dict[str, Any]:
    """Logique réutilisable de sortie de salon (passation Leader -> V2 ou clôture si dernier participant)."""
    room_name = room_doc["room_name"]
    if room_doc.get("finished"):
        return {
            "room_name": room_name,
            "left": True,
            "finished": True,
            "uid": uid,
            "new_owner_uid": room_doc.get("owner_uid"),
            "leader_transferred": False,
        }

    now = datetime.now(UTC)
    remaining_uids = [
        u for u in (room_doc.get("participant_uids") or []) if u != uid
    ]
    recording_ops = [
        u for u in (room_doc.get("recording_operator_uids") or []) if u != uid
    ]
    raw_vmap = room_doc.get("vehicle_map")
    vehicle_map: dict[str, Any] = (
        {k: dict(v) if isinstance(v, dict) else v for k, v in raw_vmap.items()}
        if isinstance(raw_vmap, dict)
        else {}
    )

    if not remaining_uids and keep_open:
        await _remove_livekit_participant(room_name, uid)
        await db_mod.rooms.update_one(
            {"room_name": room_name},
            {"$set": {"participants": [], "count": 0, "updated_at": now}},
        )
        return {
            "room_name": room_name,
            "left": True,
            "finished": False,
            "uid": uid,
            "new_owner_uid": room_doc.get("owner_uid"),
            "leader_transferred": False,
        }

    vehicle_map.pop(uid, None)

    # Si plus aucun véhicule ne reste dans le convoi, on clôture proprement le salon vide tout en préservant l'historique
    if not remaining_uids:
        summary, archived_tracks = await _compute_convoy_summary_and_tracks(
            room_doc,
            include_tracks=True,
            simplify_for_archive=True,
        )
        db_alerts = (
            await db_mod.alerts.find({"room_name": room_name}, {"_id": 0})
            .sort("ts", -1)
            .limit(200)
            .to_list(length=200)
        )
        merged_alerts = _merge_convoy_alerts(
            db_alerts,
            room_doc.get("alerts_history"),
            limit=200,
            keep_internal_uid=True,
        )
        summary["alerts_count"] = max(int(summary.get("alerts_count") or 0), len(merged_alerts))
        close_fields: dict[str, Any] = {
            "participant_uids": [],
            "recording_operator_uids": [],
            "vehicle_map": {},
            "participants": [],
            "count": 0,
            "recording": False,
            "finished": True,
            "ended_at": now,
            "summary": summary,
            "alerts_history": merged_alerts,
            "updated_at": now,
        }
        if archived_tracks:
            close_fields["archived_tracks"] = archived_tracks
        await db_mod.rooms.update_one(
            {"room_name": room_name},
            {"$set": close_fields},
        )
        await _close_livekit_room(room_name, redis_client)
        from routers.clubs_roadbooks import clear_club_active_convoy_if_matching

        await clear_club_active_convoy_if_matching(room_doc)
        return {
            "room_name": room_name,
            "left": True,
            "finished": True,
            "uid": uid,
            "new_owner_uid": None,
            "leader_transferred": False,
        }

    # Passation automatique du rôle Leader au véhicule suivant (V2) si le Leader quitte le convoi
    was_leader = uid == room_doc.get("owner_uid")
    if was_leader:
        new_owner_uid = remaining_uids[0]
        if new_owner_uid not in recording_ops:
            recording_ops.append(new_owner_uid)
        if isinstance(vehicle_map.get(new_owner_uid), dict):
            vehicle_map[new_owner_uid]["role"] = "leader"
        else:
            vehicle_map[new_owner_uid] = {"name": new_owner_uid, "role": "leader"}
    else:
        new_owner_uid = room_doc.get("owner_uid")

    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {
            "$set": {
                "owner_uid": new_owner_uid,
                "participant_uids": remaining_uids,
                "recording_operator_uids": recording_ops,
                "vehicle_map": vehicle_map,
                "updated_at": now,
            }
        },
    )
    await _remove_livekit_participant(room_name, uid)
    return {
        "room_name": room_name,
        "left": True,
        "finished": False,
        "uid": uid,
        "new_owner_uid": new_owner_uid,
        "leader_transferred": was_leader,
    }


@router.post("/v1/convoy/rooms/{code_or_room_name}/leave")
@router.post("/convoy/rooms/{code_or_room_name}/leave", include_in_schema=False)
async def leave_convoy_room(
    code_or_room_name: str,
    request: Request,
    body: dict[str, Any] | None = Body(default=None),
    account: Account = Depends(current_account),
):
    """Permet à un pilote (y compris le Leader) de quitter sans fermer le salon : si le Leader part, V2 devient Leader."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")

    keep_open = bool((body or {}).get("keep_open", False))
    return await _leave_convoy_room_internal(
        room_doc,
        account.uid,
        getattr(request.app.state, "redis", None),
        keep_open=keep_open,
    )


@router.post("/v1/convoy/rooms/{code_or_room_name}/end")
@router.post("/convoy/rooms/{code_or_room_name}/end", include_in_schema=False)
async def end_convoy_room(
    code_or_room_name: str,
    request: Request,
    account: Account = Depends(current_account),
):
    """Clôture définitivement le salon pour tout le convoi, archive le résumé d'expédition et détruit la room LiveKit."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if account.uid != room_doc.get("owner_uid") and not account.platform_admin:
        raise HTTPException(
            status_code=403,
            detail="Seul le Leader actif du salon peut clôturer l'expédition.",
        )

    room_name = room_doc["room_name"]
    now = datetime.now(UTC)
    summary, archived_tracks = await _compute_convoy_summary_and_tracks(
        room_doc,
        include_tracks=True,
        simplify_for_archive=True,
    )
    db_alerts = (
        await db_mod.alerts.find({"room_name": room_name}, {"_id": 0})
        .sort("ts", -1)
        .limit(200)
        .to_list(length=200)
    )
    merged_alerts = _merge_convoy_alerts(
        db_alerts,
        room_doc.get("alerts_history"),
        limit=200,
        keep_internal_uid=True,
    )
    summary["alerts_count"] = max(int(summary.get("alerts_count") or 0), len(merged_alerts))
    end_set_fields: dict[str, Any] = {
        "finished": True,
        "ended_at": now,
        "ended_by_uid": account.uid,
        "summary": summary,
        "alerts_history": merged_alerts,
        "count": 0,
        "participants": [],
        "recording": False,
        "updated_at": now,
    }
    if archived_tracks:
        end_set_fields["archived_tracks"] = archived_tracks
    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {"$set": end_set_fields},
    )
    await _close_livekit_room(room_name, getattr(request.app.state, "redis", None))
    from routers.clubs_roadbooks import clear_club_active_convoy_if_matching

    await clear_club_active_convoy_if_matching(room_doc)
    await notify_convoy_participants(
        room_doc,
        exclude_uid=account.uid,
        title="Convoi terminé",
        body=f"{account.display_name} a clôturé l'expédition {room_doc.get('title') or room_name}.",
        data={
            "event": "convoy_ended",
            "room_name": room_name,
            "access_code": str(_extract_access_code(room_doc) or ""),
        },
        high_priority=False,
    )
    return {
        "room_name": room_name,
        "access_code": _extract_access_code(room_doc),
        "finished": True,
        "ended_at": _to_iso_utc(now) or now.isoformat(),
        "summary": summary,
    }


@router.get("/v1/convoy/history")
@router.get("/convoy/history", include_in_schema=False)
async def list_convoy_history(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    account: Account = Depends(current_account),
):
    """Retourne l'historique complet et paginé des convois (actifs et terminés) auxquels l'utilisateur a participé."""
    query = {
        "mode": "convoy",
        "$or": [
            {"owner_uid": account.uid},
            {"participant_uids": account.uid},
            {"history_participant_uids": account.uid},
        ],
    }
    docs = (
        await db_mod.rooms.find(query, {"_id": 0})
        .sort("created_at", -1)
        .to_list(length=5000)
    )

    convoys: list[dict[str, Any]] = []
    for raw_doc in docs:
        doc = await _reconcile_convoy_lifecycle(raw_doc)
        participants = _serialize_participants(doc, use_history=True)
        created_at_iso = _ensure_created_at_iso(doc)
        ended_at_iso = _to_iso_utc(doc.get("ended_at"))
        start_date_iso = (
            _to_iso_utc(doc.get("start_date") or doc.get("scheduled_at"))
            or created_at_iso
        )
        end_date_iso = _to_iso_utc(doc.get("end_date") or doc.get("scheduled_end_at"))
        finished = _is_convoy_finished(doc)
        access_code = _extract_access_code(doc)

        checklist = _normalize_checklist(doc.get("checklist"), created_at_iso)
        checklist_done = sum(1 for it in checklist if _is_checklist_item_ready(it))
        checklist_total = len(checklist)

        planned_route = list(doc.get("planned_route") or [])
        planned_dist = float(
            doc.get("planned_distance_km")
            or _compute_route_distance_km(planned_route)
        )
        pinpoints_count = len(doc.get("pinpoints") or [])
        archived_alerts_count = len(doc.get("alerts_history") or [])

        raw_summary = doc.get("summary")
        if isinstance(raw_summary, dict):
            alerts_count = max(int(raw_summary.get("alerts_count") or 0), archived_alerts_count)
            summary = {
                **raw_summary,
                "checklist_completed_count": checklist_done,
                "checklist_total_count": checklist_total,
                "alerts_count": alerts_count,
            }
        else:
            alerts_count = archived_alerts_count
            summary = {
                "total_participants": len(participants),
                "planned_distance_km": planned_dist,
                "actual_distance_km": 0.0,
                "max_speed_kmh": 0.0,
                "checklist_completed_count": checklist_done,
                "checklist_total_count": checklist_total,
                "alerts_count": alerts_count,
            }

        convoys.append(
            {
                "room_name": doc["room_name"],
                "access_code": access_code,
                "title": doc.get("title") or doc["room_name"],
                "owner_uid": doc.get("owner_uid"),
                "is_leader": account.uid == doc.get("owner_uid"),
                "finished": finished,
                "locked": bool(doc.get("locked")),
                "start_date": start_date_iso,
                "end_date": end_date_iso,
                "created_at": created_at_iso,
                "ended_at": ended_at_iso,
                "planned_route": planned_route,
                "planned_distance_km": planned_dist,
                "checklist_completed_count": checklist_done,
                "checklist_total_count": checklist_total,
                "pinpoints_count": pinpoints_count,
                "alerts_count": alerts_count,
                "participants": participants,
                "summary": summary,
            }
        )

    convoys.sort(
        key=lambda item: (
            item["created_at"],
            item.get("start_date") or "",
            item["room_name"],
        ),
        reverse=True,
    )
    total_count = len(convoys)
    page = convoys[offset : offset + limit]

    return {
        "count": len(page),
        "total_count": total_count,
        "offset": offset,
        "limit": limit,
        "convoys": page,
    }


@router.get("/v1/convoy/rooms/{code_or_room_name}/summary")
@router.get("/convoy/rooms/{code_or_room_name}/summary", include_in_schema=False)
async def get_convoy_room_summary(
    code_or_room_name: str,
    request: Request,
    account: Account = Depends(current_account),
):
    """Retourne le dossier complet d'un convoi (dates, participants avec photos, tracé prévu, trace GPS réelle, checklist et alertes)."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce convoi.")

    room_doc = await _reconcile_convoy_lifecycle(room_doc)
    room_name = room_doc["room_name"]
    created_at_iso = _ensure_created_at_iso(room_doc)
    ended_at_iso = _to_iso_utc(room_doc.get("ended_at"))
    start_date_iso = (
        _to_iso_utc(room_doc.get("start_date") or room_doc.get("scheduled_at"))
        or created_at_iso
    )
    end_date_iso = _to_iso_utc(room_doc.get("end_date") or room_doc.get("scheduled_end_at"))
    finished = _is_convoy_finished(room_doc)
    access_code = _extract_access_code(room_doc)

    summary, recorded_tracks = await _compute_convoy_summary_and_tracks(
        room_doc,
        include_tracks=True,
    )
    participants = _serialize_participants(room_doc, use_history=True)
    v_max_temp = (
        summary.get("vehicle_max_engine_temp_c")
        if isinstance(summary.get("vehicle_max_engine_temp_c"), dict)
        else {}
    )
    v_min_batt = (
        summary.get("vehicle_min_battery_v")
        if isinstance(summary.get("vehicle_min_battery_v"), dict)
        else {}
    )
    for p in participants:
        p_uid = p.get("uid")
        if p_uid in v_max_temp:
            p["max_engine_temp_c"] = v_max_temp[p_uid]
        if p_uid in v_min_batt:
            p["min_battery_v"] = v_min_batt[p_uid]

    planned_route = list(room_doc.get("planned_route") or [])
    checklist = _normalize_checklist(room_doc.get("checklist"), created_at_iso)

    alerts_docs = (
        await db_mod.alerts.find({"room_name": room_name}, {"_id": 0})
        .sort("ts", -1)
        .limit(200)
        .to_list(length=200)
    )
    merged_alerts = _merge_convoy_alerts(alerts_docs, room_doc.get("alerts_history"), limit=200)
    summary["alerts_count"] = max(
        int(summary.get("alerts_count") or 0),
        len(merged_alerts),
        int((room_doc.get("summary") or {}).get("alerts_count") or 0),
    )

    return {
        "room_name": room_name,
        "access_code": access_code,
        "title": room_doc.get("title") or room_name,
        "owner_uid": room_doc.get("owner_uid"),
        "is_leader": account.uid == room_doc.get("owner_uid"),
        "finished": finished,
        "start_date": start_date_iso,
        "end_date": end_date_iso,
        "created_at": created_at_iso,
        "ended_at": ended_at_iso,
        "participants": participants,
        "planned_route": planned_route,
        "planned_distance_km": float(
            room_doc.get("planned_distance_km")
            or _compute_route_distance_km(planned_route)
        ),
        "checklist": checklist,
        "pinpoints": await _hydrate_room_pinpoints(room_doc, request),
        "alerts": merged_alerts,
        "summary": summary,
        "recorded_tracks": recorded_tracks,
    }


@router.get("/v1/convoy/rooms/{code_or_room_name}/export.gpx")
@router.get("/convoy/rooms/{code_or_room_name}/export.gpx", include_in_schema=False)
async def export_convoy_room_gpx(
    code_or_room_name: str,
    account: Account = Depends(current_account),
):
    """Exporte le tracé prévu, les pinpoints tactiques et les traces GPS réelles du convoi au format standard GPX 1.1."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce convoi.")

    _, recorded_tracks = await _compute_convoy_summary_and_tracks(
        room_doc,
        include_tracks=True,
        max_points_per_vehicle=2000,
    )
    title = xml_escape(str(room_doc.get("title") or room_doc["room_name"]))
    code = xml_escape(str(room_doc.get("access_code") or "WAYKOO"))
    participants_by_uid = {
        p["uid"]: p for p in _serialize_participants(room_doc, use_history=True)
    }

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="Waykoo 4x4 Expedition" xmlns="http://www.topografix.com/GPX/1/1">',
        f"  <metadata><name>{title} ({code})</name></metadata>",
    ]

    for pin in room_doc.get("pinpoints") or []:
        if not isinstance(pin, dict):
            continue
        p_lat = pin.get("lat")
        p_lng = pin.get("lng")
        if isinstance(p_lat, (int, float)) and isinstance(p_lng, (int, float)):
            p_name = xml_escape(str(pin.get("label") or pin.get("kind") or "Repère"))
            p_type = xml_escape(str(pin.get("kind") or "waypoint"))
            lines.append(
                f'  <wpt lat="{p_lat:.6f}" lon="{p_lng:.6f}"><name>{p_name}</name><type>{p_type}</type></wpt>'
            )

    planned_route = list(room_doc.get("planned_route") or [])
    if planned_route:
        lines.append(f"  <rte><name>Tracé prévu — {title}</name>")
        for wp in planned_route:
            w_name = xml_escape(str(wp.get("name") or "Étape"))
            lines.append(
                f'    <rtept lat="{float(wp["lat"]):.6f}" lon="{float(wp["lng"]):.6f}"><name>{w_name}</name></rtept>'
            )
        lines.append("  </rte>")

    for uid, pts in recorded_tracks.items():
        p_info = participants_by_uid.get(uid) or {}
        trk_name = xml_escape(
            f"{p_info.get('slot', '')} {p_info.get('name', uid)} ({p_info.get('vehicle_name', '4x4')})".strip()
        )
        lines.append(f"  <trk><name>{trk_name}</name><trkseg>")
        for pt in pts:
            ele = float(pt.get("altitude") or 0.0)
            lines.append(
                f'    <trkpt lat="{float(pt["lat"]):.6f}" lon="{float(pt["lng"]):.6f}"><ele>{ele:.1f}</ele></trkpt>'
            )
        lines.append("  </trkseg></trk>")

    lines.append("</gpx>")
    gpx_xml = "\n".join(lines)
    filename = f"waykoo-{code.lower()}.gpx"
    return Response(
        content=gpx_xml,
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/v1/convoy/rooms/{code_or_room_name}/telemetry")
@router.get("/convoy/rooms/{code_or_room_name}/telemetry", include_in_schema=False)
async def get_convoy_telemetry_history(
    code_or_room_name: str,
    limit: int = 2000,
    account: Account = Depends(current_account),
):
    """Retourne l'historique GPS ordonné d'un salon pour le replay post-expédition (Journal du Trip)."""
    room_doc = await _find_convoy_room(code_or_room_name, include_finished=True)
    if not can_join_room(account, room_doc):
        raise HTTPException(status_code=403, detail="Accès refusé à ce salon.")

    safe_limit = max(1, min(10_000, int(limit)))
    room_name = room_doc["room_name"]
    cursor = (
        db_mod.col.find({"room_name": room_name}, {"_id": 0, "_id_redis": 0, "packet_b64": 0})
        .sort("capture_ts", 1)
        .limit(safe_limit)
    )
    items = await cursor.to_list(length=safe_limit)
    for item in items:
        if isinstance(item.get("inserted_at"), datetime):
            item["inserted_at"] = item["inserted_at"].isoformat()
    return {
        "room_name": room_name,
        "access_code": room_doc.get("access_code"),
        "count": len(items),
        "items": items,
    }
