"""Routes publiques du catalogue mondial de véhicules Waykoo (marques, modèles, recherche & sync hors-ligne)."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from typing import Any
import unicodedata

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

router = APIRouter(tags=["waykoo-vehicles"])

CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "vehicles_catalog.json"
CACHE_CONTROL_HEADER = "public, max-age=86400"


def _norm(value: str) -> str:
    """Normalise une chaîne pour recherche insensible aux accents et à la casse."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"\s+", " ", ascii_text).strip()


@lru_cache(maxsize=1)
def _load_catalog() -> dict[str, Any]:
    raw_bytes = CATALOG_PATH.read_bytes()
    data = json.loads(raw_bytes.decode("utf-8"))
    etag = f'"veh-{hashlib.sha256(raw_bytes).hexdigest()[:16]}"'

    makes_by_key: dict[str, dict[str, Any]] = {}
    search_index: list[dict[str, Any]] = []

    for make in data.get("makes", []):
        make_id = str(make["id"])
        make_name = str(make["name"])
        make_norm = _norm(make_name)
        make_entry = {
            **make,
            "_name_norm": make_norm,
            "_id_norm": _norm(make_id),
        }
        makes_by_key[make_id.casefold()] = make_entry
        makes_by_key[make_norm] = make_entry

        for model in make.get("models", []):
            model_name = str(model["name"])
            full_name = f"{make_name} {model_name}"
            search_index.append(
                {
                    "make_id": make_id,
                    "make": make_name,
                    "country": make.get("country", ""),
                    "model_id": str(model["id"]),
                    "model": model_name,
                    "full_name": full_name,
                    "category": str(model.get("category", "car")),
                    "popular": bool(model.get("popular", False)),
                    "_make_norm": make_norm,
                    "_model_norm": _norm(model_name),
                    "_full_norm": _norm(full_name),
                }
            )

    return {
        "raw": data,
        "etag": etag,
        "categories": set(data.get("categories") or []),
        "makes_by_key": makes_by_key,
        "search_index": search_index,
    }


def _validate_category(category: str | None, valid_categories: set[str]) -> str | None:
    if category is None or not category.strip():
        return None
    cleaned = category.strip().lower()
    if cleaned not in valid_categories:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Catégorie inconnue '{category}'. "
                f"Valeurs autorisées : {', '.join(sorted(valid_categories))}."
            ),
        )
    return cleaned


@router.get("/v1/vehicles/makes")
@router.get("/vehicles/makes", include_in_schema=False)
async def list_vehicle_makes(
    q: str = Query(default="", max_length=80, description="Filtre par nom de marque"),
    category: str | None = Query(
        default=None,
        description="Filtrer les marques ayant au moins un modèle dans cette catégorie (4x4, suv, pickup, car, van, moto, quad_ssv)",
    ),
    popular_first: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=300),
):
    """Liste les marques de véhicules du catalogue mondial Waykoo."""
    cat_data = _load_catalog()
    cat_filter = _validate_category(category, cat_data["categories"])
    q_norm = _norm(q)

    results: list[dict[str, Any]] = []
    for make in cat_data["raw"].get("makes", []):
        if q_norm and q_norm not in _norm(make["name"]) and q_norm not in _norm(make["id"]):
            continue
        models = make.get("models", [])
        if cat_filter:
            models = [m for m in models if m.get("category") == cat_filter]
            if not models:
                continue
        results.append(
            {
                "id": make["id"],
                "name": make["name"],
                "country": make.get("country", ""),
                "popular": bool(make.get("popular", False)),
                "models_count": len(models),
            }
        )

    if popular_first:
        results.sort(key=lambda m: (not m["popular"], m["name"].casefold()))
    else:
        results.sort(key=lambda m: m["name"].casefold())

    total = len(results)
    sliced = results[:limit]
    return {
        "version": cat_data["raw"].get("version", "1.0.0"),
        "updated_at": cat_data["raw"].get("updated_at"),
        "count": len(sliced),
        "total": total,
        "makes": sliced,
    }


@router.get("/v1/vehicles/models")
@router.get("/vehicles/models", include_in_schema=False)
async def list_vehicle_models(
    make: str = Query(..., min_length=1, max_length=80, description="Identifiant ou nom de la marque (ex: toyota ou Toyota)"),
    q: str = Query(default="", max_length=80, description="Filtre par nom de modèle"),
    category: str | None = Query(default=None),
    popular_first: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=300),
):
    """Liste les modèles disponibles pour une marque donnée."""
    cat_data = _load_catalog()
    cat_filter = _validate_category(category, cat_data["categories"])
    make_doc = cat_data["makes_by_key"].get(make.strip().casefold()) or cat_data["makes_by_key"].get(
        _norm(make)
    )
    if not make_doc:
        raise HTTPException(status_code=404, detail=f"Marque introuvable : '{make}'.")

    q_norm = _norm(q)
    make_name = make_doc["name"]
    models_out: list[dict[str, Any]] = []
    for m in make_doc.get("models", []):
        if cat_filter and m.get("category") != cat_filter:
            continue
        if q_norm and q_norm not in _norm(m["name"]):
            continue
        models_out.append(
            {
                "id": m["id"],
                "name": m["name"],
                "full_name": f"{make_name} {m['name']}",
                "category": m.get("category", "car"),
                "popular": bool(m.get("popular", False)),
            }
        )

    if popular_first:
        models_out.sort(key=lambda m: (not m["popular"], m["name"].casefold()))
    else:
        models_out.sort(key=lambda m: m["name"].casefold())

    total = len(models_out)
    sliced = models_out[:limit]
    return {
        "make": {
            "id": make_doc["id"],
            "name": make_name,
            "country": make_doc.get("country", ""),
            "popular": bool(make_doc.get("popular", False)),
        },
        "count": len(sliced),
        "total": total,
        "models": sliced,
    }


@router.get("/v1/vehicles/search")
@router.get("/vehicles/search", include_in_schema=False)
async def search_vehicles(
    q: str = Query(..., min_length=1, max_length=80, description="Recherche marque et/ou modèle (ex: land cruiser, patrol y61, duster)"),
    category: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
):
    """Recherche globale instantanée insensible aux accents sur tout le catalogue mondial."""
    cat_data = _load_catalog()
    cat_filter = _validate_category(category, cat_data["categories"])
    q_norm = _norm(q)
    tokens = [t for t in q_norm.split(" ") if t]
    if not tokens:
        return {"query": q, "count": 0, "results": []}

    scored: list[tuple[int, bool, str, dict[str, Any]]] = []
    for item in cat_data["search_index"]:
        if cat_filter and item["category"] != cat_filter:
            continue
        full_norm = item["_full_norm"]
        if not all(tok in full_norm for tok in tokens):
            continue

        if q_norm == full_norm or q_norm == item["_model_norm"]:
            rank = 0
        elif (
            full_norm.startswith(q_norm)
            or item["_model_norm"].startswith(q_norm)
            or item["_make_norm"].startswith(q_norm)
        ):
            rank = 1
        else:
            rank = 2

        scored.append(
            (
                rank,
                not item["popular"],
                item["full_name"].casefold(),
                {
                    "make_id": item["make_id"],
                    "make": item["make"],
                    "country": item["country"],
                    "model_id": item["model_id"],
                    "model": item["model"],
                    "full_name": item["full_name"],
                    "category": item["category"],
                    "popular": item["popular"],
                },
            )
        )

    scored.sort(key=lambda row: (row[0], row[1], row[2]))
    results = [row[3] for row in scored[:limit]]
    return {
        "query": q,
        "count": len(results),
        "results": results,
    }


@router.get("/v1/vehicles/catalog")
@router.get("/vehicles/catalog", include_in_schema=False)
async def get_vehicles_catalog(
    request: Request,
    category: str | None = Query(default=None),
):
    """Retourne le catalogue complet pour mise en cache hors-ligne sur mobile (support ETag / 304)."""
    cat_data = _load_catalog()
    cat_filter = _validate_category(category, cat_data["categories"])

    etag = cat_data["etag"] if not cat_filter else f'{cat_data["etag"][:-1]}-{cat_filter}"'
    if_none_match = (request.headers.get("if-none-match") or "").strip()
    if if_none_match and if_none_match == etag:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": CACHE_CONTROL_HEADER},
        )

    if not cat_filter:
        payload = cat_data["raw"]
    else:
        filtered_makes = []
        models_count = 0
        for make in cat_data["raw"].get("makes", []):
            matching = [m for m in make.get("models", []) if m.get("category") == cat_filter]
            if matching:
                models_count += len(matching)
                filtered_makes.append({**make, "models": matching})
        payload = {
            "version": cat_data["raw"].get("version", "1.0.0"),
            "updated_at": cat_data["raw"].get("updated_at"),
            "categories": cat_data["raw"].get("categories", []),
            "category_filter": cat_filter,
            "makes_count": len(filtered_makes),
            "models_count": models_count,
            "makes": filtered_makes,
        }

    return JSONResponse(
        content=payload,
        headers={"ETag": etag, "Cache-Control": CACHE_CONTROL_HEADER},
    )
