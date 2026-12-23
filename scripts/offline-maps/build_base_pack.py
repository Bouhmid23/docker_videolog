#!/usr/bin/env python3
"""
Construit le pack de base hors-ligne (`base/`) et son manifest (`base/manifest.json`) :
- Styles OpenFreeMap (liberty, bright, dark) -> styles/{liberty,bright,dark}_template.json
- Sprites associés (@1x et @2x .json/.png) -> sprites/{style}[@2x].{json,png}
- Polices SDF PBF Noto Sans {Regular,Bold,Italic} couvrant Latin + Accents + Arabe :
  0-255, 256-511, 1536-1791, 8192-8447, 64256-64511, 65024-65279, 65280-65535
- Manifest `base/manifest.json` avec relativePath littéral (espaces conservés) et url encodée (%20).

Usage :
  python scripts/offline-maps/build_base_pack.py --output-dir ./offline-maps-dist/v1/base --public-base-url https://maps.waykoo.app/v1/base --version 2026.12
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import sys
import urllib.parse
import urllib.request

from pmtiles_inspector import compute_file_sha256

OPENFREEMAP_BASE = "https://tiles.openfreemap.org"
STYLE_NAMES = ("liberty", "bright", "dark")
FONT_FAMILIES = ("Noto Sans Regular", "Noto Sans Bold", "Noto Sans Italic")
GLYPH_RANGES = (
    "0-255",
    "256-511",
    "1536-1791",
    "8192-8447",
    "64256-64511",
    "65024-65279",
    "65280-65535",
)
REQUIRED_MARKER_GLYPH = "glyphs/Noto Sans Regular/0-255.pbf"


def _download_bytes(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "WaykooOfflineMapsBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _encode_relative_url(public_base_url: str, relative_path: str) -> str:
    clean_base = public_base_url.rstrip("/")
    encoded_segments = "/".join(urllib.parse.quote(seg, safe="") for seg in relative_path.split("/"))
    return f"{clean_base}/{encoded_segments}"


def _write_file(base_dir: Path, relative_path: str, content: bytes) -> Path:
    dest = base_dir / Path(*relative_path.split("/"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return dest


def build_base_pack(
    output_dir: Path,
    *,
    public_base_url: str,
    version: str,
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    files_written: list[str] = []
    fonts_url_template = f"{OPENFREEMAP_BASE}/fonts/{{fontstack}}/{{range}}.pbf"

    # 1. Styles OpenFreeMap (liberty, bright, dark) + leurs sprites
    for style_name in STYLE_NAMES:
        style_url = f"{OPENFREEMAP_BASE}/styles/{style_name}"
        raw_style = _download_bytes(style_url)
        style_json = json.loads(raw_style.decode("utf-8"))

        rel_style = f"styles/{style_name}_template.json"
        _write_file(
            output_dir,
            rel_style,
            json.dumps(style_json, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        )
        files_written.append(rel_style)

        # Récupérer le template de glyphs officiel si renseigné par le style
        glyphs_tpl = style_json.get("glyphs")
        if isinstance(glyphs_tpl, str) and "{fontstack}" in glyphs_tpl and "{range}" in glyphs_tpl:
            fonts_url_template = glyphs_tpl

        # Télécharger les sprites (@1x et @2x) si référencés par le style
        sprite_ref = style_json.get("sprite")
        sprite_base_url = None
        if isinstance(sprite_ref, str) and sprite_ref.startswith("http"):
            sprite_base_url = sprite_ref.rstrip("/")
        elif isinstance(sprite_ref, list) and sprite_ref:
            first_url = sprite_ref[0].get("url") if isinstance(sprite_ref[0], dict) else None
            if isinstance(first_url, str) and first_url.startswith("http"):
                sprite_base_url = first_url.rstrip("/")

        if sprite_base_url:
            for suffix in (".json", ".png", "@2x.json", "@2x.png"):
                try:
                    data = _download_bytes(f"{sprite_base_url}{suffix}")
                    rel_sprite = f"sprites/{style_name}{suffix}"
                    _write_file(output_dir, rel_sprite, data)
                    files_written.append(rel_sprite)
                except Exception as exc:
                    print(f"[WARN] Sprite optionnel ignoré ({style_name}{suffix}): {exc}", file=sys.stderr)

    # 2. Polices SDF PBF (Noto Sans Regular/Bold/Italic — Latin + Accents + Arabe)
    for family in FONT_FAMILIES:
        encoded_family = urllib.parse.quote(family, safe="")
        for rng in GLYPH_RANGES:
            glyph_url = fonts_url_template.replace("{fontstack}", encoded_family).replace("{range}", rng)
            rel_glyph = f"glyphs/{family}/{rng}.pbf"
            try:
                glyph_bytes = _download_bytes(glyph_url)
                _write_file(output_dir, rel_glyph, glyph_bytes)
                files_written.append(rel_glyph)
            except Exception as exc:
                if rel_glyph == REQUIRED_MARKER_GLYPH:
                    raise RuntimeError(f"Glyph obligatoire introuvable ({glyph_url}): {exc}") from exc
                print(f"[WARN] Glyph ignoré ({rel_glyph}): {exc}", file=sys.stderr)

    if REQUIRED_MARKER_GLYPH not in files_written:
        raise RuntimeError(f"Le marqueur obligatoire '{REQUIRED_MARKER_GLYPH}' est absent du pack de base.")

    # 3. Génération du manifest.json avec tailles exactes et SHA-256
    manifest_files: list[dict] = []
    total_size_bytes = 0
    for rel_path in sorted(dict.fromkeys(files_written)):
        file_path = output_dir / Path(*rel_path.split("/"))
        size_bytes = file_path.stat().st_size
        total_size_bytes += size_bytes
        manifest_files.append(
            {
                "relativePath": rel_path,
                "url": _encode_relative_url(public_base_url, rel_path),
                "sizeBytes": size_bytes,
                "sha256": compute_file_sha256(file_path),
            }
        )

    manifest = {
        "version": version,
        "files": manifest_files,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"Base pack prêt : {manifest_path} "
        f"({len(manifest_files)} fichiers, {total_size_bytes / 1024 / 1024:.2f} Mo)"
    )
    return {
        "version": version,
        "manifestUrl": f"{public_base_url.rstrip('/')}/manifest.json",
        "totalSizeBytes": total_size_bytes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Construit le pack de base hors-ligne Waykoo (styles, sprites, glyphs).")
    parser.add_argument("--output-dir", type=Path, required=True, help="Dossier cible (ex: ./offline-maps-dist/v1/base)")
    parser.add_argument("--public-base-url", type=str, required=True, help="URL publique du dossier base (ex: https://maps.waykoo.app/v1/base)")
    parser.add_argument("--version", type=str, default=datetime.now(UTC).strftime("%Y.%m"), help="Version du pack (ex: 2026.12)")
    args = parser.parse_args()

    build_base_pack(args.output_dir, public_base_url=args.public_base_url, version=args.version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
