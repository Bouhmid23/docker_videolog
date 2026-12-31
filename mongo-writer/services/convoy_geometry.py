"""Service de géométrie GPS, itinéraires prédéfinis, simplification Douglas-Peucker et export GPX 1.1."""
from __future__ import annotations

from html import escape as xml_escape
import math
from typing import Any
import uuid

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


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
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


def normalize_planned_route(raw_route: Any, preset_key: Any = None) -> list[dict[str, Any]]:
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


def compute_route_distance_km(waypoints: list[dict[str, Any]]) -> float:
    if len(waypoints) < 2:
        return 0.0
    total = 0.0
    for i in range(1, len(waypoints)):
        prev = waypoints[i - 1]
        curr = waypoints[i]
        total += haversine_km(
            float(prev["lat"]),
            float(prev["lng"]),
            float(curr["lat"]),
            float(curr["lng"]),
        )
    return round(total, 2)


def point_to_segment_distance_deg(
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


def simplify_track_douglas_peucker(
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
                dist = point_to_segment_distance_deg(pts[idx], pts[start_i], pts[end_i])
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


def build_convoy_gpx_xml(
    room_doc: dict[str, Any],
    recorded_tracks: dict[str, list[dict[str, Any]]],
    participants: list[dict[str, Any]],
) -> tuple[str, str]:
    """Construit le document XML GPX 1.1 et le nom de fichier téléchargeable pour un convoi."""
    title = xml_escape(str(room_doc.get("title") or room_doc["room_name"]))
    code = xml_escape(str(room_doc.get("access_code") or "WAYKOO"))
    participants_by_uid = {p["uid"]: p for p in participants}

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
    return "\n".join(lines), f"waykoo-{code.lower()}.gpx"
