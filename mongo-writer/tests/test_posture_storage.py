"""Stockage des paquets de pose (topic posture) : regroupement par tranche de 2 s."""
import base64
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mongomock_motor import AsyncMongoMockClient

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017/videolog")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import writer


def _msg(msg_id, ts, who="uid_a", room="room-1", raw=b"\x07" + bytes(274)):
    return (msg_id, {
        "room_name": room, "participant": who, "server_ts": str(ts),
        "packet_b64": base64.b64encode(raw).decode("ascii"),
    })


def test_parse_posture_valid_and_invalid():
    entry = writer.parse_posture(*_msg("1-0", 5000.0))
    assert entry["room_name"] == "room-1" and entry["participant"] == "uid_a"
    assert entry["server_ts"] == 5000.0 and len(entry["packet"]) == 275
    assert writer.parse_posture("2-0", {"room_name": "r"}) is None
    assert writer.parse_posture("3-0", {**_msg("3-0", 1)[1], "packet_b64": "%%%"}) is None
    assert writer.parse_posture("4-0", {**_msg("4-0", "abc")[1]}) is None


def test_build_ops_groups_by_two_second_bucket_and_participant():
    entries = [writer.parse_posture(*_msg(f"{i}-0", ts, who))
               for i, (ts, who) in enumerate([(1000, "a"), (1900, "a"), (2100, "a"), (1500, "b")])]
    ops = writer.build_posture_ops(entries)
    assert len(ops) == 3   # (a, 0) deux paquets, (a, 1), (b, 0)


@pytest.mark.asyncio
async def test_flush_stores_packets_in_order_into_one_bucket_document():
    postures = AsyncMongoMockClient().videolog.postures
    entries = [writer.parse_posture(*_msg(f"{i}-0", 10_000 + i * 40)) for i in range(5)]
    await writer.flush_postures(postures, entries)
    await writer.flush_postures(postures, [writer.parse_posture(*_msg("9-0", 10_900))])
    docs = await postures.find({}).to_list(length=10)
    assert len(docs) == 1
    assert docs[0]["bucket"] == 5 and len(docs[0]["packets"]) == 6
    assert [p["ts"] for p in docs[0]["packets"]] == [10_000, 10_040, 10_080, 10_120, 10_160, 10_900]
    assert bytes(docs[0]["packets"][0]["b"]) == b"\x07" + bytes(274)


@pytest.mark.asyncio
async def test_process_acks_valid_and_ignores_corrupt_messages():
    r = AsyncMock()
    postures = AsyncMongoMockClient().videolog.postures
    n = await writer.process_posture_messages(
        r, postures, [_msg("1-0", 1000), ("2-0", {"junk": "1"}), _msg("3-0", 1100)])
    assert n == 2
    r.xack.assert_awaited_once_with(writer.POSTURE_STREAM, writer.CONSUMER_GROUP, "1-0", "3-0", "2-0")
    assert len(await postures.find({}).to_list(length=10)) == 1


@pytest.mark.asyncio
async def test_failed_write_does_not_ack():
    r = AsyncMock()
    broken = AsyncMock()
    broken.bulk_write.side_effect = RuntimeError("mongo down")
    with pytest.raises(RuntimeError):
        await writer.process_posture_messages(r, broken, [_msg("1-0", 1000)])
    r.xack.assert_not_awaited()


def test_default_retention_is_30_days():
    assert writer.POSTURE_TTL_DAYS == 30


def test_parse_alert_keeps_threshold():
    base = {"room_name": "r", "participant": "u", "type": "hr_max", "value": "190", "ts": "1", "pts_ms": "0"}
    assert writer.parse_alert("1-0", {**base, "threshold": "185"})["threshold"] == 185.0
    assert writer.parse_alert("2-0", base)["threshold"] is None
