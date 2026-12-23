"""Enregistrement par participant : droits, verrou, état, relecture filtrée."""
from types import SimpleNamespace

import pytest

import db as db_mod
from test_v1_sessions_exploitation import _bootstrap_org_and_members


class _FakeEgress:
    started: list = []
    stopped: list = []

    async def start_participant_egress(self, req):
        _FakeEgress.started.append(req.identity)
        return SimpleNamespace(egress_id=f"EG_{req.identity}", status=0)

    async def stop_egress(self, req):
        _FakeEgress.stopped.append(req.egress_id)
        return SimpleNamespace(egress_id=req.egress_id, status=0)


class _FakeLiveKit:
    def __init__(self, *args, **kwargs):
        self.egress = _FakeEgress()

    async def aclose(self):
        pass


@pytest.fixture(autouse=True)
def fake_livekit(monkeypatch):
    import livekit.api as lkapi

    _FakeEgress.started, _FakeEgress.stopped = [], []
    monkeypatch.setattr(lkapi, "LiveKitAPI", _FakeLiveKit)


async def _session(client, mock_claims):
    org_id, _ = await _bootstrap_org_and_members(client, mock_claims)
    mock_claims.update({"uid": "coach-1", "email": "coach@club.fr", "email_verified": True})
    r = await client.post(
        f"/v1/orgs/{org_id}/sessions",
        json={"title": "Séance", "participant_uids": ["ath-1", "ath-2"]},
    )
    return org_id, r.json()["session"]["room_name"]


@pytest.mark.asyncio
async def test_athlete_records_only_himself(client, mock_claims):
    _, room = await _session(client, mock_claims)
    mock_claims.update({"uid": "ath-1", "email": "athlete1@club.fr", "email_verified": True})

    own = await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-1")
    assert own.status_code == 200
    assert _FakeEgress.started == ["ath-1"]

    other = await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-2")
    assert other.status_code == 403


def _as(mock_claims, uid):
    mock_claims.update({"uid": uid, "email": f"{uid}@club.fr", "email_verified": True})


@pytest.mark.asyncio
async def test_coach_cannot_start_a_trainee_recording(client, mock_claims):
    """Consentement : seule la personne filmée démarre son enregistrement."""
    _, room = await _session(client, mock_claims)
    r = await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-2")
    assert r.status_code == 403
    assert _FakeEgress.started == []


@pytest.mark.asyncio
async def test_each_trainee_records_himself_in_parallel_without_duplicate(client, mock_claims):
    _, room = await _session(client, mock_claims)
    _as(mock_claims, "ath-2")
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-2")).status_code == 200
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-2")).status_code == 409
    _as(mock_claims, "ath-1")
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-1")).status_code == 200
    assert _FakeEgress.started == ["ath-2", "ath-1"]


@pytest.mark.asyncio
async def test_missing_or_foreign_identity_rejected(client, mock_claims):
    _, room = await _session(client, mock_claims)
    assert (await client.post(f"/mobile/rooms/{room}/recording/start")).status_code == 422
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-3")).status_code == 403


@pytest.mark.asyncio
async def test_coach_can_stop_and_status_visibility(client, mock_claims):
    _, room = await _session(client, mock_claims)
    for uid in ("ath-1", "ath-2"):
        _as(mock_claims, uid)
        await client.post(f"/mobile/rooms/{room}/recording/start?participant={uid}")

    _as(mock_claims, "coach-1")
    st = await client.get(f"/mobile/rooms/{room}/recordings")
    assert {r["participant_identity"] for r in st.json()["recordings"]} == {"ath-1", "ath-2"}

    _as(mock_claims, "ath-1")
    own_view = await client.get(f"/mobile/rooms/{room}/recordings")
    assert {r["participant_identity"] for r in own_view.json()["recordings"]} == {"ath-1"}
    other_stop = await client.post(f"/mobile/rooms/{room}/recording/stop?participant=ath-2")
    assert other_stop.status_code == 403

    _as(mock_claims, "coach-1")
    stop = await client.post(f"/mobile/rooms/{room}/recording/stop?participant=ath-1")
    assert stop.status_code == 200
    assert _FakeEgress.stopped == ["EG_ath-1"]


@pytest.mark.asyncio
async def test_session_detail_shows_each_athlete_only_his_recording(client, mock_claims):
    org_id, room = await _session(client, mock_claims)
    for uid in ("ath-1", "ath-2"):
        await db_mod.recs.insert_one(
            {
                "egress_id": f"EG_{uid}",
                "room_name": room,
                "participant_identity": uid,
                "participant_uid": uid,
                "status": "completed",
                "files": [{"filename": f"{room}/{uid}.mp4", "size": 10, "duration_s": 5}],
                "video_started_at": "2026-12-03T10:00:00+00:00",
            }
        )
    coach_view = await client.get(f"/v1/orgs/{org_id}/sessions/{room}")
    assert {r["participant_uid"] for r in coach_view.json()["recordings"]} == {"ath-1", "ath-2"}

    mock_claims.update({"uid": "ath-2", "email": "athlete2@club.fr", "email_verified": True})
    own = await client.get(f"/v1/orgs/{org_id}/sessions/{room}")
    assert [r["participant_uid"] for r in own.json()["recordings"]] == ["ath-2"]


@pytest.mark.asyncio
async def test_coach_video_is_linked_to_the_athlete_and_stops_with_it(client, mock_claims):
    org_id, room = await _session(client, mock_claims)
    coach = f"/mobile/rooms/{room}/recording/start?participant=coach-1:web&linked_to=ath-1"

    # Rien à accompagner tant que le sportif ne s'enregistre pas.
    assert (await client.post(coach)).status_code == 409

    _as(mock_claims, "ath-1")
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-1")).status_code == 200
    # Un sportif ne peut pas lier sa vidéo à un autre.
    own_link = await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-1&linked_to=ath-2")
    assert own_link.status_code == 403

    _as(mock_claims, "coach-1")
    assert (await client.post(coach)).status_code == 200
    assert (await client.post(coach)).status_code == 409

    _as(mock_claims, "ath-1")
    assert (await client.post(f"/mobile/rooms/{room}/recording/stop?participant=ath-1")).status_code == 200
    assert _FakeEgress.stopped == ["EG_ath-1", "EG_coach-1:web"]

    await db_mod.recs.update_many({}, {"$set": {"files": [{"filename": "v.mp4", "size": 10}]}})
    seen = (await client.get(f"/v1/orgs/{org_id}/sessions/{room}")).json()["recordings"]
    assert {(r["participant_uid"], r["linked_egress_id"]) for r in seen} == {
        ("ath-1", None),
        ("coach-1", "EG_ath-1"),
    }

    _as(mock_claims, "ath-2")
    other = (await client.get(f"/v1/orgs/{org_id}/sessions/{room}")).json()["recordings"]
    assert other == []
