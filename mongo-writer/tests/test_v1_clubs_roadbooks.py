"""Tests Plan #2 : Clubs persistants, Bibliothèque de Roadbooks et notifications Push Sortie Club en direct."""
from __future__ import annotations

import re
from unittest.mock import AsyncMock

import pytest

import api as api_mod
import auth_firebase
import db as db_mod
import push_fcm
import routers.convoy_rooms as convoy_mod


@pytest.mark.asyncio
async def test_clubs_crud_join_leave_ownership_transfer_and_deletion(client):
    """Vérifie GET/POST /v1/convoy/clubs, POST /join et DELETE /{club_id}/leave (passation owner + suppression si vide)."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    assert (await client.get("/v1/convoy/clubs")).status_code == 401

    g1 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Amine Leader", "vehicle_name": "Toyota Hilux"},
    )
    uid1 = g1.json()["uid"]
    h1 = {"Authorization": f"Bearer {g1.json()['token']}"}

    g2 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Sami Member", "vehicle_name": "Nissan Patrol"},
    )
    uid2 = g2.json()["uid"]
    h2 = {"Authorization": f"Bearer {g2.json()['token']}"}

    g3 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Outsider", "vehicle_name": "Duster"},
    )
    h3 = {"Authorization": f"Bearer {g3.json()['token']}"}

    # 1. Création du club par Amine
    create_res = await client.post(
        "/v1/convoy/clubs",
        json={
            "name": "Atlas Sahara 4x4",
            "description": "Raids dunes sud tunisien",
            "category": "4x4",
        },
        headers=h1,
    )
    assert create_res.status_code == 200, create_res.text
    club = create_res.json()
    club_id = club["id"]
    club_code = club["club_code"]
    assert re.fullmatch(r"[A-Z0-9]{6,8}", club_code)
    assert club["name"] == "Atlas Sahara 4x4"
    assert club["category"] == "4x4"
    assert club["owner_uid"] == uid1
    assert club["member_count"] == 1
    assert club["members"][0]["uid"] == uid1
    assert club["members"][0]["role"] == "owner"
    assert club["active_room_code"] is None
    assert club["created_at_ms"] > 0

    # 2. Sami rejoint par club_code (idempotent sur double appel)
    join_res = await client.post(
        "/v1/convoy/clubs/join",
        json={"club_code": club_code.lower()},
        headers=h2,
    )
    assert join_res.status_code == 200, join_res.text
    joined = join_res.json()
    assert joined["id"] == club_id
    assert joined["member_count"] == 2
    assert {m["uid"] for m in joined["members"]} == {uid1, uid2}

    rejoin_res = await client.post(
        "/v1/convoy/clubs/join",
        json={"club_code": club_code},
        headers=h2,
    )
    assert rejoin_res.status_code == 200
    assert rejoin_res.json()["member_count"] == 2

    # Code inconnu -> 404 ; trop court -> 422
    assert (await client.post("/v1/convoy/clubs/join", json={"club_code": "NOPE999"}, headers=h3)).status_code == 404
    assert (await client.post("/v1/convoy/clubs/join", json={"club_code": "AB"}, headers=h3)).status_code == 422

    # 3. GET /v1/convoy/clubs retourne le club pour Amine et Sami, mais pas pour Outsider
    assert len((await client.get("/v1/convoy/clubs", headers=h1)).json()["clubs"]) == 1
    assert len((await client.get("/v1/convoy/clubs", headers=h2)).json()["clubs"]) == 1
    assert (await client.get("/v1/convoy/clubs", headers=h3)).json()["clubs"] == []

    # Outsider ne peut pas quitter un club dont il n'est pas membre
    assert (await client.delete(f"/v1/convoy/clubs/{club_id}/leave", headers=h3)).status_code == 403

    # 4. Amine (owner) quitte -> Sami devient owner
    leave1 = await client.delete(f"/v1/convoy/clubs/{club_id}/leave", headers=h1)
    assert leave1.status_code == 200
    assert leave1.json()["status"] == "ok"

    sami_clubs = (await client.get("/v1/convoy/clubs", headers=h2)).json()["clubs"]
    assert len(sami_clubs) == 1
    assert sami_clubs[0]["owner_uid"] == uid2
    assert sami_clubs[0]["member_count"] == 1
    assert sami_clubs[0]["members"][0]["role"] == "owner"

    # 5. Sami (dernier membre) quitte -> club supprimé de MongoDB
    leave2 = await client.delete(f"/v1/convoy/clubs/{club_id}/leave", headers=h2)
    assert leave2.status_code == 200
    assert leave2.json()["status"] == "ok"
    assert await db_mod.clubs.find_one({"_id": club_id}) is None


@pytest.mark.asyncio
async def test_club_start_convoy_and_room_club_id_fcm_push_and_auto_clear(
    client, monkeypatch
):
    """Vérifie le lancement d'une sortie club (via /start-convoy et /rooms club_id), le push FCM et le nettoyage à la clôture."""
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", AsyncMock())
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    sent_pushes: list[dict] = []

    async def fake_send_fcm(tokens, title, body, data=None, *, high_priority=True):
        sent_pushes.append(
            {
                "tokens": list(tokens),
                "title": title,
                "body": body,
                "data": dict(data or {}),
                "high_priority": high_priority,
            }
        )
        return {"sent": len(tokens), "failed": 0, "invalid_tokens": []}

    monkeypatch.setattr(push_fcm, "send_fcm_multicast", fake_send_fcm)

    g1 = await client.post("/v1/convoy/auth/guest", json={"username": "Karim Club"})
    h1 = {"Authorization": f"Bearer {g1.json()['token']}"}
    await client.patch("/v1/convoy/me", json={"fcm_token": "tok-karim-owner"}, headers=h1)

    g2 = await client.post("/v1/convoy/auth/guest", json={"username": "Nadia Member"})
    h2 = {"Authorization": f"Bearer {g2.json()['token']}"}
    await client.patch("/v1/convoy/me", json={"fcm_token": "tok-nadia-member"}, headers=h2)

    g3 = await client.post("/v1/convoy/auth/guest", json={"username": "Non Membre"})
    h3 = {"Authorization": f"Bearer {g3.json()['token']}"}

    club = (
        await client.post(
            "/v1/convoy/clubs",
            json={"name": "Dunes Riders", "category": "moto"},
            headers=h1,
        )
    ).json()
    club_id = club["id"]
    await client.post("/v1/convoy/clubs/join", json={"club_code": club["club_code"]}, headers=h2)

    # Non-membre interdit de lancer une sortie club
    assert (await client.post(f"/v1/convoy/clubs/{club_id}/start-convoy", json={}, headers=h3)).status_code == 403
    assert (
        await client.post(
            "/v1/convoy/rooms",
            json={"title": "Intrus", "club_id": club_id},
            headers=h3,
        )
    ).status_code == 403

    # 1. Lancement via POST /v1/convoy/clubs/{club_id}/start-convoy
    start_res = await client.post(
        f"/v1/convoy/clubs/{club_id}/start-convoy",
        json={"title": "Matinale Ksar Ghilane"},
        headers=h1,
    )
    assert start_res.status_code == 200, start_res.text
    room1 = start_res.json()
    code1 = room1["access_code"]
    assert room1["club_id"] == club_id

    # Vérifier le push FCM : uniquement Nadia (pas Karim qui lance) avec event=club_convoy_started + access_code
    assert len(sent_pushes) == 1
    assert sent_pushes[0]["tokens"] == ["tok-nadia-member"]
    assert sent_pushes[0]["data"]["event"] == "club_convoy_started"
    assert sent_pushes[0]["data"]["access_code"] == code1
    assert sent_pushes[0]["data"]["club_id"] == club_id

    # GET /v1/convoy/clubs reflète la sortie active
    my_clubs = (await client.get("/v1/convoy/clubs", headers=h2)).json()["clubs"]
    assert my_clubs[0]["active_room_code"] == code1
    assert my_clubs[0]["active_room_title"] == "Matinale Ksar Ghilane"

    # Clôture du convoi -> active_room_code nettoyé automatiquement
    end_res = await client.post(f"/v1/convoy/rooms/{code1}/end", headers=h1)
    assert end_res.status_code == 200
    after_end_clubs = (await client.get("/v1/convoy/clubs", headers=h2)).json()["clubs"]
    assert after_end_clubs[0]["active_room_code"] is None
    assert after_end_clubs[0]["active_room_title"] is None

    # 2. Lancement via POST /v1/convoy/rooms avec club_id optionnel
    room2_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Sortie Nocturne", "club_id": club_id},
        headers=h2,
    )
    assert room2_res.status_code == 200
    code2 = room2_res.json()["access_code"]

    # Ici c'est Nadia qui lance -> seul Karim reçoit le push club_convoy_started
    assert sent_pushes[-1]["tokens"] == ["tok-karim-owner"]
    assert sent_pushes[-1]["data"]["event"] == "club_convoy_started"
    assert sent_pushes[-1]["data"]["access_code"] == code2


@pytest.mark.asyncio
async def test_roadbooks_crud_visibility_filters_and_permissions(client):
    """Vérifie GET/POST/DELETE /v1/convoy/roadbooks (personnel, club, public, filtres category/club_id/public, 403)."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    g1 = await client.post("/v1/convoy/auth/guest", json={"username": "Walid Author"})
    uid1 = g1.json()["uid"]
    h1 = {"Authorization": f"Bearer {g1.json()['token']}"}

    g2 = await client.post("/v1/convoy/auth/guest", json={"username": "Mehdi Clubmate"})
    h2 = {"Authorization": f"Bearer {g2.json()['token']}"}

    g3 = await client.post("/v1/convoy/auth/guest", json={"username": "Ines Explorer"})
    h3 = {"Authorization": f"Bearer {g3.json()['token']}"}

    club = (
        await client.post(
            "/v1/convoy/clubs",
            json={"name": "Erg Oriental", "category": "4x4"},
            headers=h1,
        )
    ).json()
    club_id = club["id"]
    await client.post("/v1/convoy/clubs/join", json={"club_code": club["club_code"]}, headers=h2)

    waypoints = [
        {"id": "wp1", "name": "Douz", "lat": 33.4663, "lng": 9.0203, "order": 1},
        {"id": "wp2", "name": "Tembaine", "lat": 32.8931, "lng": 9.1314, "order": 2},
    ]

    # 1. Roadbook privé de Walid (calcul distance_km automatique si 0)
    rb_priv = (
        await client.post(
            "/v1/convoy/roadbooks",
            json={
                "id": "rb_walid_priv",
                "title": "Piste Secrète Tembaine",
                "region": "Kébili",
                "category": "4x4",
                "difficulty": "sand",
                "elevation_gain_m": 420,
                "waypoints": waypoints,
                "recommended_pack_theme": "desert",
                "is_public": False,
            },
            headers=h1,
        )
    )
    assert rb_priv.status_code == 200, rb_priv.text
    priv_dto = rb_priv.json()
    assert priv_dto["id"] == "rb_walid_priv"
    assert priv_dto["owner_uid"] == uid1
    assert priv_dto["distance_km"] > 50.0
    assert priv_dto["recommended_pack_theme"] == "desert"

    # Mise à jour (upsert) par l'auteur -> OK ; par un autre -> 403
    rb_upd = await client.post(
        "/v1/convoy/roadbooks",
        json={
            "id": "rb_walid_priv",
            "title": "Piste Secrète Tembaine v2",
            "region": "Kébili",
            "category": "4x4",
            "difficulty": "hard",
            "waypoints": waypoints,
            "is_public": False,
        },
        headers=h1,
    )
    assert rb_upd.status_code == 200
    assert rb_upd.json()["title"] == "Piste Secrète Tembaine v2"
    assert rb_upd.json()["difficulty"] == "hard"

    assert (
        await client.post(
            "/v1/convoy/roadbooks",
            json={"id": "rb_walid_priv", "title": "Hijack", "waypoints": waypoints},
            headers=h2,
        )
    ).status_code == 403

    # 2. Roadbook partagé dans le club par Walid
    rb_club = await client.post(
        "/v1/convoy/roadbooks",
        json={
            "title": "Boucle Sabria Club",
            "region": "Douz",
            "category": "4x4",
            "difficulty": "sand",
            "waypoints": waypoints,
            "club_id": club_id,
            "is_public": False,
        },
        headers=h1,
    )
    assert rb_club.status_code == 200
    club_rb_id = rb_club.json()["id"]

    # Non-membre ne peut pas publier dans le club
    assert (
        await client.post(
            "/v1/convoy/roadbooks",
            json={"title": "Spam Club", "club_id": club_id},
            headers=h3,
        )
    ).status_code == 403

    # 3. Roadbook public moto publié par Ines
    rb_pub = await client.post(
        "/v1/convoy/roadbooks",
        json={
            "title": "Col de Matmata Moto",
            "region": "Gabès",
            "category": "moto",
            "difficulty": "moderate",
            "waypoints": waypoints,
            "is_public": True,
        },
        headers=h3,
    )
    assert rb_pub.status_code == 200
    pub_rb_id = rb_pub.json()["id"]

    # 4. Vérifications visibilité & filtres GET /v1/convoy/roadbooks
    # Mehdi (membre du club) voit le roadbook du club, mais pas le privé de Walid ni le public d'Ines sans public=true
    mehdi_default = (await client.get("/v1/convoy/roadbooks", headers=h2)).json()["roadbooks"]
    assert {r["id"] for r in mehdi_default} == {club_rb_id}

    # Avec public=true, Mehdi voit aussi le roadbook public d'Ines
    mehdi_with_pub = (await client.get("/v1/convoy/roadbooks?public=true", headers=h2)).json()["roadbooks"]
    assert {r["id"] for r in mehdi_with_pub} == {club_rb_id, pub_rb_id}

    # Filtre category=moto + public=true -> uniquement Matmata Moto
    moto_only = (
        await client.get("/v1/convoy/roadbooks?public=true&category=moto", headers=h2)
    ).json()["roadbooks"]
    assert [r["id"] for r in moto_only] == [pub_rb_id]

    # Filtre club_id=... -> uniquement le roadbook du club
    club_only = (
        await client.get(f"/v1/convoy/roadbooks?club_id={club_id}", headers=h1)
    ).json()["roadbooks"]
    assert [r["id"] for r in club_only] == [club_rb_id]

    # 5. Suppression : 403 pour non-propriétaire, 200 {"status":"ok"} pour propriétaire
    assert (await client.delete(f"/v1/convoy/roadbooks/{club_rb_id}", headers=h2)).status_code == 403
    del_ok = await client.delete(f"/v1/convoy/roadbooks/{club_rb_id}", headers=h1)
    assert del_ok.status_code == 200
    assert del_ok.json()["status"] == "ok"
    assert await db_mod.roadbooks.find_one({"_id": club_rb_id}) is None
