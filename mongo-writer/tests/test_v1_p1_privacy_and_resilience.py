"""Tests Lot P1 : expiration 24h & masquage Live Track, traces Douglas-Peucker figées après purge TTL 90j, et webhook RGPD."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import time
from unittest.mock import AsyncMock

import pytest

import api as api_mod
import auth_firebase
import db as db_mod
from routers import convoy_rooms as convoy_mod


@pytest.mark.asyncio
async def test_live_track_redacts_positions_after_close_and_returns_410_after_24h(
    client, monkeypatch
):
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())

    r_lead = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "LeaderP1", "vehicle_name": "Toyota Land Cruiser"},
    )
    assert r_lead.status_code == 200
    h_lead = {"Authorization": f"Bearer {r_lead.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Raid Chott El Jerid"},
        headers=h_lead,
    )
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    share_res = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h_lead)
    assert share_res.status_code == 200
    token = share_res.json()["token"]

    now_ms = int(time.time() * 1000)
    await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={
            "points": [
                {
                    "seq_num": 1,
                    "ts": now_ms,
                    "lat": 33.9197,
                    "lng": 8.1335,
                    "speed": 62.0,
                    "altitude": 45.0,
                }
            ]
        },
        headers=h_lead,
    )

    # Convoi actif -> position visible
    live_active = await client.get(f"/v1/convoy/public/live/{token}")
    assert live_active.status_code == 200
    d_active = live_active.json()
    assert d_active["finished"] is False
    assert d_active["positions_redacted"] is False
    assert d_active["vehicles"][0]["lat"] == 33.9197
    assert d_active["vehicles"][0]["lng"] == 8.1335

    # Clôture du convoi -> dans la fenêtre des 24 h : 200 OK avec bandeau clôturé MAIS positions GPS masquées
    end_res = await client.post(f"/v1/convoy/rooms/{code}/end", headers=h_lead)
    assert end_res.status_code == 200

    live_closed = await client.get(f"/v1/convoy/public/live/{token}")
    assert live_closed.status_code == 200
    d_closed = live_closed.json()
    assert d_closed["finished"] is True
    assert d_closed["positions_redacted"] is True
    assert d_closed["expires_at"] is not None
    assert d_closed["vehicles"][0]["lat"] is None
    assert d_closed["vehicles"][0]["lng"] is None
    assert d_closed["vehicles"][0]["speed_kmh"] is None

    # Simulation > 24 h après clôture -> 410 Gone
    expired_ended_at = datetime.now(UTC) - timedelta(hours=25)
    await db_mod.rooms.update_one(
        {"room_name": room_name},
        {"$set": {"ended_at": expired_ended_at}},
    )
    live_expired = await client.get(f"/v1/convoy/public/live/{token}")
    assert live_expired.status_code == 410


@pytest.mark.asyncio
async def test_archived_douglas_peucker_tracks_survive_90d_raw_telemetry_purge_and_respect_gdpr_delete(
    client, monkeypatch
):
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())

    r_lead = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "LeadArchive", "vehicle_name": "Defender 110"},
    )
    r_mem = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "MemArchive", "vehicle_name": "Hilux"},
    )
    lead_uid = r_lead.json()["uid"]
    mem_uid = r_mem.json()["uid"]
    h_lead = {"Authorization": f"Bearer {r_lead.json()['token']}"}
    h_mem = {"Authorization": f"Bearer {r_mem.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Expedition Douz -> Ksar Ghilane"},
        headers=h_lead,
    )
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]
    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h_mem)

    # Injecter une trace multi-points (ligne quasi-droite + virage prononcé) pour le leader et le membre
    base_ms = int(time.time() * 1000) - 60_000
    lead_pts = [
        {"seq_num": i + 1, "ts": base_ms + i * 1000, "lat": 33.460 + i * 0.002, "lng": 9.020 + (0.015 if i == 5 else 0.0), "speed": 58.0, "altitude": 80.0 + i, "temp_c": 92, "battery_v": 13.7}
        for i in range(10)
    ]
    mem_pts = [
        {"seq_num": i + 1, "ts": base_ms + i * 1000, "lat": 33.461 + i * 0.002, "lng": 9.021, "speed": 52.0, "altitude": 79.0}
        for i in range(6)
    ]
    assert (await client.post(f"/v1/convoy/rooms/{code}/telemetry/sync", json={"points": lead_pts}, headers=h_lead)).status_code == 200
    assert (await client.post(f"/v1/convoy/rooms/{code}/telemetry/sync", json={"points": mem_pts}, headers=h_mem)).status_code == 200

    # Clôture du convoi -> fige summary + archived_tracks simplifiées Douglas-Peucker
    end_res = await client.post(f"/v1/convoy/rooms/{code}/end", headers=h_lead)
    assert end_res.status_code == 200

    room_doc = await db_mod.rooms.find_one({"room_name": room_name})
    assert isinstance(room_doc.get("archived_tracks"), dict)
    assert lead_uid in room_doc["archived_tracks"]
    assert mem_uid in room_doc["archived_tracks"]
    # Vérifier la simplification : les points archivés ne contiennent pas de timestamps fins `ts`
    assert len(room_doc["archived_tracks"][lead_uid]) < len(lead_pts)
    assert "ts" not in room_doc["archived_tracks"][lead_uid][0]

    # Simuler l'expiration TTL 90 jours : suppression complète des points bruts dans db.telemetry
    await db_mod.col.delete_many({"room_name": room_name})
    assert await db_mod.col.count_documents({"room_name": room_name}) == 0

    # GET /summary et GET /export.gpx fonctionnent toujours grâce au summary + archived_tracks figés
    sum_res = await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h_lead)
    assert sum_res.status_code == 200
    s_data = sum_res.json()
    assert s_data["summary"]["actual_distance_km"] > 0
    assert s_data["summary"]["max_engine_temp_c"] == 92
    assert lead_uid in s_data["recorded_tracks"]
    assert len(s_data["recorded_tracks"][lead_uid]) >= 2

    gpx_res = await client.get(f"/v1/convoy/rooms/{code}/export.gpx", headers=h_lead)
    assert gpx_res.status_code == 200
    assert "<trkpt " in gpx_res.text

    # Suppression RGPD du compte membre -> retire aussi sa trace archivée sans toucher à celle du leader
    del_res = await client.delete("/v1/pilot/account", headers=h_mem)
    assert del_res.status_code == 204
    room_after = await db_mod.rooms.find_one({"room_name": room_name})
    assert mem_uid not in (room_after.get("archived_tracks") or {})
    assert lead_uid in (room_after.get("archived_tracks") or {})


@pytest.mark.asyncio
async def test_web_delete_account_request_notifies_admin_webhook_without_pii(
    client, monkeypatch
):
    captured: list[tuple[str, dict]] = []

    class _FakeHttpClient:
        async def post(self, url: str, json: dict, timeout: float = 4.0):
            captured.append((url, json))

    monkeypatch.setenv("DELETE_REQUEST_WEBHOOK_URL", "https://hooks.internal.waykoo.app/gdpr")
    monkeypatch.setattr(api_mod.app.state, "http_client", _FakeHttpClient(), raising=False)

    res = await client.post(
        "/v1/public/delete-account-request",
        json={
            "identifier": "secret.pilot@example.com",
            "auth_type": "google",
            "confirm": True,
        },
    )
    assert res.status_code == 201
    ref = res.json()["reference"]
    assert len(captured) == 1
    url, payload = captured[0]
    assert url == "https://hooks.internal.waykoo.app/gdpr"
    assert payload["reference"] == ref
    assert payload["event"] == "account_deletion_request"
    assert "secret.pilot@example.com" not in str(payload)
