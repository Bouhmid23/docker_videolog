"""
Waykoo Convoy API
Point d'entrée FastAPI minimaliste 100 % dédié à Waykoo (salons par code unique, LiveKit, GPS/LoRa & enregistrements).
"""
from contextlib import asynccontextmanager
import time

from fastapi import FastAPI
from fastapi.openapi.docs import (
    get_swagger_ui_html,
    get_swagger_ui_oauth2_redirect_html,
)
import redis.asyncio as aioredis

from core_config import REDIS_URL
from db import ensure_indexes
from routers import (
    convoy_rooms,
    live_rooms,
    live_token,
    recordings,
    routing,
)


@asynccontextmanager
async def lifespan(application: FastAPI):
    redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
    application.state.redis = redis_client
    await ensure_indexes()
    try:
        yield
    finally:
        await redis_client.aclose()


app = FastAPI(title="Waykoo Convoy API", docs_url=None, lifespan=lifespan)

app.include_router(convoy_rooms.router)
app.include_router(live_rooms.router)
app.include_router(live_token.router)
app.include_router(recordings.router)
app.include_router(routing.router)


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "service": "waykoo-convoy-api", "ts": time.time()}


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
