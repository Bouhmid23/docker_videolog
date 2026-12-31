"""Notifications Push Firebase Cloud Messaging (FCM) pour les événements critiques Convoi."""
import asyncio
import logging
import os
from typing import Any

from auth_firebase import _firebase_app
import db as db_mod

log = logging.getLogger(__name__)


def is_fcm_enabled() -> bool:
    return os.environ.get("FCM_ENABLED", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


async def send_fcm_multicast(
    tokens: list[str],
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    *,
    high_priority: bool = True,
) -> dict[str, Any]:
    """Envoie une notification push multicast via Firebase Admin SDK."""
    unique_tokens = list(
        dict.fromkeys(t.strip() for t in tokens if isinstance(t, str) and t.strip())
    )
    if not unique_tokens or not is_fcm_enabled():
        return {"sent": 0, "failed": 0, "invalid_tokens": []}

    try:
        from firebase_admin import messaging

        fb_app = _firebase_app()
    except Exception as exc:
        log.debug("FCM indisponible (Firebase non configuré): %s", exc)
        return {"sent": 0, "failed": 0, "invalid_tokens": []}

    str_data = {str(k): str(v) for k, v in (data or {}).items() if v is not None}
    message = messaging.MulticastMessage(
        tokens=unique_tokens,
        notification=messaging.Notification(title=title, body=body),
        data=str_data,
        android=messaging.AndroidConfig(
            priority="high" if high_priority else "normal",
        ),
        apns=messaging.APNSConfig(
            headers={"apns-priority": "10" if high_priority else "5"},
        ),
    )

    try:
        batch_resp = await asyncio.to_thread(
            messaging.send_each_for_multicast,
            message,
            app=fb_app,
        )
    except Exception as exc:
        log.warning("Échec d'envoi FCM multicast: %s", exc)
        return {"sent": 0, "failed": len(unique_tokens), "invalid_tokens": []}

    invalid_tokens: list[str] = []
    unregistered_cls = getattr(messaging, "UnregisteredError", None)
    for idx, send_resp in enumerate(getattr(batch_resp, "responses", []) or []):
        if not getattr(send_resp, "success", True):
            err = getattr(send_resp, "exception", None)
            err_name = type(err).__name__ if err is not None else ""
            if (unregistered_cls is not None and isinstance(err, unregistered_cls)) or (
                "unregistered" in err_name.lower()
            ):
                if idx < len(unique_tokens):
                    invalid_tokens.append(unique_tokens[idx])

    return {
        "sent": int(getattr(batch_resp, "success_count", 0) or 0),
        "failed": int(getattr(batch_resp, "failure_count", 0) or 0),
        "invalid_tokens": invalid_tokens,
    }


async def notify_convoy_participants(
    room_doc: dict[str, Any],
    *,
    exclude_uid: str | None,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    high_priority: bool = True,
) -> dict[str, Any]:
    """Notifie les participants d'un convoi disposant d'un fcm_token enregistré et purge les tokens expirés."""
    if not is_fcm_enabled():
        return {"sent": 0, "failed": 0, "invalid_tokens": []}

    raw_uids = room_doc.get("participant_uids") or []
    target_uids = [
        str(uid).strip()
        for uid in raw_uids
        if isinstance(uid, str) and uid.strip() and uid != exclude_uid
    ]
    if not target_uids:
        return {"sent": 0, "failed": 0, "invalid_tokens": []}

    try:
        cursor = db_mod.users_col.find(
            {"_id": {"$in": target_uids}},
            {"_id": 1, "fcm_token": 1},
        )
        tokens: list[str] = []
        async for doc in cursor:
            tok = doc.get("fcm_token")
            if isinstance(tok, str) and tok.strip():
                tokens.append(tok.strip())

        if not tokens:
            return {"sent": 0, "failed": 0, "invalid_tokens": []}

        result = await send_fcm_multicast(
            tokens,
            title=title,
            body=body,
            data=data,
            high_priority=high_priority,
        )
        invalid_tokens = result.get("invalid_tokens") or []
        if invalid_tokens:
            await db_mod.users_col.update_many(
                {"fcm_token": {"$in": invalid_tokens}},
                {"$unset": {"fcm_token": ""}},
            )
        return result
    except Exception as exc:
        log.warning("Notification FCM convoi ignorée suite à une erreur: %s", exc)
        return {"sent": 0, "failed": 0, "invalid_tokens": []}


async def notify_club_members(
    club_doc: dict[str, Any],
    *,
    exclude_uid: str | None,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    high_priority: bool = True,
) -> dict[str, Any]:
    """Notifie les membres d'un club disposant d'un fcm_token enregistré (sauf l'initiateur) et purge les tokens expirés."""
    if not is_fcm_enabled():
        return {"sent": 0, "failed": 0, "invalid_tokens": []}

    raw_members = club_doc.get("members") or []
    target_uids: list[str] = []
    seen: set[str] = set()
    for member in raw_members:
        uid = member.get("uid") if isinstance(member, dict) else member
        if isinstance(uid, str):
            clean_uid = uid.strip()
            if clean_uid and clean_uid != exclude_uid and clean_uid not in seen:
                seen.add(clean_uid)
                target_uids.append(clean_uid)

    if not target_uids:
        return {"sent": 0, "failed": 0, "invalid_tokens": []}

    try:
        cursor = db_mod.users_col.find(
            {"_id": {"$in": target_uids}},
            {"_id": 1, "fcm_token": 1},
        )
        tokens: list[str] = []
        async for doc in cursor:
            tok = doc.get("fcm_token")
            if isinstance(tok, str) and tok.strip():
                tokens.append(tok.strip())

        if not tokens:
            return {"sent": 0, "failed": 0, "invalid_tokens": []}

        result = await send_fcm_multicast(
            tokens,
            title=title,
            body=body,
            data=data,
            high_priority=high_priority,
        )
        invalid_tokens = result.get("invalid_tokens") or []
        if invalid_tokens:
            await db_mod.users_col.update_many(
                {"fcm_token": {"$in": invalid_tokens}},
                {"$unset": {"fcm_token": ""}},
            )
        return result
    except Exception as exc:
        log.warning("Notification FCM club ignorée suite à une erreur: %s", exc)
        return {"sent": 0, "failed": 0, "invalid_tokens": []}
