"""Définition des pays prioritaires Waykoo (Maghreb + Europe) pour la génération PMTiles v3 & places.json."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CountrySpec:
    id: str
    iso_code: str
    region: str  # "maghreb" | "europe" | "other"
    geofabrik_path: str
    names: dict[str, str]
    fallback_bounds: dict[str, float]

    @property
    def geofabrik_url(self) -> str:
        return f"https://download.geofabrik.de/{self.geofabrik_path}"


COUNTRIES: dict[str, CountrySpec] = {
    "tunisia": CountrySpec(
        id="tunisia",
        iso_code="TN",
        region="maghreb",
        geofabrik_path="africa/tunisia-latest.osm.pbf",
        names={
            "fr": "Tunisie",
            "en": "Tunisia",
            "it": "Tunisia",
            "de": "Tunesien",
            "es": "Túnez",
            "ar": "تونس",
        },
        fallback_bounds={"minLat": 30.22, "minLng": 7.52, "maxLat": 37.56, "maxLng": 11.60},
    ),
    "algeria": CountrySpec(
        id="algeria",
        iso_code="DZ",
        region="maghreb",
        geofabrik_path="africa/algeria-latest.osm.pbf",
        names={
            "fr": "Algérie",
            "en": "Algeria",
            "it": "Algeria",
            "de": "Algerien",
            "es": "Argelia",
            "ar": "الجزائر",
        },
        fallback_bounds={"minLat": 18.96, "minLng": -8.67, "maxLat": 37.09, "maxLng": 11.98},
    ),
    "morocco": CountrySpec(
        id="morocco",
        iso_code="MA",
        region="maghreb",
        geofabrik_path="africa/morocco-latest.osm.pbf",
        names={
            "fr": "Maroc",
            "en": "Morocco",
            "it": "Marocco",
            "de": "Marokko",
            "es": "Marruecos",
            "ar": "المغرب",
        },
        fallback_bounds={"minLat": 21.33, "minLng": -17.11, "maxLat": 35.93, "maxLng": -0.99},
    ),
    "libya": CountrySpec(
        id="libya",
        iso_code="LY",
        region="maghreb",
        geofabrik_path="africa/libya-latest.osm.pbf",
        names={
            "fr": "Libye",
            "en": "Libya",
            "it": "Libia",
            "de": "Libyen",
            "es": "Libia",
            "ar": "ليبيا",
        },
        fallback_bounds={"minLat": 19.50, "minLng": 9.39, "maxLat": 33.17, "maxLng": 25.15},
    ),
    "france": CountrySpec(
        id="france",
        iso_code="FR",
        region="europe",
        geofabrik_path="europe/france-latest.osm.pbf",
        names={
            "fr": "France",
            "en": "France",
            "it": "Francia",
            "de": "Frankreich",
            "es": "Francia",
            "ar": "فرنسا",
        },
        fallback_bounds={"minLat": 41.33, "minLng": -5.14, "maxLat": 51.09, "maxLng": 9.56},
    ),
    "italy": CountrySpec(
        id="italy",
        iso_code="IT",
        region="europe",
        geofabrik_path="europe/italy-latest.osm.pbf",
        names={
            "fr": "Italie",
            "en": "Italy",
            "it": "Italia",
            "de": "Italien",
            "es": "Italia",
            "ar": "إيطاليا",
        },
        fallback_bounds={"minLat": 35.49, "minLng": 6.62, "maxLat": 47.09, "maxLng": 18.52},
    ),
    "spain": CountrySpec(
        id="spain",
        iso_code="ES",
        region="europe",
        geofabrik_path="europe/spain-latest.osm.pbf",
        names={
            "fr": "Espagne",
            "en": "Spain",
            "it": "Spagna",
            "de": "Spanien",
            "es": "España",
            "ar": "إسبانيا",
        },
        fallback_bounds={"minLat": 27.64, "minLng": -18.16, "maxLat": 43.79, "maxLng": 4.33},
    ),
    "switzerland": CountrySpec(
        id="switzerland",
        iso_code="CH",
        region="europe",
        geofabrik_path="europe/switzerland-latest.osm.pbf",
        names={
            "fr": "Suisse",
            "en": "Switzerland",
            "it": "Svizzera",
            "de": "Schweiz",
            "es": "Suiza",
            "ar": "سويسرا",
        },
        fallback_bounds={"minLat": 45.82, "minLng": 5.96, "maxLat": 47.81, "maxLng": 10.49},
    ),
}

DEFAULT_PRIORITY_ORDER = [
    "tunisia",
    "algeria",
    "morocco",
    "libya",
    "france",
    "italy",
    "spain",
    "switzerland",
]
