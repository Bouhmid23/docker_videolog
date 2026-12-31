"""Service de validation, persistance et hydratation des photos JPEG des repères tactiques."""
from __future__ import annotations

import base64
import binascii
import os
import re
from typing import Any

from fastapi import HTTPException, Request

import db as db_mod

MAX_PINPOINT_PHOTO_BYTES = 150 * 1024  # 150 Ko max après décodage
MAX_PINPOINT_PHOTO_B64_CHARS = 260_000
JPEG_SOI_MAGIC = b"\xff\xd8\xff"


def decode_and_validate_pinpoint_jpeg(raw_b64: Any) -> tuple[bytes, str] | None:
    """Valide un champ optionnel `photo_base64` (JPEG `FF D8 FF`, <= 150 Ko décodé) et renvoie `(bytes, base64_canonique)`."""
    if raw_b64 is None:
        return None
    if not isinstance(raw_b64, str):
        raise HTTPException(
            status_code=422,
            detail="photo_base64 doit être une chaîne Base64.",
        )
    cleaned = raw_b64.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_PINPOINT_PHOTO_B64_CHARS:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 dépasse la taille maximale autorisée de 150 Ko après décodage.",
        )
    if cleaned[:5].lower() == "data:":
        cleaned = re.sub(r"^data:[^;]+;base64,", "", cleaned, count=1, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", "", cleaned)
    if not cleaned:
        return None

    # Tolérer les variantes Base64 URL-safe tout en ré-encodant en RFC 4648 standard
    std_b64 = cleaned.replace("-", "+").replace("_", "/")
    rem = len(std_b64) % 4
    if rem == 1:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 invalide (encodage Base64 corrompu).",
        )
    if rem:
        std_b64 += "=" * (4 - rem)

    try:
        raw_bytes = base64.b64decode(std_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 invalide (encodage Base64 corrompu).",
        ) from exc

    if len(raw_bytes) > MAX_PINPOINT_PHOTO_BYTES:
        raise HTTPException(
            status_code=422,
            detail="photo_base64 dépasse la taille maximale autorisée de 150 Ko après décodage.",
        )
    if len(raw_bytes) < 4 or not raw_bytes.startswith(JPEG_SOI_MAGIC):
        raise HTTPException(
            status_code=422,
            detail="photo_base64 doit être une image JPEG valide (en-tête FF D8 FF requis).",
        )

    canonical_b64 = base64.b64encode(raw_bytes).decode("ascii")
    return raw_bytes, canonical_b64


def build_pinpoint_photo_url(
    room_name: str,
    pin_id: str,
    request: Request | None = None,
) -> str:
    path = f"/v1/convoy/rooms/{room_name}/pinpoints/{pin_id}/photo.jpg"
    public_base = str(os.environ.get("WAYKOO_PUBLIC_API_URL") or "").strip().rstrip("/")
    if public_base:
        return f"{public_base}{path}"
    if request is not None:
        fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip()
        fwd_host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or ""
        ).split(",", 1)[0].strip()
        if fwd_proto and fwd_host:
            return f"{fwd_proto}://{fwd_host}{path}"
        base = str(request.base_url).rstrip("/")
        if base:
            return f"{base}{path}"
    return path


def serialize_pinpoint_dto(
    pin: dict[str, Any],
    *,
    room_name: str,
    photo_b64: str = "",
    request: Request | None = None,
) -> dict[str, Any]:
    out = {k: v for k, v in pin.items() if k != "has_photo"}
    pin_id = str(out.get("id") or "").strip()
    resolved_b64 = str(photo_b64 or out.get("photo_base64") or "").strip()
    raw_url = str(out.get("photo_url") or "").strip()
    has_photo = bool(resolved_b64 or raw_url or pin.get("has_photo"))
    if has_photo and not raw_url and room_name and pin_id:
        raw_url = build_pinpoint_photo_url(room_name, pin_id, request)
    out["photo_url"] = raw_url if has_photo else ""
    out["photo_base64"] = resolved_b64
    return out


async def hydrate_room_pinpoints(
    room_doc: dict[str, Any],
    request: Request | None = None,
) -> list[dict[str, Any]]:
    """Hydrate les repères tactiques d'un salon avec `photo_base64` et `photo_url` pour TacticalPinpointDto."""
    raw_pins = room_doc.get("pinpoints")
    if not isinstance(raw_pins, list) or not raw_pins:
        return []
    room_name = str(room_doc.get("room_name") or "").strip()
    media_by_pin_id: dict[str, str] = {}
    if room_name:
        media_docs = await db_mod.pinpoint_media.find(
            {"room_name": room_name},
            {"_id": 0, "pin_id": 1, "photo_base64": 1},
        ).to_list(length=200)
        for m in media_docs:
            if isinstance(m, dict) and m.get("pin_id") and m.get("photo_base64"):
                media_by_pin_id[str(m["pin_id"])] = str(m["photo_base64"])

    hydrated: list[dict[str, Any]] = []
    for p in raw_pins:
        if not isinstance(p, dict):
            continue
        pin_id = str(p.get("id") or "").strip()
        hydrated.append(
            serialize_pinpoint_dto(
                p,
                room_name=room_name,
                photo_b64=media_by_pin_id.get(pin_id, ""),
                request=request,
            )
        )
    return hydrated
