"""Rate limiting léger partagé via Redis (avec repli mémoire en dev/tests)."""
import logging
import time

from fastapi import HTTPException, Request

log = logging.getLogger(__name__)

_MEM_RATE_LIMITS: dict[str, tuple[int, float]] = {}


def reset_memory_rate_limits() -> None:
    """Réinitialise les compteurs mémoire (utile entre deux tests unitaires)."""
    _MEM_RATE_LIMITS.clear()


def get_client_ip(request: Request) -> str:
    """Extrait l'IP client réelle de façon résistante au spoofing X-Forwarded-For.

    Priorité :
    1. `X-Real-IP` (écrasé par Nginx avec `$remote_addr`, non forgeable par le client).
    2. Dernière entrée non vide de `X-Forwarded-For` (ajoutée par le reverse-proxy de confiance,
       contrairement à la première entrée qui peut être forgée par le client).
    3. `request.client.host`.
    """
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip[:64]

    xff = request.headers.get("x-forwarded-for") or ""
    if xff.strip():
        hops = [part.strip() for part in xff.split(",") if part.strip()]
        if hops:
            return hops[-1][:64]

    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


async def enforce_rate_limit(
    request: Request,
    scope: str,
    identifier: str,
    limit_per_min: int,
) -> None:
    """Applique une limite de requêtes par minute (Redis INCR + EXPIRE, repli mémoire)."""
    if limit_per_min <= 0:
        return

    now = time.time()
    bucket = int(now // 60)
    retry_after = max(1, 60 - (int(now) % 60))
    safe_id = (identifier or "anonymous").strip()[:96]
    key = f"rl:{scope}:{safe_id}:{bucket}"

    redis = getattr(request.app.state, "redis", None)
    if redis is not None:
        try:
            count = int(await redis.incr(key))
            if count == 1:
                await redis.expire(key, 65)
            if count > limit_per_min:
                raise HTTPException(
                    status_code=429,
                    detail="rate_limit_exceeded",
                    headers={"Retry-After": str(retry_after)},
                )
            return
        except HTTPException:
            raise
        except Exception as exc:
            log.debug("Redis rate-limit fallback for %s: %s", scope, exc)

    if len(_MEM_RATE_LIMITS) > 2000:
        expired = [k for k, (_, exp) in _MEM_RATE_LIMITS.items() if exp <= now]
        for k in expired:
            _MEM_RATE_LIMITS.pop(k, None)

    count, expires_at = _MEM_RATE_LIMITS.get(key, (0, (bucket + 1) * 60.0 + 5.0))
    if expires_at <= now:
        count = 0
        expires_at = (bucket + 1) * 60.0 + 5.0
    count += 1
    _MEM_RATE_LIMITS[key] = (count, expires_at)

    if count > limit_per_min:
        raise HTTPException(
            status_code=429,
            detail="rate_limit_exceeded",
            headers={"Retry-After": str(retry_after)},
        )
