"""Route publique GET /v1/offline-maps/catalog.json pour les cartes pays PMTiles v3 hors-ligne Waykoo."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
import httpx

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-offline-maps"])

CATALOG_CACHE_CONTROL = "public, max-age=3600"
_ALLOWED_REGIONS = {"maghreb", "north_africa", "europe", "other"}

# Cache mémoire par worker : {"raw_bytes": bytes, "etag": str, "expires_at": float, "source": str}
_catalog_cache: dict[str, Any] = {}


def reset_offline_maps_cache() -> None:
    """Vide le cache mémoire du catalogue cartes hors-ligne (utile pour les tests)."""
    _catalog_cache.clear()


def _cache_ttl_s() -> int:
    try:
        return max(0, min(3600, int(os.environ.get("OFFLINE_MAPS_CACHE_TTL_S", "300"))))
    except (TypeError, ValueError):
        return 300


def _validate_catalog_payload(payload: Any) -> dict[str, Any]:
    """Vérifie que le catalogue JSON respecte le contrat minimal attendu par le client mobile."""
    if not isinstance(payload, dict):
        raise ValueError("catalog root must be a JSON object")
    if payload.get("schemaVersion") != 1:
        raise ValueError("catalog schemaVersion must be 1")
    base_pack = payload.get("basePack")
    if not isinstance(base_pack, dict) or not str(base_pack.get("manifestUrl") or "").strip():
        raise ValueError("catalog basePack.manifestUrl is required")
    countries = payload.get("countries")
    if not isinstance(countries, list):
        raise ValueError("catalog countries must be a list")
    for country in countries:
        if not isinstance(country, dict):
            raise ValueError("country entry must be an object")
        for key in ("id", "isoCode", "pmtilesUrl", "placesUrl"):
            if not str(country.get(key) or "").strip():
                raise ValueError(f"country missing required field '{key}'")
        region = str(country.get("region") or "").strip().lower()
        if region not in _ALLOWED_REGIONS:
            raise ValueError(f"invalid country region '{region}'")
    return payload


def _find_local_catalog_path() -> Path | None:
    local_dir = (os.environ.get("OFFLINE_MAPS_LOCAL_DIR") or "").strip()
    if not local_dir:
        return None
    root = Path(local_dir)
    for candidate in (root / "v1" / "catalog.json", root / "catalog.json"):
        if candidate.is_file():
            return candidate
    return root / "v1" / "catalog.json"


def _r2_config() -> dict[str, str] | None:
    endpoint = (os.environ.get("OFFLINE_MAPS_R2_ENDPOINT") or "").strip()
    bucket = (os.environ.get("OFFLINE_MAPS_R2_BUCKET") or "").strip()
    access_key = (os.environ.get("OFFLINE_MAPS_R2_ACCESS_KEY_ID") or "").strip()
    secret_key = (os.environ.get("OFFLINE_MAPS_R2_SECRET_ACCESS_KEY") or "").strip()
    if not (endpoint and bucket and access_key and secret_key):
        return None
    return {
        "endpoint": endpoint,
        "bucket": bucket,
        "access_key": access_key,
        "secret_key": secret_key,
        "key": (os.environ.get("OFFLINE_MAPS_R2_CATALOG_KEY") or "v1/catalog.json").lstrip("/"),
        "region": (os.environ.get("OFFLINE_MAPS_R2_REGION") or "auto").strip(),
    }


def _remote_catalog_url() -> str | None:
    explicit = (os.environ.get("OFFLINE_MAPS_CATALOG_URL") or "").strip()
    if explicit:
        return explicit
    public_base = (os.environ.get("OFFLINE_MAPS_PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if not public_base:
        return None
    if public_base.endswith("/v1"):
        return f"{public_base}/catalog.json"
    return f"{public_base}/v1/catalog.json"


def _fetch_from_r2_sync(cfg: dict[str, str]) -> bytes | None:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError

    client = boto3.client(
        "s3",
        endpoint_url=cfg["endpoint"],
        aws_access_key_id=cfg["access_key"],
        aws_secret_access_key=cfg["secret_key"],
        region_name=cfg["region"],
        config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=8),
    )
    try:
        resp = client.get_object(Bucket=cfg["bucket"], Key=cfg["key"])
        return resp["Body"].read()
    except ClientError as exc:
        code = str((exc.response.get("Error") or {}).get("Code") or "")
        if code in {"NoSuchKey", "404", "NotFound"}:
            return None
        raise


async def _fetch_from_http(url: str, http_client: httpx.AsyncClient | None) -> bytes | None:
    if http_client is not None:
        resp = await http_client.get(url, headers={"Accept": "application/json"})
    else:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"Accept": "application/json"})
    if resp.status_code == 404:
        return None
    if resp.status_code >= 400:
        raise RuntimeError(f"upstream HTTP {resp.status_code}")
    return resp.content


async def _load_catalog_bytes(request: Request) -> tuple[bytes, str]:
    """Charge et valide le catalogue depuis disque local, Cloudflare R2/S3, ou URL publique."""
    now = time.monotonic()
    ttl = _cache_ttl_s()
    cached_bytes = _catalog_cache.get("raw_bytes")
    if cached_bytes is not None and now < float(_catalog_cache.get("expires_at") or 0.0):
        return cached_bytes, str(_catalog_cache["etag"])

    local_path = _find_local_catalog_path()
    r2_cfg = _r2_config()
    remote_url = _remote_catalog_url()

    if local_path is None and r2_cfg is None and remote_url is None:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "offline_maps_not_configured",
                "message": (
                    "Le catalogue des cartes hors-ligne n'est pas encore configuré "
                    "(définir OFFLINE_MAPS_LOCAL_DIR, OFFLINE_MAPS_PUBLIC_BASE_URL ou OFFLINE_MAPS_R2_*)."
                ),
            },
        )

    raw_bytes: bytes | None = None
    source_name = ""

    # 1. Disque local (VPS auto-hébergé)
    if local_path is not None and local_path.is_file():
        raw_bytes = await asyncio.to_thread(local_path.read_bytes)
        source_name = f"local:{local_path}"

    # 2. Cloudflare R2 / S3
    if raw_bytes is None and r2_cfg is not None:
        try:
            raw_bytes = await asyncio.to_thread(_fetch_from_r2_sync, r2_cfg)
            source_name = f"r2:{r2_cfg['bucket']}/{r2_cfg['key']}"
        except Exception as exc:
            log.warning("Échec lecture catalogue R2 (%s): %s", r2_cfg["bucket"], exc)
            if cached_bytes is not None:
                return cached_bytes, str(_catalog_cache["etag"])
            if remote_url is None:
                raise HTTPException(
                    status_code=503,
                    detail="offline_maps_upstream_unavailable",
                ) from exc

    # 3. URL HTTP/CDN publique (ex. https://maps.waykoo.app/v1/catalog.json)
    if raw_bytes is None and remote_url is not None:
        try:
            http_client = getattr(request.app.state, "http_client", None)
            raw_bytes = await _fetch_from_http(remote_url, http_client)
            source_name = f"http:{remote_url}"
        except Exception as exc:
            log.warning("Échec lecture catalogue HTTP (%s): %s", remote_url, exc)
            if cached_bytes is not None:
                return cached_bytes, str(_catalog_cache["etag"])
            raise HTTPException(
                status_code=503,
                detail="offline_maps_upstream_unavailable",
            ) from exc

    if raw_bytes is None:
        raise HTTPException(
            status_code=404,
            detail="offline_maps_catalog_not_found",
        )

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
        _validate_catalog_payload(parsed)
    except Exception as exc:
        log.error("Catalogue cartes hors-ligne invalide (%s): %s", source_name, exc)
        if cached_bytes is not None:
            return cached_bytes, str(_catalog_cache["etag"])
        raise HTTPException(
            status_code=503,
            detail="offline_maps_catalog_invalid",
        ) from exc

    canonical_bytes = json.dumps(parsed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    etag = f'"om-{hashlib.sha256(canonical_bytes).hexdigest()[:16]}"'
    if ttl > 0:
        _catalog_cache.update(
            {
                "raw_bytes": canonical_bytes,
                "etag": etag,
                "expires_at": now + ttl,
                "source": source_name,
            }
        )
    return canonical_bytes, etag


@router.get("/v1/offline-maps/catalog.json")
@router.get("/offline-maps/catalog.json", include_in_schema=False)
async def get_offline_maps_catalog(request: Request):
    """Catalogue public des packs cartes hors-ligne PMTiles v3 (aucune authentification requise)."""
    raw_bytes, etag = await _load_catalog_bytes(request)
    headers = {
        "Cache-Control": CATALOG_CACHE_CONTROL,
        "ETag": etag,
    }
    if_none_match = (request.headers.get("if-none-match") or "").strip()
    if if_none_match and (if_none_match == etag or if_none_match == f"W/{etag}"):
        return Response(status_code=304, headers=headers)

    return Response(
        content=raw_bytes,
        status_code=200,
        media_type="application/json; charset=utf-8",
        headers=headers,
    )
