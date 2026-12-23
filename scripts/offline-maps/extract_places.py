#!/usr/bin/env python3
"""
Extrait un index léger `<country>.places.json` depuis un fichier `.osm.pbf` Geofabrik.

Catégories extraites (`k`) conformes au contrat mobile Waykoo :
- "city"    : place=city
- "town"    : place=town
- "village" : place=village | hamlet (nommés)
- "oasis"   : natural=oasis | place=oasis
- "pass"    : mountain_pass=yes | natural=saddle
- "fuel"    : amenity=fuel
- "water"   : amenity=drinking_water | natural=spring
- "repair"  : shop=car_repair

Usage :
  python scripts/offline-maps/extract_places.py --pbf tunisia-latest.osm.pbf --country-id tunisia --country-label Tunisie --output countries/tunisia.places.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import unicodedata

CATEGORY_PRIORITY = {
    "city": 0,
    "town": 1,
    "oasis": 2,
    "pass": 3,
    "village": 4,
    "fuel": 5,
    "water": 6,
    "repair": 7,
}


def classify_osm_tags(tags: dict[str, str]) -> str | None:
    place = tags.get("place", "").strip().lower()
    amenity = tags.get("amenity", "").strip().lower()
    natural = tags.get("natural", "").strip().lower()
    shop = tags.get("shop", "").strip().lower()
    mountain_pass = tags.get("mountain_pass", "").strip().lower()

    if place == "city":
        return "city"
    if place == "town":
        return "town"
    if place == "oasis" or natural == "oasis":
        return "oasis"
    if mountain_pass == "yes" or natural == "saddle":
        return "pass"
    if place in {"village", "hamlet"}:
        return "village"
    if amenity == "fuel":
        return "fuel"
    if amenity == "drinking_water" or natural == "spring":
        return "water"
    if shop == "car_repair":
        return "repair"
    return None


def pick_primary_and_alt_name(tags: dict[str, str], kind: str) -> tuple[str, str]:
    primary = (
        tags.get("name:fr")
        or tags.get("name")
        or tags.get("brand")
        or tags.get("operator")
        or tags.get("name:en")
        or tags.get("name:ar")
        or ""
    ).strip()

    if not primary:
        if kind == "fuel":
            primary = "Station-service"
        elif kind == "water":
            primary = "Point d'eau"
        elif kind == "repair":
            primary = "Garage auto"
        else:
            return "", ""

    alt = (tags.get("name:ar") or "").strip()
    if alt == primary:
        alt = ""
    return primary[:96], alt[:96]


def build_region_label(tags: dict[str, str], country_label: str) -> str:
    local = (
        tags.get("addr:city")
        or tags.get("is_in:state")
        or tags.get("is_in:region")
        or tags.get("addr:state")
        or ""
    ).strip()
    if local and country_label and country_label.lower() not in local.lower():
        return f"{local}, {country_label}"[:96]
    return (local or country_label)[:96]


def _norm_key(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    return decomposed.encode("ascii", "ignore").decode("ascii").lower().strip()


def extract_places_from_pbf(
    pbf_path: Path,
    *,
    country_id: str,
    country_label: str,
    max_entries: int = 25000,
) -> dict:
    try:
        import osmium
    except ImportError as exc:
        raise RuntimeError(
            "Le module Python 'osmium' (pyosmium) est requis pour extraire places.json. "
            "Installez-le via `pip install -r scripts/offline-maps/requirements.txt`."
        ) from exc

    collected: list[dict] = []
    seen: set[tuple[str, str, int, int]] = set()

    def _add_entry(tags_obj, lat: float, lng: float) -> None:
        if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lng <= 180.0):
            return
        tags = {t.k: t.v for t in tags_obj}
        kind = classify_osm_tags(tags)
        if not kind:
            return
        name, alt = pick_primary_and_alt_name(tags, kind)
        if not name:
            return
        dedup_key = (kind, _norm_key(name) or name.lower(), round(lat * 200), round(lng * 200))
        if dedup_key in seen:
            return
        seen.add(dedup_key)

        region = build_region_label(tags, country_label)
        entry: dict = {
            "n": name,
            "k": kind,
            "lat": round(lat, 5),
            "lng": round(lng, 5),
        }
        if alt:
            entry["a"] = alt
        if region:
            entry["r"] = region
        collected.append(entry)

    class _PlacesHandler(osmium.SimpleHandler):
        def node(self, n):
            if not n.tags or not n.location.valid():
                return
            _add_entry(n.tags, n.location.lat, n.location.lon)

        def way(self, w):
            if not w.tags or not w.nodes:
                return
            tags_preview = {t.k: t.v for t in w.tags}
            if not classify_osm_tags(tags_preview):
                return
            lats: list[float] = []
            lngs: list[float] = []
            for nd in w.nodes:
                if nd.location.valid():
                    lats.append(nd.location.lat)
                    lngs.append(nd.location.lon)
            if lats and lngs:
                _add_entry(w.tags, sum(lats) / len(lats), sum(lngs) / len(lngs))

    handler = _PlacesHandler()
    handler.apply_file(str(pbf_path), locations=True)

    collected.sort(key=lambda item: (CATEGORY_PRIORITY.get(item["k"], 99), item["n"].casefold()))
    if len(collected) > max_entries:
        collected = collected[:max_entries]

    return {
        "schemaVersion": 1,
        "countryId": country_id,
        "places": collected,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extrait <country>.places.json depuis un .osm.pbf Geofabrik.")
    parser.add_argument("--pbf", type=Path, required=True, help="Chemin du fichier .osm.pbf")
    parser.add_argument("--country-id", type=str, required=True, help="Identifiant pays (ex: tunisia)")
    parser.add_argument("--country-label", type=str, default="", help="Nom FR du pays (ex: Tunisie)")
    parser.add_argument("--output", type=Path, required=True, help="Fichier JSON de sortie")
    parser.add_argument("--max-entries", type=int, default=25000, help="Nombre max de lieux/POI conservés")
    args = parser.parse_args()

    payload = extract_places_from_pbf(
        args.pbf,
        country_id=args.country_id.strip().lower(),
        country_label=args.country_label.strip(),
        max_entries=args.max_entries,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Places extrait : {args.output} ({len(payload['places'])} entrées)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
