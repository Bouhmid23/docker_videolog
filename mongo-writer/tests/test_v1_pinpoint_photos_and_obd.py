"""Tests Persistance Photos de Repères Tactiques (JPEG <= 150 Ko) & Télémétrie OBD-II ELM327 dans /summary."""
from __future__ import annotations

import base64
import struct
from unittest.mock import AsyncMock
import uuid

import pytest

import api as api_mod
import auth_firebase
import db as db_mod
import routers.convoy_rooms as convoy_mod
import writer as writer_mod


def _make_fake_jpeg(size_bytes: int = 2048) -> bytes:
    """Construit un buffer binaire JPEG valide commençant par FF D8 FF E0 ... et finissant par FF D9."""
    assert size_bytes >= 8
    header = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    if size_bytes <= len(header) + 2:
        return b"\xff\xd8\xff\xdb" + (b"\x42" * (size_bytes - 6)) + b"\xff\xd9"
    body_len = size_bytes - len(header) - 2
    return header + (b"\x5a" * body_len) + b"\xff\xd9"


@pytest.mark.asyncio
async def test_pinpoint_photo_persistence_late_join_summary_and_binary_endpoint(
    client, monkeypatch
):
    """Une photo JPEG <= 150 Ko sur POST /pinpoints est persistée, visible aux retardataires, dans /rooms/{code} et /summary."""
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", AsyncMock())
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    g1 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Leader Mehdi", "vehicle_name": "Toyota Land Cruiser 79"},
    )
    assert g1.status_code == 200
    h_leader = {"Authorization": f"Bearer {g1.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Traversée Grand Erg"},
        headers=h_leader,
    )
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    # 1. Leader publie un repère photo compressé (~32 Ko JPEG) avec Idempotency-Key
    jpeg_bytes = _make_fake_jpeg(32 * 1024)
    jpeg_b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    idem_key = str(uuid.uuid4())

    pin_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={
            "kind": "photo",
            "label": "Cordon dunaire praticable",
            "lat": 33.412345,
            "lng": 9.023456,
            "photo_base64": f"data:image/jpeg;base64,{jpeg_b64}",
        },
        headers={**h_leader, "Idempotency-Key": idem_key},
    )
    assert pin_res.status_code == 200, pin_res.text
    pin_payload = pin_res.json()
    created_pin = pin_payload["pinpoint"]
    pin_id = created_pin["id"]

    # Le préfixe data: est normalisé en Base64 RFC 4648 pur (décodable directement par Kotlin Base64.Default)
    assert created_pin["photo_base64"] == jpeg_b64
    assert created_pin["photo_url"].endswith(f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg")
    assert len(pin_payload["pinpoints"]) == 1
    assert pin_payload["pinpoints"][0]["photo_base64"] == jpeg_b64

    # Rejeu idempotent : pas de doublon, photo_base64 toujours présente
    replay_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={
            "kind": "photo",
            "label": "Cordon dunaire praticable",
            "lat": 33.412345,
            "lng": 9.023456,
            "photo_base64": jpeg_b64,
        },
        headers={**h_leader, "Idempotency-Key": idem_key},
    )
    assert replay_res.status_code == 200
    assert replay_res.headers.get("Idempotency-Replayed") == "true"
    assert replay_res.json()["pinpoint"]["id"] == pin_id
    assert replay_res.json()["pinpoint"]["photo_base64"] == jpeg_b64

    # Vérifier que room_state ne stocke pas le blob Base64 brut (évite toute inflation de GET /v1/convoy/history)
    raw_room = await db_mod.rooms.find_one({"room_name": room_name})
    assert raw_room is not None
    assert "photo_base64" not in raw_room["pinpoints"][0]
    media_doc = await db_mod.pinpoint_media.find_one({"room_name": room_name, "pin_id": pin_id})
    assert media_doc is not None
    assert media_doc["size_bytes"] == len(jpeg_bytes)

    # 2. Repère sans photo : rétrocompatibilité (photo_base64="", photo_url="")
    no_photo_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "bivouac", "label": "Campement nuit", "lat": 33.45, "lng": 9.08},
        headers=h_leader,
    )
    assert no_photo_res.status_code == 200
    assert no_photo_res.json()["pinpoint"]["photo_base64"] == ""
    assert no_photo_res.json()["pinpoint"]["photo_url"] == ""

    # 3. Un second pilote rejoint le salon PLUS TARD -> retrouve immédiatement la photo dans join et GET /rooms/{code}
    g2 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Sami V2", "vehicle_name": "Nissan Patrol Y61"},
    )
    assert g2.status_code == 200
    h_late = {"Authorization": f"Bearer {g2.json()['token']}"}

    # Avant d'avoir rejoint, l'accès binaire à la photo est refusé (403)
    forbidden_photo = await client.get(
        f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg",
        headers=h_late,
    )
    assert forbidden_photo.status_code == 403

    join_res = await client.post(
        "/v1/convoy/rooms/join",
        json={"access_code": code},
        headers=h_late,
    )
    assert join_res.status_code == 200
    joined_pins = {p["id"]: p for p in join_res.json()["pinpoints"]}
    assert joined_pins[pin_id]["photo_base64"] == jpeg_b64
    assert joined_pins[pin_id]["photo_url"].endswith(f"/pinpoints/{pin_id}/photo.jpg")

    state_res = await client.get(f"/v1/convoy/rooms/{code}", headers=h_late)
    assert state_res.status_code == 200
    state_pins = {p["id"]: p for p in state_res.json()["pinpoints"]}
    assert state_pins[pin_id]["photo_base64"] == jpeg_b64

    # L'URL binaire photo_url fonctionne également (200 image/jpeg + ETag 304)
    bin_res = await client.get(
        f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg",
        headers=h_late,
    )
    assert bin_res.status_code == 200
    assert bin_res.headers["content-type"] == "image/jpeg"
    assert bin_res.content == jpeg_bytes
    etag = bin_res.headers["etag"]

    not_mod = await client.get(
        f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg",
        headers={**h_late, "If-None-Match": etag},
    )
    assert not_mod.status_code == 304

    # 4. Clôture du convoi -> Revoir le parcours (/summary) conserve la photo pour tous les participants
    end_res = await client.post(f"/v1/convoy/rooms/{code}/end", headers=h_leader)
    assert end_res.status_code == 200

    summary_res = await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h_late)
    assert summary_res.status_code == 200
    sum_pins = {p["id"]: p for p in summary_res.json()["pinpoints"]}
    assert sum_pins[pin_id]["photo_base64"] == jpeg_b64
    assert sum_pins[pin_id]["photo_url"].endswith(f"/pinpoints/{pin_id}/photo.jpg")


@pytest.mark.asyncio
async def test_pinpoint_photo_validation_jpeg_magic_size_limit_and_deletion(client):
    """Valide la limite stricte de 150 Ko décodés, l'en-tête JPEG FF D8 FF et la purge lors d'un DELETE pinpoint."""
    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Test Validation Photo"},
    )
    assert create_res.status_code == 200
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    # 1. Fichier PNG (89 50 4E 47) rejeté en 422
    fake_png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 128).decode("ascii")
    png_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "photo", "label": "PNG interdit", "lat": 33.1, "lng": 8.2, "photo_base64": fake_png_b64},
    )
    assert png_res.status_code == 422
    assert "FF D8 FF" in png_res.json()["detail"] or "JPEG" in png_res.json()["detail"]

    # 2. Base64 corrompu rejeté en 422
    bad_b64_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "photo", "label": "Corrompu", "lat": 33.1, "lng": 8.2, "photo_base64": "%%%not_base64%%%"},
    )
    assert bad_b64_res.status_code == 422

    # 3. JPEG > 150 Ko (153 601 octets après décodage) rejeté en 422
    oversized_b64 = base64.b64encode(_make_fake_jpeg(150 * 1024 + 1)).decode("ascii")
    over_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "photo", "label": "Trop lourd", "lat": 33.1, "lng": 8.2, "photo_base64": oversized_b64},
    )
    assert over_res.status_code == 422
    assert "150" in over_res.json()["detail"]

    # 4. JPEG exactement à 150 Ko (153 600 octets) accepté en 200
    exact_150k = _make_fake_jpeg(150 * 1024)
    exact_b64 = base64.b64encode(exact_150k).decode("ascii")
    ok_res = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "photo", "label": "Exact 150 Ko", "lat": 33.12, "lng": 8.25, "photo_base64": exact_b64},
    )
    assert ok_res.status_code == 200
    pin_id = ok_res.json()["pinpoint"]["id"]

    # 5. Suppression du pinpoint -> nettoie aussi db.pinpoint_media
    del_res = await client.delete(f"/v1/convoy/rooms/{code}/pinpoints/{pin_id}")
    assert del_res.status_code == 200
    assert del_res.json()["pinpoints"] == []
    assert await db_mod.pinpoint_media.find_one({"room_name": room_name, "pin_id": pin_id}) is None

    photo_404 = await client.get(f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg")
    assert photo_404.status_code == 404


@pytest.mark.asyncio
async def test_obd2_elm327_engine_temp_and_battery_metrics_in_summary_and_gdpr_purge(
    client, monkeypatch
):
    """Vérifie max_engine_temp_c et min_battery_v par véhicule dans /summary (présents si mesurés, omis sinon)."""
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", AsyncMock())
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    g1 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Karim OBD", "vehicle_name": "Defender 110"},
    )
    uid1 = g1.json()["uid"]
    h1 = {"Authorization": f"Bearer {g1.json()['token']}"}

    g2 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Youssef Sans OBD", "vehicle_name": "Jimny"},
    )
    uid2 = g2.json()["uid"]
    h2 = {"Authorization": f"Bearer {g2.json()['token']}"}

    create_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Raid Dunes & OBD-II"},
        headers=h1,
    )
    code = create_res.json()["access_code"]
    room_name = create_res.json()["room_name"]

    join_res = await client.post(
        "/v1/convoy/rooms/join",
        json={"access_code": code},
        headers=h2,
    )
    assert join_res.status_code == 200

    # 1. Avant toute mesure OBD-II : aucun champ OBD-II dans /summary
    sum_empty = (await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h1)).json()
    assert "max_engine_temp_c" not in sum_empty["summary"]
    assert "min_battery_v" not in sum_empty["summary"]
    assert "vehicle_obd" not in sum_empty["summary"]
    for p in sum_empty["participants"]:
        assert "max_engine_temp_c" not in p
        assert "min_battery_v" not in p

    # 2. Karim (V1) envoie des points OBD-II via batch sync + via ingestion writer (trame binaire v4 décodée)
    sync1 = await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={
            "points": [
                {"seq_num": 1, "ts": 1700000001000, "lat": 33.46, "lng": 9.02, "speed": 45.0, "battery_v": 13.8, "temp_c": 89},
                {"seq_num": 2, "ts": 1700000005000, "lat": 33.47, "lng": 9.03, "speed": 32.0, "battery_v": 11.8, "temp_c": 107},
                {"seq_num": 3, "ts": 1700000009000, "lat": 33.48, "lng": 9.04, "speed": 50.0, "battery_v": 12.6, "temp_c": 96},
            ]
        },
        headers=h1,
    )
    assert sync1.status_code == 200

    # Simuler également un point issu de writer.parse_telemetry (flux LiveKit -> Redis -> MongoDB)
    parsed_live_doc = writer_mod.parse_telemetry(
        "1700000012000-0",
        {
            "room_name": room_name,
            "participant": uid1,
            "ts": "1700000012000",
            "capture_ts": "1700000012000",
            "pts_ms": "12000",
            "server_ts": "1700000012050",
            "role": "leader",
            "speed": "28.5",
            "battery_v": "11.6",
            "temp_c": "109",
            "lat": "33.49",
            "lng": "9.05",
            "altitude": "140",
            "raw": '{"role":"leader","speed":28.5,"battery_v":11.6,"temp_c":109}',
        },
    )
    await db_mod.col.insert_one(parsed_live_doc)

    # Youssef (V2) envoie uniquement du GPS sans adaptateur ELM327 (battery_v/temp_c absents)
    sync2 = await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={
            "points": [
                {"seq_num": 1, "ts": 1700000002000, "lat": 33.461, "lng": 9.021, "speed": 44.0, "battery_v": None, "temp_c": None},
                {"seq_num": 2, "ts": 1700000006000, "lat": 33.471, "lng": 9.031, "speed": 34.0, "battery_v": None, "temp_c": None},
            ]
        },
        headers=h2,
    )
    assert sync2.status_code == 200

    # 3. Vérification de /summary après clôture
    await client.post(f"/v1/convoy/rooms/{code}/end", headers=h1)
    summary_res = await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h2)
    assert summary_res.status_code == 200
    body = summary_res.json()
    metrics = body["summary"]

    assert metrics["max_engine_temp_c"] == 109
    assert isinstance(metrics["max_engine_temp_c"], int)  # Compatible Int? et Double? côté Kotlin
    assert metrics["min_battery_v"] == 11.6
    assert metrics["vehicle_max_engine_temp_c"] == {uid1: 109}
    assert metrics["vehicle_min_battery_v"] == {uid1: 11.6}
    assert metrics["vehicle_obd"] == {uid1: {"max_engine_temp_c": 109, "min_battery_v": 11.6}}

    by_uid = {p["uid"]: p for p in body["participants"]}
    assert by_uid[uid1]["max_engine_temp_c"] == 109
    assert by_uid[uid1]["min_battery_v"] == 11.6
    assert "max_engine_temp_c" not in by_uid[uid2]
    assert "min_battery_v" not in by_uid[uid2]

    # 4. Si Karim supprime son compte (DELETE /v1/pilot/account), ses diagnostics OBD personnels disparaissent
    del_acc = await client.delete("/v1/pilot/account", headers=h1)
    assert del_acc.status_code == 204

    after_purge = (await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h2)).json()
    assert uid1 not in after_purge["summary"].get("vehicle_max_engine_temp_c", {})
    assert uid1 not in after_purge["summary"].get("vehicle_min_battery_v", {})
    assert uid1 not in after_purge["summary"].get("vehicle_obd", {})


def test_binary_v4_obd2_decoding_in_telemetry_agent():
    """Vérifie que telemetry-agent décode fidèlement battery_v (uint8 * 0.1V) et temp_c (int8 °C) d'une trame OBD-II v4."""
    import importlib.util
    from pathlib import Path

    agent_path = Path(__file__).resolve().parents[2] / "telemetry-agent" / "agent.py"
    spec = importlib.util.spec_from_file_location("waykoo_telemetry_agent_test", agent_path)
    assert spec and spec.loader
    agent_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent_mod)

    # Trame v4 : role=0 (leader), speed=64.50 km/h (6450), battery=11.9V (119), temp=108°C, GPS Tozeur
    pkt = struct.pack(
        ">BBHBbiihHHIBb",
        4,
        0,
        6450,
        119,
        108,
        int(33.9197 * 10_000_000),
        int(8.1335 * 10_000_000),
        85,
        270,
        42,
        12345678,
        0,
        -68,
    )
    decoded = agent_mod.decode_binary_packet(pkt, 12345678.0)
    assert decoded is not None
    assert decoded["battery_v"] == 11.9
    assert decoded["temp_c"] == 108

    # Sentinelles (battery_raw=255, temp_raw=127) -> absents (pas de pollution OBD quand non connecté)
    pkt_no_obd = struct.pack(
        ">BBHBbiihHHIBb",
        4,
        1,
        3000,
        255,
        127,
        int(33.92 * 10_000_000),
        int(8.14 * 10_000_000),
        90,
        180,
        43,
        12345680,
        0,
        127,
    )
    decoded_no_obd = agent_mod.decode_binary_packet(pkt_no_obd, 12345680.0)
    assert decoded_no_obd is not None
    assert "battery_v" not in decoded_no_obd
    assert "temp_c" not in decoded_no_obd
