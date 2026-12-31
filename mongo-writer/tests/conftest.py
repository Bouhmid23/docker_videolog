"""Fixtures partagées pour les tests de l'API Waykoo Convoy."""
import os
from pathlib import Path
import sys

from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient
import pytest
import pytest_asyncio

os.environ.setdefault("LIVEKIT_API_KEY", "test-key")
os.environ.setdefault("LIVEKIT_API_SECRET", "test-secret-012345678901234567890123")
os.environ.setdefault("MONGO_URL", "mongodb://mongo:27017/videolog")
os.environ.setdefault("REDIS_URL", "redis://redis:6379")
os.environ.setdefault("MINIO_ACCESS_KEY", "minioadmin")
os.environ.setdefault("MINIO_SECRET_KEY", "minioadmin")
os.environ.setdefault("MINIO_PUBLIC_URL", "https://minio.waykoo.test")
os.environ.setdefault("LIVEKIT_PUBLIC_URL", "wss://livekit.waykoo.test")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import api as api_mod  # noqa: E402
import auth_firebase  # noqa: E402
import db as db_mod  # noqa: E402
from rate_limit import reset_memory_rate_limits  # noqa: E402


@pytest.fixture
def mock_claims():
    return {
        "uid": "pilot-firebase-1",
        "email": "walid@waykoo.app",
        "name": "Walid",
        "email_verified": True,
        "platform_admin": False,
    }


@pytest_asyncio.fixture
async def client(mock_claims):
    mock_client = AsyncMongoMockClient()
    mock_db = mock_client["waykoo_test"]
    prev_mongo = db_mod.mongo
    db_mod.mongo = mock_client

    mapping = {
        "col": mock_db.telemetry,
        "recs": mock_db.recordings,
        "sess": mock_db.sessions,
        "alerts": mock_db.alerts,
        "pings": mock_db.quick_pings,
        "rooms": mock_db.room_state,
        "users_col": mock_db.users,
        "token_revocations": mock_db.token_revocations,
        "idempotency_keys": mock_db.idempotency_keys,
        "account_deletion_requests": mock_db.account_deletion_requests,
        "pinpoint_media": mock_db.pinpoint_media,
        "clubs": mock_db.clubs,
        "roadbooks": mock_db.roadbooks,
        "user_subscriptions": mock_db.user_subscriptions,
        "billing_webhook_events": mock_db.billing_webhook_events,
    }
    for attr, coll in mapping.items():
        setattr(db_mod, attr, coll)
        for mod in (auth_firebase, api_mod):
            if hasattr(mod, attr):
                setattr(mod, attr, coll)

    async def override_firebase_user():
        return dict(mock_claims)

    api_mod.app.dependency_overrides[auth_firebase.firebase_user] = override_firebase_user
    api_mod.app.state.redis = None
    reset_memory_rate_limits()

    transport = ASGITransport(app=api_mod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    db_mod.mongo = prev_mongo
    reset_memory_rate_limits()
    api_mod.app.dependency_overrides.clear()
