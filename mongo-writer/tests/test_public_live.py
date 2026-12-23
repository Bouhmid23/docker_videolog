"""Lien public : qui peut l'activer, ce qu'un visiteur obtient, et quand."""
import base64
import json

import pytest

import db as db_mod
from test_v1_sessions_exploitation import _bootstrap_org_and_members


def _as(mock_claims, uid):
    mock_claims.update({"uid": uid, "email": f"{uid}@club.fr", "email_verified": True})


async def _room(client, mock_claims, athletes):
    org_id, _ = await _bootstrap_org_and_members(client, mock_claims)
    _as(mock_claims, "coach-1")
    r = await client.post(f"/v1/orgs/{org_id}/sessions", json={"title": "Sortie", "participant_uids": athletes})
    return org_id, r.json()["session"]["room_name"]


async def _share(client, mock_claims, room):
    _as(mock_claims, "ath-1")
    r = await client.post(f"/mobile/rooms/{room}/share")
    assert r.status_code == 200
    return r.json()["url"].rsplit("/", 1)[1]


@pytest.mark.asyncio
async def test_only_the_solo_athlete_can_enable(client, mock_claims):
    _, room = await _room(client, mock_claims, ["ath-1"])
    assert (await client.post(f"/mobile/rooms/{room}/share")).status_code == 403  # le coach
    token = await _share(client, mock_claims, room)
    assert len(token) >= 32
    _as(mock_claims, "coach-1")
    assert (await client.get(f"/mobile/rooms/{room}/share")).json()["url"].endswith(token)


@pytest.mark.asyncio
async def test_group_session_cannot_be_shared(client, mock_claims):
    _, room = await _room(client, mock_claims, ["ath-1", "ath-2"])
    _as(mock_claims, "ath-1")
    assert (await client.post(f"/mobile/rooms/{room}/share")).status_code == 422


@pytest.mark.asyncio
async def test_visitor_access_follows_the_session(client, mock_claims):
    org_id, room = await _room(client, mock_claims, ["ath-1"])
    token = await _share(client, mock_claims, room)
    await db_mod.col.insert_many([
        {"room_name": room, "participant": "ath-1", "server_ts": ts, "heart_rate": 120, "altitude": 30.0}
        for ts in (1000.0, 2000.0)
    ] + [{"room_name": room, "participant": "coach-1", "server_ts": 3000.0, "heart_rate": 60}])

    # Avant la diffusion : rien.
    assert (await client.get(f"/public/live/{token}")).json() == {"state": "waiting"}
    assert (await client.post(f"/public/live/{token}/token")).status_code == 409
    assert (await client.get(f"/public/live/{token}/telemetry")).status_code == 409

    await db_mod.rooms.update_one({"room_name": room}, {"$set": {"participants": ["ath-1"]}})
    assert (await client.get(f"/public/live/{token}")).json()["state"] == "live"
    jwt = (await client.post(f"/public/live/{token}/token")).json()["token"]
    claims = json.loads(base64.urlsafe_b64decode(jwt.split(".")[1] + "=="))
    assert claims["sub"].startswith("viewer-")
    assert claims["video"]["hidden"] is True
    assert claims["video"]["canPublish"] is False and claims["video"]["canPublishData"] is False

    history = (await client.get(f"/public/live/{token}/telemetry")).json()
    assert [p["server_ts"] for p in history] == [1000.0, 2000.0]  # jamais celles du coach
    newer = (await client.get(f"/public/live/{token}/telemetry?after=1000")).json()
    assert [p["server_ts"] for p in newer] == [2000.0]

    await db_mod.rooms.update_one({"room_name": room}, {"$set": {"finished": True}})
    assert (await client.get(f"/public/live/{token}")).json() == {"state": "ended"}
    assert (await client.get(f"/public/live/{token}/telemetry")).status_code == 409


@pytest.mark.asyncio
async def test_revoke_or_second_athlete_kills_the_link(client, mock_claims):
    org_id, room = await _room(client, mock_claims, ["ath-1"])
    token = await _share(client, mock_claims, room)
    assert (await client.delete(f"/mobile/rooms/{room}/share")).status_code == 200
    assert (await client.get(f"/public/live/{token}")).status_code == 404

    token = await _share(client, mock_claims, room)
    _as(mock_claims, "coach-1")
    r = await client.patch(
        f"/v1/orgs/{org_id}/sessions/{room}/participants", json={"add": ["ath-2"]}
    )
    assert r.status_code == 200
    assert (await client.get(f"/public/live/{token}")).status_code == 404
