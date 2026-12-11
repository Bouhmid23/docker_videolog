"""Alerte e-mail « athlète en attente, coach absent »."""
import pytest

from services import coach_alert


@pytest.fixture
def outbox(monkeypatch):
    sent: list[dict] = []

    async def fake_send(**kwargs):
        sent.append(kwargs)
        return True

    monkeypatch.setattr(coach_alert, "smtp_configured", lambda: True)
    monkeypatch.setattr(coach_alert, "send_coach_missing_email", fake_send)
    return sent


async def _seed(participants):
    db = coach_alert.db_mod
    for uid, role in (("coach", "coach"), ("coach2", "coach"), ("lea", "athlete")):
        await db.users_col.insert_one({"_id": uid, "email": f"{uid}@club.fr", "first_name": uid})
        await db.memberships_col.insert_one(
            {"org_id": "org", "uid": uid, "role": role, "status": "active"}
        )
    await db.rooms.insert_one(
        {"room_name": "r1", "org_id": "org", "owner_uid": "coach", "title": "Seuil",
         "participants": participants}
    )


@pytest.mark.asyncio
async def test_alert_sent_once_when_athlete_waits_alone(client, outbox):
    await _seed(["lea", "telemetry-agent"])

    assert await coach_alert.alert_missing_coaches() == 1
    assert await coach_alert.alert_missing_coaches() == 0
    assert len(outbox) == 1
    assert outbox[0]["to_email"] == "coach@club.fr"
    assert outbox[0]["athlete_names"] == "lea"
    assert outbox[0]["session_url"].endswith("/app/live/r1")


@pytest.mark.asyncio
@pytest.mark.parametrize("participants", [[], ["coach:web", "lea"], ["coach2", "lea"], ["coach2"]])
async def test_no_alert_without_waiting_athlete(client, outbox, participants):
    await _seed(participants)

    assert await coach_alert.alert_missing_coaches() == 0
    assert outbox == []


@pytest.mark.asyncio
async def test_failed_send_is_retried(client, outbox, monkeypatch):
    await _seed(["lea"])

    async def failing_send(**kwargs):
        return False

    with monkeypatch.context() as m:
        m.setattr(coach_alert, "send_coach_missing_email", failing_send)
        assert await coach_alert.alert_missing_coaches() == 0
    assert await coach_alert.alert_missing_coaches() == 1
