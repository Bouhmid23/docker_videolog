"""Tests de durcissement P0 : anti-usurpation invité, IP rate-limit, audience Google OAuth, secrets stricts et verrou sweeper."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException
import pytest
from starlette.requests import Request

import api as api_mod
import auth_firebase
import db as db_mod
import rate_limit
from routers import convoy_rooms


def _make_request(headers: dict[str, str], client_host: str = "127.0.0.1") -> Request:
    raw_headers = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/v1/convoy/auth/guest",
        "headers": raw_headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


@pytest.mark.asyncio
async def test_guest_auth_blocks_uid_takeover_and_allows_owner_refresh(client):
    # 1. Victime crée son compte invité
    victim_res = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Victime", "vehicle_name": "Toyota Hilux"},
    )
    assert victim_res.status_code == 200
    victim = victim_res.json()
    victim_uid = victim["uid"]
    victim_token = victim["token"]

    # 2. Attaquant tente de reprendre l'uid de la victime sans Bearer token
    attack_res = await client.post(
        "/v1/convoy/auth/guest",
        json={"uid": victim_uid, "username": "Attaquant", "vehicle_name": "Fake 4x4"},
    )
    assert attack_res.status_code == 200
    attacker = attack_res.json()
    assert attacker["uid"] != victim_uid
    assert attacker["uid"].startswith("guest_")

    # Le profil de la victime en base est intact
    victim_doc = await db_mod.users_col.find_one({"_id": victim_uid})
    assert victim_doc["display_name"] == "Victime"
    assert victim_doc["vehicle_name"] == "Toyota Hilux"

    # 3. Attaquant tente de reprendre l'uid de la victime avec son propre Bearer token
    attack_res_2 = await client.post(
        "/v1/convoy/auth/guest",
        json={"uid": victim_uid, "username": "Attaquant2"},
        headers={"Authorization": f"Bearer {attacker['token']}"},
    )
    assert attack_res_2.status_code == 200
    assert attack_res_2.json()["uid"] != victim_uid

    # 4. La victime légitime avec son Bearer token peut rafraîchir sa session en gardant son uid
    refresh_res = await client.post(
        "/v1/convoy/auth/guest",
        json={"uid": victim_uid, "username": "Victime Renommée", "vehicle_name": "Toyota Land Cruiser"},
        headers={"Authorization": f"Bearer {victim_token}"},
    )
    assert refresh_res.status_code == 200
    refreshed = refresh_res.json()
    assert refreshed["uid"] == victim_uid
    assert refreshed["username"] == "Victime Renommée"
    assert refreshed["vehicle_name"] == "Toyota Land Cruiser"


@pytest.mark.asyncio
async def test_rate_limit_get_client_ip_resists_xff_spoofing(client, monkeypatch):
    # X-Real-IP prioritaire sur un X-Forwarded-For forgé
    req_real = _make_request(
        {
            "X-Forwarded-For": "1.2.3.4, 203.0.113.42",
            "X-Real-IP": "203.0.113.42",
        }
    )
    assert rate_limit.get_client_ip(req_real) == "203.0.113.42"

    # Sans X-Real-IP, on lit le dernier hop (proxy de confiance), pas le premier (forgé)
    req_xff = _make_request({"X-Forwarded-For": "9.9.9.9, 198.51.100.7"})
    assert rate_limit.get_client_ip(req_xff) == "198.51.100.7"

    # E2E : changer la 1ère IP forgée dans X-Forwarded-For ne contourne plus le rate limit
    monkeypatch.setenv("RATE_LIMIT_AUTH_PER_MIN", "2")
    rate_limit.reset_memory_rate_limits()

    for idx in range(2):
        r = await client.post(
            "/v1/convoy/auth/guest",
            json={"username": f"Driver{idx}"},
            headers={
                "X-Forwarded-For": f"10.0.0.{idx + 1}, 203.0.113.99",
                "X-Real-IP": "203.0.113.99",
            },
        )
        assert r.status_code == 200

    blocked = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "DriverBlocked"},
        headers={
            "X-Forwarded-For": "88.88.88.88, 203.0.113.99",
            "X-Real-IP": "203.0.113.99",
        },
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "rate_limit_exceeded"


@pytest.mark.asyncio
async def test_google_id_token_fallback_enforces_audience_allowlist(monkeypatch):
    fake_fb_auth = MagicMock()
    fake_fb_auth.verify_id_token.side_effect = ValueError("not a firebase token")
    monkeypatch.setattr(auth_firebase, "_firebase_app", lambda: object())
    monkeypatch.setitem(__import__("sys").modules, "firebase_admin.auth", fake_fb_auth)
    import firebase_admin

    monkeypatch.setattr(firebase_admin, "auth", fake_fb_auth, raising=False)

    fake_verify = MagicMock(return_value={"sub": "12345", "aud": "foreign-app-client-id"})
    from google.oauth2 import id_token as google_id_token

    monkeypatch.setattr(google_id_token, "verify_oauth2_token", fake_verify)

    # 1. Sans GOOGLE_OAUTH_CLIENT_IDS configuré, le fallback est refusé (401)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_IDS", raising=False)
    with pytest.raises(HTTPException) as exc1:
        await auth_firebase.verify_google_or_firebase_id_token("fake-google-token")
    assert exc1.value.status_code == 401
    fake_verify.assert_not_called()

    # 2. Avec liste blanche configurée mais aud non autorisée -> 401
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_IDS", "waykoo-android-id,waykoo-ios-id")
    with pytest.raises(HTTPException) as exc2:
        await auth_firebase.verify_google_or_firebase_id_token("fake-google-token")
    assert exc2.value.status_code == 401

    # 3. Avec aud autorisée -> accepté
    fake_verify.return_value = {"sub": "12345", "aud": "waykoo-ios-id", "email": "pilot@waykoo.app"}
    claims = await auth_firebase.verify_google_or_firebase_id_token("fake-google-token")
    assert claims["uid"] == "google_12345"
    assert claims["email"] == "pilot@waykoo.app"


def test_validate_jwt_secret_configuration_strict_mode(monkeypatch):
    monkeypatch.setenv("WAYKOO_STRICT_SECRETS", "true")
    monkeypatch.setenv("WAYKOO_JWT_SECRET", "short-secret")
    with pytest.raises(RuntimeError):
        auth_firebase.validate_jwt_secret_configuration()

    monkeypatch.setenv("WAYKOO_JWT_SECRET", "waykoo-dev-secret")
    with pytest.raises(RuntimeError):
        auth_firebase.validate_jwt_secret_configuration()

    monkeypatch.setenv("WAYKOO_JWT_SECRET", "0123456789abcdef0123456789abcdef")
    auth_firebase.validate_jwt_secret_configuration()


@pytest.mark.asyncio
async def test_convoy_sweeper_uses_distributed_redis_lock(monkeypatch):
    sweep_mock = AsyncMock(return_value=0)
    monkeypatch.setattr(convoy_rooms, "sweep_expired_convoys", sweep_mock)

    class _FakeLockRedis:
        def __init__(self):
            self.keys: set[str] = set()

        async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
            if nx and key in self.keys:
                return False
            self.keys.add(key)
            return True

    fake_redis = _FakeLockRedis()
    first = await api_mod.run_sweeper_once_with_lock(fake_redis, lock_ttl_s=60)
    second = await api_mod.run_sweeper_once_with_lock(fake_redis, lock_ttl_s=60)

    assert first is True
    assert second is False
    assert sweep_mock.await_count == 1
