"""Mot de passe oublié par notre SMTP ; chaque activité issue d'un direct ne reçoit que sa vidéo."""
import pytest

import db as db_mod
import routers.accounts as accounts_router
from services.live_to_activity import convert_room_to_activities


@pytest.mark.asyncio
async def test_reset_email_same_answer_and_one_per_minute(client, monkeypatch):
    sent: list[tuple[str, str]] = []

    async def fake_link(email, continue_url):
        if email == "inconnu@club.fr":
            raise ValueError("inconnu")
        return "https://x.firebaseapp.com/__/auth/action?oobCode=ABC"

    async def fake_send(email, url):
        sent.append((email, url))
        return True

    monkeypatch.setattr(accounts_router, "smtp_configured", lambda: True)
    monkeypatch.setattr(accounts_router, "generate_reset_link", fake_link)
    monkeypatch.setattr(accounts_router, "send_password_reset_email", fake_send)

    for email in ("Coach@club.fr", "coach@club.fr", "inconnu@club.fr"):
        r = await client.post("/v1/auth/password-reset", json={"email": email})
        assert r.status_code == 200 and r.json() == {"status": "sent"}

    assert len(sent) == 1
    assert sent[0][0] == "coach@club.fr"
    assert sent[0][1].endswith("/auth/action?mode=resetPassword&oobCode=ABC")


@pytest.mark.asyncio
async def test_live_activity_gets_only_its_own_video(client):
    await db_mod.rooms.insert_one({"room_name": "salle-1", "org_id": "org-1", "title": "Direct"})
    for uid in ("ath-1", "ath-2"):
        for i in range(2):
            await db_mod.col.insert_one(
                {"room_name": "salle-1", "participant": uid, "server_ts": 1_700_000_000_000 + i * 1000, "telemetry": {}}
            )
        await db_mod.recs.insert_one(
            {"room_name": "salle-1", "status": "completed", "egress_id": f"EG_{uid}", "participant_uid": uid,
             "files": [{"filename": f"{uid}.mp4"}]}
        )

    activities = await convert_room_to_activities("salle-1")

    assert len(activities) == 2
    for act in activities:
        videos = await db_mod.video_assets_col.find({"activity_id": act["_id"]}).to_list(10)
        assert [v["egress_id"] for v in videos] == [f"EG_{act['uid']}"]
