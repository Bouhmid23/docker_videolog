"""Tests unitaires dédiés à Waykoo Telemetry Agent et au Webhook LiveKit/Egress."""
import asyncio
import json
import os
from pathlib import Path
import struct
import sys
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

for key, val in {
    "LIVEKIT_URL": "ws://localhost:7880",
    "LIVEKIT_API_KEY": "test-key",
    "LIVEKIT_API_SECRET": "test-secret-012345678901234567890123",
    "REDIS_URL": "redis://localhost:6379",
    "MINIO_ACCESS_KEY": "test-minio",
    "MINIO_SECRET_KEY": "test-secret",
    "MINIO_PUBLIC_URL": "http://minio:9000",
    "ALERT_CONVOY_SPEED_MAX": "110",
    "ALERT_BATTERY_MIN_V": "11.5",
}.items():
    os.environ.setdefault(key, val)

AGENT_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = AGENT_DIR.parent

if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

import agent  # noqa: E402
import egress.webhook as webhook  # noqa: E402


@pytest.fixture(autouse=True)
def reset_agent_state():
    agent.active_rooms.clear()
    agent.session_starts.clear()
    agent.participant_counts.clear()
    agent.redis_client = AsyncMock()
    agent.ROOM_NAMES = []
    yield
    agent.active_rooms.clear()
    agent.session_starts.clear()
    agent.participant_counts.clear()


@pytest.mark.parametrize(
    "input_url, expected_url",
    [
        ("ws://livekit:7880", "http://livekit:7880"),
        ("wss://livekit.waykoo.app", "https://livekit.waykoo.app"),
        ("ws://192.168.1.3:7880", "http://192.168.1.3:7880"),
        ("http://localhost:7880", "http://localhost:7880"),
        ("https://livekit.waykoo.app", "https://livekit.waykoo.app"),
    ],
)
def test_livekit_url_conversion(input_url, expected_url):
    assert agent.get_http_livekit_url(input_url) == expected_url


def test_decode_waykoo_v4_and_compat_packets():
    now_ms = time.time() * 1000
    ts_mod = int(now_ms) % (1 << 32)

    # Waykoo v4 (26 octets : leader, 52.0 km/h, 12.6V, 28°C, alt 312m, cap 145°, seq 42, LoRa+SOS+TTL=3, RSSI -72dBm)
    flags_v4 = 0x01 | 0x02 | (3 << 4)
    pkt_v4 = struct.pack(
        ">BBHBbiihHHIBb",
        4,
        0,
        5200,
        126,
        28,
        int(33.9182 * 1e7),
        int(8.1335 * 1e7),
        312,
        145,
        42,
        ts_mod,
        flags_v4,
        -72,
    )
    dec_v4 = agent.decode_binary_packet(pkt_v4, now_ms)
    assert dec_v4 is not None
    assert dec_v4["role"] == "leader"
    assert dec_v4["speed"] == 52.0
    assert dec_v4["battery_v"] == 12.6
    assert dec_v4["temp_c"] == 28
    assert dec_v4["altitude"] == 312.0
    assert dec_v4["bearing"] == 145
    assert dec_v4["seq_num"] == 42
    assert dec_v4["transport"] == "lora_mesh"
    assert dec_v4["sos"] is True
    assert dec_v4["ttl_hops"] == 3
    assert dec_v4["rssi_dbm"] == -72

    # Compatibilité v2 (21 octets) et v3 (25 octets) mappés sur leader/member
    pkt_v2 = struct.pack(
        ">BBHBBiihBI",
        2,
        1,
        4500,
        0,
        0,
        int(33.9182 * 1e7),
        int(8.1335 * 1e7),
        31200,
        180,
        ts_mod,
    )
    dec_v2 = agent.decode_binary_packet(pkt_v2, now_ms)
    assert dec_v2 is not None
    assert dec_v2["role"] == "member"
    assert dec_v2["speed"] == 45.0
    assert dec_v2["altitude"] == 312.0
    assert dec_v2["bearing"] == 180

    assert agent.decode_binary_packet(b"\x04\x00", now_ms) is None


@pytest.mark.asyncio
async def test_lora_mesh_relay_via_source_participant():
    mock_redis = AsyncMock()
    agent.redis_client = mock_redis

    packet = MagicMock()
    packet.topic = "telemetry"
    packet.participant.identity = "guest_leader_v1"
    packet.data = json.dumps(
        {
            "type": "telemetry",
            "ts": 1732630005000,
            "payload": {
                "source_participant": "guest_member_v3",
                "role": "member",
                "speed": 44.5,
                "battery_v": 12.3,
                "lat": 33.9101,
                "lng": 8.1299,
                "altitude": 298,
                "bearing": 150,
            },
        }
    ).encode("utf-8")

    await agent.on_data_received("waykoo-dune42", packet)

    mock_redis.xadd.assert_awaited_once()
    stream_name, event = mock_redis.xadd.await_args.args[:2]
    assert stream_name == "telemetry:stream"
    assert event["participant"] == "guest_member_v3"
    raw_payload = json.loads(event["raw"])
    assert raw_payload["relayed_by"] == "guest_leader_v1"
    assert raw_payload["transport"] == "lora_mesh"


@pytest.mark.asyncio
async def test_convoy_alerts_sos_speed_and_battery():
    with patch("agent.emit_alert", new_callable=AsyncMock) as mock_emit:
        # 1. Conduite désert normale à 58 km/h et 12.6V -> aucune alerte
        await agent.maybe_emit_alerts(
            "waykoo-room",
            "guest_v1",
            {"role": "leader", "speed": "58.0", "battery_v": "12.6", "sos": ""},
            1000.0,
            1700000001.0,
        )
        mock_emit.assert_not_awaited()

        # 2. Survitesse (> 110 km/h) + Batterie faible (< 11.5V) + SOS actif
        await agent.maybe_emit_alerts(
            "waykoo-room",
            "guest_v2",
            {"role": "member", "speed": "118.5", "battery_v": "11.1", "sos": "true"},
            2000.0,
            1700000002.0,
        )
        emitted_types = [call.args[4] for call in mock_emit.await_args_list]
        assert emitted_types == ["speed_max", "BATTERY_LOW", "SOS_CONVOY"]
        sos_msg = mock_emit.await_args_list[2].args[6]
        assert "guest_v2" not in sos_msg


@pytest.mark.asyncio
async def test_dynamic_room_lifecycle_and_reconciliation():
    async def dummy_run_room(name: str):
        try:
            while True:
                await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            pass

    with patch("agent.run_room", side_effect=dummy_run_room):
        t1 = agent.start_watching_room("waykoo-dune42")
        agent.participant_counts["__cooldown__:waykoo-dune42"] = {"u:sos": 1.0}
        assert "waykoo-dune42" in agent.active_rooms
        assert agent.start_watching_room("waykoo-dune42") is t1
        await agent.stop_watching_room("waykoo-dune42")
        assert "waykoo-dune42" not in agent.active_rooms
        assert "__cooldown__:waykoo-dune42" not in agent.participant_counts


@pytest.mark.asyncio
async def test_webhook_preserves_convoy_room_on_temporary_empty_timeout():
    """Une coupure 4G temporaire qui vide LiveKit ne doit pas clôturer définitivement un salon Convoi."""
    mock_r = AsyncMock()
    mock_rooms_col = AsyncMock()
    mock_rooms_col.find_one.return_value = {
        "access_code": "DUNE42",
        "mode": "convoy",
        "finished": False,
    }

    with patch.object(webhook, "r", mock_r), patch.object(
        webhook, "rooms_col", mock_rooms_col
    ), patch.object(webhook, "_cancel_stop", new_callable=AsyncMock):
        await webhook.handle_room_finished({"room": {"name": "waykoo-dune42-123"}})

        mock_rooms_col.update_one.assert_awaited_once()
        _flt, update_doc = mock_rooms_col.update_one.await_args.args[:2]
        assert "finished" not in update_doc["$set"]
        assert update_doc["$set"]["count"] == 0
        assert webhook._normalize_role("leader") == "leader"
        assert webhook._normalize_role("member") == "member"
