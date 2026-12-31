"""Routes /v1/billing/* : Source of Truth monétisation Waykoo Pro / Pass Raid 14j / Waykoo Club + Webhooks RevenueCat."""
from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
import json
import logging
import os
from pathlib import Path
import secrets
import time
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
import httpx
import jwt

from auth_firebase import Account, current_account
import db as db_mod

log = logging.getLogger(__name__)
router = APIRouter(tags=["waykoo-billing"])

DAY_MS = 24 * 60 * 60 * 1000
RAID_PASS_DURATION_MS = 14 * DAY_MS

SKU_CATALOG: dict[str, dict[str, Any]] = {
    "waykoo_pro_monthly": {
        "tier": "pro_subscription",
        "kind": "subscription",
        "default_duration_ms": 31 * DAY_MS,
        "max_convoy_vehicles": 15,
    },
    "waykoo_pro_annual": {
        "tier": "pro_subscription",
        "kind": "subscription",
        "default_duration_ms": 366 * DAY_MS,
        "max_convoy_vehicles": 15,
    },
    "waykoo_raid_pass_14d": {
        "tier": "pro_raid_pass_14d",
        "kind": "non_renewing",
        "default_duration_ms": RAID_PASS_DURATION_MS,
        "max_convoy_vehicles": 15,
    },
    "waykoo_club_annual": {
        "tier": "club_pro",
        "kind": "subscription",
        "default_duration_ms": 366 * DAY_MS,
        "max_convoy_vehicles": 60,
    },
}

TIER_MAX_VEHICLES: dict[str, int] = {
    "free": 4,
    "pro_raid_pass_14d": 15,
    "pro_subscription": 15,
    "club_pro": 60,
}

_ACTIVE_RC_EVENTS = {
    "INITIAL_PURCHASE",
    "RENEWAL",
    "NON_RENEWING_PURCHASE",
    "UNCANCELLATION",
    "PRODUCT_CHANGE",
}
_DEACTIVATE_RC_EVENTS = {"EXPIRATION", "REFUND"}


def is_dev_unlock_enabled() -> bool:
    raw = os.environ.get("DEV_UNLOCK") or os.environ.get("WAYKOO_BILLING_DEV_UNLOCK") or "false"
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _free_entitlement_dto(provider: str | None = None) -> dict[str, Any]:
    return {
        "tier": "free",
        "product_id": None,
        "expires_at_ms": 0,
        "is_active": False,
        "max_convoy_vehicles": TIER_MAX_VEHICLES["free"],
        "provider": provider,
    }


def _parse_iso_to_epoch_ms(raw: Any) -> int:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = int(raw)
        return val * 1000 if 0 < val < 10_000_000_000 else max(0, val)
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if s.isdigit():
            val = int(s)
            return val * 1000 if 0 < val < 10_000_000_000 else val
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return int(dt.timestamp() * 1000)
        except ValueError:
            return 0
    return 0


def _decode_jws_payload_unverified(jws_token: str) -> dict[str, Any]:
    """Décode la charge utile JSON d'une chaîne JWS Apple (`header.payload.signature`)."""
    parts = str(jws_token or "").split(".")
    if len(parts) != 3:
        raise ValueError("JWS Apple malformé")
    padded = parts[1] + ("=" * ((4 - len(parts[1]) % 4) % 4))
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Payload JWS invalide")
    return parsed


async def resolve_entitlement_for_uid(
    uid: str,
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Résout les droits effectifs (`SubscriptionEntitlementDto`) d'un pilote depuis MongoDB."""
    if is_dev_unlock_enabled():
        return {
            "tier": "club_pro",
            "product_id": "waykoo_club_annual",
            "expires_at_ms": 0,
            "is_active": True,
            "max_convoy_vehicles": TIER_MAX_VEHICLES["club_pro"],
            "provider": "manual",
        }

    clean_uid = str(uid or "").strip()
    if not clean_uid:
        return _free_entitlement_dto()

    doc = await db_mod.user_subscriptions.find_one({"_id": clean_uid})
    if not isinstance(doc, dict):
        return _free_entitlement_dto()

    ref_ms = now_ms if now_ms is not None else _now_ms()
    expires_at_ms = int(doc.get("expires_at_ms") or 0)
    is_active = bool(doc.get("is_active", False))
    tier = str(doc.get("tier") or "free").strip().lower()
    if tier not in TIER_MAX_VEHICLES:
        tier = "free"

    if not is_active or tier == "free" or (expires_at_ms > 0 and ref_ms > expires_at_ms):
        if is_active and expires_at_ms > 0 and ref_ms > expires_at_ms:
            await db_mod.user_subscriptions.update_one(
                {"_id": clean_uid},
                {
                    "$set": {
                        "tier": "free",
                        "is_active": False,
                        "updated_at": datetime.now(UTC),
                    }
                },
            )
        return _free_entitlement_dto(provider=doc.get("provider"))

    return {
        "tier": tier,
        "product_id": doc.get("product_id"),
        "expires_at_ms": expires_at_ms,
        "is_active": True,
        "max_convoy_vehicles": TIER_MAX_VEHICLES[tier],
        "provider": doc.get("provider"),
    }


async def can_publish_spotter_video(uid: str, owner_uid: str | None) -> bool:
    """Autorise la caméra Spotter si DEV_UNLOCK=true ou si le pilote ou le leader du convoi a un tier != free."""
    if is_dev_unlock_enabled():
        return True
    user_ent = await resolve_entitlement_for_uid(uid)
    if user_ent["tier"] != "free" and user_ent["is_active"]:
        return True
    clean_owner = str(owner_uid or "").strip()
    if clean_owner and clean_owner != uid:
        leader_ent = await resolve_entitlement_for_uid(clean_owner)
        if leader_ent["tier"] != "free" and leader_ent["is_active"]:
            return True
    return False


async def _upsert_subscription(
    *,
    uid: str,
    tier: str,
    product_id: str | None,
    provider: str,
    is_active: bool,
    expires_at_ms: int,
    store_transaction_id: str | None = None,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    clean_tier = tier if (is_active and tier in TIER_MAX_VEHICLES) else "free"
    doc = {
        "_id": uid,
        "uid": uid,
        "tier": clean_tier,
        "product_id": product_id if is_active else None,
        "provider": provider,
        "store_transaction_id": (str(store_transaction_id).strip()[:160] if store_transaction_id else None),
        "is_active": bool(is_active and clean_tier != "free"),
        "expires_at_ms": int(expires_at_ms or 0) if is_active else 0,
        "updated_at": now,
    }
    await db_mod.user_subscriptions.update_one(
        {"_id": uid},
        {"$set": doc},
        upsert=True,
    )
    return await resolve_entitlement_for_uid(uid)


async def _verify_google_play_receipt(
    *,
    product_id: str,
    purchase_token: str,
    transaction_id: str | None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Vérifie un reçu Android via Google Play Developer API (subscriptionsv2.get ou products.get)."""
    sku = SKU_CATALOG[product_id]
    sa_raw = str(os.environ.get("GOOGLE_PLAY_SERVICE_ACCOUNT_JSON") or "").strip()
    package_name = str(os.environ.get("GOOGLE_PLAY_PACKAGE_NAME") or "com.opkodelabs.waykoo").strip()

    if not sa_raw:
        if is_dev_unlock_enabled():
            return {
                "is_active": True,
                "expires_at_ms": _now_ms() + int(sku["default_duration_ms"]),
                "store_transaction_id": transaction_id or purchase_token[:64],
            }
        raise HTTPException(
            status_code=503,
            detail="Vérification Google Play non configurée côté serveur (GOOGLE_PLAY_SERVICE_ACCOUNT_JSON manquant).",
        )

    def _load_access_token() -> str:
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2 import service_account

        scopes = ["https://www.googleapis.com/auth/androidpublisher"]
        if sa_raw.startswith("{"):
            info = json.loads(sa_raw)
            creds = service_account.Credentials.from_service_account_info(info, scopes=scopes)
        else:
            creds = service_account.Credentials.from_service_account_file(sa_raw, scopes=scopes)
        creds.refresh(GoogleAuthRequest())
        return str(creds.token)

    try:
        access_token = await asyncio.to_thread(_load_access_token)
    except Exception as exc:
        log.warning("Google Play OAuth2 token failure: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="Impossible d'authentifier le serveur auprès de Google Play Developer API.",
        ) from exc

    if sku["kind"] == "non_renewing":
        url = (
            f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/"
            f"{package_name}/purchases/products/{product_id}/tokens/{purchase_token}"
        )
    else:
        url = (
            f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/"
            f"{package_name}/purchases/subscriptionsv2/tokens/{purchase_token}"
        )

    client = http_client or httpx.AsyncClient(timeout=8.0)
    close_client = http_client is None
    try:
        resp = await client.get(url, headers={"Authorization": f"Bearer {access_token}"})
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Erreur réseau lors de la vérification Google Play.",
        ) from exc
    finally:
        if close_client:
            await client.aclose()

    if resp.status_code != 200:
        raise HTTPException(
            status_code=402,
            detail=f"Reçu Google Play refusé ou introuvable (HTTP {resp.status_code}).",
        )

    payload = resp.json()
    if sku["kind"] == "non_renewing":
        purchase_state = int(payload.get("purchaseState", -1))
        if purchase_state != 0:
            raise HTTPException(status_code=402, detail="Achat Google Play non validé ou annulé.")
        purchased_ms = _parse_iso_to_epoch_ms(payload.get("purchaseTimeMillis")) or _now_ms()
        return {
            "is_active": True,
            "expires_at_ms": purchased_ms + RAID_PASS_DURATION_MS,
            "store_transaction_id": str(payload.get("orderId") or transaction_id or purchase_token[:64]),
        }

    sub_state = str(payload.get("subscriptionState") or "").upper()
    active_states = {"SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD"}
    line_items = payload.get("lineItems") if isinstance(payload.get("lineItems"), list) else []
    expiry_ms = 0
    for item in line_items:
        if isinstance(item, dict):
            item_expiry = _parse_iso_to_epoch_ms(item.get("expiryTime"))
            if item_expiry > expiry_ms:
                expiry_ms = item_expiry

    is_active = sub_state in active_states and (expiry_ms == 0 or expiry_ms > _now_ms())
    if not is_active:
        raise HTTPException(
            status_code=402,
            detail=f"Abonnement Google Play inactif ({sub_state or 'UNKNOWN'}).",
        )
    return {
        "is_active": True,
        "expires_at_ms": expiry_ms or (_now_ms() + int(sku["default_duration_ms"])),
        "store_transaction_id": str(payload.get("latestOrderId") or transaction_id or purchase_token[:64]),
    }


async def _verify_apple_storekit_receipt(
    *,
    product_id: str,
    purchase_token: str,
    transaction_id: str | None,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Vérifie une transaction iOS StoreKit 2 via Apple App Store Server API (JWS signedTransactionInfo)."""
    sku = SKU_CATALOG[product_id]
    issuer_id = str(os.environ.get("APPLE_ISSUER_ID") or "").strip()
    key_id = str(os.environ.get("APPLE_KEY_ID") or "").strip()
    private_key = str(os.environ.get("APPLE_PRIVATE_KEY") or "").strip()
    private_key_path = str(os.environ.get("APPLE_PRIVATE_KEY_PATH") or "").strip()
    bundle_id = str(os.environ.get("APPLE_BUNDLE_ID") or "com.opkodelabs.waykoo").strip()

    if not private_key and private_key_path and Path(private_key_path).is_file():
        private_key = Path(private_key_path).read_text(encoding="utf-8")

    if not (issuer_id and key_id and private_key):
        if is_dev_unlock_enabled():
            return {
                "is_active": True,
                "expires_at_ms": _now_ms() + int(sku["default_duration_ms"]),
                "store_transaction_id": transaction_id or purchase_token[:64],
            }
        raise HTTPException(
            status_code=503,
            detail="Vérification Apple App Store non configurée côté serveur (APPLE_ISSUER_ID / APPLE_KEY_ID manquants).",
        )

    now_s = int(time.time())
    try:
        apple_jwt = jwt.encode(
            {
                "iss": issuer_id,
                "iat": now_s,
                "exp": now_s + 300,
                "aud": "appstoreconnect-v1",
                "bid": bundle_id,
            },
            private_key.replace("\\n", "\n"),
            algorithm="ES256",
            headers={"kid": key_id, "typ": "JWT"},
        )
    except Exception as exc:
        log.warning("Apple App Store JWT signing error: %s", exc)
        raise HTTPException(
            status_code=502,
            detail="Impossible de signer la requête Apple App Store Server API.",
        ) from exc

    tx_id = str(transaction_id or purchase_token).strip()
    use_sandbox = str(os.environ.get("APPLE_USE_SANDBOX") or "false").strip().lower() in {"1", "true", "yes"}
    host = "api.storekit-sandbox.itunes.apple.com" if use_sandbox else "api.storekit.itunes.apple.com"
    url = f"https://{host}/inApps/v1/transactions/{tx_id}"

    client = http_client or httpx.AsyncClient(timeout=8.0)
    close_client = http_client is None
    try:
        resp = await client.get(url, headers={"Authorization": f"Bearer {apple_jwt}"})
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Erreur réseau lors de la vérification Apple App Store.",
        ) from exc
    finally:
        if close_client:
            await client.aclose()

    if resp.status_code != 200:
        raise HTTPException(
            status_code=402,
            detail=f"Transaction Apple App Store refusée ou introuvable (HTTP {resp.status_code}).",
        )

    signed_tx = resp.json().get("signedTransactionInfo")
    if not isinstance(signed_tx, str) or not signed_tx.strip():
        raise HTTPException(status_code=502, detail="Réponse Apple App Store incomplète (signedTransactionInfo absent).")

    try:
        tx_claims = _decode_jws_payload_unverified(signed_tx)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="JWS Apple signedTransactionInfo illisible.") from exc

    if tx_claims.get("revocationDate") is not None:
        raise HTTPException(status_code=402, detail="Transaction Apple révoquée ou remboursée.")

    claimed_product = str(tx_claims.get("productId") or "").strip()
    if claimed_product and claimed_product != product_id:
        raise HTTPException(status_code=422, detail="Le product_id du reçu Apple ne correspond pas à la requête.")

    if sku["kind"] == "non_renewing":
        purchased_ms = _parse_iso_to_epoch_ms(tx_claims.get("purchaseDate")) or _now_ms()
        expires_at_ms = purchased_ms + RAID_PASS_DURATION_MS
    else:
        expires_at_ms = _parse_iso_to_epoch_ms(tx_claims.get("expiresDate")) or (
            _now_ms() + int(sku["default_duration_ms"])
        )

    if expires_at_ms > 0 and _now_ms() > expires_at_ms:
        raise HTTPException(status_code=402, detail="Abonnement ou Pass Raid Apple expiré.")

    return {
        "is_active": True,
        "expires_at_ms": expires_at_ms,
        "store_transaction_id": str(tx_claims.get("transactionId") or tx_id),
    }


@router.get("/v1/billing/entitlements")
@router.get("/billing/entitlements", include_in_schema=False)
async def get_billing_entitlements(account: Account = Depends(current_account)):
    """Retourne les droits d'abonnement effectifs (`SubscriptionEntitlementDto`) du pilote authentifié."""
    return await resolve_entitlement_for_uid(account.uid)


@router.post("/v1/billing/verify-receipt")
@router.post("/billing/verify-receipt", include_in_schema=False)
async def verify_store_receipt(
    request: Request,
    body: dict[str, Any] = Body(default_factory=dict),
    account: Account = Depends(current_account),
):
    """Vérifie un reçu Google Play / Apple StoreKit 2, met à jour `user_subscriptions` et retourne le DTO à jour."""
    platform = str(body.get("platform") or "").strip().lower()
    if platform not in {"android", "ios"}:
        raise HTTPException(
            status_code=422,
            detail="platform invalide (valeurs autorisées : android, ios).",
        )

    product_id = str(body.get("product_id") or "").strip()
    if product_id not in SKU_CATALOG:
        raise HTTPException(
            status_code=422,
            detail=f"product_id inconnu ({product_id or 'vide'}).",
        )

    purchase_token = str(body.get("purchase_token") or "").strip()
    if not purchase_token:
        raise HTTPException(status_code=422, detail="purchase_token requis.")

    transaction_id = (
        str(body.get("transaction_id")).strip()
        if isinstance(body.get("transaction_id"), str) and body.get("transaction_id").strip()
        else None
    )
    http_client = getattr(request.app.state, "http_client", None)

    if platform == "android":
        verified = await _verify_google_play_receipt(
            product_id=product_id,
            purchase_token=purchase_token,
            transaction_id=transaction_id,
            http_client=http_client,
        )
        provider = "google_play"
    else:
        verified = await _verify_apple_storekit_receipt(
            product_id=product_id,
            purchase_token=purchase_token,
            transaction_id=transaction_id,
            http_client=http_client,
        )
        provider = "apple_app_store"

    sku = SKU_CATALOG[product_id]
    return await _upsert_subscription(
        uid=account.uid,
        tier=sku["tier"],
        product_id=product_id,
        provider=provider,
        is_active=bool(verified["is_active"]),
        expires_at_ms=int(verified["expires_at_ms"]),
        store_transaction_id=verified.get("store_transaction_id"),
    )


@router.post("/v1/billing/webhooks/revenuecat")
@router.post("/billing/webhooks/revenuecat", include_in_schema=False)
async def revenuecat_webhook(
    body: dict[str, Any] = Body(default_factory=dict),
    authorization: str | None = Header(default=None),
):
    """Webhook idempotent RevenueCat (unifie Google Play + Apple App Store)."""
    expected_secret = str(os.environ.get("REVENUECAT_WEBHOOK_SECRET") or "").strip()
    if not expected_secret:
        raise HTTPException(
            status_code=503,
            detail="REVENUECAT_WEBHOOK_SECRET non configuré côté serveur.",
        )

    raw_auth = str(authorization or "").strip()
    provided = raw_auth[7:].strip() if raw_auth.lower().startswith("bearer ") else raw_auth
    if not provided or not secrets.compare_digest(provided, expected_secret):
        raise HTTPException(status_code=401, detail="Signature / secret webhook RevenueCat invalide.")

    event = body.get("event") if isinstance(body.get("event"), dict) else body
    if not isinstance(event, dict):
        raise HTTPException(status_code=422, detail="Payload webhook RevenueCat invalide.")

    event_id = str(event.get("id") or "").strip()
    if not event_id:
        raise HTTPException(status_code=422, detail="event.id requis pour l'idempotence webhook.")

    existing = await db_mod.billing_webhook_events.find_one({"_id": event_id})
    if existing:
        return {"status": "duplicate", "event_id": event_id, "processed": False}

    event_type = str(event.get("type") or "").strip().upper()
    uid = str(event.get("app_user_id") or event.get("original_app_user_id") or "").strip()
    product_id = str(event.get("product_id") or event.get("new_product_id") or "").strip()
    now = datetime.now(UTC)
    now_ms = _now_ms()

    await db_mod.billing_webhook_events.insert_one(
        {
            "_id": event_id,
            "event_id": event_id,
            "provider": "revenuecat",
            "uid": uid,
            "event_type": event_type,
            "payload_json": event,
            "received_at": now,
        }
    )

    if not uid:
        return {"status": "ignored", "event_id": event_id, "processed": True}

    store_tx = event.get("transaction_id") or event.get("original_transaction_id")

    if event_type in _ACTIVE_RC_EVENTS:
        sku = SKU_CATALOG.get(product_id)
        if not sku:
            log.warning("RevenueCat webhook %s: unknown product_id=%s", event_id, product_id)
            return {"status": "ignored_unknown_sku", "event_id": event_id, "processed": True}

        exp_ms = _parse_iso_to_epoch_ms(event.get("expiration_at_ms"))
        if exp_ms <= 0:
            purchased_ms = _parse_iso_to_epoch_ms(event.get("purchased_at_ms")) or now_ms
            exp_ms = purchased_ms + int(sku["default_duration_ms"])

        entitlement = await _upsert_subscription(
            uid=uid,
            tier=sku["tier"],
            product_id=product_id,
            provider="revenuecat",
            is_active=True,
            expires_at_ms=exp_ms,
            store_transaction_id=str(store_tx) if store_tx else None,
        )
        return {
            "status": "ok",
            "event_id": event_id,
            "processed": True,
            "entitlement": entitlement,
        }

    if event_type in _DEACTIVATE_RC_EVENTS:
        entitlement = await _upsert_subscription(
            uid=uid,
            tier="free",
            product_id=None,
            provider="revenuecat",
            is_active=False,
            expires_at_ms=0,
            store_transaction_id=str(store_tx) if store_tx else None,
        )
        return {
            "status": "ok",
            "event_id": event_id,
            "processed": True,
            "entitlement": entitlement,
        }

    if event_type == "BILLING_ISSUE":
        grace_ms = _parse_iso_to_epoch_ms(event.get("grace_period_expiration_at_ms"))
        if grace_ms > now_ms and product_id in SKU_CATALOG:
            sku = SKU_CATALOG[product_id]
            entitlement = await _upsert_subscription(
                uid=uid,
                tier=sku["tier"],
                product_id=product_id,
                provider="revenuecat",
                is_active=True,
                expires_at_ms=grace_ms,
                store_transaction_id=str(store_tx) if store_tx else None,
            )
        else:
            entitlement = await _upsert_subscription(
                uid=uid,
                tier="free",
                product_id=None,
                provider="revenuecat",
                is_active=False,
                expires_at_ms=0,
                store_transaction_id=str(store_tx) if store_tx else None,
            )
        return {
            "status": "ok",
            "event_id": event_id,
            "processed": True,
            "entitlement": entitlement,
        }

    if event_type == "CANCELLATION":
        cancel_reason = str(event.get("cancel_reason") or "").strip().upper()
        exp_ms = _parse_iso_to_epoch_ms(event.get("expiration_at_ms"))
        if cancel_reason == "CUSTOMER_SUPPORT" or (exp_ms > 0 and now_ms > exp_ms):
            entitlement = await _upsert_subscription(
                uid=uid,
                tier="free",
                product_id=None,
                provider="revenuecat",
                is_active=False,
                expires_at_ms=0,
                store_transaction_id=str(store_tx) if store_tx else None,
            )
            return {
                "status": "ok",
                "event_id": event_id,
                "processed": True,
                "entitlement": entitlement,
            }

    return {"status": "ignored", "event_id": event_id, "processed": True}
