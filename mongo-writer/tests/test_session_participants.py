"""Ajout et retrait de participants sur une session existante."""
import pytest

from test_v1_sessions_exploitation import _bootstrap_org_and_members


async def _create_session(client, mock_claims):
    org_id, _ = await _bootstrap_org_and_members(client, mock_claims)
    mock_claims.update({"uid": "coach-1", "email": "coach@club.fr", "email_verified": True})
    r = await client.post(
        f"/v1/orgs/{org_id}/sessions",
        json={"title": "Sortie seuil", "participant_uids": ["ath-1"]},
    )
    assert r.status_code == 201
    return org_id, r.json()["session"]["room_name"]


@pytest.mark.asyncio
async def test_add_and_remove_participants_keeps_organizer(client, mock_claims):
    org_id, room = await _create_session(client, mock_claims)
    url = f"/v1/orgs/{org_id}/sessions/{room}/participants"

    r = await client.patch(url, json={"add": ["ath-2"], "remove": ["ath-1", "coach-1"]})
    assert r.status_code == 200
    assert r.json()["participant_uids"] == ["ath-2", "coach-1"]  # l'organisateur ne part jamais


@pytest.mark.asyncio
async def test_add_non_member_is_rejected(client, mock_claims):
    org_id, room = await _create_session(client, mock_claims)
    r = await client.patch(
        f"/v1/orgs/{org_id}/sessions/{room}/participants", json={"add": ["outsider-1"]}
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_athlete_cannot_edit_participants(client, mock_claims):
    org_id, room = await _create_session(client, mock_claims)
    mock_claims.update({"uid": "ath-1", "email": "athlete1@club.fr", "email_verified": True})
    r = await client.patch(
        f"/v1/orgs/{org_id}/sessions/{room}/participants", json={"add": ["ath-2"]}
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_finished_session_refuses_changes(client, mock_claims):
    org_id, room = await _create_session(client, mock_claims)
    assert (await client.post(f"/v1/orgs/{org_id}/sessions/{room}/finish")).status_code == 200
    r = await client.patch(
        f"/v1/orgs/{org_id}/sessions/{room}/participants", json={"add": ["ath-2"]}
    )
    assert r.status_code == 409
