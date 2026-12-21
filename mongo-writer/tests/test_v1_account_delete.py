"""Tests pour DELETE /v1/convoy/me (suppression compte & anonymisation) et les grants LiveKit."""
from unittest.mock import AsyncMock

import jwt
import pytest

import api as api_mod
import auth_firebase
import db as db_mod
import routers.convoy_rooms as convoy_mod


@pytest.mark.asyncio
async def test_delete_me_requires_auth(client):
    """DELETE /v1/convoy/me sans jeton renvoie 401."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    res = await client.delete("/v1/convoy/me")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_delete_me_no_room_revokes_token_and_allows_fresh_google_relogin(
    client, monkeypatch
):
    """Pilote sans salon -> 200, profil supprimé, ancien token -> 401, nouveau login -> profil vierge."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    async def fake_verify_google(raw_token: str) -> dict:
        return {
            "uid": "google_del_1",
            "email": "sara@waykoo.app",
            "name": "Sara",
            "picture": "https://example.com/sara.jpg",
            "email_verified": True,
        }

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    login1 = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "tok-1", "vehicle_name": "Defender 110"},
    )
    assert login1.status_code == 200
    tok1 = login1.json()["token"]
    uid = login1.json()["uid"]
    h1 = {"Authorization": f"Bearer {tok1}"}

    await client.patch("/v1/convoy/me", json={"fcm_token": "fcm-sara"}, headers=h1)
    assert await db_mod.users_col.find_one({"_id": uid}) is not None

    del_res = await client.delete("/v1/convoy/me", headers=h1)
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted": True, "uid": uid}
    assert await db_mod.users_col.find_one({"_id": uid}) is None

    # L'ancien jeton est révoqué (401)
    me_old = await client.get("/v1/convoy/me", headers=h1)
    assert me_old.status_code == 401

    # Un nouveau login Google recrée un profil vierge avec un jeton valide
    login2 = await client.post("/v1/convoy/auth/google", json={"id_token": "tok-2"})
    assert login2.status_code == 200
    assert login2.json()["vehicle_name"] == ""
    h2 = {"Authorization": f"Bearer {login2.json()['token']}"}
    me_new = await client.get("/v1/convoy/me", headers=h2)
    assert me_new.status_code == 200
    assert me_new.json()["has_fcm_token"] is False


@pytest.mark.asyncio
async def test_delete_me_leader_with_two_participants_transfers_leadership(
    client, monkeypatch
):
    """Leader d'un salon actif avec 2 participants -> V2 devient leader et le salon reste ouvert."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    lk_remove = AsyncMock()
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", lk_remove)

    r1 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Leader1", "vehicle_name": "Patrol"},
    )
    r2 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Membre2", "vehicle_name": "Hilux"},
    )
    uid1, h1 = r1.json()["uid"], {"Authorization": f"Bearer {r1.json()['token']}"}
    uid2, h2 = r2.json()["uid"], {"Authorization": f"Bearer {r2.json()['token']}"}

    create_res = await client.post("/v1/convoy/rooms", json={"title": "Convoi Actif"}, headers=h1)
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    join_res = await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h2)
    assert join_res.status_code == 200

    del_res = await client.delete("/v1/convoy/me", headers=h1)
    assert del_res.status_code == 200
    assert del_res.json() == {"deleted": True, "uid": uid1}
    lk_remove.assert_awaited_once_with(room_name, uid1)

    room_res = await client.get(f"/v1/convoy/rooms/{code}", headers=h2)
    assert room_res.status_code == 200
    data = room_res.json()
    assert data["finished"] is False
    assert data["owner_uid"] == uid2
    assert data["is_leader"] is True
    assert [p["uid"] for p in data["participants"]] == [uid2]


@pytest.mark.asyncio
async def test_delete_me_solo_pilot_closes_room_and_livekit(client, monkeypatch):
    """Pilote seul dans son salon -> salon clôturé et room LiveKit fermée."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    lk_close = AsyncMock()
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", lk_close)

    r1 = await client.post("/v1/convoy/auth/guest", json={"username": "SoloPilot"})
    uid1, h1 = r1.json()["uid"], {"Authorization": f"Bearer {r1.json()['token']}"}

    create_res = await client.post("/v1/convoy/rooms", json={"title": "Solo Raid"}, headers=h1)
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    del_res = await client.delete("/v1/convoy/me", headers=h1)
    assert del_res.status_code == 200

    lk_close.assert_awaited_once()
    room_doc = await db_mod.rooms.find_one({"access_code": code})
    assert room_doc is not None
    assert room_doc["finished"] is True
    assert room_doc["room_name"] == room_name
    assert room_doc["participant_uids"] == []
    assert uid1 not in (room_doc.get("history_participant_uids") or [])


@pytest.mark.asyncio
async def test_delete_me_anonymizes_shared_history_and_deletes_personal_telemetry(
    client, monkeypatch
):
    """Historique partagé anonymisé ('Pilote supprimé'), autres pilotes intacts, télémétrie personnelle supprimée."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())

    async def fake_verify_google(raw_token: str) -> dict:
        return {
            "uid": "google_adel",
            "email": "adel@waykoo.app",
            "name": "Adel",
            "picture": "https://example.com/adel.jpg",
            "email_verified": True,
        }

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    r_adel = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "adel-tok", "vehicle_name": "Wrangler"},
    )
    r_karim = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Karim", "vehicle_name": "Land Cruiser"},
    )
    uid_adel, h_adel = r_adel.json()["uid"], {"Authorization": f"Bearer {r_adel.json()['token']}"}
    uid_karim, h_karim = r_karim.json()["uid"], {"Authorization": f"Bearer {r_karim.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={
            "title": "Raid Erg Partagé",
            "planned_route": [
                {"name": "Douz", "lat": 33.4663, "lng": 9.0203},
                {"name": "Tembaine", "lat": 32.8931, "lng": 9.1314},
            ],
        },
        headers=h_adel,
    )
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h_karim)

    # Checklist créée par Adel et cochée par Adel + Karim
    cl_res = await client.post(
        f"/v1/convoy/rooms/{code}/checklist",
        json={"label": "Sangle 8T", "category": "recovery"},
        headers=h_adel,
    )
    item_id = cl_res.json()["added"][0]["id"]
    await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{item_id}",
        json={"checked": True},
        headers=h_adel,
    )
    await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{item_id}",
        json={"checked": True},
        headers=h_karim,
    )

    # Pinpoints des deux pilotes
    await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "danger", "label": "Sable mou", "lat": 33.1, "lng": 9.05},
        headers=h_adel,
    )
    await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "bivouac", "label": "Camp Karim", "lat": 33.0, "lng": 9.1},
        headers=h_karim,
    )

    # Sync télémétrie batch pour Adel et Karim
    await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={
            "points": [
                {"seq_num": 1, "ts": 1700000001000, "lat": 33.46, "lng": 9.02, "speed": 45.0},
                {"seq_num": 2, "ts": 1700000005000, "lat": 33.45, "lng": 9.03, "speed": 50.0},
            ]
        },
        headers=h_adel,
    )
    await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={
            "points": [
                {"seq_num": 1, "ts": 1700000002000, "lat": 33.46, "lng": 9.02, "speed": 42.0},
            ]
        },
        headers=h_karim,
    )

    # SOS déclenché par Adel
    await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "lat": 33.1, "lng": 9.05},
        headers=h_adel,
    )

    # Clôture puis suppression du compte d'Adel
    await client.post(f"/v1/convoy/rooms/{code}/end", headers=h_adel)
    del_res = await client.delete("/v1/convoy/me", headers=h_adel)
    assert del_res.status_code == 200

    # Télémétrie d'Adel supprimée, celle de Karim conservée
    adel_pts = await db_mod.col.count_documents({"room_name": room_name, "participant": uid_adel})
    karim_pts = await db_mod.col.count_documents({"room_name": room_name, "participant": uid_karim})
    assert adel_pts == 0
    assert karim_pts == 1

    # Karim consulte le résumé du convoi terminé
    summary_res = await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h_karim)
    assert summary_res.status_code == 200
    s = summary_res.json()

    # Nombre de véhicules & agrégats préservés
    assert s["summary"]["total_participants"] == 2
    assert s["summary"]["planned_distance_km"] > 0
    assert len(s["participants"]) == 2

    karim_p = next(p for p in s["participants"] if p["uid"] == uid_karim)
    adel_p = next(p for p in s["participants"] if p["uid"] != uid_karim)
    assert karim_p["name"] == "Karim"
    assert karim_p["vehicle_name"] == "Land Cruiser"
    assert adel_p["name"] == "Pilote supprimé"
    assert adel_p["vehicle_name"] == ""
    assert adel_p["photo_url"] == ""
    assert adel_p["uid"].startswith("deleted_")

    # Checklist anonymisée pour Adel mais intacte pour Karim
    item = s["checklist"][0]
    assert item["created_by_name"] == "Pilote supprimé"
    assert any(cb["uid"] == uid_karim and cb["name"] == "Karim" for cb in item["checked_by"])
    assert any(cb["name"] == "Pilote supprimé" and cb["photo_url"] == "" for cb in item["checked_by"])

    # Pinpoints
    adel_pin = next(p for p in s["pinpoints"] if p["label"] == "Sable mou")
    karim_pin = next(p for p in s["pinpoints"] if p["label"] == "Camp Karim")
    assert adel_pin["created_by_name"] == "Pilote supprimé"
    assert karim_pin["created_by_name"] == "Karim"

    # Alertes SOS anonymisées (nom humain "Pilote supprimé", aucun identifiant technique)
    assert len(s["alerts"]) == 1
    assert s["alerts"][0]["participant"] == "Pilote supprimé"
    assert "Adel" not in (s["alerts"][0].get("message") or "")
    assert "guest_" not in (s["alerts"][0].get("participant") or "")


@pytest.mark.asyncio
async def test_livekit_token_grants_for_leader_member_and_observer(client):
    """Vérifie canPublishData=True pour leader/member (sans restriction de topic) et False pour observer."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    r_leader = await client.post("/v1/convoy/auth/guest", json={"username": "Lead"})
    r_member = await client.post("/v1/convoy/auth/guest", json={"username": "Memb"})
    h_leader = {"Authorization": f"Bearer {r_leader.json()['token']}"}
    h_member = {"Authorization": f"Bearer {r_member.json()['token']}"}

    create_res = await client.post("/v1/convoy/rooms", json={"title": "Grants Test"}, headers=h_leader)
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]
    join_res = await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h_member)

    leader_claims = jwt.decode(create_res.json()["livekit_token"], options={"verify_signature": False})
    member_claims = jwt.decode(join_res.json()["livekit_token"], options={"verify_signature": False})

    assert leader_claims["video"]["canPublish"] is True
    assert leader_claims["video"]["canPublishData"] is True
    assert member_claims["video"]["canPublish"] is True
    assert member_claims["video"]["canPublishData"] is True

    # Endpoint /token avec rôle observer -> lecture seule stricte
    obs_res = await client.post(
        "/token",
        json={"room": room_name, "role": "observer"},
        headers=h_member,
    )
    assert obs_res.status_code == 200
    obs_claims = jwt.decode(obs_res.json()["token"], options={"verify_signature": False})
    assert obs_claims["video"]["canSubscribe"] is True
    assert obs_claims["video"]["canPublish"] is False
    assert obs_claims["video"]["canPublishData"] is False
