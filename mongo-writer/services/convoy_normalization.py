"""Helpers de normalisation, dates ISO-8601 UTC, checklists, profils pilote et assainissement PII."""
from __future__ import annotations

from datetime import UTC, datetime
import re
from typing import Any
import uuid

from fastapi import HTTPException

from auth_firebase import Account, clean_vehicle_name

ACCESS_CODE_LENGTH = 6
ALLOWED_COHESION_PROFILES = ("urban", "touring", "raid")
DEFAULT_COHESION_PROFILE = "raid"
ALLOWED_SOS_SOURCES = ("manual", "auto_crash", "inactivity")
DELETED_PILOT_LABEL = "Pilote supprimé"

QUICK_PING_PRESETS: dict[str, tuple[str, bool]] = {
    "all_ok": ("Tout va bien, prêt à rouler.", False),
    "pause_5": ("Demande une courte pause (5 min).", False),
    "obstacle_slow": ("Zone cassante / obstacle devant, ralentissez.", True),
    "sand_strap": ("Enlisé dans le sable, besoin d'un coup de sangle.", True),
    "fuel_check": ("Demande un point carburant / autonomie.", False),
    "regroup": ("Regroupons le convoi à vue.", False),
}

DESERT_4X4_CHECKLIST_PRESET: list[dict[str, str]] = [
    {"label": "Plaques de désensablage (x2 min.)", "category": "recovery"},
    {"label": "Sangle kinétique 8T + manilles souples", "category": "recovery"},
    {"label": "Compresseur d'air 12V & manomètre", "category": "mechanics"},
    {"label": "Pelle de désensablage & gants", "category": "recovery"},
    {"label": "Jerrycan d'eau potable (20L / véhicule)", "category": "water_food"},
    {"label": "Jerrycan carburant de réserve (20L)", "category": "mechanics"},
    {"label": "Trousse de premiers secours & couverture survie", "category": "safety"},
    {"label": "Boîtier LoRa Mesh Waykoo / Radio VHF chargée", "category": "navigation"},
]

_TECHNICAL_ID_RE = re.compile(
    r"(?:\b(?:google|apple|guest|firebase|deleted)_[A-Za-z0-9_.-]{3,}\b|\b\d{6}\.[0-9a-f]{16,40}\.\d{4}\b)",
    re.IGNORECASE,
)
_APPLE_RAW_SUB_RE = re.compile(r"^\d{6}\.[0-9a-f]{16,40}\.\d{4}$", re.IGNORECASE)


def normalize_access_code(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return "".join(ch for ch in raw.upper().strip() if ch.isalnum())


def normalize_cohesion_profile(raw: Any, *, strict: bool = False) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return DEFAULT_COHESION_PROFILE
    val = str(raw).strip().lower()
    if val in ALLOWED_COHESION_PROFILES:
        return val
    if strict:
        raise HTTPException(
            status_code=422,
            detail="cohesion_profile invalide (valeurs autorisées : urban, touring, raid).",
        )
    return DEFAULT_COHESION_PROFILE


def normalize_sos_source(raw: Any) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "manual"
    val = str(raw).strip().lower()
    if val in ALLOWED_SOS_SOURCES:
        return val
    raise HTTPException(
        status_code=422,
        detail="source SOS invalide (valeurs autorisées : manual, auto_crash, inactivity).",
    )


def is_technical_identifier(value: str | None) -> bool:
    s = str(value or "").strip()
    if not s:
        return True
    lower = s.lower()
    if "@" in lower:
        return True
    if lower.startswith(("google_", "apple_", "guest_", "firebase_", "deleted_")):
        return True
    if _APPLE_RAW_SUB_RE.match(s):
        return True
    return False


def safe_human_name(raw_name: Any, fallback: str = "Pilote") -> str:
    s = str(raw_name or "").strip()
    if not s or is_technical_identifier(s):
        return fallback
    return s[:64]


def resolve_pilot_human_name(account: Account, room_doc: dict[str, Any]) -> str:
    vmap = room_doc.get("vehicle_map") if isinstance(room_doc.get("vehicle_map"), dict) else {}
    v_entry = vmap.get(account.uid) if isinstance(vmap.get(account.uid), dict) else {}
    for candidate in (v_entry.get("name"), account.display_name):
        name = safe_human_name(candidate, fallback="")
        if name:
            return name
    return "Pilote"


def sanitize_alert_text(text: str, *, uid: str | None = None, replacement: str = "Pilote") -> str:
    cleaned = str(text or "").strip()
    if uid and len(uid) >= 5:
        cleaned = cleaned.replace(uid, replacement)
    cleaned = _TECHNICAL_ID_RE.sub(replacement, cleaned)
    return cleaned[:200]


def to_iso_utc(raw: Any, fallback: datetime | None = None) -> str | None:
    """Convertit un datetime, une chaîne ISO ou un epoch en ISO-8601 UTC uniforme (`...Z`)."""
    dt: datetime | None = None
    if isinstance(raw, datetime):
        dt = raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        ts_val = float(raw)
        if abs(ts_val) > 1e11:
            ts_val /= 1000.0
        try:
            dt = datetime.fromtimestamp(ts_val, UTC)
        except (OSError, OverflowError, ValueError):
            dt = None
    elif isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        try:
            if len(cleaned) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
                dt = datetime.fromisoformat(f"{cleaned}T08:00:00+00:00")
            else:
                dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            dt = dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            dt = None
    if dt is None and fallback is not None:
        dt = fallback if fallback.tzinfo else fallback.replace(tzinfo=UTC)
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sanitize_alert_doc_for_api(raw: dict[str, Any]) -> dict[str, Any]:
    item = dict(raw)
    item.pop("_id", None)
    item.pop("participant_uid", None)
    raw_participant = str(item.get("participant") or "").strip()
    if raw_participant.lower().startswith("deleted_"):
        item["participant"] = DELETED_PILOT_LABEL
    elif is_technical_identifier(raw_participant):
        item["participant"] = "Pilote"
    if isinstance(item.get("message"), str):
        item["message"] = sanitize_alert_text(
            item["message"],
            replacement=item["participant"] or "Pilote",
        )
    if item.get("inserted_at") is not None:
        item["inserted_at"] = to_iso_utc(item.get("inserted_at")) or str(item.get("inserted_at"))
    return item


def extract_access_code(room_doc: dict[str, Any]) -> str:
    code = normalize_access_code(room_doc.get("access_code"))
    if len(code) == ACCESS_CODE_LENGTH:
        return code
    room_name = str(room_doc.get("room_name") or "").strip()
    m = re.match(r"^waykoo-([a-z0-9]{6})-\d+$", room_name, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return code


def ensure_created_at_iso(room_doc: dict[str, Any]) -> str:
    """Garantit une date `created_at` en ISO-8601 UTC toujours renseignée, même pour les anciens documents."""
    iso = to_iso_utc(room_doc.get("created_at"))
    if iso:
        return iso
    room_name = str(room_doc.get("room_name") or "").strip()
    m = re.search(r"-(\d{9,13})$", room_name)
    if m:
        epoch_iso = to_iso_utc(int(m.group(1)))
        if epoch_iso:
            return epoch_iso
    for key in ("start_date", "scheduled_at", "updated_at", "ended_at"):
        candidate = to_iso_utc(room_doc.get(key))
        if candidate:
            return candidate
    return "1970-01-01T00:00:00.000Z"


def is_checklist_item_ready(item: dict[str, Any]) -> bool:
    if bool(item.get("checked")):
        return True
    checked_by = item.get("checked_by")
    if isinstance(checked_by, list):
        return any(isinstance(c, dict) and str(c.get("uid") or "").strip() for c in checked_by)
    return False


def normalize_checklist(raw_checklist: Any, fallback_created_at: str = "") -> list[dict[str, Any]]:
    """Normalise la checklist complète pour garantir tous les champs attendus par le client mobile."""
    if not isinstance(raw_checklist, list):
        return []
    normalized: list[dict[str, Any]] = []
    for idx, raw_item in enumerate(raw_checklist):
        if not isinstance(raw_item, dict):
            continue
        raw_checkers = raw_item.get("checked_by")
        checked_by: list[dict[str, Any]] = []
        if isinstance(raw_checkers, list):
            for checker in raw_checkers:
                if not isinstance(checker, dict):
                    continue
                c_uid = str(checker.get("uid") or "").strip()
                if not c_uid:
                    continue
                checked_by.append(
                    {
                        "uid": c_uid,
                        "name": str(checker.get("name") or c_uid),
                        "photo_url": str(checker.get("photo_url") or "").strip(),
                        "checked_at": to_iso_utc(checker.get("checked_at"))
                        or fallback_created_at
                        or "",
                    }
                )
        is_checked = bool(raw_item.get("checked")) or len(checked_by) > 0
        normalized.append(
            {
                "id": str(raw_item.get("id") or f"chk_{idx}"),
                "label": str(raw_item.get("label") or "").strip(),
                "category": str(raw_item.get("category") or "custom").strip() or "custom",
                "checked": is_checked,
                "checked_by": checked_by,
                "created_by_uid": str(raw_item.get("created_by_uid") or "").strip(),
                "created_by_name": str(raw_item.get("created_by_name") or "").strip(),
                "created_at": to_iso_utc(raw_item.get("created_at"))
                or fallback_created_at
                or "",
            }
        )
    return normalized


def parse_iso_or_date(raw: Any, default_dt: datetime) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        try:
            if len(cleaned) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
                dt = datetime.fromisoformat(f"{cleaned}T08:00:00+00:00")
            else:
                dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return default_dt


def build_initial_checklist(
    raw_items: Any,
    use_default_preset: bool,
    account: Account,
    now_iso: str,
) -> list[dict[str, Any]]:
    source_list: list[dict[str, Any]] = []
    if isinstance(raw_items, list) and raw_items:
        for entry in raw_items[:50]:
            if isinstance(entry, str) and entry.strip():
                source_list.append({"label": entry.strip()[:120], "category": "custom"})
            elif isinstance(entry, dict) and str(entry.get("label") or "").strip():
                source_list.append(
                    {
                        "label": str(entry["label"]).strip()[:120],
                        "category": str(entry.get("category") or "custom").strip()[:32],
                    }
                )
    elif use_default_preset:
        source_list = list(DESERT_4X4_CHECKLIST_PRESET)

    items: list[dict[str, Any]] = []
    for entry in source_list:
        items.append(
            {
                "id": f"chk_{uuid.uuid4().hex[:8]}",
                "label": entry["label"],
                "category": entry.get("category", "custom"),
                "created_by_uid": account.uid,
                "created_by_name": account.display_name,
                "created_at": now_iso,
                "checked": False,
                "checked_by": [],
            }
        )
    return items


def normalize_garage_vehicles(raw_vehicles: Any, primary_vehicle: str = "") -> list[str]:
    result: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        cleaned = clean_vehicle_name(val)
        if not cleaned:
            return
        key = cleaned.casefold()
        if key not in seen and len(result) < 10:
            seen.add(key)
            result.append(cleaned)

    _add(primary_vehicle)
    if isinstance(raw_vehicles, list):
        for entry in raw_vehicles[:20]:
            _add(entry)
    return result


def normalize_language_code(raw_lang: Any, default: str = "fr") -> str:
    if not isinstance(raw_lang, str):
        return default
    cleaned = raw_lang.strip().lower()[:12]
    if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})?", cleaned):
        return cleaned
    return default


def normalize_equipment_packs(raw_packs: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_packs, list):
        return []
    packs: list[dict[str, Any]] = []
    for p_idx, raw_pack in enumerate(raw_packs[:25]):
        if not isinstance(raw_pack, dict):
            continue
        name = str(raw_pack.get("name") or "").strip()[:80]
        if not name:
            continue
        pack_id = str(raw_pack.get("id") or f"pack_{p_idx + 1}").strip()[:48]
        theme = str(raw_pack.get("theme") or "custom").strip()[:32] or "custom"
        raw_items = raw_pack.get("items") if isinstance(raw_pack.get("items"), list) else []
        items: list[dict[str, Any]] = []
        for i_idx, raw_it in enumerate(raw_items[:60]):
            if isinstance(raw_it, str) and raw_it.strip():
                items.append(
                    {
                        "id": f"item_{i_idx + 1}",
                        "label": raw_it.strip()[:120],
                        "category": "custom",
                        "checked": False,
                    }
                )
            elif isinstance(raw_it, dict) and str(raw_it.get("label") or "").strip():
                items.append(
                    {
                        "id": str(raw_it.get("id") or f"item_{i_idx + 1}").strip()[:48],
                        "label": str(raw_it["label"]).strip()[:120],
                        "category": str(raw_it.get("category") or "custom").strip()[:32] or "custom",
                        "checked": bool(raw_it.get("checked", False)),
                    }
                )
        packs.append({"id": pack_id, "name": name, "theme": theme, "items": items})
    return packs
