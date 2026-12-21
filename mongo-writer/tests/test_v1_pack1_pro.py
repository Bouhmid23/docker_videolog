"""Tests unitaires Pack 1 Pro : cohésion, SOS auto-crash (zéro ID technique + FCM), /share-link et Live Track public."""
import json
import time

import pytest

import api as api_mod
import auth_firebase
import push_fcm
import routers.convoy_rooms as convoy_mod


@pytest.mark.asyncio
async def test_cohesion_profile_defaults_and_leader_plan_update(client):
    """cohesion_profile vaut 'raid' par défaut et seul le Leader peut le changer via PATCH /plan."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    r_lead = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Ahmed", "vehicle_name": "Toyota Land Cruiser"},
    )
    r_mem = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Sami", "vehicle_name": "Nissan Patrol"},
    )
    h_lead = {"Authorization": f"Bearer {r_lead.json()['token']}"}
    h_mem = {"Authorization": f"Bearer {r_mem.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Raid Sahara Sud"},
        headers=h_lead,
    )
    assert create_res.status_code == 200
    created = create_res.json()
    assert created["cohesion_profile"] == "raid"
    code = created["access_code"]

    join_res = await client.post(
        "/v1/convoy/rooms/join",
        json={"access_code": code},
        headers=h_mem,
    )
    assert join_res.status_code == 200
    assert join_res.json()["cohesion_profile"] == "raid"

    # Non-leader refusé
    forbidden_res = await client.patch(
        f"/v1/convoy/rooms/{code}/plan",
        json={"cohesion_profile": "urban"},
        headers=h_mem,
    )
    assert forbidden_res.status_code == 403

    # Valeur invalide refusée (422)
    invalid_res = await client.patch(
        f"/v1/convoy/rooms/{code}/plan",
        json={"cohesion_profile": "hyperspace"},
        headers=h_lead,
    )
    assert invalid_res.status_code == 422

    # Leader bascule en 'touring' + ajoute un tracé avec is_substep
    patch_res = await client.patch(
        f"/v1/convoy/rooms/{code}/plan",
        json={
            "cohesion_profile": "touring",
            "planned_route": [
                {"name": "Départ", "lat": 33.919, "lng": 8.133, "is_substep": False},
                {"name": "Piste intermédiaire", "lat": 33.800, "lng": 8.250, "is_substep": True},
                {"name": "Arrivée", "lat": 33.520, "lng": 8.810, "is_substep": False},
            ],
        },
        headers=h_lead,
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["cohesion_profile"] == "touring"
    assert patched["planned_route"][1]["is_substep"] is True

    # GET /v1/convoy/rooms/{code} reflète bien 'touring'
    get_res = await client.get(f"/v1/convoy/rooms/{code}", headers=h_mem)
    assert get_res.status_code == 200
    assert get_res.json()["cohesion_profile"] == "touring"


@pytest.mark.asyncio
async def test_sos_auto_crash_gforce_privacy_and_critical_fcm(client, monkeypatch):
    """POST /sos avec source='auto_crash' + g_force persiste les champs, envoie le push critique et masque tout ID technique."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    async def fake_verify_google(raw_token: str) -> dict:
        if raw_token == "tok-ahmed":
            return {
                "uid": "google_secret_uid_9911",
                "email": "ahmed.private@waykoo.app",
                "name": "Ahmed",
                "picture": "",
                "email_verified": True,
            }
        return {
            "uid": "google_secret_uid_9922",
            "email": "karim.private@waykoo.app",
            "name": "Karim",
            "picture": "",
            "email_verified": True,
        }

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    sent_pushes: list[dict] = []

    async def fake_send_multicast(tokens, title, body, data=None, *, high_priority=True):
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

    monkeypatch.setattr(push_fcm, "send_fcm_multicast", fake_send_multicast)

    r_ahmed = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "tok-ahmed", "vehicle_name": "Toyota Land Cruiser"},
    )
    r_karim = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "tok-karim", "vehicle_name": "Ford Ranger"},
    )
    h_ahmed = {"Authorization": f"Bearer {r_ahmed.json()['token']}"}
    h_karim = {"Authorization": f"Bearer {r_karim.json()['token']}"}

    await client.patch("/v1/convoy/me", json={"fcm_token": "fcm-ahmed"}, headers=h_ahmed)
    await client.patch("/v1/convoy/me", json={"fcm_token": "fcm-karim"}, headers=h_karim)

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Raid Erg Oriental"},
        headers=h_ahmed,
    )
    code = create_res.json()["access_code"]
    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h_karim)

    # Ahmed déclenche un SOS auto_crash avec G-force et un message contenant accidentellement un ID technique
    sos_res = await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={
            "type": "sos",
            "source": "auto_crash",
            "g_force": 5.4,
            "message": "Choc brutal détecté pour google_secret_uid_9911",
            "lat": 33.8123,
            "lng": 8.4512,
        },
        headers=h_ahmed,
    )
    assert sos_res.status_code == 200
    active_alert = sos_res.json()["active_alert"]
    assert active_alert["type"] == "SOS"
    assert active_alert["source"] == "auto_crash"
    assert active_alert["g_force"] == 5.4
    assert "google_secret_uid_9911" not in active_alert["message"]

    # Vérifier le push FCM critique envoyé à Karim
    assert len(sent_pushes) == 1
    push = sent_pushes[0]
    assert push["tokens"] == ["fcm-karim"]
    assert push["high_priority"] is True
    assert push["title"] == "🚨 CHOC DÉTECTÉ — Ahmed"
    assert "5.4G" in push["body"]
    assert push["data"]["event"] == "convoy_sos"
    assert push["data"]["source"] == "auto_crash"
    assert push["data"]["g_force"] == "5.4"

    # Vérifier GET /v1/convoy/rooms/{code} : aucune fuite d'ID technique dans alerts[]
    state_res = await client.get(f"/v1/convoy/rooms/{code}", headers=h_karim)
    assert state_res.status_code == 200
    alerts = state_res.json()["alerts"]
    assert len(alerts) == 1
    assert alerts[0]["participant"] == "Ahmed"
    assert alerts[0]["source"] == "auto_crash"
    assert alerts[0]["g_force"] == 5.4
    assert "participant_uid" not in alerts[0]
    assert "google_secret_uid_9911" not in json.dumps(alerts[0])


@pytest.mark.asyncio
async def test_live_share_link_permissions_public_snapshot_zero_pii_and_html(
    client, monkeypatch
):
    """POST /share-link + GET /public/live/{token} + GET /live/{token} respectent les droits, le schéma et zéro fuite PII."""
    from unittest.mock import AsyncMock

    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())

    async def fake_verify_google(raw_token: str) -> dict:
        if raw_token == "tok-lead":
            return {
                "uid": "google_lead_4242",
                "email": "lead.secret@waykoo.app",
                "name": "Ahmed",
                "picture": "https://lh3.googleusercontent.com/secret-pic",
                "email_verified": True,
            }
        raise ValueError("Invalid token")

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    r_lead = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "tok-lead", "vehicle_name": "Toyota Land Cruiser"},
    )
    r_mem = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Nabil", "vehicle_name": "Isuzu D-Max"},
    )
    r_obs = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Observateur", "vehicle_name": ""},
    )
    h_lead = {"Authorization": f"Bearer {r_lead.json()['token']}"}
    h_mem = {"Authorization": f"Bearer {r_mem.json()['token']}"}
    h_obs = {"Authorization": f"Bearer {r_obs.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={
            "title": "Raid Sahara Sud",
            "cohesion_profile": "raid",
            "planned_route": [
                {"name": "Départ", "lat": 33.919, "lng": 8.133, "is_substep": False},
                {"name": "Bivouac Sud", "lat": 33.520, "lng": 8.810, "is_substep": False},
            ],
        },
        headers=h_lead,
    )
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]
    qr_invite_obj = create_res.json()["qr_invite"]
    qr_invite = qr_invite_obj["qr_token"] if isinstance(qr_invite_obj, dict) else str(qr_invite_obj)

    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h_mem)
    await client.post(
        "/v1/convoy/rooms/join",
        json={"access_code": code, "role": "observer"},
        headers=h_obs,
    )

    # Observateur refusé (403)
    obs_share = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_obs)
    assert obs_share.status_code == 403

    # Membre autorisé tant que la room n'est pas locked
    mem_share = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_mem)
    assert mem_share.status_code == 200
    share_data = mem_share.json()
    token = share_data["token"]
    assert len(token) >= 20
    assert share_data["url"] == f"https://track.waykoo.app/live/{token}"
    assert share_data["expires_at"].endswith("Z")

    # Appel idempotent par le Leader : réutilise le même token
    lead_share = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_lead)
    assert lead_share.status_code == 200
    assert lead_share.json()["token"] == token

    # Si le salon est verrouillé, le Membre est refusé mais le Leader reste autorisé
    await client.post(
        f"/v1/convoy/rooms/{code}/lock",
        json={"locked": True},
        headers=h_lead,
    )
    mem_locked = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_mem)
    assert mem_locked.status_code == 403
    lead_locked = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_lead)
    assert lead_locked.status_code == 200

    # Ajouter un repère tactique, de la télémétrie et un SOS auto_crash
    await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "bivouac", "label": "Campement", "lat": 33.52, "lng": 8.81},
        headers=h_lead,
    )
    now_ms = int(time.time() * 1000)
    await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={
            "points": [
                {
                    "seq_num": 1,
                    "ts": now_ms,
                    "lat": 33.8123,
                    "lng": 8.4512,
                    "speed": 54.2,
                    "bearing": 142.0,
                    "altitude": 120.0,
                }
            ]
        },
        headers=h_lead,
    )
    await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "source": "auto_crash", "g_force": 4.2, "lat": 33.8123, "lng": 8.4512},
        headers=h_lead,
    )

    # Token inconnu -> 404
    not_found = await client.get("/v1/convoy/public/live/unknown_token_123456789")
    assert not_found.status_code == 404

    # Appel PUBLIC sans Authorization + vérification CORS
    pub_res = await client.get(
        f"/v1/convoy/public/live/{token}",
        headers={"Origin": "https://track.waykoo.app"},
    )
    assert pub_res.status_code == 200
    assert pub_res.headers.get("access-control-allow-origin") == "https://track.waykoo.app"
    snap = pub_res.json()

    assert snap["title"] == "Raid Sahara Sud"
    assert snap["finished"] is False
    assert snap["cohesion_profile"] == "raid"
    assert snap["planned_distance_km"] > 0
    assert len(snap["planned_route"]) == 2
    assert snap["planned_route"][0]["is_substep"] is False
    assert len(snap["pinpoints"]) == 1
    assert snap["pinpoints"][0] == {"kind": "bivouac", "label": "Campement", "lat": 33.52, "lng": 8.81}
    assert snap["active_sos_count"] == 1
    assert isinstance(snap["server_time_ms"], int)

    # L'observateur n'est pas exposé dans vehicles[]
    assert len(snap["vehicles"]) == 2
    v1 = snap["vehicles"][0]
    assert v1["slot"] == "V1"
    assert v1["name"] == "Ahmed"
    assert v1["vehicle_name"] == "Toyota Land Cruiser"
    assert v1["is_leader"] is True
    assert v1["connected"] is True
    assert v1["lat"] == 33.8123
    assert v1["lng"] == 8.4512
    assert v1["speed_kmh"] == 54.2
    assert v1["bearing_deg"] == 142.0
    assert v1["altitude_m"] == 120.0
    assert v1["is_sos"] is True
    assert v1["sos_source"] == "auto_crash"
    assert isinstance(v1["updated_at"], int)

    # ZÉRO fuite de données privées dans tout le JSON public
    raw_dump = json.dumps(snap)
    for forbidden in (
        "google_lead_4242",
        "lead.secret@waykoo.app",
        "guest_",
        "google_",
        code,
        qr_invite,
        "owner_uid",
        "livekit_token",
        "secret-pic",
    ):
        assert forbidden not in raw_dump, f"Fuite détectée dans /public/live: {forbidden}"
    for v in snap["vehicles"]:
        assert "uid" not in v
        assert "email" not in v

    # Page HTML publique /live/{token} + logo officiel Waykoo (charte Waykoo, zéro emoji, notification de clôture)
    import re

    html_res = await client.get(f"/live/{token}")
    assert html_res.status_code == 200
    assert "text/html" in (html_res.headers.get("content-type") or "")
    assert "maplibre-gl" in html_res.text
    assert "/live/assets/waykoo-logo.png" in html_res.text
    assert "#0B1220" in html_res.text
    assert "#F97316" in html_res.text
    assert "Session clôturée" in html_res.text
    assert "sendBrowserNotification" in html_res.text
    assert not re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", html_res.text), "Aucun emoji ne doit figurer dans live_track.html"

    logo_res = await client.get("/live/assets/waykoo-logo.png")
    assert logo_res.status_code == 200
    assert "image/png" in (logo_res.headers.get("content-type") or "")
    assert len(logo_res.content) > 1000

    # Après clôture du convoi : /share-link refusé (409), /public/live retourne finished=true
    end_res = await client.post(f"/v1/convoy/rooms/{code}/end", headers=h_lead)
    assert end_res.status_code == 200

    share_after_end = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_lead)
    assert share_after_end.status_code == 409

    pub_after_end = await client.get(f"/v1/convoy/public/live/{token}")
    assert pub_after_end.status_code == 200
    snap_end = pub_after_end.json()
    assert snap_end["finished"] is True
    assert snap_end["ended_at"] is not None
    assert snap_end["active_sos_count"] == 0
    assert all(v["connected"] is False and v["is_sos"] is False for v in snap_end["vehicles"])


@pytest.mark.asyncio
async def test_expired_and_ended_convoys_auto_close_in_history_and_mobile_rooms(
    client, monkeypatch
):
    """Un convoi expiré (count=0) ou avec ended_at est automatiquement clôturé dans /history, /mobile/rooms, /rooms/{code} et /public/live."""
    from datetime import UTC, datetime, timedelta
    from livekit import api as lkapi
    import db as db_mod

    monkeypatch.setattr(lkapi.WebhookReceiver, "receive", lambda self, body, auth: None)

    # 1. Créer un convoi puis simuler une date de fin expirée (> 2h dans le passé) avec 0 participant connecté
    res_exp = await client.post("/v1/convoy/rooms", json={"title": "Raid Expiré"})
    assert res_exp.status_code == 200
    exp_code = res_exp.json()["access_code"]
    exp_room = res_exp.json()["room_name"]

    share_res = await client.post(f"/v1/convoy/rooms/{exp_code}/share-link")
    assert share_res.status_code == 200
    exp_token = share_res.json()["token"]

    past_end = datetime.now(UTC) - timedelta(hours=5)
    await db_mod.rooms.update_one(
        {"room_name": exp_room},
        {
            "$set": {
                "end_date": past_end.isoformat(),
                "scheduled_end_at": past_end.isoformat(),
                "count": 0,
            }
        },
    )

    # 2. Créer un convoi expiré en date mais AVEC 1 participant toujours connecté -> doit rester actif
    res_still_live = await client.post("/v1/convoy/rooms", json={"title": "Raid En Prolongation"})
    assert res_still_live.status_code == 200
    live_room = res_still_live.json()["room_name"]
    await db_mod.rooms.update_one(
        {"room_name": live_room},
        {
            "$set": {
                "end_date": past_end.isoformat(),
                "scheduled_end_at": past_end.isoformat(),
                "count": 1,
            }
        },
    )

    # 3. Créer un convoi présentant un état legacy incohérent (ended_at défini mais finished=False)
    res_legacy = await client.post("/v1/convoy/rooms", json={"title": "Raid Clôturé Legacy"})
    assert res_legacy.status_code == 200
    legacy_room = res_legacy.json()["room_name"]
    await db_mod.rooms.update_one(
        {"room_name": legacy_room},
        {"$set": {"finished": False, "ended_at": past_end}},
    )

    # GET /v1/convoy/history auto-clôture le convoi expiré et répare le legacy, tout en gardant le convoi actif connecté
    hist_res = await client.get("/v1/convoy/history")
    assert hist_res.status_code == 200
    by_room = {c["room_name"]: c for c in hist_res.json()["convoys"]}

    assert by_room[exp_room]["finished"] is True
    assert by_room[exp_room]["ended_at"] is not None
    assert by_room[legacy_room]["finished"] is True
    assert by_room[legacy_room]["ended_at"] is not None
    assert by_room[live_room]["finished"] is False

    # Vérifier la persistance en base MongoDB
    exp_doc = await db_mod.rooms.find_one({"room_name": exp_room}, {"_id": 0})
    assert exp_doc["finished"] is True
    assert exp_doc["ended_reason"] == "expired"
    legacy_doc = await db_mod.rooms.find_one({"room_name": legacy_room}, {"_id": 0})
    assert legacy_doc["finished"] is True

    # GET /mobile/rooms ne doit retourner QUE le convoi réellement actif
    mob_res = await client.get("/mobile/rooms")
    assert mob_res.status_code == 200
    mob_rooms = {r["room_name"] for r in mob_res.json()["rooms"]}
    assert live_room in mob_rooms
    assert exp_room not in mob_rooms
    assert legacy_room not in mob_rooms

    # GET /public/live/{token} renvoie bien finished=True pour le convoi expiré
    pub_res = await client.get(f"/v1/convoy/public/live/{exp_token}")
    assert pub_res.status_code == 200
    assert pub_res.json()["finished"] is True

    # Un webhook LiveKit retardataire ne doit PAS altérer un convoi déjà terminé
    wh_res = await client.post(
        "/webhook/livekit",
        json={
            "event": "participant_joined",
            "room": {"name": exp_room},
            "participant": {"identity": "pilot-late"},
        },
        headers={"Authorization": "Bearer fake-sig"},
    )
    assert wh_res.status_code == 200
    exp_doc_after = await db_mod.rooms.find_one({"room_name": exp_room}, {"_id": 0})
    assert exp_doc_after["finished"] is True
    assert exp_doc_after["count"] == 0
    assert exp_doc_after["participants"] == []
