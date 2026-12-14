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
