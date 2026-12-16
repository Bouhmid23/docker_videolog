"""Tests unitaires pour les endpoints du catalogue mondial de véhicules (/v1/vehicles/*)."""
import pytest


@pytest.mark.asyncio
async def test_vehicles_makes_list_filter_and_category(client):
    """GET /v1/vehicles/makes liste les marques mondiales avec filtres q et category."""
    res = await client.get("/v1/vehicles/makes")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] >= 80
    assert data["count"] > 0
    names = {m["name"] for m in data["makes"]}
    assert "Toyota" in names
    assert "Nissan" in names
    assert "Dacia" in names

    # Filtre par recherche insensible aux accents (Skoda -> Škoda)
    res_skoda = await client.get("/v1/vehicles/makes", params={"q": "skoda"})
    assert res_skoda.status_code == 200
    assert any(m["id"] == "skoda" for m in res_skoda.json()["makes"])

    # Filtre par catégorie 4x4
    res_4x4 = await client.get("/v1/vehicles/makes", params={"category": "4x4"})
    assert res_4x4.status_code == 200
    assert res_4x4.json()["count"] >= 20
    assert all(m["models_count"] >= 1 for m in res_4x4.json()["makes"])

    # Catégorie invalide -> 400
    res_bad = await client.get("/v1/vehicles/makes", params={"category": "submarine"})
    assert res_bad.status_code == 400


@pytest.mark.asyncio
async def test_vehicles_models_by_make_and_404(client):
    """GET /v1/vehicles/models retourne les modèles d'une marque et 404 si inconnue."""
    res = await client.get("/v1/vehicles/models", params={"make": "Toyota", "q": "land cruiser"})
    assert res.status_code == 200
    data = res.json()
    assert data["make"]["id"] == "toyota"
    assert data["count"] >= 5
    full_names = [m["full_name"] for m in data["models"]]
    assert "Toyota Land Cruiser 300" in full_names

    # Accès par id slug (ex: citroen sans accent)
    res_cit = await client.get("/v1/vehicles/models", params={"make": "citroen"})
    assert res_cit.status_code == 200
    assert res_cit.json()["make"]["name"] == "Citroën"

    # Marque inconnue -> 404
    res_missing = await client.get("/v1/vehicles/models", params={"make": "UnknownBrandXYZ"})
    assert res_missing.status_code == 404


@pytest.mark.asyncio
async def test_vehicles_search_multitoken_and_accent_insensitive(client):
    """GET /v1/vehicles/search supporte la recherche multi-mots et sans accents."""
    res = await client.get("/v1/vehicles/search", params={"q": "patrol y61"})
    assert res.status_code == 200
    data = res.json()
    assert data["count"] >= 1
    assert data["results"][0]["make"] == "Nissan"
    assert "Y61" in data["results"][0]["model"]

    # Sans accent : tenere -> Yamaha Ténéré 700
    res_moto = await client.get("/v1/vehicles/search", params={"q": "tenere", "category": "moto"})
    assert res_moto.status_code == 200
    assert any("Ténéré 700" in r["model"] for r in res_moto.json()["results"])


@pytest.mark.asyncio
async def test_vehicles_catalog_etag_304_and_category_filter(client):
    """GET /v1/vehicles/catalog renvoie le catalogue complet + ETag et 304 Not Modified."""
    res = await client.get("/v1/vehicles/catalog")
    assert res.status_code == 200
    etag = res.headers.get("etag")
    assert etag and etag.startswith('"veh-')
    assert "max-age=86400" in (res.headers.get("cache-control") or "")
    body = res.json()
    assert body["makes_count"] >= 80
    assert body["models_count"] >= 500

    # Deuxième requête avec If-None-Match -> 304 Not Modified
    res_304 = await client.get("/v1/vehicles/catalog", headers={"If-None-Match": etag})
    assert res_304.status_code == 304
    assert res_304.headers.get("etag") == etag

    # Filtre par catégorie pickup
    res_pickup = await client.get("/v1/vehicles/catalog", params={"category": "pickup"})
    assert res_pickup.status_code == 200
    pickup_body = res_pickup.json()
    assert pickup_body["category_filter"] == "pickup"
    assert pickup_body["models_count"] >= 20
    for make in pickup_body["makes"]:
        assert all(m["category"] == "pickup" for m in make["models"])
