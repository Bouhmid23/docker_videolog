#!/usr/bin/env python3
"""
Pipeline reproductible de génération et publication des packs cartes hors-ligne Waykoo (PMTiles v3).

Étapes :
1. Télécharge les extraits Geofabrik OSM (.osm.pbf) pour les pays demandés.
2. Génère `<country>.pmtiles` (OpenMapTiles, PMTiles v3, zooms 0..14) via Docker Planetiler.
3. Valide strictement l'en-tête binaire PMTiles v3 (magic, v3, tileType=1 MVT, bbox, zooms, SHA-256).
4. Extrait `<country>.places.json` (villes, villages, oasis, cols, carburant, eau, garages).
5. Construit le pack de base `v1/base/` (styles liberty/bright/dark, sprites, glyphs Noto Sans Latin+Arabe) + `manifest.json`.
6. Génère `v1/catalog.json` conforme au contrat mobile Waykoo.
7. Optionnel (`--upload-r2`) : publie le tout sur Cloudflare R2 / S3 avec les en-têtes HTTP exacts
   (`ContentEncoding="identity"` sur `.pmtiles`, `CacheControl="public, max-age=2592000, immutable"`).

Exemples :
  # Génération locale / VPS pour Tunisie + Algérie + Maroc
  python scripts/offline-maps/build_and_publish.py \\
    --countries tunisia,algeria,morocco \\
    --public-base-url https://maps.waykoo.app \\
    --output-dir /opt/waykoo/offline-maps-data

  # Génération + publication vers Cloudflare R2
  python scripts/offline-maps/build_and_publish.py \\
    --countries tunisia,algeria,morocco,libya,france,italy,spain,switzerland \\
    --public-base-url https://maps.waykoo.app \\
    --output-dir ./offline-maps-dist \\
    --upload-r2
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import mimetypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request

from build_base_pack import build_base_pack
from countries_config import COUNTRIES, DEFAULT_PRIORITY_ORDER, CountrySpec
from extract_places import extract_places_from_pbf
from pmtiles_inspector import compute_file_sha256, inspect_pmtiles_v3

PLANETILER_IMAGE = os.environ.get("PLANETILER_IMAGE", "ghcr.io/onthegomap/planetiler:latest")


def download_file(url: str, dest: Path, *, force: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0 and not force:
        print(f"[CACHE] Déjà téléchargé : {dest.name} ({dest.stat().st_size / 1024 / 1024:.1f} Mo)")
        return dest
    print(f"[DL] Téléchargement : {url} -> {dest}")
    tmp_dest = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "WaykooOfflineMapsBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp_dest.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)
    tmp_dest.replace(dest)
    print(f"[DL] OK : {dest.name} ({dest.stat().st_size / 1024 / 1024:.1f} Mo)")
    return dest


def run_planetiler(
    *,
    pbf_path: Path,
    pmtiles_out: Path,
    work_dir: Path,
    max_zoom: int = 14,
    java_xmx: str = "4g",
) -> None:
    """Lance Planetiler via Docker pour produire un fichier PMTiles v3 OpenMapTiles."""
    pmtiles_out.parent.mkdir(parents=True, exist_ok=True)
    sources_dir = work_dir / "planetiler-sources"
    sources_dir.mkdir(parents=True, exist_ok=True)

    # Copier ou lier le .osm.pbf dans sources_dir pour un montage unique propre
    staged_pbf = sources_dir / pbf_path.name
    if staged_pbf.resolve() != pbf_path.resolve():
        shutil.copy2(pbf_path, staged_pbf)

    out_rel_name = pmtiles_out.name
    out_dir = pmtiles_out.parent.resolve()

    cmd = [
        "docker",
        "run",
        "--rm",
        "-e",
        f"JAVA_TOOL_OPTIONS=-Xmx{java_xmx}",
        "-v",
        f"{sources_dir.resolve()}:/data/sources",
        "-v",
        f"{out_dir}:/data/out",
        PLANETILER_IMAGE,
        f"--osm-path=/data/sources/{pbf_path.name}",
        f"--output=/data/out/{out_rel_name}",
        "--download",
        "--download-dir=/data/sources",
        f"--maxzoom={max_zoom}",
        "--force",
    ]
    print(f"[PLANETILER] {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def guess_content_type(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".pmtiles"):
        return "application/vnd.pmtiles"
    if name.endswith(".json"):
        return "application/json; charset=utf-8"
    if name.endswith(".pbf"):
        return "application/x-protobuf"
    if name.endswith(".png"):
        return "image/png"
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def upload_directory_to_r2(dist_root: Path) -> None:
    """Publie l'arborescence `v1/` vers Cloudflare R2 / S3 avec les en-têtes HTTP exacts."""
    import boto3
    from botocore.config import Config

    endpoint = os.environ["OFFLINE_MAPS_R2_ENDPOINT"].strip()
    bucket = os.environ["OFFLINE_MAPS_R2_BUCKET"].strip()
    access_key = os.environ["OFFLINE_MAPS_R2_ACCESS_KEY_ID"].strip()
    secret_key = os.environ["OFFLINE_MAPS_R2_SECRET_ACCESS_KEY"].strip()
    region = os.environ.get("OFFLINE_MAPS_R2_REGION", "auto").strip()

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(signature_version="s3v4"),
    )

    v1_dir = dist_root / "v1"
    all_files = sorted(p for p in v1_dir.rglob("*") if p.is_file())
    # Publier catalog.json et manifest.json EN DERNIER pour une bascule atomique côté clients
    tail_names = {"manifest.json", "catalog.json"}
    assets = [p for p in all_files if p.name not in tail_names]
    manifests = [p for p in all_files if p.name in tail_names]

    for file_path in (*assets, *manifests):
        key = file_path.relative_to(dist_root).as_posix()
        content_type = guess_content_type(file_path)
        is_mutable_index = file_path.name in {"catalog.json", "manifest.json"}
        cache_control = (
            "public, max-age=3600"
            if is_mutable_index
            else "public, max-age=2592000, immutable"
        )
        extra_args: dict[str, str] = {
            "ContentType": content_type,
            "CacheControl": cache_control,
        }
        # CRITIQUE : ne jamais compresser HTTP les .pmtiles (reprise par Range bytes obligatoire)
        if file_path.suffix.lower() == ".pmtiles":
            extra_args["ContentEncoding"] = "identity"

        print(f"[R2] PUT s3://{bucket}/{key} ({file_path.stat().st_size} B, {cache_control})")
        s3.upload_file(str(file_path), bucket, key, ExtraArgs=extra_args)


def build_catalog_document(
    *,
    v1_dir: Path,
    public_base_url: str,
    version: str,
    country_specs: list[CountrySpec],
    base_pack_meta: dict,
    world_pmtiles_path: Path | None = None,
) -> dict:
    clean_base = public_base_url.rstrip("/")
    countries_entries: list[dict] = []

    for spec in country_specs:
        pmtiles_path = v1_dir / "countries" / f"{spec.id}.pmtiles"
        places_path = v1_dir / "countries" / f"{spec.id}.places.json"
        if not pmtiles_path.is_file() or not places_path.is_file():
            print(f"[SKIP] Pack incomplet pour {spec.id} (manque .pmtiles ou .places.json)")
            continue

        pm_info = inspect_pmtiles_v3(pmtiles_path, require_mvt=True)
        places_size = places_path.stat().st_size
        places_sha = compute_file_sha256(places_path)

        countries_entries.append(
            {
                "id": spec.id,
                "isoCode": spec.iso_code,
                "region": spec.region,
                "names": spec.names,
                "version": version,
                "pmtilesUrl": f"{clean_base}/v1/countries/{spec.id}.pmtiles",
                "pmtilesSizeBytes": pm_info.size_bytes,
                "pmtilesSha256": pm_info.sha256,
                "placesUrl": f"{clean_base}/v1/countries/{spec.id}.places.json",
                "placesSizeBytes": places_size,
                "placesSha256": places_sha,
                "bounds": pm_info.bounds,
                "minZoom": pm_info.min_zoom,
                "maxZoom": pm_info.max_zoom,
            }
        )

    catalog: dict = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "basePack": base_pack_meta,
    }

    if world_pmtiles_path is not None and world_pmtiles_path.is_file():
        world_info = inspect_pmtiles_v3(world_pmtiles_path, require_mvt=True)
        catalog["worldBasemap"] = {
            "version": version,
            "url": f"{clean_base}/v1/world/{world_pmtiles_path.name}",
            "sizeBytes": world_info.size_bytes,
            "sha256": world_info.sha256,
        }

    catalog["countries"] = countries_entries
    return catalog


def main() -> int:
    parser = argparse.ArgumentParser(description="Génère et publie les cartes hors-ligne PMTiles v3 Waykoo.")
    parser.add_argument(
        "--countries",
        type=str,
        default="tunisia",
        help="Liste de pays séparés par des virgules (ou 'all'). Ex: tunisia,algeria,morocco",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=datetime.now(UTC).strftime("%Y.%m"),
        help="Version des packs (ex: 2026.12)",
    )
    parser.add_argument(
        "--public-base-url",
        type=str,
        default=os.environ.get("OFFLINE_MAPS_PUBLIC_BASE_URL", "https://maps.waykoo.app"),
        help="Domaine public statique (ex: https://maps.waykoo.app)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("./offline-maps-dist"),
        help="Dossier racine où sera générée l'arborescence v1/",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path("./offline-maps-work"),
        help="Dossier de travail temporaire pour Geofabrik .osm.pbf et caches Planetiler",
    )
    parser.add_argument("--max-zoom", type=int, default=14, help="Zoom maximal OpenMapTiles (défaut: 14)")
    parser.add_argument("--java-xmx", type=str, default="4g", help="Mémoire JVM Planetiler (ex: 2g, 4g, 8g)")
    parser.add_argument("--force-download", action="store_true", help="Re-télécharge les extraits Geofabrik")
    parser.add_argument("--skip-planetiler", action="store_true", help="Réutilise les .pmtiles déjà présents")
    parser.add_argument("--skip-places", action="store_true", help="Réutilise les .places.json déjà présents")
    parser.add_argument("--skip-base", action="store_true", help="Réutilise v1/base/manifest.json déjà présent")
    parser.add_argument("--upload-r2", action="store_true", help="Publie v1/ vers Cloudflare R2 / S3")
    args = parser.parse_args()

    raw_countries = args.countries.strip().lower()
    if raw_countries == "all":
        selected_ids = list(DEFAULT_PRIORITY_ORDER)
    else:
        selected_ids = [c.strip().lower() for c in raw_countries.split(",") if c.strip()]

    specs: list[CountrySpec] = []
    for cid in selected_ids:
        if cid not in COUNTRIES:
            print(f"[ERROR] Pays inconnu '{cid}'. Disponibles : {', '.join(DEFAULT_PRIORITY_ORDER)}", file=sys.stderr)
            return 2
        specs.append(COUNTRIES[cid])

    clean_base = args.public_base_url.strip().rstrip("/")
    v1_dir = args.output_dir / "v1"
    (v1_dir / "countries").mkdir(parents=True, exist_ok=True)
    args.work_dir.mkdir(parents=True, exist_ok=True)

    # 1. Pack de base (styles, sprites, glyphs Latin + Arabe)
    base_dir = v1_dir / "base"
    manifest_path = base_dir / "manifest.json"
    if args.skip_base and manifest_path.is_file():
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        total_base_size = sum(int(f.get("sizeBytes") or 0) for f in manifest_data.get("files") or [])
        base_pack_meta = {
            "version": str(manifest_data.get("version") or args.version),
            "manifestUrl": f"{clean_base}/v1/base/manifest.json",
            "totalSizeBytes": total_base_size,
        }
    else:
        base_pack_meta = build_base_pack(
            base_dir,
            public_base_url=f"{clean_base}/v1/base",
            version=args.version,
        )

    # 2. Pays demandés : Geofabrik -> Planetiler PMTiles v3 -> places.json
    for spec in specs:
        pbf_dest = args.work_dir / "geofabrik" / f"{spec.id}-latest.osm.pbf"
        pmtiles_out = v1_dir / "countries" / f"{spec.id}.pmtiles"
        places_out = v1_dir / "countries" / f"{spec.id}.places.json"

        need_pbf = (not args.skip_planetiler) or (not args.skip_places)
        if need_pbf:
            download_file(spec.geofabrik_url, pbf_dest, force=args.force_download)

        if not args.skip_planetiler:
            run_planetiler(
                pbf_path=pbf_dest,
                pmtiles_out=pmtiles_out,
                work_dir=args.work_dir,
                max_zoom=args.max_zoom,
                java_xmx=args.java_xmx,
            )

        if not args.skip_places:
            places_payload = extract_places_from_pbf(
                pbf_dest,
                country_id=spec.id,
                country_label=spec.names.get("fr", spec.id.capitalize()),
            )
            places_out.write_text(
                json.dumps(places_payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            print(f"[PLACES] {places_out.name} : {len(places_payload['places'])} lieux/POI")

    # 3. Construire v1/catalog.json en incluant tous les pays présents dans v1/countries/
    present_specs = [
        COUNTRIES[cid]
        for cid in DEFAULT_PRIORITY_ORDER
        if (v1_dir / "countries" / f"{cid}.pmtiles").is_file()
        and (v1_dir / "countries" / f"{cid}.places.json").is_file()
    ]
    world_path = v1_dir / "world" / "world-z0-z5.pmtiles"
    catalog = build_catalog_document(
        v1_dir=v1_dir,
        public_base_url=clean_base,
        version=args.version,
        country_specs=present_specs,
        base_pack_meta=base_pack_meta,
        world_pmtiles_path=world_path if world_path.is_file() else None,
    )

    catalog_path = v1_dir / "catalog.json"
    catalog_path.write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[CATALOG] Écrit : {catalog_path} ({len(catalog['countries'])} pays)")

    if args.upload_r2:
        upload_directory_to_r2(args.output_dir)
        print("[R2] Publication terminée avec succès.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
