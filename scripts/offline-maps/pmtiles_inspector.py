"""Lecteur & validateur binaire strict d'en-tête PMTiles v3 (127 octets) + SHA-256 en streaming."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct

PMTILES_MAGIC = b"PMTiles"
PMTILES_V3_HEADER_SIZE = 127
TILE_TYPE_MVT = 1


@dataclass(frozen=True)
class PMTilesHeaderInfo:
    spec_version: int
    tile_type: int
    min_zoom: int
    max_zoom: int
    min_lng: float
    min_lat: float
    max_lng: float
    max_lat: float
    size_bytes: int
    sha256: str

    @property
    def bounds(self) -> dict[str, float]:
        return {
            "minLat": round(self.min_lat, 4),
            "minLng": round(self.min_lng, 4),
            "maxLat": round(self.max_lat, 4),
            "maxLng": round(self.max_lng, 4),
        }


def compute_file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Calcule l'empreinte SHA-256 hexadécimale minuscule (64 car.) en streaming."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest().lower()


def inspect_pmtiles_v3(path: Path, *, require_mvt: bool = True) -> PMTilesHeaderInfo:
    """Lit et valide l'en-tête binaire PMTiles v3 (127 octets, little-endian)."""
    size_bytes = path.stat().st_size
    if size_bytes < PMTILES_V3_HEADER_SIZE:
        raise ValueError(f"{path.name}: fichier trop petit ({size_bytes} octets < 127)")

    with path.open("rb") as fh:
        header = fh.read(PMTILES_V3_HEADER_SIZE)

    if header[:7] != PMTILES_MAGIC:
        raise ValueError(f"{path.name}: magic PMTiles invalide ({header[:7]!r})")

    spec_version = header[7]
    if spec_version != 3:
        raise ValueError(f"{path.name}: version PMTiles {spec_version} non supportée (v3 requise)")

    tile_type = header[99]
    if require_mvt and tile_type != TILE_TYPE_MVT:
        raise ValueError(f"{path.name}: tileType={tile_type} (attendu 1 = MVT vectoriel)")

    min_zoom = int(header[100])
    max_zoom = int(header[101])
    min_lon_e7, min_lat_e7, max_lon_e7, max_lat_e7 = struct.unpack_from("<4i", header, 102)

    min_lng = min_lon_e7 / 1e7
    min_lat = min_lat_e7 / 1e7
    max_lng = max_lon_e7 / 1e7
    max_lat = max_lat_e7 / 1e7

    if not (-90.0 <= min_lat <= max_lat <= 90.0) or not (-180.0 <= min_lng <= max_lng <= 180.0):
        raise ValueError(
            f"{path.name}: bbox hors bornes ({min_lat}, {min_lng}, {max_lat}, {max_lng})"
        )

    sha256 = compute_file_sha256(path)
    return PMTilesHeaderInfo(
        spec_version=spec_version,
        tile_type=tile_type,
        min_zoom=min_zoom,
        max_zoom=max_zoom,
        min_lng=min_lng,
        min_lat=min_lat,
        max_lng=max_lng,
        max_lat=max_lat,
        size_bytes=size_bytes,
        sha256=sha256,
    )
