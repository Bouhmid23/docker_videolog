"""Tests unitaires et d'intégration pour GET /v1/offline-maps/catalog.json et le pipeline PMTiles v3."""
from __future__ import annotations

import json
from pathlib import Path
import struct
import sys

import pytest

import api as api_mod
import auth_firebase
from routers import offline_maps as om_mod

PIPELINE_DIR = Path(__file__).resolve().parent.parent.parent / "scripts" / "offline-maps"
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from build_and_publish import build_catalog_document  # noqa: E402
from build_base_pack import _encode_relative_url  # noqa: E402
from countries_config import COUNTRIES  # noqa: E402
from extract_places import (  # noqa: E402
    build_region_label,
    classify_osm_tags,
    pick_primary_and_alt_name,
)
from pmtiles_inspector import inspect_pmtiles_v3  # noqa: E402


def _make_pmtiles_v3_bytes(
    *,
    version: int = 3,
    tile_type: int = 1,
    min_zoom: int = 0,
    max_zoom: int = 14,
    min_lng: float = 7.52,
    min_lat: float = 30.22,
    max_lng: float = 11.60,
    max_lat: float = 37.56,
) -> bytes:
    header = bytearray(127)
    header[0:7] = b"PMTiles"
    header[7] = version
    header[99] = tile_type
    header[100] = min_zoom
    header[101] = max_zoom
    struct.pack_into(
        "<4i",
        header,
        102,
        int(round(min_lng * 1e7)),
        int(round(min_lat * 1e7)),
        int(round(max_lng * 1e7)),
        int(round(max_lat * 1e7)),
    )
    return bytes(header) + b"\x00" * 64


@pytest.fixture(autouse=True)
def _clean_offline_maps_env(monkeypatch):
    om_mod.reset_offline_maps_cache()
    for var in (
        "OFFLINE_MAPS_LOCAL_DIR",
        "OFFLINE_MAPS_PUBLIC_BASE_URL",
        "OFFLINE_MAPS_CATALOG_URL",
        "OFFLINE_MAPS_R2_ENDPOINT",
        "OFFLINE_MAPS_R2_BUCKET",
        "OFFLINE_MAPS_R2_ACCESS_KEY_ID",
        "OFFLINE_MAPS_R2_SECRET_ACCESS_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    yield
    om_mod.reset_offline_maps_cache()


@pytest.mark.asyncio
async def test_offline_maps_catalog_returns_503_when_unconfigured(client):
    """Sans configuration, GET /v1/offline-maps/catalog.json renvoie 503 explicite sans exiger d'auth."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    res = await client.get("/v1/offline-maps/catalog.json")
    assert res.status_code == 503
    assert res.json()["detail"]["error"] == "offline_maps_not_configured"


@pytest.mark.asyncio
async def test_offline_maps_catalog_local_dir_etag_304_and_pipeline_schema(
    client, tmp_path, monkeypatch
):
    """Le catalogue généré par le pipeline est servi en public avec ETag, Cache-Control 3600s et support 304."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)

    v1_dir = tmp_path / "v1"
    (v1_dir / "countries").mkdir(parents=True)
    (v1_dir / "world").mkdir(parents=True)

    pm_path = v1_dir / "countries" / "tunisia.pmtiles"
    pm_path.write_bytes(_make_pmtiles_v3_bytes())

    world_path = v1_dir / "world" / "world-z0-z5.pmtiles"
    world_path.write_bytes(
        _make_pmtiles_v3_bytes(min_zoom=0, max_zoom=5, min_lng=-180.0, min_lat=-85.0, max_lng=180.0, max_lat=85.0)
    )

    places_path = v1_dir / "countries" / "tunisia.places.json"
    places_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "countryId": "tunisia",
                "places": [
                    {"n": "Tozeur", "a": "توزر", "r": "Tozeur, Tunisie", "k": "city", "lat": 33.9197, "lng": 8.1335}
                ],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )

    catalog_doc = build_catalog_document(
        v1_dir=v1_dir,
        public_base_url="https://maps.waykoo.app",
        version="2026.12",
        country_specs=[COUNTRIES["tunisia"]],
        base_pack_meta={
            "version": "2026.12",
            "manifestUrl": "https://maps.waykoo.app/v1/base/manifest.json",
            "totalSizeBytes": 2100000,
        },
        world_pmtiles_path=world_path,
    )
    (v1_dir / "catalog.json").write_text(json.dumps(catalog_doc, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setenv("OFFLINE_MAPS_LOCAL_DIR", str(tmp_path))

    # 1. Appel public sans Authorization
    res = await client.get("/v1/offline-maps/catalog.json")
    assert res.status_code == 200
    assert "application/json" in (res.headers.get("content-type") or "")
    assert "charset=utf-8" in (res.headers.get("content-type") or "").lower()
    assert res.headers.get("cache-control") == "public, max-age=3600"
    etag = res.headers.get("etag")
    assert etag and etag.startswith('"om-')

    body = res.json()
    assert body["schemaVersion"] == 1
    assert body["basePack"]["manifestUrl"] == "https://maps.waykoo.app/v1/base/manifest.json"
    assert body["worldBasemap"]["url"] == "https://maps.waykoo.app/v1/world/world-z0-z5.pmtiles"
    assert len(body["worldBasemap"]["sha256"]) == 64
    assert len(body["countries"]) == 1

    tn = body["countries"][0]
    assert tn["id"] == "tunisia"
    assert tn["isoCode"] == "TN"
    assert tn["region"] == "maghreb"
    assert tn["names"]["ar"] == "تونس"
    assert tn["pmtilesUrl"] == "https://maps.waykoo.app/v1/countries/tunisia.pmtiles"
    assert len(tn["pmtilesSha256"]) == 64
    assert tn["placesUrl"] == "https://maps.waykoo.app/v1/countries/tunisia.places.json"
    assert len(tn["placesSha256"]) == 64
    assert tn["bounds"] == {"minLat": 30.22, "minLng": 7.52, "maxLat": 37.56, "maxLng": 11.6}
    assert tn["minZoom"] == 0
    assert tn["maxZoom"] == 14

    # 2. Revalidation ETag -> 304 Not Modified
    res_304 = await client.get("/v1/offline-maps/catalog.json", headers={"If-None-Match": etag})
    assert res_304.status_code == 304
    assert res_304.headers.get("etag") == etag


@pytest.mark.asyncio
async def test_offline_maps_catalog_http_upstream_and_404(client, monkeypatch):
    """Mode proxy HTTP/R2 public via OFFLINE_MAPS_PUBLIC_BASE_URL + gestion 404."""
    api_mod.app.dependency_overrides.pop(auth_firebase.firebase_user, None)
    monkeypatch.setenv("OFFLINE_MAPS_PUBLIC_BASE_URL", "https://maps.waykoo.app")

    sample = {
        "schemaVersion": 1,
        "generatedAt": "2026-12-23T00:00:00Z",
        "basePack": {
            "version": "2026.12",
            "manifestUrl": "https://maps.waykoo.app/v1/base/manifest.json",
            "totalSizeBytes": 12345,
        },
        "countries": [],
    }
    raw_sample = json.dumps(sample).encode("utf-8")

    class _FakeResp:
        def __init__(self, status_code: int, content: bytes = b""):
            self.status_code = status_code
            self.content = content

    captured_urls: list[str] = []

    async def fake_fetch(url: str, _http_client):
        captured_urls.append(url)
        if "missing" in url:
            return None
        return raw_sample

    monkeypatch.setattr(om_mod, "_fetch_from_http", fake_fetch)

    res = await client.get("/v1/offline-maps/catalog.json")
    assert res.status_code == 200
    assert captured_urls == ["https://maps.waykoo.app/v1/catalog.json"]
    assert res.json()["schemaVersion"] == 1

    # 404 explicite si le fichier n'existe pas encore dans le bucket
    om_mod.reset_offline_maps_cache()
    monkeypatch.setenv("OFFLINE_MAPS_CATALOG_URL", "https://maps.waykoo.app/v1/missing.json")
    res_404 = await client.get("/v1/offline-maps/catalog.json")
    assert res_404.status_code == 404


def test_pmtiles_inspector_and_places_and_glyph_url_encoding(tmp_path):
    """Vérifie la validation PMTiles v3 binaire, l'extraction de tags OSM et l'encodage %20 des glyphs."""
    valid_path = tmp_path / "valid.pmtiles"
    valid_path.write_bytes(_make_pmtiles_v3_bytes())
    info = inspect_pmtiles_v3(valid_path)
    assert info.spec_version == 3
    assert info.tile_type == 1
    assert info.bounds == {"minLat": 30.22, "minLng": 7.52, "maxLat": 37.56, "maxLng": 11.6}

    # Rejet d'un fichier non-v3 ou non-MVT
    bad_v2 = tmp_path / "v2.pmtiles"
    bad_v2.write_bytes(_make_pmtiles_v3_bytes(version=2))
    with pytest.raises(ValueError):
        inspect_pmtiles_v3(bad_v2)

    bad_raster = tmp_path / "raster.pmtiles"
    bad_raster.write_bytes(_make_pmtiles_v3_bytes(tile_type=2))
    with pytest.raises(ValueError):
        inspect_pmtiles_v3(bad_raster)

    # Classification OSM & noms FR/AR
    assert classify_osm_tags({"place": "city"}) == "city"
    assert classify_osm_tags({"natural": "oasis"}) == "oasis"
    assert classify_osm_tags({"mountain_pass": "yes"}) == "pass"
    assert classify_osm_tags({"amenity": "fuel"}) == "fuel"
    assert classify_osm_tags({"amenity": "drinking_water"}) == "water"
    assert classify_osm_tags({"shop": "car_repair"}) == "repair"

    primary, alt = pick_primary_and_alt_name({"name": "Tozeur", "name:fr": "Tozeur", "name:ar": "توزر"}, "city")
    assert primary == "Tozeur"
    assert alt == "توزر"
    assert build_region_label({"addr:city": "Tozeur"}, "Tunisie") == "Tozeur, Tunisie"

    # Encodage URL strict des espaces sur les glyphs Noto Sans Regular
    url = _encode_relative_url("https://maps.waykoo.app/v1/base", "glyphs/Noto Sans Regular/0-255.pbf")
    assert url == "https://maps.waykoo.app/v1/base/glyphs/Noto%20Sans%20Regular/0-255.pbf"
