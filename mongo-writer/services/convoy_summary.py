"""Service d'agrégation des bilans d'expédition, métriques OBD-II, fusion des alertes et repli traces archivées."""
from __future__ import annotations

import math
from typing import Any, Callable

import db as db_mod
from services.convoy_geometry import (
    compute_route_distance_km,
    haversine_km,
    simplify_track_douglas_peucker,
)
from services.convoy_normalization import (
    is_checklist_item_ready,
    sanitize_alert_doc_for_api,
)


def merge_convoy_alerts(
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
        item = sanitize_alert_doc_for_api(raw)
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


async def compute_convoy_summary_and_tracks(
    room_doc: dict[str, Any],
    *,
    serialize_participants: Callable[..., list[dict[str, Any]]],
    include_tracks: bool = False,
    max_points_per_vehicle: int = 300,
    simplify_for_archive: bool = False,
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Calcule les statistiques globales d'un convoi et (optionnellement) les traces GPS par véhicule.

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
        checklist_done = sum(1 for it in checklist if is_checklist_item_ready(it))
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
            d = haversine_km(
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
                sampled_tracks[uid] = simplify_track_douglas_peucker(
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
    checklist_done = sum(1 for it in checklist if is_checklist_item_ready(it))
    hist_participants = serialize_participants(room_doc, use_history=True)
    planned_route = list(room_doc.get("planned_route") or [])

    summary: dict[str, Any] = {
        "total_participants": len(hist_participants),
        "total_telemetry_points": len(raw_docs),
        "planned_distance_km": float(
            room_doc.get("planned_distance_km")
            or compute_route_distance_km(planned_route)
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
