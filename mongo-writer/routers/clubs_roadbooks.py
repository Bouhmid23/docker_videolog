"""Routes /v1/convoy/clubs et /v1/convoy/roadbooks : Clubs persistants, Bibliothèque de Roadbooks et sorties club en direct."""
from __future__ import annotations

from datetime import UTC, datetime
import logging
import re
import secrets
import time
from typing import Any
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request

from auth_firebase import Account, clean_vehicle_name, current_account
import db as db_mod
from push_fcm import notify_club_members
from routers.convoy_rooms import (
    ACCESS_CODE_ALPHABET,
    _compute_route_distance_km,
    _is_convoy_finished,
    _normalize_planned_route,
    _safe_human_name,
    create_convoy_room,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-clubs-roadbooks"])

ALLOWED_CLUB_CATEGORIES = ("4x4", "moto", "quad", "van", "road")
ALLOWED_ROADBOOK_DIFFICULTIES = ("easy", "moderate", "sand", "hard")
ALLOWED_PACK_THEMES = ("desert", "mountain", "sea", "road")


def _normalize_category(raw: Any) -> str:
    val = str(raw or "4x4").strip().lower()
    return val if val in ALLOWED_CLUB_CATEGORIES else "4x4"


def _normalize_difficulty(raw: Any) -> str:
    val = str(raw or "moderate").strip().lower()
    return val if val in ALLOWED_ROADBOOK_DIFFICULTIES else "moderate"


def _normalize_pack_theme(raw: Any) -> str | None:
    if raw is None:
        return None
    val = str(raw).strip().lower()
    if not val:
        return None
    return val if val in ALLOWED_PACK_THEMES else val[:32]


def _normalize_club_code_input(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return re.sub(r"[^A-Za-z0-9]", "", raw).upper()


async def _generate_unique_club_code(name: str) -> str:
    """Génère un code de club unique de 6 à 8 caractères majuscules (ex. ATLA402)."""
    letters = "".join(ch for ch in name.upper() if "A" <= ch <= "Z")[:4]
    prefix = letters.ljust(3, "W")
    for _ in range(30):
        digits = f"{secrets.randbelow(900) + 100}"
        candidate = f"{prefix}{digits}"
        if not await db_mod.clubs.find_one({"club_code": candidate}, {"_id": 1}):
            return candidate
    for _ in range(25):
        candidate = "".join(secrets.choice(ACCESS_CODE_ALPHABET) for _ in range(7))
        if not await db_mod.clubs.find_one({"club_code": candidate}, {"_id": 1}):
            return candidate
    raise HTTPException(
        status_code=503,
        detail="Impossible de générer un code de club unique.",
    )


def _build_member_entry(account: Account, role: str) -> dict[str, Any]:
    user_doc = account.user_doc if isinstance(account.user_doc, dict) else {}
    vehicle = clean_vehicle_name(user_doc.get("vehicle_name") or account.vehicle_name)
    username = _safe_human_name(
        user_doc.get("display_name") or account.display_name,
        fallback="Pilote",
    )
    photo_url = str(user_doc.get("photo_url") or account.photo_url or "").strip()[:500]
    return {
        "uid": account.uid,
        "username": username,
        "vehicle_name": vehicle,
        "photo_url": photo_url,
        "role": role,
    }


async def _reconcile_club_active_room(club_doc: dict[str, Any]) -> dict[str, Any]:
    """Vérifie que `active_room_code` correspond bien à un salon encore actif ; sinon le nettoie."""
    active_code = club_doc.get("active_room_code")
    if not isinstance(active_code, str) or not active_code.strip():
        return club_doc

    active_room_name = club_doc.get("active_room_name")
    query: dict[str, Any] = (
        {"room_name": active_room_name}
        if isinstance(active_room_name, str) and active_room_name.strip()
        else {"access_code": active_code.strip().upper(), "mode": "convoy"}
    )
    room_doc = await db_mod.rooms.find_one(query, {"_id": 0}, sort=[("created_at", -1)])
    if room_doc and not _is_convoy_finished(room_doc):
        return club_doc

    club_id = str(club_doc.get("id") or club_doc.get("_id") or "")
    if club_id:
        await db_mod.clubs.update_one(
            {"_id": club_id},
            {
                "$set": {
                    "active_room_code": None,
                    "active_room_title": None,
                    "active_room_name": None,
                    "updated_at": datetime.now(UTC),
                }
            },
        )
    updated = dict(club_doc)
    updated["active_room_code"] = None
    updated["active_room_title"] = None
    updated["active_room_name"] = None
    return updated


def _serialize_club(club_doc: dict[str, Any]) -> dict[str, Any]:
    raw_members = club_doc.get("members") if isinstance(club_doc.get("members"), list) else []
    members: list[dict[str, Any]] = []
    for m in raw_members:
        if not isinstance(m, dict):
            continue
        uid = str(m.get("uid") or "").strip()
        if not uid:
            continue
        members.append(
            {
                "uid": uid,
                "username": str(m.get("username") or "Pilote"),
                "vehicle_name": clean_vehicle_name(m.get("vehicle_name")),
                "photo_url": str(m.get("photo_url") or "").strip(),
                "role": str(m.get("role") or "member"),
            }
        )
    club_id = str(club_doc.get("id") or club_doc.get("_id") or "")
    active_code = club_doc.get("active_room_code")
    active_title = club_doc.get("active_room_title")
    return {
        "id": club_id,
        "club_code": str(club_doc.get("club_code") or ""),
        "name": str(club_doc.get("name") or ""),
        "description": str(club_doc.get("description") or ""),
        "category": _normalize_category(club_doc.get("category")),
        "owner_uid": str(club_doc.get("owner_uid") or ""),
        "member_count": len(members),
        "active_room_code": str(active_code).strip() if isinstance(active_code, str) and active_code.strip() else None,
        "active_room_title": str(active_title).strip() if isinstance(active_title, str) and active_title.strip() else None,
        "members": members,
        "created_at_ms": int(club_doc.get("created_at_ms") or 0),
    }


def _normalize_roadbook_pinpoints(raw_pins: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_pins, list):
        return []
    result: list[dict[str, Any]] = []
    for idx, p in enumerate(raw_pins[:100], start=1):
        if not isinstance(p, dict):
            continue
        lat = p.get("lat")
        lng = p.get("lng")
        if (
            not isinstance(lat, (int, float))
            or isinstance(lat, bool)
            or not isinstance(lng, (int, float))
            or isinstance(lng, bool)
        ):
            continue
        kind = str(p.get("kind") or "waypoint").strip().lower()[:32] or "waypoint"
        result.append(
            {
                "id": str(p.get("id") or f"rpin_{idx}_{uuid.uuid4().hex[:6]}").strip()[:48],
                "kind": kind,
                "label": str(p.get("label") or "").strip()[:80],
                "lat": round(float(lat), 6),
                "lng": round(float(lng), 6),
                "created_by_uid": str(p.get("created_by_uid") or "").strip()[:64],
                "created_by_name": str(p.get("created_by_name") or "").strip()[:64],
                "created_at": str(p.get("created_at") or "").strip()[:40],
                "photo_url": str(p.get("photo_url") or "").strip()[:500],
                "photo_base64": "",
            }
        )
    return result


def _serialize_roadbook(doc: dict[str, Any]) -> dict[str, Any]:
    rb_id = str(doc.get("id") or doc.get("_id") or "")
    club_id = doc.get("club_id")
    pack_theme = doc.get("recommended_pack_theme")
    return {
        "id": rb_id,
        "title": str(doc.get("title") or ""),
        "region": str(doc.get("region") or ""),
        "category": _normalize_category(doc.get("category")),
        "difficulty": _normalize_difficulty(doc.get("difficulty")),
        "distance_km": round(float(doc.get("distance_km") or 0.0), 2),
        "elevation_gain_m": int(doc.get("elevation_gain_m") or 0),
        "waypoints": list(doc.get("waypoints") or []),
        "pinpoints": list(doc.get("pinpoints") or []),
        "recommended_pack_theme": str(pack_theme).strip() if isinstance(pack_theme, str) and pack_theme.strip() else None,
        "club_id": str(club_id).strip() if isinstance(club_id, str) and club_id.strip() else None,
        "is_public": bool(doc.get("is_public", False)),
        "owner_uid": str(doc.get("owner_uid") or ""),
        "author_name": str(doc.get("author_name") or ""),
        "created_at_ms": int(doc.get("created_at_ms") or 0),
    }


async def activate_club_convoy_and_notify(
    *,
    club_doc: dict[str, Any],
    room_name: str,
    access_code: str,
    title: str,
    starter: Account,
) -> None:
    """Met à jour le club avec le convoi en direct et notifie les membres en push FCM."""
    club_id = str(club_doc.get("id") or club_doc.get("_id") or "")
    club_name = str(club_doc.get("name") or "Club Waykoo").strip()
    now = datetime.now(UTC)

    await db_mod.clubs.update_one(
        {"_id": club_id},
        {
            "$set": {
                "active_room_code": access_code,
                "active_room_title": title,
                "active_room_name": room_name,
                "updated_at": now,
            }
        },
    )

    starter_name = _safe_human_name(starter.display_name, fallback="Un membre")
    await notify_club_members(
        club_doc,
        exclude_uid=starter.uid,
        title=f"Sortie Club en direct — {club_name}",
        body=f"{starter_name} a lancé « {title} » (code {access_code}).",
        data={
            "event": "club_convoy_started",
            "access_code": access_code,
            "club_id": club_id,
            "club_name": club_name,
            "room_name": room_name,
            "title": title,
        },
        high_priority=True,
    )


async def clear_club_active_convoy_if_matching(
    room_doc: dict[str, Any],
) -> None:
    """Nettoie `active_room_code` du club associé dès la clôture ou l'expiration du convoi."""
    club_id = str(room_doc.get("club_id") or "").strip()
    access_code = str(room_doc.get("access_code") or "").strip().upper()
    room_name = str(room_doc.get("room_name") or "").strip()
    if not club_id and not access_code and not room_name:
        return

    match_clauses: list[dict[str, Any]] = []
    if access_code:
        match_clauses.append({"active_room_code": access_code})
    if room_name:
        match_clauses.append({"active_room_name": room_name})
    if not match_clauses:
        return

    query: dict[str, Any] = {"$or": match_clauses}
    if club_id:
        query = {"$and": [{"_id": club_id}, {"$or": match_clauses}]}

    await db_mod.clubs.update_many(
        query,
        {
            "$set": {
                "active_room_code": None,
                "active_room_title": None,
                "active_room_name": None,
                "updated_at": datetime.now(UTC),
            }
        },
    )


# ---------------------------------------------------------------------------
# Endpoints Clubs Persistants
# ---------------------------------------------------------------------------


@router.get("/v1/convoy/clubs")
@router.get("/convoy/clubs", include_in_schema=False)
async def list_my_clubs(account: Account = Depends(current_account)):
    """Retourne tous les clubs dont l'utilisateur authentifié est membre."""
    docs = (
        await db_mod.clubs.find({"members.uid": account.uid})
        .sort("created_at_ms", -1)
        .to_list(length=200)
    )
    clubs_out: list[dict[str, Any]] = []
    for raw_doc in docs:
        doc = await _reconcile_club_active_room(raw_doc)
        clubs_out.append(_serialize_club(doc))
    return {"clubs": clubs_out}


@router.post("/v1/convoy/clubs")
@router.post("/convoy/clubs", include_in_schema=False)
async def create_club(
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Crée un club persistant, génère un club_code unique et ajoute le créateur en role='owner'."""
    raw_name = body.get("name")
    if not isinstance(raw_name, str) or len(raw_name.strip()) < 2:
        raise HTTPException(
            status_code=422,
            detail="Un nom de club d'au moins 2 caractères est requis.",
        )
    name = raw_name.strip()[:80]
    description = str(body.get("description") or "").strip()[:300]
    category = _normalize_category(body.get("category"))
    club_code = await _generate_unique_club_code(name)

    now = datetime.now(UTC)
    now_ms = int(time.time() * 1000)
    club_id = f"club_{uuid.uuid4().hex[:12]}"
    owner_member = _build_member_entry(account, role="owner")

    club_doc: dict[str, Any] = {
        "_id": club_id,
        "id": club_id,
        "club_code": club_code,
        "name": name,
        "description": description,
        "category": category,
        "owner_uid": account.uid,
        "members": [owner_member],
        "active_room_code": None,
        "active_room_title": None,
        "active_room_name": None,
        "created_at_ms": now_ms,
        "updated_at": now,
    }
    await db_mod.clubs.insert_one(club_doc)
    return _serialize_club(club_doc)


@router.post("/v1/convoy/clubs/join")
@router.post("/convoy/clubs/join", include_in_schema=False)
async def join_club_by_code(
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Ajoute l'utilisateur authentifié au club identifié par `club_code` (idempotent s'il est déjà membre)."""
    code = _normalize_club_code_input(body.get("club_code") or body.get("code"))
    if len(code) < 4 or len(code) > 12:
        raise HTTPException(
            status_code=422,
            detail="Un code de club valide (6 à 8 caractères) est requis.",
        )

    club_doc = await db_mod.clubs.find_one({"club_code": code})
    if not club_doc:
        raise HTTPException(status_code=404, detail="Aucun club trouvé pour ce code.")

    club_doc = await _reconcile_club_active_room(club_doc)
    raw_members = list(club_doc.get("members") or [])
    existing_idx = next(
        (i for i, m in enumerate(raw_members) if isinstance(m, dict) and m.get("uid") == account.uid),
        None,
    )
    now = datetime.now(UTC)

    if existing_idx is None:
        raw_members.append(_build_member_entry(account, role="member"))
    else:
        prev_role = str(raw_members[existing_idx].get("role") or "member")
        raw_members[existing_idx] = _build_member_entry(account, role=prev_role)

    club_id = str(club_doc.get("id") or club_doc.get("_id"))
    await db_mod.clubs.update_one(
        {"_id": club_id},
        {"$set": {"members": raw_members, "updated_at": now}},
    )
    updated = {**club_doc, "members": raw_members}
    return _serialize_club(updated)


@router.delete("/v1/convoy/clubs/{club_id}/leave")
@router.delete("/convoy/clubs/{club_id}/leave", include_in_schema=False)
async def leave_club(
    club_id: str,
    account: Account = Depends(current_account),
):
    """Retire l'utilisateur authentifié du club (supprime le club s'il était le dernier membre)."""
    clean_id = (club_id or "").strip()
    club_doc = await db_mod.clubs.find_one({"$or": [{"_id": clean_id}, {"id": clean_id}]})
    if not club_doc:
        raise HTTPException(status_code=404, detail="Club introuvable.")

    raw_members = [m for m in (club_doc.get("members") or []) if isinstance(m, dict)]
    if not any(m.get("uid") == account.uid for m in raw_members):
        raise HTTPException(status_code=403, detail="Vous n'êtes pas membre de ce club.")

    remaining = [dict(m) for m in raw_members if m.get("uid") != account.uid]
    doc_id = club_doc["_id"]

    if not remaining:
        await db_mod.clubs.delete_one({"_id": doc_id})
        return {"status": "ok", "left": True, "finished": True}

    new_owner_uid = club_doc.get("owner_uid")
    if new_owner_uid == account.uid:
        new_owner_uid = remaining[0]["uid"]
        remaining[0]["role"] = "owner"

    await db_mod.clubs.update_one(
        {"_id": doc_id},
        {
            "$set": {
                "owner_uid": new_owner_uid,
                "members": remaining,
                "updated_at": datetime.now(UTC),
            }
        },
    )
    return {"status": "ok", "left": True, "finished": False}


@router.post("/v1/convoy/clubs/{club_id}/start-convoy")
@router.post("/convoy/clubs/{club_id}/start-convoy", include_in_schema=False)
async def start_club_convoy(
    club_id: str,
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Lance une sortie en direct rattachée au club et envoie une notification push FCM à ses membres."""
    clean_id = (club_id or "").strip()
    club_doc = await db_mod.clubs.find_one({"$or": [{"_id": clean_id}, {"id": clean_id}]})
    if not club_doc:
        raise HTTPException(status_code=404, detail="Club introuvable.")

    raw_members = [m for m in (club_doc.get("members") or []) if isinstance(m, dict)]
    if not any(m.get("uid") == account.uid for m in raw_members) and not account.platform_admin:
        raise HTTPException(status_code=403, detail="Seuls les membres du club peuvent lancer une sortie club.")

    room_body = dict(body or {})
    room_body["club_id"] = str(club_doc.get("id") or club_doc["_id"])
    if not str(room_body.get("title") or "").strip():
        room_body["title"] = f"{club_doc.get('name') or 'Club'} · Sortie"

    return await create_convoy_room(request=request, body=room_body, account=account)


# ---------------------------------------------------------------------------
# Endpoints Bibliothèque de Roadbooks
# ---------------------------------------------------------------------------


@router.get("/v1/convoy/roadbooks")
@router.get("/convoy/roadbooks", include_in_schema=False)
async def list_roadbooks(
    club_id: str | None = Query(default=None),
    category: str | None = Query(default=None),
    public: bool = Query(default=False),
    account: Account = Depends(current_account),
):
    """Retourne les roadbooks de l'utilisateur, ceux de ses clubs, et les roadbooks publics si `public=true`."""
    my_clubs = await db_mod.clubs.find(
        {"members.uid": account.uid},
        {"_id": 1, "id": 1},
    ).to_list(length=200)
    my_club_ids = [
        str(c.get("id") or c.get("_id"))
        for c in my_clubs
        if isinstance(c, dict) and (c.get("id") or c.get("_id"))
    ]

    access_clauses: list[dict[str, Any]] = [{"owner_uid": account.uid}]
    if my_club_ids:
        access_clauses.append({"club_id": {"$in": my_club_ids}})
    if public:
        access_clauses.append({"is_public": True})

    and_filters: list[dict[str, Any]] = [{"$or": access_clauses}]
    if isinstance(club_id, str) and club_id.strip():
        and_filters.append({"club_id": club_id.strip()})
    if isinstance(category, str) and category.strip():
        and_filters.append({"category": _normalize_category(category)})

    query: dict[str, Any] = and_filters[0] if len(and_filters) == 1 else {"$and": and_filters}
    docs = (
        await db_mod.roadbooks.find(query)
        .sort("created_at_ms", -1)
        .to_list(length=200)
    )
    return {"roadbooks": [_serialize_roadbook(doc) for doc in docs]}


@router.post("/v1/convoy/roadbooks")
@router.post("/convoy/roadbooks", include_in_schema=False)
async def upsert_roadbook(
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Enregistre ou met à jour un roadbook personnel, de club ou public."""
    raw_title = body.get("title")
    if not isinstance(raw_title, str) or len(raw_title.strip()) < 2:
        raise HTTPException(
            status_code=422,
            detail="Un titre de roadbook d'au moins 2 caractères est requis.",
        )
    title = raw_title.strip()[:100]

    raw_club_id = body.get("club_id")
    club_id = str(raw_club_id).strip() if isinstance(raw_club_id, str) and raw_club_id.strip() else None
    if club_id:
        club_doc = await db_mod.clubs.find_one({"$or": [{"_id": club_id}, {"id": club_id}]})
        if not club_doc:
            raise HTTPException(status_code=404, detail="Club associé introuvable.")
        members = [m for m in (club_doc.get("members") or []) if isinstance(m, dict)]
        if not any(m.get("uid") == account.uid for m in members) and not account.platform_admin:
            raise HTTPException(
                status_code=403,
                detail="Vous devez être membre de ce club pour y publier un roadbook.",
            )
        club_id = str(club_doc.get("id") or club_doc["_id"])

    raw_id = str(body.get("id") or "").strip()
    rb_id = (
        raw_id[:64]
        if raw_id and re.fullmatch(r"[A-Za-z0-9_.:-]{3,64}", raw_id)
        else f"rb_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    )

    existing = await db_mod.roadbooks.find_one({"$or": [{"_id": rb_id}, {"id": rb_id}]})
    if existing and existing.get("owner_uid") != account.uid and not account.platform_admin:
        raise HTTPException(
            status_code=403,
            detail="Seul l'auteur de ce roadbook peut le modifier.",
        )

    waypoints = _normalize_planned_route(body.get("waypoints"))
    pinpoints = _normalize_roadbook_pinpoints(body.get("pinpoints"))

    raw_dist = body.get("distance_km")
    if isinstance(raw_dist, (int, float)) and not isinstance(raw_dist, bool) and float(raw_dist) > 0:
        distance_km = round(float(raw_dist), 2)
    else:
        distance_km = _compute_route_distance_km(waypoints)

    raw_elev = body.get("elevation_gain_m")
    try:
        elevation_gain_m = max(0, int(round(float(raw_elev)))) if raw_elev is not None and not isinstance(raw_elev, bool) else 0
    except (TypeError, ValueError):
        elevation_gain_m = 0

    now = datetime.now(UTC)
    now_ms = int(time.time() * 1000)
    raw_created_ms = body.get("created_at_ms")
    if existing and existing.get("created_at_ms"):
        created_at_ms = int(existing["created_at_ms"])
    elif isinstance(raw_created_ms, (int, float)) and not isinstance(raw_created_ms, bool) and int(raw_created_ms) > 0:
        created_at_ms = int(raw_created_ms)
    else:
        created_at_ms = now_ms

    author_name = _safe_human_name(
        body.get("author_name") or account.display_name,
        fallback="Pilote",
    )
    owner_uid = str(existing["owner_uid"]) if existing and existing.get("owner_uid") else account.uid
    doc_id = existing["_id"] if existing else rb_id

    rb_doc: dict[str, Any] = {
        "_id": doc_id,
        "id": str(doc_id),
        "title": title,
        "region": str(body.get("region") or "").strip()[:80],
        "category": _normalize_category(body.get("category")),
        "difficulty": _normalize_difficulty(body.get("difficulty")),
        "distance_km": distance_km,
        "elevation_gain_m": elevation_gain_m,
        "waypoints": waypoints,
        "pinpoints": pinpoints,
        "recommended_pack_theme": _normalize_pack_theme(body.get("recommended_pack_theme")),
        "club_id": club_id,
        "is_public": bool(body.get("is_public", False)),
        "owner_uid": owner_uid,
        "author_name": author_name,
        "created_at_ms": created_at_ms,
        "updated_at": now,
    }

    await db_mod.roadbooks.update_one(
        {"_id": doc_id},
        {"$set": rb_doc},
        upsert=True,
    )
    return _serialize_roadbook(rb_doc)


@router.delete("/v1/convoy/roadbooks/{roadbook_id}")
@router.delete("/convoy/roadbooks/{roadbook_id}", include_in_schema=False)
async def delete_roadbook(
    roadbook_id: str,
    account: Account = Depends(current_account),
):
    """Supprime un roadbook si `owner_uid == current_user.uid`."""
    clean_id = (roadbook_id or "").strip()
    existing = await db_mod.roadbooks.find_one({"$or": [{"_id": clean_id}, {"id": clean_id}]})
    if not existing:
        raise HTTPException(status_code=404, detail="Roadbook introuvable.")
    if existing.get("owner_uid") != account.uid and not account.platform_admin:
        raise HTTPException(
            status_code=403,
            detail="Seul l'auteur de ce roadbook peut le supprimer.",
        )

    await db_mod.roadbooks.delete_one({"_id": existing["_id"]})
    return {"status": "ok", "finished": False, "left": False}
