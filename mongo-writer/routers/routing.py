"""Proxy de routage serveur Waykoo : OSRM / OpenRouteService, cache Redis, rate-limit et bascule hors-piste."""
from collections import OrderedDict
import json
import logging
import math
import os
import time
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
import httpx

from auth_firebase import Account, current_account

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-routing"])

DEFAULT_OSRM_BASE_URL = "https://router.project-osrm.org"
DEFAULT_ORS_BASE_URL = "https://api.openrouteservice.org"
MAX_MEMORY_CACHE_ENTRIES = 512

_memory_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
_memory_rate_buckets: dict[str, list[float]] = {}


def clear_routing_state() -> None:
    """Réinitialise le cache mémoire et les compteurs de débit (utile pour les tests)."""
    _memory_cache.clear()
    _memory_rate_buckets.clear()


def _max_snap_distance_m() -> float:
    raw = os.environ.get("ROUTING_MAX_SNAP_DISTANCE_M", "500")
    try:
        return max(50.0, min(5000.0, float(raw)))
    except ValueError:
        return 500.0


def _cache_ttl_s() -> int:
    raw = os.environ.get("ROUTING_CACHE_TTL_S", "3600")
    try:
        return max(0, min(86400, int(raw)))
    except ValueError:
        return 3600


def _rate_limit_per_min() -> int:
    raw = os.environ.get("ROUTING_RATE_LIMIT_PER_MIN", "30")
    try:
        return max(1, min(600, int(raw)))
    except ValueError:
        return 30


def _resolve_provider() -> str:
    explicit = (os.environ.get("ROUTING_PROVIDER") or "").strip().lower()
    if explicit in {"osrm", "openrouteservice", "ors"}:
        return "openrouteservice" if explicit in {"openrouteservice", "ors"} else "osrm"
    if (os.environ.get("ROUTING_ORS_API_KEY") or "").strip():
        return "openrouteservice"
    return "osrm"


def _normalize_profile(raw: Any) -> str:
    val = str(raw or "driving").strip().lower()
    if val in {"driving", "car", "driving-car", "auto", "4x4"}:
        return "driving"
    if val in {"cycling", "bike", "bicycle", "cycling-regular"}:
        return "cycling"
    if val in {"walking", "foot", "pedestrian", "foot-walking"}:
        return "walking"
    raise HTTPException(
        status_code=422,
        detail="Profil de routage non supporté (valeurs acceptées : driving, cycling, walking).",
    )


def _parse_coord_point(raw: Any, label: str) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise HTTPException(status_code=422, detail=f"Coordonnées '{label}' requises ({{lat, lng}}).")
    lat = raw.get("lat")
    lng = raw.get("lng") if "lng" in raw else raw.get("lon")
    if (
        not isinstance(lat, (int, float))
        or not isinstance(lng, (int, float))
        or isinstance(lat, bool)
        or isinstance(lng, bool)
    ):
        raise HTTPException(status_code=422, detail=f"Coordonnées '{label}' invalides (lat/lng numériques requis).")
    lat_f = float(lat)
    lng_f = float(lng)
    if not (math.isfinite(lat_f) and math.isfinite(lng_f)) or not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lng_f <= 180.0):
        raise HTTPException(status_code=422, detail=f"Coordonnées '{label}' hors bornes géographiques.")
    return {"lat": round(lat_f, 6), "lng": round(lng_f, 6)}


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _initial_bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    if abs(lat1 - lat2) < 1e-9 and abs(lng1 - lng2) < 1e-9:
        return 0.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dlambda = math.radians(lng2 - lng1)
    y = math.sin(dlambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlambda)
    return round((math.degrees(math.atan2(y, x)) + 360.0) % 360.0, 1)


def _decode_polyline5(encoded: str) -> list[dict[str, float]]:
    """Décode une polyline Google/OSRM précision 1e-5 en liste `{lat, lng}`."""
    if not encoded:
        return []
    coords: list[dict[str, float]] = []
    idx = 0
    lat = 0
    lng = 0
    length = len(encoded)
    while idx < length:
        for is_lng in (False, True):
            shift = 0
            result = 0
            while idx < length:
                b = ord(encoded[idx]) - 63
                idx += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if is_lng:
                lng += delta
            else:
                lat += delta
        coords.append({"lat": round(lat / 1e5, 6), "lng": round(lng / 1e5, 6)})
    return coords


def _encode_polyline5(points: list[dict[str, float]]) -> str:
    """Encode une liste `{lat, lng}` en polyline précision 1e-5."""
    out: list[str] = []
    prev_lat = 0
    prev_lng = 0
    for pt in points:
        lat_i = round(float(pt["lat"]) * 1e5)
        lng_i = round(float(pt["lng"]) * 1e5)
        for delta in (lat_i - prev_lat, lng_i - prev_lng):
            val = ~(delta << 1) if delta < 0 else (delta << 1)
            while val >= 0x20:
                out.append(chr((0x20 | (val & 0x1F)) + 63))
                val >>= 5
            out.append(chr(val + 63))
        prev_lat, prev_lng = lat_i, lng_i
    return "".join(out)


def _modifier_phrase(modifier: str) -> str:
    mapping = {
        "uturn": "faites demi-tour",
        "sharp right": "serrez fort à droite",
        "right": "tournez à droite",
        "slight right": "tenez la droite",
        "straight": "continuez tout droit",
        "slight left": "tenez la gauche",
        "left": "tournez à gauche",
        "sharp left": "serrez fort à gauche",
    }
    return mapping.get(modifier.lower(), "")


def _format_osrm_instruction_fr(step: dict[str, Any]) -> str:
    maneuver = step.get("maneuver") if isinstance(step.get("maneuver"), dict) else {}
    m_type = str(maneuver.get("type") or "turn").lower()
    modifier = str(maneuver.get("modifier") or "").lower()
    road_name = str(step.get("name") or "").strip()
    road_suffix = f" sur {road_name}" if road_name else ""
    dir_phrase = _modifier_phrase(modifier)

    if m_type == "depart":
        return f"Départ{road_suffix}"
    if m_type == "arrive":
        return "Vous êtes arrivé à destination"
    if m_type in {"roundabout", "rotary"}:
        exit_num = maneuver.get("exit")
        if exit_num:
            return f"Au rond-point, prenez la {exit_num}e sortie{road_suffix}"
        return f"Traversez le rond-point{road_suffix}"
    if m_type in {"exit roundabout", "exit rotary"}:
        return f"Sortez du rond-point{road_suffix}"
    if m_type == "new name":
        return f"Continuez{road_suffix}"
    if m_type == "fork":
        return f"À la bifurcation, {dir_phrase or 'continuez'}{road_suffix}".strip()
    if m_type == "merge":
        return f"Rejoignez la voie{road_suffix}"
    if dir_phrase:
        return f"{dir_phrase.capitalize()}{road_suffix}"
    return f"Continuez{road_suffix}"


def _build_osrm_maneuver_code(maneuver: dict[str, Any]) -> str:
    """Convertit une manœuvre OSRM (type + modifier) en identifiant kebab-case attendu par le client."""
    m_type = str(maneuver.get("type") or "turn").strip().lower()
    modifier = str(maneuver.get("modifier") or "").strip().lower()

    if m_type in {"roundabout", "rotary"}:
        return "roundabout"
    if m_type in {"exit roundabout", "exit rotary"}:
        return "roundabout"
    if m_type in {"depart", "arrive", "merge"}:
        return m_type
    if m_type == "uturn" or modifier == "uturn":
        return "uturn"
    if m_type == "fork" and modifier:
        return f"fork-{modifier.replace(' ', '-')}"
    if modifier:
        if modifier == "straight":
            return "straight"
        return f"turn-{modifier.replace(' ', '-')}"
    return m_type.replace(" ", "-") or "turn"


def _build_ors_maneuver_code(raw_type: Any) -> str:
    """Mappe le code numérique de manœuvre OpenRouteService v2 vers les identifiants kebab-case."""
    mapping = {
        0: "turn-left",
        1: "turn-right",
        2: "turn-sharp-left",
        3: "turn-sharp-right",
        4: "turn-slight-left",
        5: "turn-slight-right",
        6: "straight",
        7: "roundabout",
        8: "roundabout",
        9: "uturn",
        10: "arrive",
        11: "depart",
        12: "fork-left",
        13: "fork-right",
    }
    try:
        return mapping.get(int(raw_type), "turn")
    except (TypeError, ValueError):
        return str(raw_type or "turn").strip().lower().replace(" ", "-")


def _build_off_road_response(
    *,
    points: list[dict[str, float]],
    profile: str,
    provider: str,
    reason: str,
    max_snap_m: float,
    cached: bool = False,
) -> dict[str, Any]:
    total_m = 0.0
    for i in range(1, len(points)):
        total_m += _haversine_m(
            points[i - 1]["lat"],
            points[i - 1]["lng"],
            points[i]["lat"],
            points[i]["lng"],
        )
    bearing = _initial_bearing_deg(
        points[0]["lat"],
        points[0]["lng"],
        points[-1]["lat"],
        points[-1]["lng"],
    )
    return {
        "status": reason,
        "off_road": True,
        "mode": "off_road",
        "reason": reason,
        "provider": provider,
        "profile": profile,
        "cached": cached,
        "distance_m": round(total_m, 1),
        "duration_s": 0.0,
        "bearing_deg": bearing,
        "max_snap_distance_m": max_snap_m,
        "polyline": [],
        "encoded_polyline": "",
        "steps": [],
    }


async def _enforce_rate_limit(uid: str, redis_client: Any) -> None:
    limit = _rate_limit_per_min()
    if redis_client is not None:
        key = f"routing:rl:{uid}:{int(time.time() // 60)}"
        try:
            count = await redis_client.incr(key)
            if count == 1:
                await redis_client.expire(key, 65)
            if count > limit:
                raise HTTPException(
                    status_code=429,
                    detail="rate_limit_exceeded",
                    headers={"Retry-After": "60"},
                )
            return
        except HTTPException:
            raise
        except Exception as exc:
            log.debug("Redis rate limit fallback mémoire : %s", exc)

    now = time.monotonic()
    bucket = [ts for ts in _memory_rate_buckets.get(uid, []) if (now - ts) < 60.0]
    if len(bucket) >= limit:
        _memory_rate_buckets[uid] = bucket
        raise HTTPException(
            status_code=429,
            detail="rate_limit_exceeded",
            headers={"Retry-After": "60"},
        )
    bucket.append(now)
    _memory_rate_buckets[uid] = bucket


async def _read_route_cache(cache_key: str, redis_client: Any) -> dict[str, Any] | None:
    if redis_client is not None:
        try:
            raw = await redis_client.get(cache_key)
            if raw:
                return json.loads(raw)
        except Exception as exc:
            log.debug("Redis cache get ignoré : %s", exc)

    entry = _memory_cache.get(cache_key)
    if entry is None:
        return None
    expires_at, payload = entry
    if time.monotonic() > expires_at:
        _memory_cache.pop(cache_key, None)
        return None
    _memory_cache.move_to_end(cache_key)
    return dict(payload)


async def _write_route_cache(
    cache_key: str,
    payload: dict[str, Any],
    ttl_s: int,
    redis_client: Any,
) -> None:
    if ttl_s <= 0:
        return
    if redis_client is not None:
        try:
            await redis_client.setex(cache_key, ttl_s, json.dumps(payload))
        except Exception as exc:
            log.debug("Redis cache setex ignoré : %s", exc)

    _memory_cache[cache_key] = (time.monotonic() + ttl_s, dict(payload))
    _memory_cache.move_to_end(cache_key)
    while len(_memory_cache) > MAX_MEMORY_CACHE_ENTRIES:
        _memory_cache.popitem(last=False)


async def _route_via_osrm(
    *,
    points: list[dict[str, float]],
    profile: str,
    max_snap_m: float,
) -> dict[str, Any]:
    osrm_profile = {"driving": "driving", "cycling": "cycling", "walking": "foot"}[profile]
    base_url = (os.environ.get("ROUTING_OSRM_BASE_URL") or DEFAULT_OSRM_BASE_URL).strip().rstrip("/")
    coords_str = ";".join(f"{pt['lng']},{pt['lat']}" for pt in points)
    radiuses_str = ";".join(str(int(max_snap_m)) for _ in points)
    url = f"{base_url}/route/v1/{osrm_profile}/{coords_str}"
    params = {
        "overview": "full",
        "geometries": "polyline",
        "steps": "true",
        "radiuses": radiuses_str,
    }

    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(url, params=params)

    try:
        data = resp.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Réponse invalide du moteur OSRM.") from exc

    code = str(data.get("code") or "")
    if code in {"NoSegment", "NoRoute"}:
        reason = "off_road" if code == "NoSegment" else "no_route"
        return _build_off_road_response(
            points=points,
            profile=profile,
            provider="osrm",
            reason=reason,
            max_snap_m=max_snap_m,
        )

    if resp.status_code >= 400 or code != "Ok":
        raise HTTPException(
            status_code=502,
            detail=f"Erreur du moteur de routage OSRM ({code or resp.status_code}).",
        )

    waypoints = data.get("waypoints") or []
    for idx, wp in enumerate(waypoints):
        snap_dist = wp.get("distance") if isinstance(wp, dict) else None
        if isinstance(snap_dist, (int, float)) and float(snap_dist) > max_snap_m:
            return _build_off_road_response(
                points=points,
                profile=profile,
                provider="osrm",
                reason="off_road",
                max_snap_m=max_snap_m,
            )
        loc = wp.get("location") if isinstance(wp, dict) else None
        if isinstance(loc, list) and len(loc) >= 2 and idx < len(points):
            snapped_m = _haversine_m(
                points[idx]["lat"],
                points[idx]["lng"],
                float(loc[1]),
                float(loc[0]),
            )
            if snapped_m > max_snap_m:
                return _build_off_road_response(
                    points=points,
                    profile=profile,
                    provider="osrm",
                    reason="off_road",
                    max_snap_m=max_snap_m,
                )

    routes = data.get("routes") or []
    if not routes:
        return _build_off_road_response(
            points=points,
            profile=profile,
            provider="osrm",
            reason="no_route",
            max_snap_m=max_snap_m,
        )

    primary = routes[0]
    polyline_str = str(primary.get("geometry") or "")
    geometry = _decode_polyline5(polyline_str) if polyline_str else list(points)
    if not polyline_str and geometry:
        polyline_str = _encode_polyline5(geometry)

    steps: list[dict[str, Any]] = []
    step_idx = 0
    for leg in primary.get("legs") or []:
        if not isinstance(leg, dict):
            continue
        for raw_step in leg.get("steps") or []:
            if not isinstance(raw_step, dict):
                continue
            maneuver = raw_step.get("maneuver") if isinstance(raw_step.get("maneuver"), dict) else {}
            loc = maneuver.get("location") if isinstance(maneuver.get("location"), list) else []
            step_idx += 1
            steps.append(
                {
                    "index": step_idx,
                    "instruction": _format_osrm_instruction_fr(raw_step),
                    "maneuver": _build_osrm_maneuver_code(maneuver),
                    "maneuver_type": str(maneuver.get("type") or "turn"),
                    "maneuver_modifier": str(maneuver.get("modifier") or ""),
                    "road_name": str(raw_step.get("name") or ""),
                    "distance_m": round(float(raw_step.get("distance") or 0.0), 1),
                    "duration_s": round(float(raw_step.get("duration") or 0.0), 1),
                    "lat": round(float(loc[1]), 6) if len(loc) >= 2 else points[0]["lat"],
                    "lng": round(float(loc[0]), 6) if len(loc) >= 2 else points[0]["lng"],
                }
            )

    bearing = (
        _initial_bearing_deg(
            geometry[0]["lat"],
            geometry[0]["lng"],
            geometry[1]["lat"],
            geometry[1]["lng"],
        )
        if len(geometry) >= 2
        else _initial_bearing_deg(
            points[0]["lat"],
            points[0]["lng"],
            points[-1]["lat"],
            points[-1]["lng"],
        )
    )
    return {
        "status": "ok",
        "off_road": False,
        "mode": "road",
        "provider": "osrm",
        "profile": profile,
        "cached": False,
        "distance_m": round(float(primary.get("distance") or 0.0), 1),
        "duration_s": round(float(primary.get("duration") or 0.0), 1),
        "bearing_deg": bearing,
        "polyline": geometry,
        "encoded_polyline": polyline_str,
        "steps": steps,
    }


async def _route_via_ors(
    *,
    points: list[dict[str, float]],
    profile: str,
    max_snap_m: float,
    language: str = "fr",
) -> dict[str, Any]:
    api_key = (os.environ.get("ROUTING_ORS_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="ROUTING_ORS_API_KEY non configurée sur le serveur.",
        )

    ors_profile = {
        "driving": "driving-car",
        "cycling": "cycling-regular",
        "walking": "foot-walking",
    }[profile]
    base_url = (os.environ.get("ROUTING_ORS_BASE_URL") or DEFAULT_ORS_BASE_URL).strip().rstrip("/")
    url = f"{base_url}/v2/directions/{ors_profile}/json"
    payload = {
        "coordinates": [[pt["lng"], pt["lat"]] for pt in points],
        "radiuses": [max_snap_m for _ in points],
        "instructions": True,
        "language": language or "fr",
    }
    headers = {"Authorization": api_key, "Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.post(url, json=payload, headers=headers)

    try:
        data = resp.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Réponse invalide d'OpenRouteService.") from exc

    err_obj = data.get("error") if isinstance(data.get("error"), dict) else {}
    err_code = err_obj.get("code")
    if resp.status_code == 404 or err_code in {2009, 2010}:
        return _build_off_road_response(
            points=points,
            profile=profile,
            provider="openrouteservice",
            reason="off_road" if err_code == 2010 else "no_route",
            max_snap_m=max_snap_m,
        )

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"Erreur OpenRouteService ({err_code or resp.status_code}).",
        )

    routes = data.get("routes") or []
    if not routes:
        return _build_off_road_response(
            points=points,
            profile=profile,
            provider="openrouteservice",
            reason="no_route",
            max_snap_m=max_snap_m,
        )

    primary = routes[0]
    summary = primary.get("summary") if isinstance(primary.get("summary"), dict) else {}
    polyline_str = str(primary.get("geometry") or "")
    geometry = _decode_polyline5(polyline_str) if polyline_str else list(points)

    steps: list[dict[str, Any]] = []
    step_idx = 0
    for seg in primary.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        for raw_step in seg.get("steps") or []:
            if not isinstance(raw_step, dict):
                continue
            wp_range = raw_step.get("way_points") or [0]
            pt_idx = int(wp_range[0]) if wp_range else 0
            coord = geometry[pt_idx] if 0 <= pt_idx < len(geometry) else points[0]
            step_idx += 1
            steps.append(
                {
                    "index": step_idx,
                    "instruction": str(raw_step.get("instruction") or "Continuer"),
                    "maneuver": _build_ors_maneuver_code(raw_step.get("type")),
                    "maneuver_type": str(raw_step.get("type") or "turn"),
                    "maneuver_modifier": "",
                    "road_name": str(raw_step.get("name") or ""),
                    "distance_m": round(float(raw_step.get("distance") or 0.0), 1),
                    "duration_s": round(float(raw_step.get("duration") or 0.0), 1),
                    "lat": coord["lat"],
                    "lng": coord["lng"],
                }
            )

    bearing = (
        _initial_bearing_deg(
            geometry[0]["lat"],
            geometry[0]["lng"],
            geometry[1]["lat"],
            geometry[1]["lng"],
        )
        if len(geometry) >= 2
        else _initial_bearing_deg(
            points[0]["lat"],
            points[0]["lng"],
            points[-1]["lat"],
            points[-1]["lng"],
        )
    )
    return {
        "status": "ok",
        "off_road": False,
        "mode": "road",
        "provider": "openrouteservice",
        "profile": profile,
        "cached": False,
        "distance_m": round(float(summary.get("distance") or 0.0), 1),
        "duration_s": round(float(summary.get("duration") or 0.0), 1),
        "bearing_deg": bearing,
        "polyline": geometry,
        "encoded_polyline": polyline_str,
        "steps": steps,
    }


@router.post("/v1/routing/route")
@router.post("/routing/route", include_in_schema=False)
async def compute_convoy_route(
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Calcule un itinéraire routier (OSRM / OpenRouteService) avec cache, rate-limit et bascule hors-route > 500 m."""
    raw_origin = body.get("origin") if "origin" in body else body.get("from")
    raw_dest = body.get("destination") if "destination" in body else body.get("to")
    origin = _parse_coord_point(raw_origin, "origin")
    destination = _parse_coord_point(raw_dest, "destination")
    raw_waypoints = body.get("waypoints")
    via_points: list[dict[str, float]] = []
    if isinstance(raw_waypoints, list):
        if len(raw_waypoints) > 25:
            raise HTTPException(status_code=422, detail="Maximum 25 waypoints intermédiaires autorisés.")
        for idx, wp in enumerate(raw_waypoints, start=1):
            via_points.append(_parse_coord_point(wp, f"waypoints[{idx}]"))

    points = [origin, *via_points, destination]
    profile = _normalize_profile(body.get("profile"))
    language = str(body.get("language") or "fr").strip().lower()[:8] or "fr"
    provider = _resolve_provider()
    max_snap_m = _max_snap_distance_m()
    redis_client = getattr(request.app.state, "redis", None)

    await _enforce_rate_limit(account.uid, redis_client)

    rounded_coords = ";".join(f"{pt['lat']:.4f},{pt['lng']:.4f}" for pt in points)
    cache_key = f"routing:v2:{provider}:{profile}:{language}:{int(max_snap_m)}:{rounded_coords}"
    cached_payload = await _read_route_cache(cache_key, redis_client)
    if cached_payload is not None:
        cached_payload["cached"] = True
        return cached_payload

    try:
        if provider == "openrouteservice":
            result = await _route_via_ors(
                points=points,
                profile=profile,
                max_snap_m=max_snap_m,
                language=language,
            )
        else:
            result = await _route_via_osrm(
                points=points,
                profile=profile,
                max_snap_m=max_snap_m,
            )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Délai d'attente dépassé sur le moteur de routage.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Moteur de routage temporairement indisponible.") from exc

    await _write_route_cache(cache_key, result, _cache_ttl_s(), redis_client)
    return result
