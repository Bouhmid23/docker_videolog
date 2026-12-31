"""Authentification Waykoo : jetons rapides mobiles (wk1.*) et comptes Firebase."""
import asyncio
import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
import logging
import os
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import db as db_mod

log = logging.getLogger(__name__)

FIREBASE_PROJECT_ID = os.environ.get("FIREBASE_PROJECT_ID") or "waykoo"
FIREBASE_SERVICE_ACCOUNT_FILE = os.environ.get(
    "FIREBASE_SERVICE_ACCOUNT_FILE",
    "/run/secrets/firebase/firebase-service-account.json",
)
WAYKOO_JWT_SECRET = (
    os.environ.get("WAYKOO_JWT_SECRET")
    or os.environ.get("LIVEKIT_API_SECRET")
    or "waykoo-dev-secret"
)
WAYKOO_TOKEN_PREFIX = "wk1."
WAYKOO_QR_PREFIX = "wkq1."
WAYKOO_QR_URI_SCHEME = "waykoo://join?t="
DEFAULT_QR_TTL_SECONDS = 300
LEGACY_DEFAULT_VEHICLE_NAMES = {"4x4 waykoo"}

bearer_scheme = HTTPBearer(auto_error=False)


def clean_vehicle_name(raw: object) -> str:
    """Normalise un modèle de véhicule et purge l'ancien défaut implicite « 4x4 Waykoo »."""
    if not isinstance(raw, str):
        return ""
    val = raw.strip()[:60]
    if val.casefold() in LEGACY_DEFAULT_VEHICLE_NAMES:
        return ""
    return val


def _allowed_google_oauth_client_ids() -> set[str]:
    raw = os.environ.get("GOOGLE_OAUTH_CLIENT_IDS", "")
    return {cid.strip() for cid in raw.split(",") if cid.strip()}


def validate_jwt_secret_configuration() -> None:
    """Valide la robustesse du secret JWT Waykoo au démarrage (fail-fast en mode strict/prod)."""
    strict_env = os.environ.get("WAYKOO_STRICT_SECRETS", "").strip().lower()
    docs_disabled = os.environ.get("ENABLE_API_DOCS", "true").strip().lower() in {
        "0",
        "false",
        "no",
        "off",
    }
    strict_mode = strict_env in {"1", "true", "yes", "on"} or (
        strict_env == "" and docs_disabled
    )
    explicit_jwt = (os.environ.get("WAYKOO_JWT_SECRET") or "").strip()
    effective = _primary_jwt_secret()

    if effective == "waykoo-dev-secret" or len(effective) < 24:
        msg = (
            "WAYKOO_JWT_SECRET est absent, trop court (< 24 caractères) ou utilise la valeur par défaut."
        )
        if strict_mode:
            raise RuntimeError(msg)
        log.warning(msg)
    elif not explicit_jwt:
        msg = "WAYKOO_JWT_SECRET non défini : repli actif sur LIVEKIT_API_SECRET."
        if strict_mode:
            raise RuntimeError(msg)
        log.warning(msg)


def _primary_jwt_secret() -> str:
    return (
        (os.environ.get("WAYKOO_JWT_SECRET") or "").strip()
        or (os.environ.get("LIVEKIT_API_SECRET") or "").strip()
        or WAYKOO_JWT_SECRET
    )


def _verification_jwt_secrets() -> list[str]:
    """Retourne les clés de vérification autorisées (clé principale + repli temporaire LIVEKIT_API_SECRET)."""
    primary = _primary_jwt_secret()
    secrets_list = [primary]
    allow_fallback = os.environ.get("WAYKOO_ALLOW_LEGACY_LK_JWT_FALLBACK", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    if allow_fallback:
        lk_secret = (os.environ.get("LIVEKIT_API_SECRET") or "").strip()
        if lk_secret and lk_secret not in secrets_list:
            secrets_list.append(lk_secret)
    return secrets_list


def _qr_signing_key(secret: str | None = None) -> bytes:
    """Dérive une clé HMAC distincte pour les jetons QR afin d'isoler strictement wk1.* et wkq1.*."""
    base = secret if secret is not None else _primary_jwt_secret()
    return hmac.new(
        base.encode("utf-8"),
        b"waykoo-qr-invite-v1",
        hashlib.sha256,
    ).digest()


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding)


def _uid_hash(uid: str) -> str:
    return hashlib.sha256(uid.encode("utf-8")).hexdigest()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def get_next_token_version(uid: str) -> int:
    """Retourne la prochaine version de jeton pour un uid afin d'invalider toute session antérieure."""
    rev_doc = await db_mod.token_revocations.find_one(
        {"_id": _uid_hash(uid)},
        {"min_token_version": 1},
    )
    if not rev_doc:
        return 1
    return max(1, int(rev_doc.get("min_token_version") or 0) + 1)


async def revoke_account_tokens(
    uid: str,
    *,
    raw_token: str | None = None,
    current_tv: int | None = None,
) -> None:
    """Révoque immédiatement les jetons existants d'un compte supprimé."""
    uid_key = _uid_hash(uid)
    existing = await db_mod.token_revocations.find_one(
        {"_id": uid_key},
        {"min_token_version": 1},
    ) or {}
    new_min_tv = max(
        1,
        int(existing.get("min_token_version") or 0) + 1,
        int(current_tv or 0),
    )
    now = datetime.now(UTC)
    update_doc: dict = {
        "$set": {
            "min_token_version": new_min_tv,
            "revoked_before_ts": time.time(),
            "updated_at": now,
        }
    }
    if isinstance(raw_token, str) and raw_token.strip():
        update_doc["$push"] = {
            "revoked_tokens": {
                "$each": [_token_hash(raw_token.strip())],
                "$slice": -20,
            }
        }
    await db_mod.token_revocations.update_one(
        {"_id": uid_key},
        update_doc,
        upsert=True,
    )


def issue_waykoo_guest_token(
    uid: str,
    username: str,
    vehicle_name: str | None = None,
    ttl_seconds: int = 30 * 86400,
    *,
    email: str | None = None,
    photo_url: str | None = None,
    auth_provider: str = "waykoo_guest",
    token_version: int = 1,
) -> str:
    """Émet un jeton signé HMAC-SHA256 pour l'authentification mobile Waykoo (invité ou Google)."""
    now_s = int(time.time())
    payload: dict = {
        "iss": "waykoo-guest",
        "uid": uid,
        "name": username,
        "vehicle_name": vehicle_name or "",
        "email_verified": True,
        "auth_provider": auth_provider,
        "tv": int(token_version),
        "iat": now_s,
        "exp": now_s + max(300, int(ttl_seconds)),
    }
    if email:
        payload["email"] = email.strip().lower()
    if photo_url:
        payload["picture"] = photo_url.strip()
        payload["photo_url"] = photo_url.strip()
    body_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = hmac.new(
        _primary_jwt_secret().encode("utf-8"),
        body_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{WAYKOO_TOKEN_PREFIX}{body_b64}.{_b64url_encode(sig)}"


def verify_waykoo_guest_token(token: str) -> dict | None:
    """Vérifie un jeton `wk1.<payload>.<sig>` et retourne ses claims ou None si ce n'est pas un jeton Waykoo."""
    if not token or not token.startswith(WAYKOO_TOKEN_PREFIX):
        return None
    rest = token[len(WAYKOO_TOKEN_PREFIX) :]
    parts = rest.split(".")
    if len(parts) != 2:
        raise HTTPException(
            status_code=401,
            detail="Invalid Waykoo token format.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    body_b64, sig_b64 = parts
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception as error:
        raise HTTPException(
            status_code=401,
            detail="Invalid Waykoo token signature encoding.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    sig_valid = any(
        hmac.compare_digest(
            hmac.new(
                sec.encode("utf-8"),
                body_b64.encode("ascii"),
                hashlib.sha256,
            ).digest(),
            actual_sig,
        )
        for sec in _verification_jwt_secrets()
    )
    if not sig_valid:
        raise HTTPException(
            status_code=401,
            detail="Invalid Waykoo token signature.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except Exception as error:
        raise HTTPException(
            status_code=401,
            detail="Invalid Waykoo token payload.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    if not isinstance(claims, dict) or not claims.get("uid"):
        raise HTTPException(
            status_code=401,
            detail="Waykoo token has no user identity.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    exp = claims.get("exp")
    if isinstance(exp, (int, float)) and time.time() > exp:
        raise HTTPException(
            status_code=401,
            detail="Waykoo token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return claims


def extract_waykoo_qr_token(raw: str) -> str:
    """Extrait et valide la forme d'un jeton `wkq1.*` depuis une chaîne brute ou une URI `waykoo://join?t=...`."""
    if not isinstance(raw, str):
        raise HTTPException(status_code=422, detail="Jeton QR invalide.")
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > 320:
        raise HTTPException(status_code=422, detail="Format de QR Code invalide ou trop long.")
    if cleaned.lower().startswith("waykoo://join"):
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(cleaned)
        if parsed.scheme.lower() != "waykoo" or parsed.netloc.lower() != "join":
            raise HTTPException(status_code=422, detail="URI QR Waykoo non reconnue.")
        token_list = parse_qs(parsed.query).get("t") or []
        if not token_list or not token_list[0]:
            raise HTTPException(status_code=422, detail="Paramètre de jeton manquant dans le QR Code.")
        cleaned = token_list[0].strip()
    if not cleaned.startswith(WAYKOO_QR_PREFIX):
        raise HTTPException(status_code=401, detail="Ce QR Code n'est pas un jeton d'invitation Waykoo valide.")
    return cleaned


def issue_waykoo_room_qr_token(
    *,
    room_name: str,
    access_code: str,
    qr_version: int = 1,
    ttl_seconds: int = DEFAULT_QR_TTL_SECONDS,
) -> dict:
    """Émet un jeton QR signé HMAC-SHA256 à durée de vie courte (5 min par défaut) lié au salon et à sa version QR."""
    now_s = int(time.time())
    safe_ttl = max(60, min(3600, int(ttl_seconds)))
    exp_s = now_s + safe_ttl
    payload = {
        "iss": "waykoo-qr",
        "r": room_name,
        "c": access_code,
        "v": int(qr_version),
        "iat": now_s,
        "exp": exp_s,
    }
    body_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    # Signature HMAC-SHA256 tronquée à 16 octets (128 bits) pour garder un QR Code compact et lisible de loin
    sig_16 = hmac.new(
        _qr_signing_key(),
        body_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()[:16]
    qr_token = f"{WAYKOO_QR_PREFIX}{body_b64}.{_b64url_encode(sig_16)}"
    return {
        "qr_token": qr_token,
        "qr_uri": f"{WAYKOO_QR_URI_SCHEME}{qr_token}",
        "expires_at": datetime.fromtimestamp(exp_s, UTC).isoformat(),
        "ttl_seconds": safe_ttl,
        "qr_version": int(qr_version),
    }


def verify_waykoo_room_qr_token(raw_qr: str) -> dict:
    """Vérifie la signature cryptographique et l'expiration d'un jeton d'invitation QR `wkq1.*`."""
    token = extract_waykoo_qr_token(raw_qr)
    rest = token[len(WAYKOO_QR_PREFIX) :]
    parts = rest.split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=401, detail="Format de jeton QR invalide.")
    body_b64, sig_b64 = parts
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception as error:
        raise HTTPException(status_code=401, detail="Signature QR illisible.") from error
    qr_sig_valid = any(
        hmac.compare_digest(
            hmac.new(
                _qr_signing_key(sec),
                body_b64.encode("ascii"),
                hashlib.sha256,
            ).digest()[:16],
            actual_sig,
        )
        for sec in _verification_jwt_secrets()
    )
    if not qr_sig_valid:
        raise HTTPException(status_code=401, detail="Signature du QR Code invalide ou falsifiée.")
    try:
        claims = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except Exception as error:
        raise HTTPException(status_code=401, detail="Contenu du QR Code corrompu.") from error
    if (
        not isinstance(claims, dict)
        or claims.get("iss") != "waykoo-qr"
        or not claims.get("r")
        or not claims.get("c")
        or not isinstance(claims.get("v"), int)
    ):
        raise HTTPException(status_code=401, detail="Jeton QR incomplet.")
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or time.time() > exp:
        raise HTTPException(
            status_code=410,
            detail="Ce QR Code a expiré. Demandez un QR actualisé ou saisissez le code à 6 caractères.",
        )
    return claims


def _firebase_app():
    import firebase_admin
    from firebase_admin import credentials

    try:
        return firebase_admin.get_app()
    except ValueError:
        if os.path.isfile(FIREBASE_SERVICE_ACCOUNT_FILE):
            try:
                with open(FIREBASE_SERVICE_ACCOUNT_FILE, encoding="utf-8") as fh:
                    cert_data = json.load(fh)
                cert_project_id = str(cert_data.get("project_id") or "").strip()
            except Exception:
                cert_project_id = ""

            # Ignorer l'ancien certificat videolog-on-air si le projet cible est waykoo
            if cert_project_id and cert_project_id != "videolog-on-air":
                effective_project_id = cert_project_id or FIREBASE_PROJECT_ID
                try:
                    return firebase_admin.initialize_app(
                        credentials.Certificate(FIREBASE_SERVICE_ACCOUNT_FILE),
                        options={"projectId": effective_project_id} if effective_project_id else None,
                    )
                except Exception as error:
                    log.exception("Firebase Admin SDK certificate initialization failed")
                    raise HTTPException(
                        status_code=503,
                        detail="Firebase Authentication is unavailable.",
                    ) from error
            elif cert_project_id == "videolog-on-air":
                log.warning(
                    "Ancien certificat 'videolog-on-air' détecté dans %s ; utilisation de FIREBASE_PROJECT_ID=%s.",
                    FIREBASE_SERVICE_ACCOUNT_FILE,
                    FIREBASE_PROJECT_ID,
                )

        if FIREBASE_PROJECT_ID:
            try:
                return firebase_admin.initialize_app(options={"projectId": FIREBASE_PROJECT_ID})
            except Exception as error:
                log.exception("Firebase Admin SDK projectId initialization failed")
                raise HTTPException(
                    status_code=503,
                    detail="Firebase Authentication is unavailable.",
                ) from error
        raise HTTPException(
            status_code=503,
            detail="Firebase Authentication is not configured on the server.",
        )


async def verify_google_or_firebase_id_token(raw_id_token: str) -> dict:
    """Vérifie un ID Token Firebase (projet waykoo) ou un ID Token Google OAuth2 (Credential Manager)."""
    if not isinstance(raw_id_token, str) or not raw_id_token.strip():
        raise HTTPException(status_code=422, detail="Un id_token Google/Firebase est requis.")
    token = raw_id_token.strip()

    from firebase_admin import auth

    firebase_app = _firebase_app()
    try:
        claims = await asyncio.to_thread(
            auth.verify_id_token,
            token,
            check_revoked=False,
            clock_skew_seconds=30,
            app=firebase_app,
        )
        uid = claims.get("uid") or claims.get("sub")
        if uid:
            claims["uid"] = str(uid)
            return claims
    except Exception as fb_err:
        # Repli sur la vérification directe d'un Google ID Token (Credential Manager)
        # uniquement si GOOGLE_OAUTH_CLIENT_IDS est explicitement configuré (empêche les tokens d'autres apps).
        allowed_audiences = _allowed_google_oauth_client_ids()
        if allowed_audiences:
            try:
                from google.auth.transport import requests as google_requests
                from google.oauth2 import id_token as google_id_token

                g_claims = await asyncio.to_thread(
                    google_id_token.verify_oauth2_token,
                    token,
                    google_requests.Request(),
                    audience=None,
                    clock_skew_in_seconds=30,
                )
                aud = str(g_claims.get("aud") or "").strip()
                if aud not in allowed_audiences:
                    log.warning(
                        "Google ID Token rejeté : audience '%s' absente de GOOGLE_OAUTH_CLIENT_IDS",
                        aud,
                    )
                else:
                    sub = g_claims.get("sub") or g_claims.get("uid")
                    if sub:
                        g_claims["uid"] = (
                            f"google_{sub}"
                            if not str(sub).startswith("google_")
                            else str(sub)
                        )
                        return g_claims
            except Exception:
                pass
        log.warning("Échec de vérification du jeton Google/Firebase : %s", fb_err)
        raise HTTPException(
            status_code=401,
            detail="Le jeton d'authentification Google / Firebase est invalide ou expiré.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from fb_err

    raise HTTPException(status_code=401, detail="Identité utilisateur absente du jeton Google.")


async def firebase_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="An authentication token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    waykoo_claims = verify_waykoo_guest_token(credentials.credentials)
    if waykoo_claims is not None:
        waykoo_claims["_raw_token"] = credentials.credentials
        return waykoo_claims

    from firebase_admin import auth

    firebase_app = _firebase_app()
    try:
        claims = await asyncio.to_thread(
            auth.verify_id_token,
            credentials.credentials,
            check_revoked=True,
            clock_skew_seconds=10,
            app=firebase_app,
        )
    except (auth.InvalidIdTokenError, auth.ExpiredIdTokenError, auth.RevokedIdTokenError) as error:
        raise HTTPException(
            status_code=401,
            detail="The Firebase ID token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except Exception as error:
        log.exception("Firebase ID token verification failed")
        raise HTTPException(
            status_code=503,
            detail="Firebase Authentication is temporarily unavailable.",
        ) from error

    if not claims.get("uid"):
        raise HTTPException(status_code=401, detail="Firebase token has no user identity.")
    claims["_raw_token"] = credentials.credentials
    return claims


@dataclass
class Account:
    uid: str
    email: str | None
    email_verified: bool
    platform_admin: bool
    user_doc: dict | None
    claim_name: str | None = None
    claim_vehicle: str | None = None
    claim_photo_url: str | None = None
    claim_auth_provider: str | None = None

    @property
    def display_name(self) -> str:
        if self.user_doc:
            explicit = (self.user_doc.get("display_name") or "").strip()
            if explicit:
                return explicit
            first = (self.user_doc.get("first_name") or "").strip()
            last = (self.user_doc.get("last_name") or "").strip()
            full = f"{first} {last}".strip()
            if full:
                return full
        if self.claim_name and self.claim_name.strip():
            return self.claim_name.strip()
        return self.email or self.uid

    @property
    def vehicle_name(self) -> str:
        if self.user_doc and "vehicle_name" in self.user_doc:
            return clean_vehicle_name(self.user_doc.get("vehicle_name"))
        return clean_vehicle_name(self.claim_vehicle)

    @property
    def photo_url(self) -> str:
        if self.user_doc:
            p = (self.user_doc.get("photo_url") or "").strip()
            if p:
                return p
        return (self.claim_photo_url or "").strip()

    @property
    def auth_provider(self) -> str:
        if self.user_doc:
            ap = (self.user_doc.get("auth_provider") or "").strip()
            if ap:
                return ap
        if self.claim_auth_provider and self.claim_auth_provider.strip():
            return self.claim_auth_provider.strip()
        return "waykoo_guest" if self.uid.startswith("guest_") else "google"


async def current_account(claims: dict = Depends(firebase_user)) -> Account:
    uid = claims["uid"]
    email = (claims.get("email") or "").strip().lower() or None
    email_verified = bool(claims.get("email_verified", True))
    platform_admin = bool(claims.get("platform_admin"))
    claim_photo = (claims.get("photo_url") or claims.get("picture") or "").strip() or None

    user_doc = await db_mod.users_col.find_one({"_id": uid})

    rev_doc = await db_mod.token_revocations.find_one({"_id": _uid_hash(uid)})
    if rev_doc:
        raw_token = claims.get("_raw_token")
        if isinstance(raw_token, str) and raw_token.strip():
            if _token_hash(raw_token.strip()) in (rev_doc.get("revoked_tokens") or []):
                raise HTTPException(
                    status_code=401,
                    detail="Token has been revoked.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        if claims.get("iss") == "waykoo-guest":
            if int(claims.get("tv") or 0) <= int(rev_doc.get("min_token_version") or 0):
                raise HTTPException(
                    status_code=401,
                    detail="Account session has been revoked.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        else:
            iat = claims.get("iat")
            revoked_before = float(rev_doc.get("revoked_before_ts") or 0.0)
            if isinstance(iat, (int, float)) and float(iat) <= revoked_before:
                raise HTTPException(
                    status_code=401,
                    detail="Account session has been revoked.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if not isinstance(iat, (int, float)) and user_doc is None:
                raise HTTPException(
                    status_code=401,
                    detail="Account session has been revoked.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

    if user_doc:
        now = datetime.now(UTC)
        last_login = user_doc.get("last_login_at")
        should_touch = True
        if isinstance(last_login, datetime):
            ll = last_login if last_login.tzinfo else last_login.replace(tzinfo=UTC)
            should_touch = (now - ll) > timedelta(hours=1)
        elif isinstance(last_login, str):
            try:
                ll = datetime.fromisoformat(last_login.replace("Z", "+00:00"))
                should_touch = (now - ll) > timedelta(hours=1)
            except ValueError:
                should_touch = True

        updates: dict = {}
        if should_touch:
            updates["last_login_at"] = now
        if email_verified and not user_doc.get("email_verified"):
            updates["email_verified"] = True
            user_doc["email_verified"] = True
        if claim_photo and not user_doc.get("photo_url"):
            updates["photo_url"] = claim_photo
            user_doc["photo_url"] = claim_photo
        if updates:
            await db_mod.users_col.update_one({"_id": uid}, {"$set": updates})

    return Account(
        uid=uid,
        email=email,
        email_verified=email_verified,
        platform_admin=platform_admin,
        user_doc=user_doc,
        claim_name=claims.get("name"),
        claim_vehicle=claims.get("vehicle_name"),
        claim_photo_url=claim_photo,
        claim_auth_provider=claims.get("auth_provider"),
    )


async def account_for_idempotent_delete(claims: dict = Depends(firebase_user)) -> Account:
    """Valide la signature et l'expiration du Bearer token (401 sinon), tout en autorisant un rejeu idempotent après suppression."""
    uid = claims["uid"]
    email = (claims.get("email") or "").strip().lower() or None
    email_verified = bool(claims.get("email_verified", True))
    platform_admin = bool(claims.get("platform_admin"))
    claim_photo = (claims.get("photo_url") or claims.get("picture") or "").strip() or None
    user_doc = await db_mod.users_col.find_one({"_id": uid})
    return Account(
        uid=uid,
        email=email,
        email_verified=email_verified,
        platform_admin=platform_admin,
        user_doc=user_doc,
        claim_name=claims.get("name"),
        claim_vehicle=claims.get("vehicle_name"),
        claim_photo_url=claim_photo,
        claim_auth_provider=claims.get("auth_provider"),
    )


def can_join_room(account: Account, room: dict) -> bool:
    if account.platform_admin:
        return True
    if account.uid == room.get("owner_uid"):
        return True
    if account.uid in (room.get("participant_uids") or []):
        return True
    if account.uid in (room.get("history_participant_uids") or []):
        return True
    vmap = room.get("vehicle_map")
    if isinstance(vmap, dict) and account.uid in vmap:
        return True
    hist_vmap = room.get("history_vehicle_map")
    if isinstance(hist_vmap, dict) and account.uid in hist_vmap:
        return True
    return False


def can_control_recording(account: Account, room: dict) -> bool:
    if account.platform_admin:
        return True
    if account.uid == room.get("owner_uid"):
        return True
    if account.uid in (room.get("recording_operator_uids") or []):
        return True
    return False
