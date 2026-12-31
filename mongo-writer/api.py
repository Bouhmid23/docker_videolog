"""
Waykoo Convoy API
Point d'entrée FastAPI minimaliste 100 % dédié à Waykoo (salons par code unique, LiveKit, GPS/LoRa & enregistrements).
"""
import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import json
import logging
import os
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import (
    get_swagger_ui_html,
    get_swagger_ui_oauth2_redirect_html,
)
from fastapi.responses import JSONResponse
import httpx
import redis.asyncio as aioredis

from auth_firebase import validate_jwt_secret_configuration
import db as db_mod
from core_config import LK_KEY, LK_SECRET, LK_URL, REDIS_URL
from db import ensure_indexes
from routers import (
    billing,
    clubs_roadbooks,
    convoy_rooms,
    legal_pages,
    live_rooms,
    live_token,
    live_track,
    offline_maps,
    pilot,
    # Enregistrements vidéo Egress/MinIO mis de côté
    # recordings,
    routing,
    vehicles,
)


class _JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def _configure_logging() -> None:
    if os.environ.get("LOG_FORMAT", "text").strip().lower() != "json":
        return
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        root.addHandler(handler)
    formatter = _JsonLogFormatter()
    for handler in root.handlers:
        handler.setFormatter(formatter)


_configure_logging()
ENABLE_API_DOCS = os.environ.get("ENABLE_API_DOCS", "true").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}


async def run_sweeper_once_with_lock(
    redis_client,
    *,
    lock_ttl_s: int = 55,
    lock_key: str = "waykoo:lock:convoy_sweeper",
) -> bool:
    """Exécute un cycle de clôture des convois expirés sous verrou distribué Redis (multi-workers Uvicorn)."""
    if redis_client is not None:
        token = f"{os.getpid()}:{secrets.token_hex(6)}"
        try:
            acquired = await redis_client.set(
                lock_key,
                token,
                nx=True,
                ex=max(15, int(lock_ttl_s)),
            )
            if not acquired:
                return False
        except Exception:
            logging.getLogger(__name__).debug(
                "Redis lock unavailable for convoy sweeper; proceeding locally",
                exc_info=True,
            )
    await convoy_rooms.sweep_expired_convoys()
    return True


async def _convoy_expiration_sweeper(interval_s: float, redis_client=None) -> None:
    """Clôture périodiquement les convois expirés en arrière-plan (verrouillé via Redis)."""
    await asyncio.sleep(min(30.0, interval_s))
    lock_ttl = max(30, min(300, int(interval_s * 0.8)))
    while True:
        try:
            await run_sweeper_once_with_lock(redis_client, lock_ttl_s=lock_ttl)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger(__name__).warning("Convoy expiration sweep failed", exc_info=True)
        await asyncio.sleep(interval_s)


@asynccontextmanager
async def lifespan(application: FastAPI):
    validate_jwt_secret_configuration()
    redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
    http_client = httpx.AsyncClient(timeout=8.0)
    application.state.redis = redis_client
    application.state.http_client = http_client
    await ensure_indexes()

    try:
        sweep_interval = max(60.0, float(os.environ.get("CONVOY_SWEEP_INTERVAL_SECONDS", "600")))
    except (TypeError, ValueError):
        sweep_interval = 600.0
    sweeper_task = asyncio.create_task(
        _convoy_expiration_sweeper(sweep_interval, redis_client=redis_client)
    )
    try:
        yield
    finally:
        sweeper_task.cancel()
        try:
            await sweeper_task
        except asyncio.CancelledError:
            pass
        await http_client.aclose()
        await redis_client.aclose()


app = FastAPI(
    title="Waykoo Convoy API",
    docs_url=None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
    lifespan=lifespan,
)

_CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ALLOW_ORIGINS",
        "https://track.waykoo.app,https://waykoo.app,http://localhost:8001,http://127.0.0.1:8001",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "If-None-Match", "Idempotency-Key"],
    expose_headers=["ETag", "Idempotency-Key", "Idempotency-Replayed", "Retry-After"],
)

app.include_router(convoy_rooms.router)
app.include_router(clubs_roadbooks.router)
app.include_router(billing.router)
app.include_router(pilot.router)
app.include_router(legal_pages.router)
app.include_router(live_rooms.router)
app.include_router(live_token.router)
app.include_router(live_track.router)
app.include_router(offline_maps.router)
# Enregistrements vidéo Egress/MinIO mis de côté
# app.include_router(recordings.router)
app.include_router(routing.router)
app.include_router(vehicles.router)


def _http_livekit_url(raw_url: str) -> str:
    cleaned = (raw_url or "http://livekit:7880").strip()
    if cleaned.startswith("ws://"):
        return "http://" + cleaned[5:]
    if cleaned.startswith("wss://"):
        return "https://" + cleaned[6:]
    return cleaned


async def check_livekit_health(timeout_s: float = 2.0) -> str:
    """Vérifie la joignabilité et l'authentification du serveur LiveKit SFU (`ok` ou `down`)."""
    from livekit import api as lkapi
    from livekit.protocol import room as proto_room

    lk = None
    try:
        lk = lkapi.LiveKitAPI(_http_livekit_url(LK_URL), LK_KEY, LK_SECRET)
        await asyncio.wait_for(
            lk.room.list_rooms(proto_room.ListRoomsRequest()),
            timeout=timeout_s,
        )
        return "ok"
    except Exception:
        return "down"
    finally:
        if lk is not None:
            try:
                await lk.aclose()
            except Exception:
                pass


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "service": "waykoo-convoy-api", "ts": time.time()}


@app.get("/v1/health", tags=["system"])
async def v1_health(request: Request):
    """Diagnostic santé mobile Vague A : retourne l'état `ok|down` de LiveKit, MongoDB et Redis."""
    mongo_status = "down"
    redis_status = "down"

    async def _probe_mongo() -> str:
        try:
            await asyncio.wait_for(db_mod.mongo.admin.command("ping"), timeout=2.0)
            return "ok"
        except Exception:
            return "down"

    async def _probe_redis() -> str:
        redis_client = getattr(request.app.state, "redis", None)
        if redis_client is None:
            return "down"
        try:
            await asyncio.wait_for(redis_client.ping(), timeout=2.0)
            return "ok"
        except Exception:
            return "down"

    livekit_status, mongo_status, redis_status = await asyncio.gather(
        check_livekit_health(timeout_s=2.0),
        _probe_mongo(),
        _probe_redis(),
    )
    overall_ok = (
        livekit_status == "ok"
        and mongo_status == "ok"
        and redis_status == "ok"
    )
    return {
        "status": "ok" if overall_ok else "degraded",
        "service": "waykoo-convoy-api",
        "livekit": livekit_status,
        "mongo": mongo_status,
        "redis": redis_status,
        "ts": time.time(),
    }


@app.get("/ready", tags=["system"])
async def ready(request: Request):
    mongo_status = "error"
    redis_status = "error"

    try:
        await asyncio.wait_for(db_mod.mongo.admin.command("ping"), timeout=2.0)
        mongo_status = "ok"
    except Exception:
        mongo_status = "error"

    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is None:
        redis_status = "unavailable"
    else:
        try:
            await asyncio.wait_for(redis_client.ping(), timeout=2.0)
            redis_status = "ok"
        except Exception:
            redis_status = "error"

    all_ok = mongo_status == "ok" and redis_status == "ok"
    payload = {
        "status": "ready" if all_ok else "degraded",
        "mongo": mongo_status,
        "redis": redis_status,
        "ts": time.time(),
    }
    if all_ok:
        return payload
    return JSONResponse(status_code=503, content=payload)


if ENABLE_API_DOCS:

    @app.get("/docs", include_in_schema=False)
    async def api_docs():
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title=f"{app.title} - Swagger UI",
            oauth2_redirect_url="/docs/oauth2-redirect",
        )

    @app.get("/docs/oauth2-redirect", include_in_schema=False)
    async def api_docs_oauth_redirect():
        return get_swagger_ui_oauth2_redirect_html()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001, log_level="info")
