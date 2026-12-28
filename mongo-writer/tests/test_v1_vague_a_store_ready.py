"""Tests Vague A Store-ready : /v1/pilot/export, DELETE /v1/pilot/account (204 idempotent), Idempotency-Key 24 h, /v1/health et pages web FR/EN."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import re
from unittest.mock import AsyncMock
import uuid

import pytest

import api as api_mod
import auth_firebase
import db as db_mod
import push_fcm
import routers.convoy_rooms as convoy_mod

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002600-\U000027BF"
    "]"
)


class _FakeRedisForPurge:
    """Simule Redis Streams (telemetry:stream, telemetry:alerts) + KV pour tester l'idempotence et la purge RGPD."""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.streams: dict[str, list[tuple[str, dict[str, str]]]] = {
            "telemetry:stream": [],
            "telemetry:alerts": [],
        }

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.kv[key] = value
        return True

    async def incr(self, key: str) -> int:
        val = int(self.kv.get(key, "0")) + 1
        self.kv[key] = str(val)
        return val

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for k in keys:
            if k in self.kv:
                del self.kv[k]
                removed += 1
        return removed

    async def scan_iter(self, match: str = "*", count: int = 100):
        import fnmatch

        for k in list(self.kv.keys()):
            if fnmatch.fnmatch(k, match):
                yield k

    async def xrange(
        self,
        stream: str,
        min: str = "-",
        max: str = "+",
        count: int | None = None,
    ) -> list[tuple[str, dict[str, str]]]:
        items = list(self.streams.get(stream, []))
        return items[:count] if count else items

    async def xdel(self, stream: str, *entry_ids: str) -> int:
        targets = set(entry_ids)
        before = self.streams.get(stream, [])
        after = [(eid, data) for eid, data in before if eid not in targets]
        self.streams[stream] = after
        return len(before) - len(after)


@pytest.mark.asyncio
async def test_pilot_export_schema_no_raw_oauth_ids_90d_cutoff_and_rate_limit(
    client, monkeypatch
):
    """GET /v1/pilot/export renvoie profil/garage/langue/convois/SOS/pings/checklists, filtre >90j, masque les IDs Google/Apple et limite à 1 req/min."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    raw_google_uid = "google_oauth_secret_884422"
    raw_apple_sub = "001425.9f8e7d6c5b4a3210fedcba98.1234"

    async def fake_verify_google(raw_token: str) -> dict:
        return {
            "uid": raw_google_uid,
            "email": "amine.private@gmail.com",
            "name": "Amine",
            "picture": "https://example.com/amine.png",
            "email_verified": True,
        }

    monkeypatch.setattr(convoy_mod, "verify_google_or_firebase_id_token", fake_verify_google)

    unauth = await client.get("/v1/pilot/export")
    assert unauth.status_code == 401

    login_res = await client.post(
        "/v1/convoy/auth/google",
        json={"id_token": "tok-amine", "vehicle_name": "Toyota Land Cruiser 200"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['token']}"}

    # Enregistrer garage_vehicles, langue et lots de matériel via PATCH /v1/convoy/me
    patch_res = await client.patch(
        "/v1/convoy/me",
        json={
            "garage_vehicles": ["Toyota Land Cruiser 200", "Can-Am Maverick X3"],
            "language": "en",
            "equipment_packs": [
                {
                    "id": "pack_desert",
                    "name": "Lot Bivouac Sahara",
                    "theme": "desert",
                    "items": [
                        {"id": "i1", "label": "Plaques Maxtrax", "category": "recovery", "checked": True}
                    ],
                }
            ],
        },
        headers=headers,
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["language"] == "en"
    assert "Can-Am Maverick X3" in patch_res.json()["garage_vehicles"]

    # Créer un convoi avec checklist, émettre un SOS et un quick-ping contenant des IDs bruts
    room_res = await client.post(
        "/v1/convoy/rooms",
        json={"title": "Traversée Grand Erg", "use_default_checklist": True},
        headers=headers,
    )
    code = room_res.json()["access_code"]
    room_name = room_res.json()["room_name"]

    await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={
            "type": "sos",
            "source": "manual",
            "message": f"Panne embrayage {raw_google_uid} / {raw_apple_sub} contact amine.private@gmail.com",
            "lat": 33.41,
            "lng": 9.02,
        },
        headers=headers,
    )
    ping_res = await client.post(
        f"/v1/convoy/rooms/{code}/pings",
        json={
            "code": "sand_strap",
            "message": f"Besoin sangle pour {raw_google_uid} ({raw_apple_sub})",
            "lat": 33.42,
            "lng": 9.03,
        },
        headers=headers,
    )
    assert ping_res.status_code == 200

    # Insérer 1 point GPS récent (5 jours) et 1 point GPS ancien (120 jours -> doit être exclu !)
    now = datetime.now(UTC)
    recent_dt = now - timedelta(days=5)
    old_dt = now - timedelta(days=120)
    await db_mod.col.insert_many(
        [
            {
                "room_name": room_name,
                "participant": raw_google_uid,
                "capture_ts": recent_dt.timestamp() * 1000.0,
                "ts": recent_dt.timestamp() * 1000.0,
                "inserted_at": recent_dt,
                "telemetry": {"speed": 48.5, "transport": "4g", "gps": {"lat": 33.45, "lng": 9.01, "altitude": 120.0}},
            },
            {
                "room_name": room_name,
                "participant": raw_google_uid,
                "capture_ts": old_dt.timestamp() * 1000.0,
                "ts": old_dt.timestamp() * 1000.0,
                "inserted_at": old_dt,
                "telemetry": {"speed": 60.0, "transport": "4g", "gps": {"lat": 31.11, "lng": 8.11, "altitude": 250.0}},
            },
        ]
    )

    export_res = await client.get("/v1/pilot/export", headers=headers)
    assert export_res.status_code == 200
    payload = export_res.json()
    raw_dump = json.dumps(payload)

    # Aucune fuite d'ID Google/Apple brut ni d'e-mail
    assert raw_google_uid not in raw_dump
    assert raw_apple_sub not in raw_dump
    assert "amine.private@gmail.com" not in raw_dump

    assert payload["profile"]["username"] == "Amine"
    assert payload["profile"]["language"] == "en"
    assert payload["profile"]["garage_vehicles"] == [
        "Toyota Land Cruiser 200",
        "Can-Am Maverick X3",
    ]
    assert len(payload["convoys"]) == 1
    assert payload["convoys"][0]["code"] == code
    assert payload["convoys"][0]["role"] == "leader"

    kinds = {e["kind"] for e in payload["pings_and_sos"]}
    assert kinds == {"sos", "ping"}
    assert len(payload["equipment_packs"]) == 1
    assert len(payload["checklists"]) == 1
    assert len(payload["checklists"][0]["items"]) >= 8

    # Filtre strict <= 90 jours sur les positions brutes
    assert len(payload["recent_positions"]) == 1
    assert payload["recent_positions"][0]["lat"] == 33.45

    # Rate-limit strict : 1 req/min/pilote -> 429 au 2e appel immédiat
    second_res = await client.get("/v1/pilot/export", headers=headers)
    assert second_res.status_code == 429
    assert "Retry-After" in second_res.headers


@pytest.mark.asyncio
async def test_delete_pilot_account_204_idempotent_purges_mongo_redis_and_live_links(
    client, monkeypatch
):
    """DELETE /v1/pilot/account renvoie 204 idempotent, refuse 401 sans token valide, purge Mongo+Redis+liens live et anonymise l'historique partagé."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    monkeypatch.setattr(convoy_mod, "_close_livekit_room", AsyncMock())
    monkeypatch.setattr(convoy_mod, "_remove_livekit_participant", AsyncMock())

    fake_redis = _FakeRedisForPurge()
    api_mod.app.state.redis = fake_redis

    # Sans jeton ou jeton forgé -> 401 strict (ne jamais faire croire à un succès)
    assert (await client.delete("/v1/pilot/account")).status_code == 401
    assert (
        await client.delete(
            "/v1/pilot/account",
            headers={"Authorization": "Bearer wk1.invalid.token"},
        )
    ).status_code == 401

    r_p1 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Youssef", "vehicle_name": "Defender 110"},
    )
    r_p2 = await client.post(
        "/v1/convoy/auth/guest",
        json={"username": "Nadia", "vehicle_name": "Jimny"},
    )
    uid1 = r_p1.json()["uid"]
    uid2 = r_p2.json()["uid"]
    h1 = {"Authorization": f"Bearer {r_p1.json()['token']}"}
    h2 = {"Authorization": f"Bearer {r_p2.json()['token']}"}

    await client.patch("/v1/convoy/me", json={"fcm_token": "fcm-youssef"}, headers=h1)

    room_res = await client.post("/v1/convoy/rooms", json={"title": "Raid Ksar Ghilane"}, headers=h1)
    code = room_res.json()["access_code"]
    room_name = room_res.json()["room_name"]
    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h2)

    # Lien Live Track créé par Youssef
    share_res = await client.post(f"/v1/convoy/rooms/{code}/share-link", headers=h1)
    assert share_res.status_code == 200
    share_token = share_res.json()["token"]
    assert (await client.get(f"/v1/convoy/public/live/{share_token}")).status_code == 200

    # Quick-ping + SOS + télémétrie Mongo + entrées Redis Stream pour Youssef et Nadia
    await client.post(
        f"/v1/convoy/rooms/{code}/pings",
        json={"code": "obstacle_slow", "lat": 33.1, "lng": 9.2},
        headers=h1,
    )
    await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "lat": 33.1, "lng": 9.2},
        headers=h1,
    )
    await client.post(
        f"/v1/convoy/rooms/{code}/telemetry/sync",
        json={"points": [{"seq_num": 1, "ts": 1798000000000, "lat": 33.1, "lng": 9.2}]},
        headers=h1,
    )
    fake_redis.streams["telemetry:stream"] = [
        ("1-0", {"room_name": room_name, "participant": uid1, "lat": "33.1"}),
        ("2-0", {"room_name": room_name, "participant": f"{uid1}:mobile", "lat": "33.2"}),
        ("3-0", {"room_name": room_name, "participant": uid2, "lat": "33.3"}),
    ]
    fake_redis.streams["telemetry:alerts"] = [
        ("10-0", {"room_name": room_name, "participant": uid1, "type": "SOS_CONVOY"}),
        ("11-0", {"room_name": room_name, "participant": uid2, "type": "BATTERY_LOW"}),
    ]

    # Clôturer le convoi puis supprimer le compte de Youssef via DELETE /v1/pilot/account
    await client.post(f"/v1/convoy/rooms/{code}/end", headers=h1)

    del1 = await client.delete("/v1/pilot/account", headers=h1)
    assert del1.status_code == 204
    assert del1.content == b""

    # Vérifications de purge réelle :
    assert await db_mod.users_col.find_one({"_id": uid1}) is None
    assert await db_mod.col.count_documents({"participant": uid1}) == 0
    assert [eid for eid, _ in fake_redis.streams["telemetry:stream"]] == ["3-0"]
    assert [eid for eid, _ in fake_redis.streams["telemetry:alerts"]] == ["11-0"]

    # Le lien Live Track créé par Youssef est révoqué (404)
    assert (await client.get(f"/v1/convoy/public/live/{share_token}")).status_code == 404

    # L'historique partagé vu par Nadia est anonymisé (« Pilote supprimé »)
    summary_res = await client.get(f"/v1/convoy/rooms/{code}/summary", headers=h2)
    assert summary_res.status_code == 200
    names = {p["name"] for p in summary_res.json()["participants"]}
    assert "Pilote supprimé" in names
    assert "Youssef" not in json.dumps(summary_res.json())

    # Toute autre route refuse désormais l'ancien jeton de Youssef en 401
    assert (await client.get("/v1/convoy/me", headers=h1)).status_code == 401
    assert (await client.get("/v1/pilot/export", headers=h1)).status_code == 401

    # Rejeu idempotent de DELETE /v1/pilot/account avec le même jeton -> 204 No Content !
    del2 = await client.delete("/v1/pilot/account", headers=h1)
    assert del2.status_code == 204


@pytest.mark.asyncio
async def test_idempotency_key_24h_prevents_duplicates_on_sos_pings_and_pinpoints(
    client, monkeypatch
):
    """Un rejeu avec le même Idempotency-Key (UUID) sur /sos, /pings et /pinpoints ne duplique ni en base ni en push FCM."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    sent_pushes: list[dict] = []

    async def fake_send_multicast(tokens, title, body, data=None, *, high_priority=True):
        sent_pushes.append({"tokens": list(tokens), "title": title, "data": dict(data or {})})
        return {"sent": len(tokens), "failed": 0, "invalid_tokens": []}

    monkeypatch.setattr(push_fcm, "send_fcm_multicast", fake_send_multicast)

    r1 = await client.post("/v1/convoy/auth/guest", json={"username": "PiloteA"})
    r2 = await client.post("/v1/convoy/auth/guest", json={"username": "PiloteB"})
    h1 = {"Authorization": f"Bearer {r1.json()['token']}"}
    h2 = {"Authorization": f"Bearer {r2.json()['token']}"}
    await client.patch("/v1/convoy/me", json={"fcm_token": "fcm-b"}, headers=h2)

    room_res = await client.post("/v1/convoy/rooms", json={"title": "Test Idempotence"}, headers=h1)
    code = room_res.json()["access_code"]
    room_name = room_res.json()["room_name"]
    await client.post("/v1/convoy/rooms/join", json={"access_code": code}, headers=h2)

    # Clé non-UUID rejetée en 422
    bad_res = await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos"},
        headers={**h1, "Idempotency-Key": "not-a-valid-uuid"},
    )
    assert bad_res.status_code == 422

    # 1. SOS rejoué 2 fois avec le même UUID -> 1 seule alerte + 1 seul push
    sos_uuid = str(uuid.uuid4())
    sos1 = await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "lat": 33.9, "lng": 8.1},
        headers={**h1, "Idempotency-Key": sos_uuid},
    )
    sos2 = await client.post(
        f"/v1/convoy/rooms/{code}/sos",
        json={"type": "sos", "lat": 33.9, "lng": 8.1},
        headers={**h1, "Idempotency-Key": sos_uuid},
    )
    assert sos1.status_code == 200
    assert sos2.status_code == 200
    assert sos1.headers.get("Idempotency-Replayed") == "false"
    assert sos2.headers.get("Idempotency-Replayed") == "true"
    assert sos1.json() == sos2.json()
    assert await db_mod.alerts.count_documents({"room_name": room_name}) == 1
    assert len(sent_pushes) == 1

    # 2. Quick-ping warning rejoué 2 fois (via /pings puis /quick-pings) -> 1 seul ping + 1 seul push
    ping_uuid = str(uuid.uuid4())
    pg1 = await client.post(
        f"/v1/convoy/rooms/{code}/pings",
        json={"code": "obstacle_slow", "lat": 33.91, "lng": 8.11},
        headers={**h1, "Idempotency-Key": ping_uuid},
    )
    pg2 = await client.post(
        f"/v1/convoy/rooms/{code}/quick-pings",
        json={"code": "obstacle_slow", "lat": 33.91, "lng": 8.11},
        headers={**h1, "Idempotency-Key": ping_uuid},
    )
    assert pg1.status_code == 200
    assert pg2.status_code == 200
    assert pg2.headers.get("Idempotency-Replayed") == "true"
    assert pg1.json()["ping"]["id"] == pg2.json()["ping"]["id"]
    assert await db_mod.pings.count_documents({"room_name": room_name}) == 1
    assert len(sent_pushes) == 2

    # 3. Repère danger rejoué 2 fois -> 1 seul pinpoint + 1 seul push
    pin_uuid = str(uuid.uuid4())
    pin1 = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "danger", "label": "Cordon dunaire abrupt", "lat": 33.95, "lng": 8.15},
        headers={**h1, "Idempotency-Key": pin_uuid},
    )
    pin2 = await client.post(
        f"/v1/convoy/rooms/{code}/pinpoints",
        json={"kind": "danger", "label": "Cordon dunaire abrupt", "lat": 33.95, "lng": 8.15},
        headers={**h1, "Idempotency-Key": pin_uuid},
    )
    assert pin1.status_code == 200
    assert pin2.status_code == 200
    assert pin2.headers.get("Idempotency-Replayed") == "true"
    assert pin1.json()["pinpoint"]["id"] == pin2.json()["pinpoint"]["id"]
    assert len(pin2.json()["pinpoints"]) == 1
    assert len(sent_pushes) == 3


@pytest.mark.asyncio
async def test_v1_health_reports_livekit_ok_and_down(client, monkeypatch):
    """GET /v1/health inclut livekit: 'ok' | 'down' en restant lisible (HTTP 200) pour le diagnostic mobile."""
    api_mod.app.state.redis = _FakeRedisForPurge()

    monkeypatch.setattr(api_mod, "check_livekit_health", AsyncMock(return_value="ok"))
    ok_res = await client.get("/v1/health")
    assert ok_res.status_code == 200
    ok_data = ok_res.json()
    assert ok_data["livekit"] == "ok"
    assert ok_data["mongo"] == "ok"
    assert ok_data["redis"] == "ok"
    assert ok_data["status"] == "ok"

    monkeypatch.setattr(api_mod, "check_livekit_health", AsyncMock(return_value="down"))
    down_res = await client.get("/v1/health")
    assert down_res.status_code == 200
    down_data = down_res.json()
    assert down_data["livekit"] == "down"
    assert down_data["status"] == "degraded"


@pytest.mark.asyncio
async def test_legal_pages_privacy_terms_and_delete_account_fr_en_and_form(client):
    """/privacy, /terms et /delete-account sont servis en FR/EN sans emojis, et le formulaire web enregistre un ticket."""
    for path in ("/privacy", "/terms", "/delete-account"):
        res_fr = await client.get(f"{path}?lang=fr")
        res_en = await client.get(f"{path}?lang=en")
        assert res_fr.status_code == 200
        assert res_en.status_code == 200
        assert "text/html" in res_fr.headers["content-type"]
        assert 'lang="fr"' in res_fr.text
        assert 'lang="en"' in res_en.text
        assert _EMOJI_RE.search(res_fr.text) is None

    assert "Politique de confidentialité" in (await client.get("/privacy?lang=fr")).text
    assert "Waykoo Privacy Policy" in (await client.get("/privacy?lang=en")).text
    assert "Conditions Générales" in (await client.get("/terms?lang=fr")).text
    assert "Waykoo Terms of Use" in (await client.get("/terms?lang=en")).text

    logo_res = await client.get("/assets/waykoo-logo.png")
    assert logo_res.status_code == 200
    assert logo_res.headers["content-type"] == "image/png"

    # Soumission formulaire sans case de confirmation -> 422
    bad_form = await client.post(
        "/delete-account?lang=fr",
        content="identifier=pilote@waykoo.app&auth_type=google",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert bad_form.status_code == 422

    # Soumission formulaire valide -> 200 HTML avec référence WK-DEL-... + document créé en base
    good_form = await client.post(
        "/delete-account?lang=en",
        content="identifier=pilote@waykoo.app&auth_type=google&confirm=yes&note=Store+review",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert good_form.status_code == 200
    assert "WK-DEL-" in good_form.text
    assert await db_mod.account_deletion_requests.count_documents({}) == 1
