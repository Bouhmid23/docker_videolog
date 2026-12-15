"""Tests d'intégration complets pour l'API Waykoo Convoy (/v1/convoy/*, /mobile/rooms, /token, /health)."""
from datetime import UTC, datetime, timedelta
import pytest

import api as api_mod
import auth_firebase


@pytest.mark.asyncio
async def test_health_and_pilot_profile(client):
    """Vérifie le endpoint /health et la gestion du profil pilote (/v1/convoy/me)."""
    r_health = await client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["service"] == "waykoo-convoy-api"

    r_me = await client.get("/v1/convoy/me")
    assert r_me.status_code == 200
    assert r_me.json()["uid"] == "pilot-firebase-1"

    r_patch = await client.patch(
        "/v1/convoy/me",
        json={"username": "Walid Leader", "vehicle_name": "Nissan Patrol Y61"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["username"] == "Walid Leader"
    assert r_patch.json()["vehicle_name"] == "Nissan Patrol Y61"


@pytest.mark.asyncio
async def test_convoy_guest_auth_and_token_verification(client):
    """Un pilote peut s'authentifier par simple nom d'utilisateur et obtenir un jeton wk1.* valide."""
    res = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Walid", "vehicle_name": "Toyota Land Cruiser 200"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["username"] == "Walid"
    assert data["vehicle_name"] == "Toyota Land Cruiser 200"
    assert data["uid"].startswith("guest_")
    assert data["token"].startswith("wk1.")

    claims = auth_firebase.verify_waykoo_guest_token(data["token"])
    assert claims is not None
    assert claims["uid"] == data["uid"]
    assert claims["name"] == "Walid"
    assert claims["email_verified"] is True


@pytest.mark.asyncio
async def test_convoy_create_join_sync_dedup_sos_and_replay_flow(client):
    """Flux complet Waykoo : création par code unique, jonction V2, sync dédupliquée LoRa, SOS, lobby et replay."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    # 1. Authentification de Walid (Leader V1)
    r_walid = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Walid", "vehicle_name": "Toyota Land Cruiser 200"},
    )
    assert r_walid.status_code == 200
    walid_token = r_walid.json()["token"]
    walid_uid = r_walid.json()["uid"]

    # 2. Walid crée un salon Convoi
    r_create = await client.post(
        "/v1/convoy/rooms",
        headers={"Authorization": f"Bearer {walid_token}"},
        json={"title": "Expédition Chott El Jerid"},
    )
    assert r_create.status_code == 200, r_create.text
    room_info = r_create.json()
    access_code = room_info["access_code"]
    room_name = room_info["room_name"]
    assert len(access_code) == 6
    assert room_info["is_leader"] is True
    assert room_info["livekit_token"]
    assert room_info["participants"][0]["slot"] == "V1"

    # 3. Authentification de Ghassen (V2)
    r_ghassen = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Ghassen", "vehicle_name": "Jeep Wrangler"},
    )
    ghassen_token = r_ghassen.json()["token"]
    ghassen_uid = r_ghassen.json()["uid"]

    # Tant que Ghassen n'a pas saisi le code, l'accès au salon est refusé
    r_forbidden = await client.get(
        f"/v1/convoy/rooms/{access_code}",
        headers={"Authorization": f"Bearer {ghassen_token}"},
    )
    assert r_forbidden.status_code == 403

    # 4. Ghassen rejoint avec le code (normalisation casse + tirets)
    formatted_code = f"{access_code[:3].lower()}-{access_code[3:].lower()}"
    r_join = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {ghassen_token}"},
        json={"access_code": formatted_code},
    )
    assert r_join.status_code == 200, r_join.text
    join_data = r_join.json()
    assert join_data["room_name"] == room_name
    assert join_data["is_leader"] is False
    assert len(join_data["participants"]) == 2
    assert join_data["participants"][1]["slot"] == "V2"
    assert join_data["participants"][1]["vehicle_name"] == "Jeep Wrangler"

    # 5. Vérification des routes /token, /mobile/rooms et /rooms/{room_name}/lobby
    r_lk = await client.post(
        "/token",
        headers={"Authorization": f"Bearer {ghassen_token}"},
        json={"room": room_name},
    )
    assert r_lk.status_code == 200
    assert r_lk.json()["token"]

    r_list = await client.get(
        "/mobile/rooms",
        headers={"Authorization": f"Bearer {ghassen_token}"},
    )
    assert r_list.status_code == 200
    assert r_list.json()["count"] == 1
    assert r_list.json()["rooms"][0]["access_code"] == access_code

    r_lobby = await client.get(
        f"/rooms/{room_name}/lobby",
        headers={"Authorization": f"Bearer {ghassen_token}"},
    )
    assert r_lobby.status_code == 200
    assert len(r_lobby.json()["participants"]) == 2

    # 6. Synchronisation batch de positions GPS + vérification de la déduplication
    batch_payload = {
        "points": [
            {
                "participant": walid_uid,
                "seq_num": 10,
                "ts": 1732630001000,
                "lat": 33.9182,
                "lng": 8.1335,
                "altitude": 312.0,
                "speed": 52.0,
                "bearing": 145.0,
                "battery_v": 12.6,
                "temp_c": 28,
                "transport": "4g",
            },
            {
                "participant": ghassen_uid,
                "seq_num": 42,
                "ts": 1732630002000,
                "lat": 33.9150,
                "lng": 8.1300,
                "altitude": 305.0,
                "speed": 48.0,
                "bearing": 142.0,
                "battery_v": 12.4,
                "rssi_dbm": -72,
                "transport": "lora_mesh",
            },
        ]
    }
    r_sync1 = await client.post(
        f"/v1/convoy/rooms/{access_code}/telemetry/sync",
        headers={"Authorization": f"Bearer {walid_token}"},
        json=batch_payload,
    )
    assert r_sync1.status_code == 200
    assert r_sync1.json()["inserted"] == 2

    # Ré-envoi du même lot -> 0 doublon inséré
    r_sync2 = await client.post(
        f"/v1/convoy/rooms/{access_code}/telemetry/sync",
        headers={"Authorization": f"Bearer {ghassen_token}"},
        json=batch_payload,
    )
    assert r_sync2.status_code == 200
    assert r_sync2.json()["inserted"] == 0
    assert r_sync2.json()["deduplicated"] == 2

    # 7. Lecture de l'état consolidé et de l'historique Replay
    r_state = await client.get(
        f"/v1/convoy/rooms/{access_code}",
        headers={"Authorization": f"Bearer {ghassen_token}"},
    )
    assert r_state.status_code == 200
    state = r_state.json()
    assert state["latest_positions"][ghassen_uid]["transport"] == "lora_mesh"
    assert state["latest_positions"][ghassen_uid]["relayed_by"] == walid_uid

    r_hist = await client.get(
        f"/v1/convoy/rooms/{access_code}/telemetry",
        headers={"Authorization": f"Bearer {walid_token}"},
    )
    assert r_hist.status_code == 200
    assert r_hist.json()["count"] == 2

    # 8. Déclenchement et levée d'une alerte SOS
    r_sos = await client.post(
        f"/v1/convoy/rooms/{access_code}/sos",
        headers={"Authorization": f"Bearer {ghassen_token}"},
        json={"type": "sos", "message": "Ensablé derrière la grande dune", "lat": 33.915, "lng": 8.13},
    )
    assert r_sos.status_code == 200
    assert r_sos.json()["active_alert"]["type"] == "SOS"

    r_clear = await client.post(
        f"/v1/convoy/rooms/{access_code}/sos",
        headers={"Authorization": f"Bearer {ghassen_token}"},
        json={"type": "clear"},
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["active_alert"] is None

    # 9. Clôture réservée au Leader V1
    r_end_denied = await client.post(
        f"/v1/convoy/rooms/{access_code}/end",
        headers={"Authorization": f"Bearer {ghassen_token}"},
    )
    assert r_end_denied.status_code == 403

    r_end_ok = await client.post(
        f"/v1/convoy/rooms/{access_code}/end",
        headers={"Authorization": f"Bearer {walid_token}"},
    )
    assert r_end_ok.status_code == 200
    assert r_end_ok.json()["finished"] is True

    r_join_after_end = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {ghassen_token}"},
        json={"access_code": access_code},
    )
    assert r_join_after_end.status_code == 404


@pytest.mark.asyncio
async def test_convoy_qr_join_security_rotation_lock_and_rate_limit(client, monkeypatch):
    """Vérifie la sécurité complète du QR Code : signature HMAC, URI waykoo://, révocation, verrouillage et anti-bruteforce."""
    from routers.convoy_rooms import clear_join_rate_limits

    clear_join_rate_limits()
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    # 1. Leader crée un salon -> reçoit déjà un qr_invite signé
    r_leader = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Walid", "vehicle_name": "Land Cruiser"},
    )
    leader_token = r_leader.json()["token"]

    r_room = await client.post(
        "/v1/convoy/rooms",
        headers={"Authorization": f"Bearer {leader_token}"},
        json={"title": "Traversée Grand Erg"},
    )
    assert r_room.status_code == 200
    room_data = r_room.json()
    code = room_data["access_code"]
    qr_uri_v1 = room_data["qr_invite"]["qr_uri"]
    qr_token_v1 = room_data["qr_invite"]["qr_token"]
    assert qr_uri_v1.startswith("waykoo://join?t=wkq1.")

    # 2. Sonia (V2) rejoint directement en scannant l'URI complète du QR Code (sans saisir le code à 6 caractères)
    r_sonia = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Sonia", "vehicle_name": "Ford Ranger Raptor"},
    )
    sonia_token = r_sonia.json()["token"]

    r_join_qr = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {sonia_token}"},
        json={"qr_token": qr_uri_v1},
    )
    assert r_join_qr.status_code == 200, r_join_qr.text
    assert r_join_qr.json()["access_code"] == code
    assert r_join_qr.json()["participants"][1]["slot"] == "V2"
    assert r_join_qr.json()["participants"][1]["name"] == "Sonia"

    # Un membre déjà dans le salon (Sonia V2) peut récupérer un QR frais, mais NE PEUT PAS le révoquer
    r_member_qr = await client.get(
        f"/v1/convoy/rooms/{code}/qr",
        headers={"Authorization": f"Bearer {sonia_token}"},
    )
    assert r_member_qr.status_code == 200
    assert r_member_qr.json()["qr_version"] == 1

    r_member_rotate_denied = await client.post(
        f"/v1/convoy/rooms/{code}/qr/rotate",
        headers={"Authorization": f"Bearer {sonia_token}"},
    )
    assert r_member_rotate_denied.status_code == 403

    # 3. Sécurité cryptographique : altération d'un caractère, confusion wk1.* vs wkq1.*, ou URL malveillante
    r_mehdi = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Mehdi", "vehicle_name": "Mitsubishi Pajero"},
    )
    mehdi_token = r_mehdi.json()["token"]

    tampered = qr_token_v1[:-2] + ("AA" if not qr_token_v1.endswith("AA") else "BB")
    r_tampered = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {mehdi_token}"},
        json={"qr_token": tampered},
    )
    assert r_tampered.status_code == 401

    # Un jeton d'authentification utilisateur wk1.* ne peut jamais être accepté comme jeton QR wkq1.*
    r_wrong_type = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {mehdi_token}"},
        json={"qr_token": leader_token},
    )
    assert r_wrong_type.status_code == 401

    # Une URL externe piégée est rejetée
    r_evil_url = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {mehdi_token}"},
        json={"qr_token": "https://evil.example/steal?t=wkq1.abc.def"},
    )
    assert r_evil_url.status_code in (401, 422)

    # 4. Révocation (rotation) du QR par le Leader : l'ancien QR v1 renvoie 410 Gone, le nouveau v2 fonctionne
    r_rotate = await client.post(
        f"/v1/convoy/rooms/{code}/qr/rotate",
        headers={"Authorization": f"Bearer {leader_token}"},
    )
    assert r_rotate.status_code == 200
    qr_token_v2 = r_rotate.json()["qr_token"]
    assert r_rotate.json()["qr_version"] == 2

    r_revoked = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {mehdi_token}"},
        json={"qr_token": qr_token_v1},
    )
    assert r_revoked.status_code == 410

    r_join_v2 = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {mehdi_token}"},
        json={"qr_token": qr_token_v2},
    )
    assert r_join_v2.status_code == 200
    assert r_join_v2.json()["participants"][2]["slot"] == "V3"

    # 5. Verrouillage du salon au départ du convoi : bloque un inconnu (423), mais autorise V2 à se reconnecter
    r_lock = await client.post(
        f"/v1/convoy/rooms/{code}/lock",
        headers={"Authorization": f"Bearer {leader_token}"},
        json={"locked": True},
    )
    assert r_lock.status_code == 200
    assert r_lock.json()["locked"] is True

    r_stranger = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Inconnu"},
    )
    stranger_token = r_stranger.json()["token"]

    r_locked_code = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {stranger_token}"},
        json={"access_code": code},
    )
    assert r_locked_code.status_code == 423

    r_locked_qr = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {stranger_token}"},
        json={"qr_token": qr_token_v2},
    )
    assert r_locked_qr.status_code == 423

    # Sonia (V2 déjà inscrite) peut toujours se reconnecter malgré le verrouillage
    r_sonia_rejoin = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {sonia_token}"},
        json={"access_code": code},
    )
    assert r_sonia_rejoin.status_code == 200

    # 6. Protection anti-bruteforce : 8 mauvais codes déclenchent HTTP 429 à la 9e tentative
    for _ in range(8):
        res_bad = await client.post(
            "/v1/convoy/rooms/join",
            headers={"Authorization": f"Bearer {stranger_token}"},
            json={"access_code": "ZZZZ99"},
        )
        assert res_bad.status_code == 404

    res_rate_limited = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {stranger_token}"},
        json={"access_code": "ZZZZ99"},
    )
    assert res_rate_limited.status_code == 429
    clear_join_rate_limits()


@pytest.mark.asyncio
async def test_leader_leave_transfers_leadership_to_v2_and_end_deletes_livekit_room(
    client, monkeypatch
):
    """Vérifie : 1) V1 quitte sans fermer -> V2 devient Leader et le salon reste ouvert, 2) V2 termine -> LiveKit delete_room appelé et V3 voit finished=True."""
    from unittest.mock import AsyncMock
    import routers.convoy_rooms as convoy_mod

    mock_close_lk = AsyncMock()
    mock_remove_lk = AsyncMock()
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", mock_close_lk)
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", mock_remove_lk)
    convoy_mod.clear_join_rate_limits()
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    # 1. Création du convoi par V1 (Walid), rejoint par V2 (Ghassen) et V3 (Sonia)
    r_v1 = await client.post("/v1/convoy/auth/guest", json={"username": "Walid"})
    r_v2 = await client.post("/v1/convoy/auth/guest", json={"username": "Ghassen"})
    r_v3 = await client.post("/v1/convoy/auth/guest", json={"username": "Sonia"})
    t_v1, uid_v1 = r_v1.json()["token"], r_v1.json()["uid"]
    t_v2, uid_v2 = r_v2.json()["token"], r_v2.json()["uid"]
    t_v3, _uid_v3 = r_v3.json()["token"], r_v3.json()["uid"]

    r_create = await client.post(
        "/v1/convoy/rooms",
        headers={"Authorization": f"Bearer {t_v1}"},
        json={"title": "Convoi Ksar Ghilane"},
    )
    code = r_create.json()["access_code"]
    room_name = r_create.json()["room_name"]

    await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {t_v2}"},
        json={"access_code": code},
    )
    await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {t_v3}"},
        json={"access_code": code},
    )

    # 2. Walid (Leader V1) quitte SANS fermer le salon -> Ghassen (ancien V2) devient automatiquement Leader !
    r_leave_v1 = await client.post(
        f"/v1/convoy/rooms/{code}/leave",
        headers={"Authorization": f"Bearer {t_v1}"},
    )
    assert r_leave_v1.status_code == 200
    leave_data = r_leave_v1.json()
    assert leave_data["left"] is True
    assert leave_data["finished"] is False
    assert leave_data["leader_transferred"] is True
    assert leave_data["new_owner_uid"] == uid_v2
    mock_remove_lk.assert_awaited_once_with(room_name, uid_v1)
    mock_close_lk.assert_not_awaited()

    # L'état du salon vu par Sonia montre bien que le salon est toujours actif et que Ghassen est désormais Leader (V1)
    r_state_active = await client.get(
        f"/v1/convoy/rooms/{code}",
        headers={"Authorization": f"Bearer {t_v3}"},
    )
    assert r_state_active.status_code == 200
    state_active = r_state_active.json()
    assert state_active["finished"] is False
    assert state_active["owner_uid"] == uid_v2
    assert len(state_active["participants"]) == 2
    assert state_active["participants"][0]["uid"] == uid_v2
    assert state_active["participants"][0]["is_leader"] is True
    assert state_active["participants"][0]["role"] == "leader"

    # 3. Ghassen (nouveau Leader) clique sur "Terminer pour tous" (/end) -> LiveKit delete_room appelé + Sonia reçoit finished=True
    r_end = await client.post(
        f"/v1/convoy/rooms/{code}/end",
        headers={"Authorization": f"Bearer {t_v2}"},
    )
    assert r_end.status_code == 200
    assert r_end.json()["finished"] is True
    mock_close_lk.assert_awaited_once()
    assert mock_close_lk.await_args.args[0] == room_name

    r_state_ended = await client.get(
        f"/v1/convoy/rooms/{code}",
        headers={"Authorization": f"Bearer {t_v3}"},
    )
    assert r_state_ended.status_code == 200
    assert r_state_ended.json()["finished"] is True

    # 4. Si un pilote crée un salon seul et le quitte (/leave), le salon vide s'auto-clôture
    mock_close_lk.reset_mock()
    r_solo = await client.post(
        "/v1/convoy/rooms",
        headers={"Authorization": f"Bearer {t_v1}"},
        json={"title": "Reconnaissance Solo"},
    )
    solo_code = r_solo.json()["access_code"]
    r_solo_leave = await client.post(
        f"/v1/convoy/rooms/{solo_code}/leave",
        headers={"Authorization": f"Bearer {t_v1}"},
    )
    assert r_solo_leave.status_code == 200
    assert r_solo_leave.json()["finished"] is True
    mock_close_lk.assert_awaited_once()


@pytest.mark.asyncio
async def test_google_auth_planned_route_checklist_pinpoints_history_and_gpx(
    client, monkeypatch
):
    """Vérifie Google Auth (photo_url), dates/tracé, checklist collaborative, pinpoints, historique et export GPX."""
    from unittest.mock import AsyncMock
    import routers.convoy_rooms as convoy_mod

    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", AsyncMock())
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    # 1. Connexion Google pour Ahmed (Leader V1) avec photo de profil Google
    async def fake_verify_google(raw_token: str) -> dict:
        if raw_token == "valid-google-token-ahmed":
            return {
                "uid": "google_uid_ahmed",
                "email": "ahmed@waykoo.app",
                "name": "Ahmed Bouachiri",
                "picture": "https://lh3.googleusercontent.com/a/ahmed-avatar.jpg",
                "email_verified": True,
            }
        if raw_token == "valid-google-token-walid":
            return {
                "uid": "google_uid_walid",
                "email": "walid@waykoo.app",
                "name": "Walid",
                "picture": "https://lh3.googleusercontent.com/a/walid-avatar.jpg",
                "email_verified": True,
            }
        raise ValueError("Invalid token")

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    r_google1 = await client.post(
        "/v1/convoy/auth/google",
        json={
            "id_token": "valid-google-token-ahmed",
            "vehicle_name": "Toyota Land Cruiser 300",
        },
    )
    assert r_google1.status_code == 200, r_google1.text
    g1 = r_google1.json()
    assert g1["auth_type"] == "google"
    assert g1["uid"] == "google_uid_ahmed"
    assert g1["photo_url"] == "https://lh3.googleusercontent.com/a/ahmed-avatar.jpg"
    t_ahmed = g1["token"]

    r_google2 = await client.post(
        "/v1/convoy/auth/google",
        json={
            "id_token": "valid-google-token-walid",
            "vehicle_name": "Ford Ranger Raptor",
        },
    )
    assert r_google2.status_code == 200
    t_walid = r_google2.json()["token"]

    # 2. Ahmed crée un convoi planifié avec dates, tracé prédéfini et checklist Pack Désert 4x4
    start_dt = datetime.now(UTC) + timedelta(days=1)
    end_dt = start_dt + timedelta(days=3)
    r_create = await client.post(
        "/v1/convoy/rooms",
        headers={"Authorization": f"Bearer {t_ahmed}"},
        json={
            "title": "Raid Chott & Ong Jemel",
            "start_date": start_dt.isoformat(),
            "end_date": end_dt.isoformat(),
            "route_preset": "chott_ong_jemel",
            "use_default_checklist": True,
        },
    )
    assert r_create.status_code == 200, r_create.text
    created = r_create.json()
    code = created["access_code"]
    assert created["start_date"].startswith(start_dt.date().isoformat())
    assert created["end_date"].startswith(end_dt.date().isoformat())
    assert len(created["planned_route"]) == 4
    assert created["planned_distance_km"] > 20.0
    assert len(created["checklist"]) == 8
    assert created["participants"][0]["photo_url"] == "https://lh3.googleusercontent.com/a/ahmed-avatar.jpg"

    # 3. Ahmed quitte temporairement avec keep_open=True pour inviter sur WhatsApp/Messenger -> salon reste ouvert !
    r_leave_keep = await client.post(
        f"/v1/convoy/rooms/{code}/leave",
        headers={"Authorization": f"Bearer {t_ahmed}"},
        json={"keep_open": True},
    )
    assert r_leave_keep.status_code == 200
    assert r_leave_keep.json()["finished"] is False

    # 4. Walid rejoint le salon -> son avatar Google est visible dans les participants
    r_join = await client.post(
        "/v1/convoy/rooms/join",
        headers={"Authorization": f"Bearer {t_walid}"},
        json={"access_code": code},
    )
    assert r_join.status_code == 200
    participants = r_join.json()["participants"]
    assert len(participants) == 2
    assert participants[1]["photo_url"] == "https://lh3.googleusercontent.com/a/walid-avatar.jpg"

    # 5. Checklist collaborative : Walid ajoute un élément et le coche, Ahmed le coche aussi
    r_add_chk = await client.post(
        f"/v1/convoy/rooms/{code}/checklist",
        headers={"Authorization": f"Bearer {t_walid}"},
        json={"label": "Tente de toit & sac de couchage -5°C", "category": "bivouac"},
    )
    assert r_add_chk.status_code == 200
    new_item_id = r_add_chk.json()["added"][0]["id"]

    r_check_walid = await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{new_item_id}",
        headers={"Authorization": f"Bearer {t_walid}"},
        json={"checked": True},
    )
    assert r_check_walid.status_code == 200
    assert r_check_walid.json()["item"]["checked"] is True
    assert len(r_check_walid.json()["item"]["checked_by"]) == 1
    assert r_check_walid.json()["item"]["checked_by"][0]["name"] == "Walid"
    assert r_check_walid.json()["item"]["checked_by"][0]["photo_url"].endswith("walid-avatar.jpg")

    r_check_ahmed = await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{new_item_id}",
        headers={"Authorization": f"Bearer {t_ahmed}"},
        json={"checked": True},
    )
    assert r_check_ahmed.status_code == 200
    assert len(r_check_ahmed.json()["item"]["checked_by"]) == 2

    # 6. Ajout d'un pinpoint tactique Bivouac sur la carte
    r_pin = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        headers={"Authorization": f"Bearer {t_ahmed}"},
        json={"kind": "bivouac", "label": "Bivouac abrité derrière la dune", "lat": 33.992, "lng": 7.842},
    )
    assert r_pin.status_code == 200
    assert len(r_pin.json()["pinpoints"]) == 1

    # 7. Envoi de points GPS pour le calcul de distance réelle et l'export GPX
    await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        headers={"Authorization": f"Bearer {t_ahmed}"},
        json={
            "points": [
                {"seq_num": 1, "ts": 1732630001000, "lat": 33.9197, "lng": 8.1335, "altitude": 95.0, "speed": 64.0},
                {"seq_num": 2, "ts": 1732630060000, "lat": 33.9450, "lng": 8.0420, "altitude": 118.0, "speed": 78.0},
            ]
        },
    )

    # 8. Ahmed (Leader) marque le convoi comme terminé
    r_end = await client.post(
        f"/v1/convoy/rooms/{code}/end",
        headers={"Authorization": f"Bearer {t_ahmed}"},
    )
    assert r_end.status_code == 200
    end_data = r_end.json()
    assert end_data["finished"] is True
    assert end_data["summary"]["total_participants"] == 2
    assert end_data["summary"]["checklist_completed_count"] == 1
    assert end_data["summary"]["actual_distance_km"] > 5.0
    assert end_data["summary"]["max_speed_kmh"] == 78.0

    # 9. Historique et dossier complet accessibles par Walid comme par Ahmed
    r_hist = await client.get(
        "/v1/convoy/history",
        headers={"Authorization": f"Bearer {t_walid}"},
    )
    assert r_hist.status_code == 200
    hist = r_hist.json()
    assert hist["count"] >= 1
    convoy_entry = next(c for c in hist["convoys"] if c["access_code"] == code)
    assert convoy_entry["finished"] is True
    assert convoy_entry["checklist_completed_count"] == 1

    r_summary = await client.get(
        f"/v1/convoy/rooms/{code}/summary",
        headers={"Authorization": f"Bearer {t_walid}"},
    )
    assert r_summary.status_code == 200
    summary_doc = r_summary.json()
    assert summary_doc["title"] == "Raid Chott & Ong Jemel"
    assert "google_uid_ahmed" in summary_doc["recorded_tracks"]
    assert len(summary_doc["recorded_tracks"]["google_uid_ahmed"]) == 2

    # 10. Export GPX 1.1 valide
    r_gpx = await client.get(
        f"/v1/convoy/rooms/{code}/export.gpx",
        headers={"Authorization": f"Bearer {t_walid}"},
    )
    assert r_gpx.status_code == 200
    assert "<gpx" in r_gpx.text
    assert "<rte>" in r_gpx.text
    assert "<trk>" in r_gpx.text
    assert "<wpt" in r_gpx.text


@pytest.mark.asyncio
async def test_auth_vehicle_name_rules_no_legacy_default(client, monkeypatch):
    """Vérifie Google/Guest/PATCH /me : jamais '4x4 Waykoo', accepte '' ou absent, et ne réécrase jamais un véhicule existant."""
    import db as db_mod
    import routers.convoy_rooms as convoy_mod

    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    async def fake_verify_google(raw_token: str) -> dict:
        return {
            "uid": "google_uid_sami",
            "email": "sami@waykoo.app",
            "name": "Sami",
            "picture": "https://lh3.googleusercontent.com/a/sami.jpg",
            "email_verified": True,
        }

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    # 1. Google Login sans vehicle_name -> renvoie "" (jamais "4x4 Waykoo")
    r1 = await client.post("/v1/convoy/auth/google", json={"id_token": "tok-sami"})
    assert r1.status_code == 200, r1.text
    assert r1.json()["vehicle_name"] == ""
    token_sami = r1.json()["token"]

    # 2. PATCH /v1/convoy/me avec uniquement vehicle_name
    r_patch = await client.patch(
        "/v1/convoy/me",
        headers={"Authorization": f"Bearer {token_sami}"},
        json={"vehicle_name": "Nissan Patrol Y61"},
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["vehicle_name"] == "Nissan Patrol Y61"

    # 3. Reconnexion Google avec vehicle_name: "" -> conserve "Nissan Patrol Y61"
    r2 = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "tok-sami", "vehicle_name": ""},
    )
    assert r2.status_code == 200
    assert r2.json()["vehicle_name"] == "Nissan Patrol Y61"

    # 4. Ancienne valeur "4x4 Waykoo" en base est assainie en ""
    await db_mod.users_col.update_one(
        {"_id": "google_uid_sami"},
        {"$set": {"vehicle_name": "4x4 Waykoo"}},
    )
    r3 = await client.post("/v1/convoy/auth/google", json={"id_token": "tok-sami"})
    assert r3.status_code == 200
    assert r3.json()["vehicle_name"] == ""

    r_me = await client.get(
        "/v1/convoy/me",
        headers={"Authorization": f"Bearer {r3.json()['token']}"},
    )
    assert r_me.status_code == 200
    assert r_me.json()["vehicle_name"] == ""

    # 5. Guest auth avec vehicle_name: "" accepté
    r_guest = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Nabil", "vehicle_name": ""},
    )
    assert r_guest.status_code == 200
    assert r_guest.json()["vehicle_name"] == ""


@pytest.mark.asyncio
async def test_checklist_read_only_when_finished_and_permissions(client, monkeypatch):
    """Vérifie : 1) droits checklist (ajout/coche par tout membre, suppression par auteur ou leader uniquement), 2) HTTP 409 convoy_finished après clôture, 3) summary accessible par room_name."""
    from unittest.mock import AsyncMock
    import db as db_mod
    import routers.convoy_rooms as convoy_mod

    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", AsyncMock())
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    r_l = await client.post("/v1/convoy/auth/guest", json={"username": "Leader"})
    r_m1 = await client.post("/v1/convoy/auth/guest", json={"username": "Membre1"})
    r_m2 = await client.post("/v1/convoy/auth/guest", json={"username": "Membre2"})
    t_l = r_l.json()["token"]
    t_m1 = r_m1.json()["token"]
    t_m2 = r_m2.json()["token"]

    r_create = await client.post(
        "/v1/convoy/rooms",
        headers={"Authorization": f"Bearer {t_l}"},
        json={"title": "Raid Erg Oriental"},
    )
    code = r_create.json()["access_code"]
    room_name = r_create.json()["room_name"]

    await client.post("/v1/convoy/rooms/join", headers={"Authorization": f"Bearer {t_m1}"}, json={"access_code": code})
    await client.post("/v1/convoy/rooms/join", headers={"Authorization": f"Bearer {t_m2}"}, json={"access_code": code})

    # Membre1 ajoute un item et Membre2 peut le cocher
    r_add = await client.post(
        f"/v1/convoy/rooms/{code}/checklist",
        headers={"Authorization": f"Bearer {t_m1}"},
        json={"label": "Compresseur bi-cylindre"},
    )
    assert r_add.status_code == 200
    item_id = r_add.json()["added"][0]["id"]

    r_chk = await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{item_id}",
        headers={"Authorization": f"Bearer {t_m2}"},
        json={"checked": True},
    )
    assert r_chk.status_code == 200

    # Membre2 ne peut PAS supprimer l'item créé par Membre1 -> 403
    r_del_denied = await client.delete(
        f"/v1/convoy/rooms/{code}/checklist/{item_id}",
        headers={"Authorization": f"Bearer {t_m2}"},
    )
    assert r_del_denied.status_code == 403

    # Membre1 ajoute un second item puis clôture par Leader
    r_add2 = await client.post(
        f"/v1/convoy/rooms/{code}/checklist",
        headers={"Authorization": f"Bearer {t_m1}"},
        json={"label": "Sangle kinétique 10T"},
    )
    item2_id = r_add2.json()["added"][0]["id"]

    r_end = await client.post(
        f"/v1/convoy/rooms/{code}/end",
        headers={"Authorization": f"Bearer {t_l}"},
    )
    assert r_end.status_code == 200

    # Convoi terminé -> POST / PATCH / DELETE checklist doivent renvoyer HTTP 409 {"detail": "convoy_finished"}
    r_post_fin = await client.post(
        f"/v1/convoy/rooms/{code}/checklist",
        headers={"Authorization": f"Bearer {t_l}"},
        json={"label": "Lampe frontale"},
    )
    assert r_post_fin.status_code == 409
    assert r_post_fin.json()["detail"] == "convoy_finished"

    r_patch_fin = await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{item_id}",
        headers={"Authorization": f"Bearer {t_m1}"},
        json={"checked": False},
    )
    assert r_patch_fin.status_code == 409
    assert r_patch_fin.json()["detail"] == "convoy_finished"

    r_del_fin = await client.delete(
        f"/v1/convoy/rooms/{code}/checklist/{item2_id}",
        headers={"Authorization": f"Bearer {t_l}"},
    )
    assert r_del_fin.status_code == 409
    assert r_del_fin.json()["detail"] == "convoy_finished"

    # Même si finished=False mais ended_at est renseigné -> 409 convoy_finished
    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {"$set": {"finished": False}},
    )
    r_patch_ended_at = await client.patch(
        f"/v1/convoy/rooms/{code}/checklist/{item_id}",
        headers={"Authorization": f"Bearer {t_m1}"},
        json={"checked": False},
    )
    assert r_patch_ended_at.status_code == 409
    assert r_patch_ended_at.json()["detail"] == "convoy_finished"

    # GET /summary accessible via access_code, room_name et room_name.upper() avec checklist complète
    for target in (code, room_name, room_name.upper()):
        r_sum = await client.get(
            f"/v1/convoy/rooms/{target}/summary",
            headers={"Authorization": f"Bearer {t_m2}"},
        )
        assert r_sum.status_code == 200, f"target={target}: {r_sum.text}"
        s = r_sum.json()
        assert s["finished"] is True
        assert s["access_code"] == code
        assert len(s["checklist"]) == 2
        first_item = s["checklist"][0]
        assert first_item["checked"] is True
        assert len(first_item["checked_by"]) == 1
        assert first_item["checked_by"][0]["checked_at"].endswith("Z")
        assert first_item["created_by_uid"] == r_m1.json()["uid"]
        assert first_item["created_at"].endswith("Z")

    # GET /rooms/{code} sur convoi actif ou terminé contient checklist + finished
    r_state = await client.get(
        f"/v1/convoy/rooms/{code}",
        headers={"Authorization": f"Bearer {t_m2}"},
    )
    assert r_state.status_code == 200
    assert r_state.json()["finished"] is True
    assert len(r_state.json()["checklist"]) == 2


@pytest.mark.asyncio
async def test_history_sorting_created_at_iso_and_checklist_ready_count(client):
    """Vérifie GET /v1/convoy/history : created_at ISO-8601 UTC toujours présent, tri serveur décroissant et checklist_completed_count."""
    import db as db_mod

    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    r_u = await client.post("/v1/convoy/auth/guest", json={"username": "Karim"})
    tok = r_u.json()["token"]
    uid = r_u.json()["uid"]

    # Insérer un convoi legacy sans created_at et avec un item checked=False mais checked_by non vide
    await db_mod.rooms.insert_many(
        [
            {
                "room_name": "waykoo-old111-1700000000",
                "access_code": "OLD111",
                "mode": "convoy",
                "title": "Ancien Convoi",
                "owner_uid": uid,
                "participant_uids": [uid],
                "history_participant_uids": [uid],
                "finished": True,
                "ended_at": "2024-01-01T18:00:00+00:00",
                "start_date": "2024-01-01T08:00:00Z",
                "checklist": [
                    {
                        "id": "chk_legacy_1",
                        "label": "Jerrican eau",
                        "category": "water_food",
                        "checked": False,
                        "checked_by": [{"uid": uid, "name": "Karim", "photo_url": ""}],
                    },
                    {
                        "id": "chk_legacy_2",
                        "label": "Sangle",
                        "category": "recovery",
                        "checked": False,
                        "checked_by": [],
                    },
                ],
            },
            {
                "room_name": "waykoo-new222-1790000000",
                "access_code": "NEW222",
                "mode": "convoy",
                "title": "Convoi Récent",
                "owner_uid": "other_leader",
                "participant_uids": ["other_leader", uid],
                "history_participant_uids": ["other_leader", uid],
                "finished": True,
                "ended_at": "2026-11-20T18:00:00Z",
                "created_at": "2026-11-20T07:30:00+00:00",
                "checklist": [],
            },
        ]
    )

    r_hist = await client.get(
        "/v1/convoy/history",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert r_hist.status_code == 200, r_hist.text
    convoys = r_hist.json()["convoys"]
    assert len(convoys) == 2
    assert convoys[0]["access_code"] == "NEW222"
    assert convoys[0]["is_leader"] is False
    assert convoys[0]["created_at"].endswith("Z")
    assert convoys[0]["ended_at"].endswith("Z")

    assert convoys[1]["access_code"] == "OLD111"
    assert convoys[1]["is_leader"] is True
    assert convoys[1]["finished"] is True
    assert convoys[1]["created_at"].endswith("Z")
    assert convoys[1]["checklist_completed_count"] == 1
    assert convoys[1]["checklist_total_count"] == 2
