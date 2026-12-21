"""Tests pour le sprint Prod-Ready : /ready, rate limiting, token FCM et notifications push."""
import pytest

import api as api_mod
import auth_firebase
import db as db_mod
from rate_limit import reset_memory_rate_limits


class _FakeAdminOk:
    async def command(self, name: str):
        return {"ok": 1}


class _FakeAdminFail:
    async def command(self, name: str):
        raise RuntimeError("mongo down")


class _FakeMongo:
    def __init__(self, admin):
        self.admin = admin


class _FakeRedisOk:
    async def ping(self):
        return True


class _FakeRedisFail:
    async def ping(self):
        raise RuntimeError("redis down")


@pytest.mark.asyncio
async def test_ready_endpoint_healthy_and_degraded(client, monkeypatch):
    """GET /ready renvoie 200 si Mongo + Redis répondent, sinon 503."""
    monkeypatch.setattr(db_mod, "mongo", _FakeMongo(_FakeAdminOk()))
    api_mod.app.state.redis = _FakeRedisOk()

    ok_res = await client.get("/ready")
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "ready"
    assert ok_res.json()["mongo"] == "ok"
    assert ok_res.json()["redis"] == "ok"

    api_mod.app.state.redis = _FakeRedisFail()
    bad_redis = await client.get("/ready")
    assert bad_redis.status_code == 503
    assert bad_redis.json()["status"] == "degraded"
    assert bad_redis.json()["redis"] == "error"

    monkeypatch.setattr(db_mod, "mongo", _FakeMongo(_FakeAdminFail()))
    api_mod.app.state.redis = _FakeRedisOk()
    bad_mongo = await client.get("/ready")
    assert bad_mongo.status_code == 503
    assert bad_mongo.json()["mongo"] == "error"


@pytest.mark.asyncio
async def test_rate_limiting_on_auth_and_room_join(client, monkeypatch):
    """Les routes d'auth et join retournent 429 + Retry-After au-delà du quota."""
    reset_memory_rate_limits()
    monkeypatch.setenv("RATE_LIMIT_AUTH_PER_MIN", "2")
    monkeypatch.setenv("RATE_LIMIT_JOIN_PER_MIN", "2")

    for i in range(2):
        r = await client.post("/v1/convoy/auth/guest", json={"username": f"Pilote{i}"})
        assert r.status_code == 200

    blocked_auth = await client.post("/v1/convoy/auth/guest", json={"username": "Pilote2"})
    assert blocked_auth.status_code == 429
    assert blocked_auth.json()["detail"] == "rate_limit_exceeded"
    assert int(blocked_auth.headers["Retry-After"]) >= 1

    # Vérifier le rate limit sur /v1/convoy/rooms/join
    r1 = await client.post("/v1/convoy/rooms/join", json={"access_code": "AAAAAA"})
    r2 = await client.post("/v1/convoy/rooms/join", json={"access_code": "BBBBBB"})
    assert r1.status_code == 404
    assert r2.status_code == 404

    blocked_join = await client.post("/v1/convoy/rooms/join", json={"access_code": "CCCCCC"})
    assert blocked_join.status_code == 429
    assert blocked_join.json()["detail"] == "rate_limit_exceeded"


@pytest.mark.asyncio
async def test_fcm_token_save_clear_and_convoy_notifications(client, monkeypatch):
    """PATCH /v1/convoy/me gère fcm_token et SOS/danger/end notifient les autres participants."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    sent_calls: list[dict] = []

    async def fake_send_multicast(
        tokens: list[str],
        title: str,
        body: str,
        data=None,
        *,
        high_priority: bool = True,
    ):
        sent_calls.append(
            {
                "tokens": tokens,
                "title": title,
                "body": body,
                "data": data or {},
                "high_priority": high_priority,
            }
        )
        return {"sent": len(tokens), "failed": 0, "invalid_tokens": []}

    monkeypatch.setattr("push_fcm.send_fcm_multicast", fake_send_multicast)

    # 1. Leader s'authentifie et enregistre son fcm_token
    leader_res = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Walid", "vehicle_name": "Patrol"},
    )
    assert leader_res.status_code == 200
    leader_headers = {"Authorization": f"Bearer {leader_res.json()['token']}"}

    me_before = await client.get("/v1/convoy/me", headers=leader_headers)
    assert me_before.status_code == 200
    assert me_before.json()["has_fcm_token"] is False

    patch_set = await client.patch(
        "/v1/convoy/me",
        json={"fcm_token": "fcm-leader-token"},
        headers=leader_headers,
    )
    assert patch_set.status_code == 200
    assert patch_set.json()["has_fcm_token"] is True

    # 2. Invité crée un token wk1.* et enregistre son fcm_token
    guest_res = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Nabil", "vehicle_name": "Hilux"},
    )
    assert guest_res.status_code == 200
    guest_headers = {"Authorization": f"Bearer {guest_res.json()['token']}"}
    guest_patch = await client.patch(
        "/v1/convoy/me",
        json={"fcm_token": "fcm-guest-token"},
        headers=guest_headers,
    )
    assert guest_patch.status_code == 200
    assert guest_patch.json()["has_fcm_token"] is True

    # 3. Leader crée un convoi et Nabil rejoint
    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Raid Erg"},
        headers=leader_headers,
    )
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]

    join_res = await client.post(
        "/v1/convoy/rooms/join",
        json={"access_code": code},
        headers=guest_headers,
    )
    assert join_res.status_code == 200

    # 4. Nabil déclenche un SOS -> seul le leader doit être notifié (pas l'émetteur)
    sos_res = await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "message": "Enlisement dune Sud", "lat": 33.91, "lng": 8.13},
        headers=guest_headers,
    )
    assert sos_res.status_code == 200
    assert len(sent_calls) == 1
    assert sent_calls[0]["tokens"] == ["fcm-leader-token"]
    assert sent_calls[0]["data"]["event"] == "convoy_sos"
    assert sent_calls[0]["high_priority"] is True

    # 5. Leader poste un pinpoint danger -> seul Nabil est notifié
    pin_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "danger", "label": "Oued profond", "lat": 33.92, "lng": 8.14},
        headers=leader_headers,
    )
    assert pin_res.status_code == 200
    assert len(sent_calls) == 2
    assert sent_calls[1]["tokens"] == ["fcm-guest-token"]
    assert sent_calls[1]["data"]["event"] == "convoy_pinpoint_danger"

    # Pinpoint non-danger ne doit pas envoyer de push
    bivouac_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "bivouac", "label": "Campement", "lat": 33.93, "lng": 8.15},
        headers=leader_headers,
    )
    assert bivouac_res.status_code == 200
    assert len(sent_calls) == 2

    # 6. Leader clôture le convoi -> Nabil notifié
    end_res = await client.post(
        f"/v1/convoy/rooms/{code}/end",
        headers=leader_headers,
    )
    assert end_res.status_code == 200
    assert len(sent_calls) == 3
    assert sent_calls[2]["tokens"] == ["fcm-guest-token"]
    assert sent_calls[2]["data"]["event"] == "convoy_ended"
    assert sent_calls[2]["high_priority"] is False

    # 7. Effacement du fcm_token
    patch_clear = await client.patch(
        "/v1/convoy/me",
        json={"fcm_token": ""},
        headers=leader_headers,
    )
    assert patch_clear.status_code == 200
    assert patch_clear.json()["has_fcm_token"] is False


@pytest.mark.asyncio
async def test_permanent_sos_archive_survives_alerts_collection_purge(client):
    """Les SOS, points critiques et routes restent archivés dans summary/history même après purge de db.alerts."""
    create_res = await client.post(
        "/v1/convoy/rooms",
        json={
            "title": "Raid Permanent",
            "planned_route": [
                {"name": "Tozeur", "lat": 33.9197, "lng": 8.1335},
                {"name": "Ong Jemel", "lat": 33.9942, "lng": 7.8431},
            ],
        },
    )
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]

    pin_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "danger", "label": "Dune cassante", "lat": 33.95, "lng": 7.98},
    )
    assert pin_res.status_code == 200

    sos_res = await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "message": "Crevaison piste sud", "lat": 33.96, "lng": 7.95},
    )
    assert sos_res.status_code == 200

    end_res = await client.post(f"/v1/convoy/rooms/{code}/end")
    assert end_res.status_code == 200

    # Simuler une suppression totale de la collection `alerts`
    await db_mod.alerts.delete_many({})

    summary_res = await client.get(f"/v1/convoy/rooms/{code}/summary")
    assert summary_res.status_code == 200
    summary_data = summary_res.json()
    assert len(summary_data["alerts"]) == 1
    assert summary_data["alerts"][0]["message"] == "Crevaison piste sud"
    assert summary_data["summary"]["alerts_count"] >= 1
    assert len(summary_data["pinpoints"]) == 1
    assert summary_data["pinpoints"][0]["label"] == "Dune cassante"
    assert len(summary_data["planned_route"]) == 2

    hist_res = await client.get("/v1/convoy/history")
    assert hist_res.status_code == 200
    hist_data = hist_res.json()
    assert hist_data["total_count"] == 1
    assert hist_data["convoys"][0]["alerts_count"] >= 1
    assert hist_data["convoys"][0]["pinpoints_count"] == 1


@pytest.mark.asyncio
async def test_history_pagination_returns_all_convoys(client):
    """GET /v1/convoy/history supporte limit/offset et retourne total_count exact."""
    created_codes = []
    for idx in range(3):
        res = await client.post(
            "/v1/convoy/rooms",
            json={"title": f"Convoi {idx + 1}"},
        )
        assert res.status_code == 200
        created_codes.append(res.json()["access_code"])

    page1 = await client.get("/v1/convoy/history", params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total_count"] == 3
    assert p1["count"] == 2
    assert p1["offset"] == 0
    assert p1["limit"] == 2

    page2 = await client.get("/v1/convoy/history", params={"limit": 2, "offset": 2})
    assert page2.status_code == 200
    p2 = page2.json()
    assert p2["total_count"] == 3
    assert p2["count"] == 1

    returned_codes = {c["access_code"] for c in (p1["convoys"] + p2["convoys"])}
    assert returned_codes == set(created_codes)


@pytest.mark.asyncio
async def test_recordings_routes_disabled(client):
    """Les routes d'enregistrement vidéo Egress/MinIO ne doivent plus être exposées."""
    res = await client.post("/mobile/rooms/test-room/recording/start")
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_livekit_webhook_requires_auth_header(client):
    """POST /webhook/livekit doit rejeter tout appel sans en-tête Authorization."""
    res = await client.post("/webhook/livekit", json={"event": "room_started"})
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_livekit_webhook_publishes_room_events_and_tracks_participants(
    client, monkeypatch
):
    """POST /webhook/livekit met à jour participants/count et publie sur Redis `room:events`."""
    import json
    from livekit import api as lkapi
    import api as api_mod

    monkeypatch.setattr(lkapi.WebhookReceiver, "receive", lambda self, body, auth: None)

    published: list[tuple[str, dict]] = []

    class _FakeRedis:
        async def publish(self, channel: str, message: str):
            published.append((channel, json.loads(message)))

    original_redis = getattr(api_mod.app.state, "redis", None)
    api_mod.app.state.redis = _FakeRedis()
    try:
        create_res = await client.post("/v1/convoy/rooms", json={"title": "Test Webhook"})
        assert create_res.status_code == 200
        room_name = create_res.json()["room_name"]

        headers = {"Authorization": "Bearer test-livekit-sig"}

        r1 = await client.post(
            "/webhook/livekit",
            json={"event": "room_started", "room": {"name": room_name}},
            headers=headers,
        )
        assert r1.status_code == 200

        # Agent interne telemetry-agent -> ignoré dans `count`
        r2 = await client.post(
            "/webhook/livekit",
            json={
                "event": "participant_joined",
                "room": {"name": room_name},
                "participant": {"identity": "telemetry-agent"},
            },
            headers=headers,
        )
        assert r2.status_code == 200

        r3 = await client.post(
            "/webhook/livekit",
            json={
                "event": "participant_joined",
                "room": {"name": room_name},
                "participant": {"identity": "pilot-firebase-1"},
            },
            headers=headers,
        )
        assert r3.status_code == 200

        room_doc = await db_mod.rooms.find_one({"room_name": room_name}, {"_id": 0})
        assert room_doc["count"] == 1
        assert "pilot-firebase-1" in room_doc["participants"]
        assert "telemetry-agent" in room_doc["participants"]

        r4 = await client.post(
            "/webhook/livekit",
            json={
                "event": "participant_left",
                "room": {"name": room_name},
                "participant": {"identity": "pilot-firebase-1"},
            },
            headers=headers,
        )
        assert r4.status_code == 200

        room_doc_after_leave = await db_mod.rooms.find_one({"room_name": room_name}, {"_id": 0})
        assert room_doc_after_leave["count"] == 0

        r5 = await client.post(
            "/webhook/livekit",
            json={"event": "room_finished", "room": {"name": room_name}},
            headers=headers,
        )
        assert r5.status_code == 200

        # Un convoi actif reste ouvert même après room_finished LiveKit (empty_timeout)
        room_doc_after_finish = await db_mod.rooms.find_one({"room_name": room_name}, {"_id": 0})
        assert room_doc_after_finish["finished"] is False
        assert room_doc_after_finish["count"] == 0

        events = [evt["type"] for ch, evt in published if ch == "room:events"]
        assert events == [
            "room_started",
            "participant_joined",
            "participant_joined",
            "participant_left",
            "room_finished",
        ]
        assert published[1][1]["count"] == 0  # telemetry-agent exclu du count
        assert published[2][1]["count"] == 1
    finally:
        api_mod.app.state.redis = original_redis


@pytest.mark.asyncio
async def test_waykoo_jwt_secret_isolation_and_legacy_fallback(monkeypatch):
    """WAYKOO_JWT_SECRET signe les nouveaux jetons tout en acceptant temporairement LIVEKIT_API_SECRET en transition."""
    from fastapi import HTTPException
    import auth_firebase

    # 1. Émettre un jeton avec l'ancien secret LIVEKIT_API_SECRET (avant bascule WAYKOO_JWT_SECRET)
    monkeypatch.setenv("LIVEKIT_API_SECRET", "legacy-lk-secret-1234567890")
    monkeypatch.delenv("WAYKOO_JWT_SECRET", raising=False)
    legacy_token = auth_firebase.issue_waykoo_guest_token(uid="guest_old", username="Ancien")
    legacy_qr = auth_firebase.issue_waykoo_room_qr_token(room_name="waykoo-abc", access_code="ABC123")["qr_token"]

    # 2. Activer WAYKOO_JWT_SECRET distinct : l'ancien jeton reste accepté tant que le fallback est actif
    monkeypatch.setenv("WAYKOO_JWT_SECRET", "new-dedicated-waykoo-secret-9876543210")
    monkeypatch.setenv("WAYKOO_ALLOW_LEGACY_LK_JWT_FALLBACK", "true")
    assert auth_firebase.verify_waykoo_guest_token(legacy_token)["uid"] == "guest_old"
    assert auth_firebase.verify_waykoo_room_qr_token(legacy_qr)["c"] == "ABC123"

    # Un nouveau jeton est bien signé avec WAYKOO_JWT_SECRET (ne dépend plus du fallback)
    new_token = auth_firebase.issue_waykoo_guest_token(uid="guest_new", username="Nouveau")
    monkeypatch.setenv("WAYKOO_ALLOW_LEGACY_LK_JWT_FALLBACK", "false")
    assert auth_firebase.verify_waykoo_guest_token(new_token)["uid"] == "guest_new"

    with pytest.raises(HTTPException) as exc:
        auth_firebase.verify_waykoo_guest_token(legacy_token)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_sweep_expired_convoys_closes_only_expired_rooms(client):
    """sweep_expired_convoys clôture automatiquement les convois expirés sans toucher aux convois actifs."""
    from datetime import UTC, datetime, timedelta
    import routers.convoy_rooms as convoy_mod

    r_exp = await client.post("/v1/convoy/rooms", json={"title": "Convoi Abandonné"})
    r_ok = await client.post("/v1/convoy/rooms", json={"title": "Convoi En Cours"})
    exp_room = r_exp.json()["room_name"]
    ok_room = r_ok.json()["room_name"]

    past = datetime.now(UTC) - timedelta(hours=4)
    await db_mod.rooms.update_one(
        {"room_name": exp_room},
        {"$set": {"end_date": past.isoformat(), "scheduled_end_at": past.isoformat(), "count": 0}},
    )

    closed = await convoy_mod.sweep_expired_convoys()
    assert closed == 1

    exp_doc = await db_mod.rooms.find_one({"room_name": exp_room}, {"_id": 0})
    ok_doc = await db_mod.rooms.find_one({"room_name": ok_room}, {"_id": 0})
    assert exp_doc["finished"] is True
    assert exp_doc["ended_reason"] == "expired"
    assert ok_doc["finished"] is False
