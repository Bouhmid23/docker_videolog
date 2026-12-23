"""Enregistrement par participant : droits, verrou, état, relecture filtrée."""
from types import SimpleNamespace

import pytest

import db as db_mod
from test_v1_sessions_exploitation import _bootstrap_org_and_members


class _FakeRoomService:
    camera = True

    async def get_participant(self, req):
        track = SimpleNamespace(type=1, muted=not _FakeRoomService.camera)
        return SimpleNamespace(tracks=[track])


class _FakeEgress:
    started: list = []
    stopped: list = []
    composites: list = []

    async def start_participant_egress(self, req):
        _FakeEgress.started.append(req.identity)
        return SimpleNamespace(egress_id=f"EG_{req.identity}", status=0)

    async def start_room_composite_egress(self, req):
        _FakeEgress.composites.append(req)
        return SimpleNamespace(egress_id="EG_duo", status=0)

    async def stop_egress(self, req):
        _FakeEgress.stopped.append(req.egress_id)
        return SimpleNamespace(egress_id=req.egress_id, status=0)


class _FakeLiveKit:
    def __init__(self, *args, **kwargs):
        self.egress = _FakeEgress()
        self.room = _FakeRoomService()

    async def aclose(self):
        pass


@pytest.fixture(autouse=True)
def fake_livekit(monkeypatch):
    import livekit.api as lkapi

    _FakeEgress.started, _FakeEgress.stopped, _FakeEgress.composites = [], [], []
    _FakeRoomService.camera = True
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


async def _athlete_accepts(client, mock_claims, room):
    _as(mock_claims, "ath-1")
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-1")).status_code == 200


def _duo(room, athlete="ath-1", coach="coach-1:web"):
    return f"/mobile/rooms/{room}/recording/duo?athlete={athlete}&coach={coach}"


@pytest.mark.asyncio
async def test_coach_asking_to_appear_gets_one_video_with_both(client, mock_claims):
    org_id, room = await _session(client, mock_claims)
    assert (await client.post(_duo(room))).status_code == 200
    await _athlete_accepts(client, mock_claims, room)

    assert _FakeEgress.started == []
    [req] = _FakeEgress.composites
    assert req.layout == "duo|ath-1|coach-1:web"
    assert req.custom_base_url.endswith("/egress-template")
    # La vidéo reste celle du sportif : il l'arrête et la relit comme d'habitude.
    stop = await client.post(f"/mobile/rooms/{room}/recording/stop?participant=ath-1")
    assert stop.status_code == 200 and _FakeEgress.stopped == ["EG_duo"]


@pytest.mark.asyncio
async def test_athlete_is_recorded_alone_without_request_or_camera(client, mock_claims):
    _, room = await _session(client, mock_claims)
    # Demande annulée (refus, ou nouvelle demande sans la case).
    await client.post(_duo(room))
    assert (await client.delete(f"/mobile/rooms/{room}/recording/duo?athlete=ath-1")).status_code == 200
    await _athlete_accepts(client, mock_claims, room)
    assert _FakeEgress.started == ["ath-1"] and _FakeEgress.composites == []

    # Caméra du coach coupée au moment de l'accord.
    _FakeRoomService.camera = False
    _as(mock_claims, "coach-1")
    await client.post(_duo(room, athlete="ath-2"))
    _as(mock_claims, "ath-2")
    assert (await client.post(f"/mobile/rooms/{room}/recording/start?participant=ath-2")).status_code == 200
    assert _FakeEgress.composites == []


@pytest.mark.asyncio
async def test_only_the_coach_can_ask_to_appear(client, mock_claims):
    _, room = await _session(client, mock_claims)
    assert (await client.post(_duo(room, coach="ath-2"))).status_code == 403  # pas sous un autre nom
    _as(mock_claims, "ath-2")
    assert (await client.post(_duo(room, coach="ath-2"))).status_code == 403
