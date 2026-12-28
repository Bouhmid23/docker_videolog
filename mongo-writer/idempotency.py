"""Gestion de l'idempotence HTTP (en-tête Idempotency-Key, fenêtre 24 h) via Redis + MongoDB."""
from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
import logging
import time
from typing import Any
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

import db as db_mod

log = logging.getLogger(__name__)

IDEMPOTENCY_TTL_SECONDS = 86_400  # 24 heures


def extract_idempotency_key(request: Request) -> str | None:
    """Lit et valide l'en-tête optionnel `Idempotency-Key` (doit être un UUID valide s'il est fourni)."""
    if "idempotency-key" not in request.headers:
        return None
    raw = (request.headers.get("idempotency-key") or "").strip()
    if not raw:
        raise HTTPException(
            status_code=422,
            detail="L'en-tête Idempotency-Key ne peut pas être vide.",
        )
    try:
        parsed = uuid.UUID(raw)
    except (ValueError, AttributeError, TypeError) as exc:
        raise HTTPException(
            status_code=422,
            detail="L'en-tête Idempotency-Key doit être un UUID valide.",
        ) from exc
    return str(parsed)


def _storage_id(uid: str, scope: str, target: str, idem_key: str) -> str:
    uid_hash = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:24]
    safe_target = (target or "global").strip().lower()[:64]
    return f"idem:v1:{scope}:{uid_hash}:{safe_target}:{idem_key}"


async def get_idempotent_replay(
    request: Request,
    *,
    uid: str,
    scope: str,
    target: str,
    idem_key: str | None,
) -> JSONResponse | None:
    """Retourne la réponse mise en cache si la clé d'idempotence a déjà été exécutée dans les 24 dernières heures."""
    if not idem_key:
        return None

    store_key = _storage_id(uid, scope, target, idem_key)
    now_ts = time.time()

    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is not None:
        try:
            cached_raw = await redis_client.get(store_key)
            if cached_raw:
                cached = json.loads(cached_raw)
                return JSONResponse(
                    status_code=int(cached.get("status_code") or 200),
                    content=cached.get("body"),
                    headers={
                        "Idempotency-Key": idem_key,
                        "Idempotency-Replayed": "true",
                    },
                )
        except Exception as exc:
            log.debug("Redis idempotency lookup fallback for %s: %s", scope, exc)

    try:
        doc = await db_mod.idempotency_keys.find_one({"_id": store_key})
        if doc:
            exp_ts = float(doc.get("expires_at_ts") or 0.0)
            if exp_ts > now_ts:
                return JSONResponse(
                    status_code=int(doc.get("status_code") or 200),
                    content=doc.get("body"),
                    headers={
                        "Idempotency-Key": idem_key,
                        "Idempotency-Replayed": "true",
                    },
                )
    except Exception as exc:
        log.debug("MongoDB idempotency lookup fallback for %s: %s", scope, exc)

    return None


async def save_idempotent_response(
    request: Request,
    *,
    uid: str,
    scope: str,
    target: str,
    idem_key: str | None,
    response_body: dict[str, Any],
    status_code: int = 200,
    ttl_seconds: int = IDEMPOTENCY_TTL_SECONDS,
) -> JSONResponse | dict[str, Any]:
    """Enregistre le résultat d'une requête idempotente pour 24 h et renvoie la réponse enrichie de l'en-tête."""
    if not idem_key:
        return response_body

    store_key = _storage_id(uid, scope, target, idem_key)
    uid_hash = hashlib.sha256(uid.encode("utf-8")).hexdigest()[:24]
    now = datetime.now(UTC)
    expires_at_ts = time.time() + max(60, int(ttl_seconds))
    record = {
        "status_code": int(status_code),
        "body": response_body,
        "created_at_iso": now.isoformat(),
    }

    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is not None:
        try:
            await redis_client.set(
                store_key,
                json.dumps(record, ensure_ascii=False),
                ex=max(60, int(ttl_seconds)),
            )
        except Exception as exc:
            log.debug("Redis idempotency save fallback for %s: %s", scope, exc)

    try:
        await db_mod.idempotency_keys.update_one(
            {"_id": store_key},
            {
                "$set": {
                    "uid_hash": uid_hash,
                    "scope": scope,
                    "status_code": int(status_code),
                    "body": response_body,
                    "created_at": now,
                    "expires_at_ts": expires_at_ts,
                }
            },
            upsert=True,
        )
    except Exception as exc:
        log.debug("MongoDB idempotency save fallback for %s: %s", scope, exc)

    return JSONResponse(
        status_code=int(status_code),
        content=response_body,
        headers={
            "Idempotency-Key": idem_key,
            "Idempotency-Replayed": "false",
        },
    )
