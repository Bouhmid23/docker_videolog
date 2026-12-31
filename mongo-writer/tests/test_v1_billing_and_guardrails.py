"""Tests Monétisation Waykoo Pro / Pass Raid 14j / Waykoo Club : Entitlements, Verify-Receipt, Webhooks RevenueCat et Guardrails FinOps."""
from __future__ import annotations

import time

import jwt
import pytest

import api as api_mod
import auth_firebase
import db as db_mod
import routers.billing as billing_mod


async def _create_guest(client, username: str) -> tuple[str, dict[str, str]]:
    res = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": username, "vehicle_name": "Toyota Land Cruiser"},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    return data["uid"], {"Authorization": f"Bearer {data['token']}"}


@pytest.mark.asyncio
async def test_entitlements_default_free_and_raid_pass_14d_expiration(client, monkeypatch):
    """GET /v1/billing/entitlements renvoie Free par défaut et rétrograde automatiquement un Pass Raid 14j expiré."""
    monkeypatch.setenv("DEV_UNLOCK", "false")
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    assert (await client.get("/v1/billing/entitlements")).status_code == 401

    uid, headers = await _create_guest(client, "Mehdi Free")

    # 1. Par défaut : Free (4 véhicules)
    ent_free = (await client.get("/v1/billing/entitlements", headers=headers)).json()
    assert ent_free == {
        "tier": "free",
        "product_id": None,
        "expires_at_ms": 0,
        "is_active": False,
        "max_convoy_vehicles": 4,
        "provider": None,
    }

    # 2. Pass Raid 14j actif (expire dans 7 jours)
    future_ms = int(time.time() * 1000) + 7 * billing_mod.DAY_MS
    await db_mod.user_subscriptions.insert_one(
        {
            "_id": uid,
            "uid": uid,
            "tier": "pro_raid_pass_14d",
            "product_id": "waykoo_raid_pass_14d",
            "provider": "google_play",
            "is_active": True,
            "expires_at_ms": future_ms,
        }
    )
    ent_pass = (await client.get("/v1/billing/entitlements", headers=headers)).json()
    assert ent_pass["tier"] == "pro_raid_pass_14d"
    assert ent_pass["product_id"] == "waykoo_raid_pass_14d"
    assert ent_pass["is_active"] is True
    assert ent_pass["max_convoy_vehicles"] == 15
    assert ent_pass["expires_at_ms"] == future_ms

    # 3. Expiration du Pass Raid 14j (expires_at_ms dans le passé) -> retour automatique Free
    past_ms = int(time.time() * 1000) - 60_000
    await db_mod.user_subscriptions.update_one(
        {"_id": uid},
        {"$set": {"expires_at_ms": past_ms, "is_active": True}},
    )
    ent_expired = (await client.get("/v1/billing/entitlements", headers=headers)).json()
    assert ent_expired["tier"] == "free"
    assert ent_expired["is_active"] is False
    assert ent_expired["max_convoy_vehicles"] == 4

    stored = await db_mod.user_subscriptions.find_one({"_id": uid})
    assert stored["is_active"] is False
    assert stored["tier"] == "free"


@pytest.mark.asyncio
async def test_revenuecat_webhook_auth_idempotency_and_lifecycle(client, monkeypatch):
    """Vérifie auth Bearer secret, idempotence event.id, activation Pass Raid 14j / Pro / Club, et désactivation EXPIRATION/BILLING_ISSUE/REFUND."""
    monkeypatch.setenv("DEV_UNLOCK", "false")
    monkeypatch.setenv("REVENUECAT_WEBHOOK_SECRET", "rc_super_secret_test_key")
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    uid, headers = await _create_guest(client, "Amine RC")
    rc_headers = {"Authorization": "Bearer rc_super_secret_test_key"}

    # 1. Mauvais secret ou absent -> 401
    assert (await client.post("/v1/billing/webhooks/revenuecat", json={"event": {"id": "evt_0"}})).status_code == 401
    assert (
        await client.post(
            "/v1/billing/webhooks/revenuecat",
            json={"event": {"id": "evt_0"}},
            headers={"Authorization": "Bearer wrong_secret"},
        )
    ).status_code == 401

    # 2. INITIAL_PURCHASE waykoo_pro_annual -> pro_subscription (15 véhicules)
    now_ms = int(time.time() * 1000)
    exp_annual = now_ms + 365 * billing_mod.DAY_MS
    r1 = await client.post(
        "/v1/billing/webhooks/revenuecat",
        json={
            "event": {
                "id": "evt_rc_init_1",
                "type": "INITIAL_PURCHASE",
                "app_user_id": uid,
                "product_id": "waykoo_pro_annual",
                "expiration_at_ms": exp_annual,
                "transaction_id": "GPA.1234-5678",
            }
        },
        headers=rc_headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["processed"] is True
    assert r1.json()["entitlement"]["tier"] == "pro_subscription"
    assert r1.json()["entitlement"]["max_convoy_vehicles"] == 15
    assert r1.json()["entitlement"]["provider"] == "revenuecat"

    # 3. Idempotence : rejeu du même event.id ignoré proprement
    r1_dup = await client.post(
        "/v1/billing/webhooks/revenuecat",
        json={
            "event": {
                "id": "evt_rc_init_1",
                "type": "EXPIRATION",
                "app_user_id": uid,
            }
        },
        headers=rc_headers,
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["status"] == "duplicate"
    assert r1_dup.json()["processed"] is False
    assert (await client.get("/v1/billing/entitlements", headers=headers)).json()["tier"] == "pro_subscription"

    # 4. NON_RENEWING_PURCHASE waykoo_raid_pass_14d sans expiration_at_ms -> now + 14j
    r_pass = await client.post(
        "/v1/billing/webhooks/revenuecat",
        json={
            "event": {
                "id": "evt_rc_pass_2",
                "type": "NON_RENEWING_PURCHASE",
                "app_user_id": uid,
                "product_id": "waykoo_raid_pass_14d",
                "purchased_at_ms": now_ms,
            }
        },
        headers=rc_headers,
    )
    assert r_pass.status_code == 200
    pass_ent = r_pass.json()["entitlement"]
    assert pass_ent["tier"] == "pro_raid_pass_14d"
    assert pass_ent["expires_at_ms"] == now_ms + billing_mod.RAID_PASS_DURATION_MS

    # 5. RENEWAL waykoo_club_annual -> club_pro (60 véhicules)
    r_club = await client.post(
        "/v1/billing/webhooks/revenuecat",
        json={
            "event": {
                "id": "evt_rc_club_3",
                "type": "RENEWAL",
                "app_user_id": uid,
                "product_id": "waykoo_club_annual",
                "expiration_at_ms": exp_annual,
            }
        },
        headers=rc_headers,
    )
    assert r_club.status_code == 200
    assert r_club.json()["entitlement"]["tier"] == "club_pro"
    assert r_club.json()["entitlement"]["max_convoy_vehicles"] == 60

    # 6. REFUND -> retour Free
    r_ref = await client.post(
        "/v1/billing/webhooks/revenuecat",
        json={
            "event": {
                "id": "evt_rc_refund_4",
                "type": "REFUND",
                "app_user_id": uid,
                "product_id": "waykoo_club_annual",
            }
        },
        headers=rc_headers,
    )
    assert r_ref.status_code == 200
    assert r_ref.json()["entitlement"]["tier"] == "free"
    assert r_ref.json()["entitlement"]["is_active"] is False
    assert r_ref.json()["entitlement"]["max_convoy_vehicles"] == 4


@pytest.mark.asyncio
async def test_verify_receipt_android_and_ios(client, monkeypatch):
    """Vérifie POST /v1/billing/verify-receipt pour Google Play et Apple StoreKit 2 + validation 422."""
    monkeypatch.setenv("DEV_UNLOCK", "false")
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    uid, headers = await _create_guest(client, "Walid Store")

    # Rejets 422
    assert (
        await client.post(
            "/v1/billing/verify-receipt",
            json={"platform": "windows", "product_id": "waykoo_pro_annual", "purchase_token": "tok"},
            headers=headers,
        )
    ).status_code == 422
    assert (
        await client.post(
            "/v1/billing/verify-receipt",
            json={"platform": "android", "product_id": "unknown_sku", "purchase_token": "tok"},
            headers=headers,
        )
    ).status_code == 422

    future_ms = int(time.time() * 1000) + 30 * billing_mod.DAY_MS

    async def fake_google_verify(**kwargs):
        assert kwargs["product_id"] == "waykoo_pro_monthly"
        return {
            "is_active": True,
            "expires_at_ms": future_ms,
            "store_transaction_id": "GPA.9999",
        }

    async def fake_apple_verify(**kwargs):
        assert kwargs["product_id"] == "waykoo_club_annual"
        return {
            "is_active": True,
            "expires_at_ms": future_ms + 300 * billing_mod.DAY_MS,
            "store_transaction_id": "2000000888",
        }

    monkeypatch.setattr(billing_mod, "_verify_google_play_receipt", fake_google_verify)
    monkeypatch.setattr(billing_mod, "_verify_apple_storekit_receipt", fake_apple_verify)

    r_and = await client.post(
        "/v1/billing/verify-receipt",
        json={
            "platform": "android",
            "product_id": "waykoo_pro_monthly",
            "purchase_token": "gp_tok_abc",
            "transaction_id": "GPA.9999",
        },
        headers=headers,
    )
    assert r_and.status_code == 200, r_and.text
    assert r_and.json()["tier"] == "pro_subscription"
    assert r_and.json()["provider"] == "google_play"
    assert r_and.json()["max_convoy_vehicles"] == 15

    r_ios = await client.post(
        "/v1/billing/verify-receipt",
        json={
            "platform": "ios",
            "product_id": "waykoo_club_annual",
            "purchase_token": "jws_tok_xyz",
            "transaction_id": "2000000888",
        },
        headers=headers,
    )
    assert r_ios.status_code == 200, r_ios.text
    assert r_ios.json()["tier"] == "club_pro"
    assert r_ios.json()["provider"] == "apple_app_store"
    assert r_ios.json()["max_convoy_vehicles"] == 60
    assert (await db_mod.user_subscriptions.find_one({"_id": uid}))["store_transaction_id"] == "2000000888"


@pytest.mark.asyncio
async def test_convoy_vehicle_capacity_guardrail_4_15_60_and_free_guests(client, monkeypatch):
    """Vérifie le cap 4 (Free), 15 (Pro/Pass Raid) et 60 (Club) véhicules, HTTP 402 CONVOY_CAPACITY_LIMIT, et invités gratuits."""
    monkeypatch.setenv("DEV_UNLOCK", "false")
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    # 1. Leader FREE -> plafond 4 véhicules
    leader_uid, h_leader = await _create_guest(client, "Leader Free")
    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Sortie Free 4 Max"},
        headers=h_leader,
    )
    assert create_res.status_code == 200
    assert create_res.json()["max_vehicles"] == 4
    code = create_res.json()["access_code"]

    # 3 invités gratuits rejoignent (total = 4 véhicules : leader + 3 invités)
    guest_headers_list = []
    for idx in range(2, 5):
        _, h_g = await _create_guest(client, f"Guest V{idx}")
        guest_headers_list.append(h_g)
        jr = await client.post(
            "/v1/convoy/rooms/join",
            json={"access_code": code},
            headers=h_g,
        )
        assert jr.status_code == 200, jr.text

    # 5e véhicule -> bloqué en HTTP 402 avec code CONVOY_CAPACITY_LIMIT et max_vehicles=4
    _, h_g5 = await _create_guest(client, "Guest V5 Blocked")
    r_block = await client.post(
        f"/v1/convoy/rooms/{code}/join",
        json={},
        headers=h_g5,
    )
    assert r_block.status_code == 402, r_block.text
    assert r_block.json()["code"] == "CONVOY_CAPACITY_LIMIT"
    assert r_block.json()["max_vehicles"] == 4

    # Un observateur lecture seule peut tout de même rejoindre (ne compte pas comme véhicule)
    r_obs = await client.post(
        f"/v1/convoy/rooms/{code}/join",
        json={"role": "observer"},
        headers=h_g5,
    )
    assert r_obs.status_code == 200

    # Reconnexion d'un membre existant toujours autorisée
    r_rejoin = await client.post(
        "/v1/convoy/rooms/join",
        json={"access_code": code},
        headers=guest_headers_list[0],
    )
    assert r_rejoin.status_code == 200

    # 2. Leader passe en PRO (15 véhicules) -> un nouvel invité gratuit V5 peut maintenant rejoindre !
    future_ms = int(time.time() * 1000) + 14 * billing_mod.DAY_MS
    await db_mod.user_subscriptions.insert_one(
        {
            "_id": leader_uid,
            "uid": leader_uid,
            "tier": "pro_raid_pass_14d",
            "product_id": "waykoo_raid_pass_14d",
            "provider": "revenuecat",
            "is_active": True,
            "expires_at_ms": future_ms,
        }
    )
    _, h_g6 = await _create_guest(client, "Guest V6 ProRoom")
    r_pro_join = await client.post(
        f"/v1/convoy/rooms/{code}/join",
        json={},
        headers=h_g6,
    )
    assert r_pro_join.status_code == 200
    assert r_pro_join.json()["max_vehicles"] == 15

    # 3. Leader CLUB (60 véhicules) -> crée un convoi de capacité 60
    club_uid, h_club = await _create_guest(client, "Club Organizer")
    await db_mod.user_subscriptions.insert_one(
        {
            "_id": club_uid,
            "uid": club_uid,
            "tier": "club_pro",
            "product_id": "waykoo_club_annual",
            "provider": "revenuecat",
            "is_active": True,
            "expires_at_ms": future_ms,
        }
    )
    club_room = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Grand Raid Club 60"},
        headers=h_club,
    )
    assert club_room.status_code == 200
    assert club_room.json()["max_vehicles"] == 60


@pytest.mark.asyncio
async def test_livekit_video_guardrail_free_vs_pro_vs_dev_unlock(client, monkeypatch):
    """Vérifie canPublishSources : microphone+data toujours autorisés en Free, camera réservée Pro/Club/DEV_UNLOCK."""
    monkeypatch.setenv("DEV_UNLOCK", "false")
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    leader_uid, h_leader = await _create_guest(client, "Lead Free")
    member_uid, h_member = await _create_guest(client, "Member Free")

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Test Video Guardrail"},
        headers=h_leader,
    )
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]
    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h_member)

    # 1. Free user dans salon Free -> audio PTT + DataChannel OK, mais PAS de camera
    tok_free = await client.post(
        f"/v1/convoy/rooms/{code}/livekit-token",
        json={},
        headers=h_member,
    )
    assert tok_free.status_code == 200, tok_free.text
    assert tok_free.json()["can_publish_video"] is False
    assert tok_free.json()["can_publish_sources"] == ["microphone"]
    claims_free = jwt.decode(tok_free.json()["token"], options={"verify_signature": False})
    assert claims_free["video"]["canPublish"] is True
    assert claims_free["video"]["canPublishData"] is True
    assert claims_free["video"]["canPublishSources"] == ["microphone"]

    # Idem sur /token historique
    legacy_free = await client.post("/token", json={"room": room_name}, headers=h_leader)
    assert legacy_free.status_code == 200
    legacy_claims = jwt.decode(legacy_free.json()["token"], options={"verify_signature": False})
    assert legacy_claims["video"]["canPublishSources"] == ["microphone"]

    # 2. Leader passe Pro -> Leader ET membre invité débloquent "camera"
    future_ms = int(time.time() * 1000) + 30 * billing_mod.DAY_MS
    await db_mod.user_subscriptions.insert_one(
        {
            "_id": leader_uid,
            "uid": leader_uid,
            "tier": "pro_subscription",
            "product_id": "waykoo_pro_annual",
            "provider": "revenuecat",
            "is_active": True,
            "expires_at_ms": future_ms,
        }
    )
    tok_member_in_pro = await client.post(
        f"/v1/convoy/rooms/{code}/livekit-token",
        json={},
        headers=h_member,
    )
    assert tok_member_in_pro.status_code == 200
    assert tok_member_in_pro.json()["can_publish_video"] is True
    assert tok_member_in_pro.json()["can_publish_sources"] == ["microphone", "camera"]
    claims_pro = jwt.decode(tok_member_in_pro.json()["token"], options={"verify_signature": False})
    assert claims_pro["video"]["canPublishSources"] == ["microphone", "camera"]

    # 3. Rôle observer reste strictement lecture seule même dans un salon Pro
    tok_obs = await client.post(
        f"/v1/convoy/rooms/{code}/livekit-token",
        json={"role": "observer"},
        headers=h_member,
    )
    assert tok_obs.status_code == 200
    assert tok_obs.json()["can_publish_video"] is False
    assert tok_obs.json()["can_publish_sources"] == []
    claims_obs = jwt.decode(tok_obs.json()["token"], options={"verify_signature": False})
    assert claims_obs["video"]["canPublish"] is False
    assert claims_obs["video"]["canPublishData"] is False

    # 4. DEV_UNLOCK=true débloque camera même pour un salon Free
    await db_mod.user_subscriptions.delete_many({})
    monkeypatch.setenv("DEV_UNLOCK", "true")
    tok_dev = await client.post(
        f"/v1/convoy/rooms/{code}/livekit-token",
        json={},
        headers=h_member,
    )
    assert tok_dev.status_code == 200
    assert tok_dev.json()["can_publish_video"] is True
    assert tok_dev.json()["can_publish_sources"] == ["microphone", "camera"]
    assert member_uid != leader_uid
