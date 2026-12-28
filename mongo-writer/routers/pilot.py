"""Routes pilote Vague A Store-ready : export RGPD (/v1/pilot/export) et suppression compte 204 (/v1/pilot/account)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import os
import re
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials

from auth_firebase import (
    Account,
    account_for_idempotent_delete,
    bearer_scheme,
    clean_vehicle_name,
    current_account,
)
import db as db_mod
from rate_limit import enforce_rate_limit
from routers.convoy_rooms import (
    _compute_route_distance_km,
    _ensure_created_at_iso,
    _extract_access_code,
    _is_convoy_finished,
    _normalize_checklist,
    _normalize_equipment_packs,
    _normalize_garage_vehicles,
    _normalize_language_code,
    _reconcile_convoy_lifecycle,
    _safe_human_name,
    _sanitize_alert_text,
    _to_iso_utc,
    purge_pilot_account_data,
)

router = APIRouter(tags=["waykoo-pilot"])

RAW_TELEMETRY_RETENTION_DAYS = 90
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _pilot_export_rate_limit() -> int:
    try:
        return int(os.environ.get("RATE_LIMIT_PILOT_EXPORT_PER_MIN", "1"))
    except (TypeError, ValueError):
        return 1


def _detect_preferred_language(user_doc: dict[str, Any], request: Request) -> str:
    saved_lang = user_doc.get("language")
    if isinstance(saved_lang, str) and saved_lang.strip():
        return _normalize_language_code(saved_lang)
    accept_lang = (request.headers.get("accept-language") or "").strip()
    if accept_lang:
        primary = accept_lang.split(",", 1)[0].split(";", 1)[0].strip()
        if primary:
            return _normalize_language_code(primary)
    return "fr"


def _scrub_identifiers(text: Any, *, uid: str, replacement: str) -> str:
    cleaned = _sanitize_alert_text(str(text or ""), uid=uid, replacement=replacement)
    cleaned = _EMAIL_RE.sub(replacement, cleaned)
    return cleaned.strip()


def _extract_point_datetime(doc: dict[str, Any]) -> datetime | None:
    for key in ("capture_ts", "ts"):
        raw = doc.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
            ts_val = float(raw)
            if ts_val > 1e11:
                ts_val /= 1000.0
            try:
                return datetime.fromtimestamp(ts_val, UTC)
            except (OSError, OverflowError, ValueError):
                pass
    inserted = doc.get("inserted_at")
    if isinstance(inserted, datetime):
        return inserted if inserted.tzinfo else inserted.replace(tzinfo=UTC)
    if isinstance(inserted, str) and inserted.strip():
        try:
            dt = datetime.fromisoformat(inserted.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            return None
    return None


@router.get("/v1/pilot/export")
@router.get("/pilot/export", include_in_schema=False)
async def export_pilot_personal_data(
    request: Request,
    account: Account = Depends(current_account),
):
    """Exporte au format JSON l'ensemble des données personnelles du pilote (RGPD / conformité stores, 1 req/min)."""
    await enforce_rate_limit(
        request,
        "pilot_export",
        account.uid,
        _pilot_export_rate_limit(),
    )

    uid = account.uid
    now = datetime.now(UTC)
    now_iso = _to_iso_utc(now) or now.isoformat()
    cutoff_dt = now - timedelta(days=RAW_TELEMETRY_RETENTION_DAYS)

    user_doc = account.user_doc
    if user_doc is None:
        user_doc = await db_mod.users_col.find_one({"_id": uid})
    doc = user_doc or {}

    human_name = _safe_human_name(
        doc.get("display_name") or account.display_name,
        fallback="Pilote",
    )
    current_vehicle = clean_vehicle_name(doc.get("vehicle_name") or account.vehicle_name)
    language = _detect_preferred_language(doc, request)
    equipment_packs = _normalize_equipment_packs(doc.get("equipment_packs"))

    # 1. Convois auxquels le pilote a participé
    room_query = {
        "mode": "convoy",
        "$or": [
            {"owner_uid": uid},
            {"participant_uids": uid},
            {"history_participant_uids": uid},
            {f"vehicle_map.{uid}": {"$exists": True}},
            {f"history_vehicle_map.{uid}": {"$exists": True}},
        ],
    }
    raw_rooms = (
        await db_mod.rooms.find(room_query, {"_id": 0})
        .sort("created_at", -1)
        .to_list(length=2000)
    )

    convoys_out: list[dict[str, Any]] = []
    convoy_checklists: list[dict[str, Any]] = []
    room_meta_by_name: dict[str, tuple[str, str]] = {}
    historical_vehicles: list[str] = list(doc.get("garage_vehicles") or [])
    archived_alerts_for_uid: list[tuple[str, dict[str, Any]]] = []
    archived_pings_for_uid: list[tuple[str, dict[str, Any]]] = []

    for raw_room in raw_rooms:
        room_doc = await _reconcile_convoy_lifecycle(raw_room, now=now)
        room_name = str(room_doc.get("room_name") or "")
        code = _extract_access_code(room_doc)
        title = str(room_doc.get("title") or room_name)
        room_meta_by_name[room_name] = (code, title)

        created_at_iso = _ensure_created_at_iso(room_doc)
        start_date_iso = (
            _to_iso_utc(room_doc.get("start_date") or room_doc.get("scheduled_at"))
            or created_at_iso
        )
        end_date_iso = _to_iso_utc(room_doc.get("end_date") or room_doc.get("scheduled_end_at"))
        ended_at_iso = _to_iso_utc(room_doc.get("ended_at"))
        finished = _is_convoy_finished(room_doc, now=now)

        vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
        hvmap = (
            room_doc.get("history_vehicle_map")
            if isinstance(room_doc.get("history_vehicle_map"), dict)
            else {}
        )
        v_entry = vmap.get(uid) if isinstance(vmap.get(uid), dict) else {}
        if not v_entry and isinstance(hvmap.get(uid), dict):
            v_entry = hvmap[uid]

        is_leader = uid == room_doc.get("owner_uid")
        role = "leader" if is_leader else str(v_entry.get("role") or "member").strip().lower()
        convoy_vehicle = clean_vehicle_name(v_entry.get("vehicle_name"))
        if convoy_vehicle:
            historical_vehicles.append(convoy_vehicle)

        planned_route = list(room_doc.get("planned_route") or [])
        planned_dist = float(
            room_doc.get("planned_distance_km")
            or _compute_route_distance_km(planned_route)
        )

        convoys_out.append(
            {
                "code": code,
                "access_code": code,
                "title": title,
                "start_date": start_date_iso,
                "end_date": end_date_iso,
                "created_at": created_at_iso,
                "ended_at": ended_at_iso,
                "finished": finished,
                "role": role,
                "vehicle_name": convoy_vehicle,
                "planned_distance_km": planned_dist,
            }
        )

        # Checklist de ce convoi (sans exposer les UID bruts des autres participants)
        norm_cl = _normalize_checklist(room_doc.get("checklist"), created_at_iso)
        if norm_cl:
            export_items: list[dict[str, Any]] = []
            for item in norm_cl:
                checkers = item.get("checked_by") if isinstance(item.get("checked_by"), list) else []
                checked_by_me = any(
                    isinstance(c, dict) and c.get("uid") == uid for c in checkers
                )
                export_items.append(
                    {
                        "id": item.get("id") or "",
                        "label": item.get("label") or "",
                        "category": item.get("category") or "custom",
                        "checked": bool(item.get("checked")),
                        "checked_by_me": checked_by_me,
                        "created_by_me": item.get("created_by_uid") == uid,
                        "created_at": item.get("created_at") or created_at_iso,
                    }
                )
            convoy_checklists.append(
                {
                    "convoy_code": code,
                    "convoy_title": title,
                    "items": export_items,
                }
            )

        for al in room_doc.get("alerts_history") or []:
            if isinstance(al, dict) and (
                al.get("participant_uid") == uid or al.get("participant") == uid
            ):
                archived_alerts_for_uid.append((room_name, al))

        for pg in room_doc.get("pings_history") or []:
            if isinstance(pg, dict) and pg.get("sender_uid") == uid:
                archived_pings_for_uid.append((room_name, pg))

    convoys_out.sort(
        key=lambda c: (c.get("created_at") or "", c.get("start_date") or ""),
        reverse=True,
    )

    garage_vehicles = _normalize_garage_vehicles(historical_vehicles, current_vehicle)

    # 2. Pings & SOS émis par le pilote (aucun identifiant Google/Apple/Firebase/invité brut)
    pings_and_sos: list[dict[str, Any]] = []
    seen_events: set[tuple[str, str, str]] = set()

    db_alerts = (
        await db_mod.alerts.find(
            {
                "$or": [
                    {"participant_uid": uid},
                    {"participant": uid},
                    {"participant": {"$regex": f"^{re.escape(uid)}:"}},
                ]
            },
            {"_id": 0},
        )
        .sort("ts", -1)
        .limit(1000)
        .to_list(length=1000)
    )
    all_alert_entries: list[tuple[str, dict[str, Any]]] = [
        (str(a.get("room_name") or ""), a) for a in db_alerts
    ] + archived_alerts_for_uid

    for r_name, al in all_alert_entries:
        ts_iso = (
            _to_iso_utc(al.get("ts"))
            or _to_iso_utc(al.get("inserted_at"))
            or now_iso
        )
        al_type = str(al.get("type") or "SOS").strip().upper()
        dedup_key = ("sos", r_name, f"{al_type}:{ts_iso[:19]}")
        if dedup_key in seen_events:
            continue
        seen_events.add(dedup_key)
        code, c_title = room_meta_by_name.get(r_name, ("", ""))
        entry: dict[str, Any] = {
            "kind": "sos",
            "type": al_type,
            "source": str(al.get("source") or "manual"),
            "message": _scrub_identifiers(
                al.get("message") or f"Alerte {al_type}",
                uid=uid,
                replacement=human_name,
            ),
            "convoy_code": code,
            "convoy_title": c_title,
            "timestamp": ts_iso,
        }
        if isinstance(al.get("g_force"), (int, float)) and not isinstance(al.get("g_force"), bool):
            entry["g_force"] = round(float(al["g_force"]), 2)
        pings_and_sos.append(entry)

    db_pings = (
        await db_mod.pings.find({"sender_uid": uid}, {"_id": 0})
        .sort("ts", -1)
        .limit(1000)
        .to_list(length=1000)
    )
    all_ping_entries: list[tuple[str, dict[str, Any]]] = [
        (str(p.get("room_name") or ""), p) for p in db_pings
    ] + archived_pings_for_uid

    for r_name, pg in all_ping_entries:
        ts_iso = (
            _to_iso_utc(pg.get("created_at"))
            or _to_iso_utc(pg.get("ts"))
            or _to_iso_utc(pg.get("inserted_at"))
            or now_iso
        )
        ping_code = str(pg.get("code") or "quick_ping").strip().lower()
        ping_id = str(pg.get("id") or "")
        dedup_key = ("ping", r_name, ping_id or f"{ping_code}:{ts_iso[:19]}")
        if dedup_key in seen_events:
            continue
        seen_events.add(dedup_key)
        code, c_title = room_meta_by_name.get(
            r_name,
            (str(pg.get("access_code") or ""), ""),
        )
        pings_and_sos.append(
            {
                "kind": "ping",
                "type": ping_code,
                "source": "quick_ping",
                "message": _scrub_identifiers(
                    pg.get("message") or ping_code,
                    uid=uid,
                    replacement=human_name,
                ),
                "convoy_code": code,
                "convoy_title": c_title,
                "timestamp": ts_iso,
            }
        )

    pings_and_sos.sort(key=lambda e: e.get("timestamp") or "", reverse=True)

    # 3. Positions GPS récentes strictement <= 90 jours (zéro position brute > 90 jours)
    raw_telemetry_docs = (
        await db_mod.col.find(
            {"$or": [{"participant": uid}, {"participant": {"$regex": f"^{re.escape(uid)}:"}}]},
            {"_id": 0, "room_name": 1, "capture_ts": 1, "ts": 1, "inserted_at": 1, "telemetry": 1},
        )
        .sort("capture_ts", -1)
        .limit(3000)
        .to_list(length=3000)
    )
    recent_positions: list[dict[str, Any]] = []
    for t_doc in raw_telemetry_docs:
        pt_dt = _extract_point_datetime(t_doc)
        if pt_dt is None or pt_dt < cutoff_dt:
            continue
        tele = t_doc.get("telemetry") if isinstance(t_doc.get("telemetry"), dict) else {}
        gps = tele.get("gps") if isinstance(tele.get("gps"), dict) else {}
        lat = gps.get("lat")
        lng = gps.get("lng")
        if not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
            continue
        r_name = str(t_doc.get("room_name") or "")
        code, _ = room_meta_by_name.get(r_name, ("", ""))
        recent_positions.append(
            {
                "convoy_code": code,
                "lat": round(float(lat), 6),
                "lng": round(float(lng), 6),
                "altitude_m": round(float(gps.get("altitude") or 0.0), 1),
                "speed_kmh": round(float(tele.get("speed") or 0.0), 1),
                "transport": str(tele.get("transport") or "4g"),
                "timestamp": _to_iso_utc(pt_dt) or pt_dt.isoformat(),
            }
        )
        if len(recent_positions) >= 2000:
            break

    auth_provider = str(doc.get("auth_provider") or account.auth_provider or "waykoo_guest")
    created_at_profile = _to_iso_utc(doc.get("created_at"))

    return {
        "schema_version": 1,
        "exported_at": now_iso,
        "retention_policy": {
            "raw_positions_max_days": RAW_TELEMETRY_RETENTION_DAYS,
        },
        "profile": {
            "username": human_name,
            "display_name": human_name,
            "vehicle_name": current_vehicle,
            "garage_vehicles": garage_vehicles,
            "language": language,
            "auth_type": auth_provider,
            "created_at": created_at_profile,
        },
        "convoys": convoys_out,
        "pings_and_sos": pings_and_sos,
        "equipment_packs": equipment_packs,
        "checklists": convoy_checklists,
        "recent_positions": recent_positions,
    }


@router.delete("/v1/pilot/account", status_code=204)
@router.delete("/pilot/account", status_code=204, include_in_schema=False)
async def delete_pilot_account_v1(
    request: Request,
    account: Account = Depends(account_for_idempotent_delete),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Response:
    """Supprime définitivement le compte pilote (profil, FCM, télémétrie Mongo/Redis, liens live, anonymisation) — 204 idempotent."""
    await purge_pilot_account_data(request, account, credentials)
    return Response(status_code=204)
