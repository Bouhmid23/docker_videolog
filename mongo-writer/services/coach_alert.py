"""Alerte e-mail au coach quand un athlète attend dans une session live sans encadrant."""
from datetime import UTC, datetime
import os
from urllib.parse import quote

from auth_firebase import identity_uid
import db as db_mod
from mailer import send_coach_missing_email, smtp_configured

STAFF_ROLES = {"owner", "admin", "coach"}


async def alert_missing_coaches() -> int:
    """Un seul e-mail par session, au créateur de la séance. Retourne le nombre d'envois."""
    if not smtp_configured():
        return 0
    app_url = os.environ.get("APP_PUBLIC_URL", "https://app.videolog.app").rstrip("/")
    sent = 0
    rooms = await db_mod.rooms.find(
        {"finished": {"$ne": True}, "coach_alert_sent_at": None}
    ).to_list(length=None)
    for room in rooms:
        org_id, owner_uid = room.get("org_id"), room.get("owner_uid")
        connected = {identity_uid(i) for i in room.get("participants") or []}
        if not org_id or not owner_uid or not connected or owner_uid in connected:
            continue
        roles = {
            m["uid"]: m.get("role")
            async for m in db_mod.memberships_col.find(
                {"org_id": org_id, "uid": {"$in": list(connected)}, "status": "active"}
            )
        }
        athletes = [uid for uid, role in roles.items() if role == "athlete"]
        if not athletes or STAFF_ROLES & set(roles.values()):
            continue
        coach = await db_mod.users_col.find_one({"_id": owner_uid}, {"email": 1})
        if not (coach or {}).get("email"):
            continue

        names = []
        async for u in db_mod.users_col.find(
            {"_id": {"$in": athletes}}, {"first_name": 1, "last_name": 1}
        ):
            name = f"{u.get('first_name') or ''} {u.get('last_name') or ''}".strip()
            names.append(name or "Un athlète")

        # Réservation atomique : jamais deux e-mails pour la même session.
        claim = await db_mod.rooms.update_one(
            {"room_name": room["room_name"], "coach_alert_sent_at": None},
            {"$set": {"coach_alert_sent_at": datetime.now(UTC)}},
        )
        if not claim.modified_count:
            continue
        ok = await send_coach_missing_email(
            to_email=coach["email"],
            athlete_names=", ".join(sorted(names)) or "Un athlète",
            session_title=room.get("title") or room["room_name"],
            session_url=f"{app_url}/app/live/{quote(room['room_name'], safe='')}",
        )
        if ok:
            sent += 1
        else:
            # Échec SMTP : on libère la session pour réessayer au passage suivant.
            await db_mod.rooms.update_one(
                {"room_name": room["room_name"]}, {"$unset": {"coach_alert_sent_at": ""}}
            )
    return sent
