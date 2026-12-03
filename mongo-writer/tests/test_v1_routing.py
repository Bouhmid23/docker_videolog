"""Tests unitaires et d'intégration pour le proxy de routage POST /v1/routing/route."""
import pytest

from routers import routing as routing_mod


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


@pytest.mark.asyncio
async def test_routing_osrm_road_cache_and_rate_limit(client, monkeypatch):
    """Vérifie le routage OSRM conforme au DTO KMP (origin/destination, polyline liste, maneuver), cache et HTTP 429."""
    routing_mod.clear_routing_state()
    monkeypatch.setenv("ROUTING_PROVIDER", "osrm")
    monkeypatch.setenv("ROUTING_MAX_SNAP_DISTANCE_M", "500")
    monkeypatch.setenv("ROUTING_RATE_LIMIT_PER_MIN", "3")

    calls = {"count": 0}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url, params=None):
            calls["count"] += 1
            return _FakeResponse(
                200,
                {
                    "code": "Ok",
                    "waypoints": [
                        {"location": [8.1335, 33.9197], "distance": 12.5, "name": "Avenue Habib Bourguiba"},
                        {"location": [9.0203, 33.4663], "distance": 18.0, "name": "Route de Douz"},
                    ],
                    "routes": [
                        {
                            "distance": 123450.2,
                            "duration": 6420.8,
                            "geometry": "_p~iF~ps|U_ulLnnqC_mqNvxq`@",
                            "legs": [
                                {
                                    "steps": [
                                        {
                                            "name": "Avenue Habib Bourguiba",
                                            "distance": 1200.0,
                                            "duration": 90.0,
                                            "maneuver": {
                                                "type": "depart",
                                                "modifier": "straight",
                                                "location": [8.1335, 33.9197],
                                            },
                                        },
                                        {
                                            "name": "P3",
                                            "distance": 122250.2,
                                            "duration": 6330.8,
                                            "maneuver": {
                                                "type": "turn",
                                                "modifier": "right",
                                                "location": [8.45, 33.75],
                                            },
                                        },
                                    ]
                                }
                            ],
                        }
                    ],
                },
            )

    monkeypatch.setattr(routing_mod.httpx, "AsyncClient", FakeAsyncClient)

    kmp_body = {
        "origin": {"lat": 33.9197, "lng": 8.1335},
        "destination": {"lat": 33.4663, "lng": 9.0203},
        "profile": "driving",
        "language": "fr",
    }

    r1 = await client.post("/v1/routing/route", json=kmp_body)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["status"] == "ok"
    assert d1["off_road"] is False
    assert d1["provider"] == "osrm"
    assert d1["cached"] is False
    assert d1["distance_m"] == 123450.2
    assert d1["duration_s"] == 6420.8
    assert isinstance(d1["polyline"], list)
    assert len(d1["polyline"]) == 3
    assert {"lat", "lng"}.issubset(d1["polyline"][0].keys())
    assert d1["encoded_polyline"] == "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
    assert len(d1["steps"]) == 2
    assert d1["steps"][0]["maneuver"] == "depart"
    assert d1["steps"][1]["maneuver"] == "turn-right"
    assert "Avenue Habib Bourguiba" in d1["steps"][0]["instruction"]
    assert "Tournez à droite" in d1["steps"][1]["instruction"]

    # 2e appel identique -> servi depuis le cache sans appel HTTP amont
    r2 = await client.post("/v1/routing/route", json=kmp_body)
    assert r2.status_code == 200
    assert r2.json()["cached"] is True
    assert calls["count"] == 1

    # Alias rétrocompatible from/to également servi depuis le cache
    r_alias = await client.post(
        "/v1/routing/route",
        json={
            "from": {"lat": 33.9197, "lng": 8.1335},
            "to": {"lat": 33.4663, "lng": 9.0203},
            "profile": "driving",
        },
    )
    assert r_alias.status_code == 200
    assert r_alias.json()["cached"] is True

    # 4e appel dépasse ROUTING_RATE_LIMIT_PER_MIN=3 -> HTTP 429
    r4 = await client.post(
        "/v1/routing/route",
        json={
            "origin": {"lat": 36.8065, "lng": 10.1815},
            "destination": {"lat": 35.8256, "lng": 10.6369},
            "profile": "driving",
        },
    )
    assert r4.status_code == 429
    assert r4.json()["detail"] == "rate_limit_exceeded"


@pytest.mark.asyncio
async def test_routing_osrm_off_road_when_nosegment_or_snap_gt_500m(client, monkeypatch):
    """Vérifie le basculement explicite off_road=True compatible DTO Kotlin sur NoSegment/NoRoute ou snap > 500 m."""
    routing_mod.clear_routing_state()
    monkeypatch.setenv("ROUTING_PROVIDER", "osrm")
    monkeypatch.setenv("ROUTING_MAX_SNAP_DISTANCE_M", "500")
    monkeypatch.setenv("ROUTING_RATE_LIMIT_PER_MIN", "30")

    scenarios = [
        _FakeResponse(400, {"code": "NoSegment", "message": "Could not find a matching segment"}),
        _FakeResponse(
            200,
            {
                "code": "Ok",
                "waypoints": [
                    {"location": [8.1335, 33.9197], "distance": 10.0},
                    {"location": [9.1400, 32.9000], "distance": 820.0},
                ],
                "routes": [{"distance": 1000.0, "duration": 100.0, "geometry": "", "legs": []}],
            },
        ),
    ]

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url, params=None):
            return scenarios.pop(0)

    monkeypatch.setattr(routing_mod.httpx, "AsyncClient", FakeAsyncClient)

    r1 = await client.post(
        "/v1/routing/route",
        json={
            "origin": {"lat": 33.9197, "lng": 8.1335},
            "destination": {"lat": 32.8931, "lng": 9.1314},
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "off_road"
    assert d1["off_road"] is True
    assert d1["duration_s"] == 0.0
    assert d1["polyline"] == []
    assert d1["distance_m"] > 100_000.0
    assert 0.0 <= d1["bearing_deg"] < 360.0
    assert d1["steps"] == []

    r2 = await client.post(
        "/v1/routing/route",
        json={
            "origin": {"lat": 33.9197, "lng": 8.1335},
            "destination": {"lat": 32.9100, "lng": 9.1500},
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["off_road"] is True
    assert d2["status"] == "off_road"
    assert d2["polyline"] == []
    assert d2["max_snap_distance_m"] == 500.0


@pytest.mark.asyncio
async def test_routing_openrouteservice_and_validation(client, monkeypatch):
    """Vérifie le mode OpenRouteService (clé API côté serveur, road + off_road) et la validation 422."""
    routing_mod.clear_routing_state()
    monkeypatch.setenv("ROUTING_PROVIDER", "openrouteservice")
    monkeypatch.setenv("ROUTING_ORS_API_KEY", "ors-secret-key")
    monkeypatch.setenv("ROUTING_RATE_LIMIT_PER_MIN", "30")

    captured_headers = {}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json=None, headers=None):
            captured_headers.update(headers or {})
            coords = (json or {}).get("coordinates") or []
            if coords[-1][0] < 8.0:
                return _FakeResponse(404, {"error": {"code": 2010, "message": "Point not routable"}})
            return _FakeResponse(
                200,
                {
                    "routes": [
                        {
                            "summary": {"distance": 54200.0, "duration": 3100.0},
                            "geometry": "_p~iF~ps|U_ulLnnqC",
                            "segments": [
                                {
                                    "steps": [
                                        {
                                            "instruction": "Prenez la direction sud-est sur C104",
                                            "type": 11,
                                            "name": "C104",
                                            "distance": 54200.0,
                                            "duration": 3100.0,
                                            "way_points": [0, 1],
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                },
            )

    monkeypatch.setattr(routing_mod.httpx, "AsyncClient", FakeAsyncClient)

    r_ok = await client.post(
        "/v1/routing/route",
        json={
            "origin": {"lat": 33.9197, "lng": 8.1335},
            "destination": {"lat": 33.4663, "lng": 9.0203},
            "profile": "driving",
            "language": "fr",
        },
    )
    assert r_ok.status_code == 200
    assert captured_headers.get("Authorization") == "ors-secret-key"
    d_ok = r_ok.json()
    assert d_ok["status"] == "ok"
    assert d_ok["off_road"] is False
    assert d_ok["provider"] == "openrouteservice"
    assert isinstance(d_ok["polyline"], list) and len(d_ok["polyline"]) == 2
    assert d_ok["steps"][0]["maneuver"] == "depart"
    assert d_ok["steps"][0]["road_name"] == "C104"

    r_off = await client.post(
        "/v1/routing/route",
        json={
            "origin": {"lat": 33.9197, "lng": 8.1335},
            "destination": {"lat": 33.0, "lng": 7.5},
        },
    )
    assert r_off.status_code == 200
    d_off = r_off.json()
    assert d_off["off_road"] is True
    assert d_off["status"] == "off_road"
    assert d_off["polyline"] == []
    assert d_off["provider"] == "openrouteservice"

    r_bad = await client.post(
        "/v1/routing/route",
        json={"origin": {"lat": 200, "lng": 8.0}, "destination": {"lat": 33.0, "lng": 9.0}},
    )
    assert r_bad.status_code == 422
