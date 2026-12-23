#!/usr/bin/env bash
set -euo pipefail

# Vérification complète du déploiement Cartes Hors-Ligne PMTiles v3 Waykoo
# Usage :
#   ./scripts/offline-maps/verify_deployment.sh https://api.waykoo.app/v1/offline-maps/catalog.json

CATALOG_URL="${1:-https://api.waykoo.app/v1/offline-maps/catalog.json}"
echo "=== 1. Vérification du catalogue : ${CATALOG_URL} ==="
CATALOG_JSON="$(curl -fsSL "${CATALOG_URL}")"

python3 - "${CATALOG_JSON}" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
assert data.get("schemaVersion") == 1, "schemaVersion != 1"
assert data.get("basePack", {}).get("manifestUrl"), "basePack.manifestUrl manquant"
countries = data.get("countries") or []
assert len(countries) >= 1, "aucun pays dans catalog.json"
print(f"OK catalog.json : schemaVersion=1, {len(countries)} pays ({', '.join(c['id'] for c in countries)})")
PY

MANIFEST_URL="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["basePack"]["manifestUrl"])' "${CATALOG_JSON}")"
FIRST_PMTILES_URL="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["countries"][0]["pmtilesUrl"])' "${CATALOG_JSON}")"
FIRST_PLACES_URL="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["countries"][0]["placesUrl"])' "${CATALOG_JSON}")"

echo ""
echo "=== 2. Vérification HEAD PMTiles : ${FIRST_PMTILES_URL} ==="
HEAD_OUT="$(curl -fsSI "${FIRST_PMTILES_URL}")"
echo "${HEAD_OUT}"
echo "${HEAD_OUT}" | grep -qi "accept-ranges: bytes" || { echo "ERREUR: Accept-Ranges: bytes manquant"; exit 1; }
echo "${HEAD_OUT}" | grep -qi "content-length:" || { echo "ERREUR: Content-Length manquant"; exit 1; }
if echo "${HEAD_OUT}" | grep -qiE "content-encoding:\s*(gzip|br|deflate)"; then
  echo "ERREUR: Content-Encoding compressé détecté sur .pmtiles (interdit pour Range bytes)"
  exit 1
fi
echo "OK HEAD .pmtiles (Accept-Ranges: bytes, pas de gzip)"

echo ""
echo "=== 3. Vérification Range 0-126 (206 Partial Content + magic PMTiles v3) ==="
TMP_HDR="$(mktemp)"
trap 'rm -f "${TMP_HDR}"' EXIT
STATUS_CODE="$(curl -sS -H "Range: bytes=0-126" -o "${TMP_HDR}" -w "%{http_code}" "${FIRST_PMTILES_URL}")"
if [[ "${STATUS_CODE}" != "206" ]]; then
  echo "ERREUR: HTTP ${STATUS_CODE} attendu 206 Partial Content"
  exit 1
fi
python3 - "${TMP_HDR}" <<'PY'
from pathlib import Path
import sys
hdr = Path(sys.argv[1]).read_bytes()
assert len(hdr) == 127, f"len={len(hdr)} != 127"
assert hdr[:7] == b"PMTiles", f"magic invalide: {hdr[:7]!r}"
assert hdr[7] == 3, f"spec_version={hdr[7]} != 3"
assert hdr[99] == 1, f"tileType={hdr[99]} != 1 (MVT)"
print(f"OK PMTiles v3 header (magic=PMTiles, v={hdr[7]}, tileType={hdr[99]}, z={hdr[100]}..{hdr[101]})")
PY

echo ""
echo "=== 4. Vérification Pack de Base : ${MANIFEST_URL} ==="
MANIFEST_JSON="$(curl -fsSL "${MANIFEST_URL}")"
python3 - "${MANIFEST_JSON}" <<'PY'
import hashlib, json, sys, urllib.request
manifest = json.loads(sys.argv[1])
files = {f["relativePath"]: f for f in manifest.get("files") or []}
required = [
    "styles/liberty_template.json",
    "styles/bright_template.json",
    "styles/dark_template.json",
    "glyphs/Noto Sans Regular/0-255.pbf",
]
for rel in required:
    assert rel in files, f"Fichier obligatoire absent du manifest : {rel}"
    entry = files[rel]
    with urllib.request.urlopen(entry["url"], timeout=20) as resp:
        assert resp.status == 200, f"HTTP {resp.status} pour {entry['url']}"
        body = resp.read()
    sha = hashlib.sha256(body).hexdigest().lower()
    assert sha == entry["sha256"], f"SHA-256 mismatch sur {rel}: {sha} != {entry['sha256']}"
    print(f"OK {rel} ({len(body)} B, sha256 validé)")
PY

echo ""
echo "=== 5. Vérification Places JSON : ${FIRST_PLACES_URL} ==="
PLACES_JSON="$(curl -fsSL "${FIRST_PLACES_URL}")"
python3 - "${PLACES_JSON}" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
assert d.get("schemaVersion") == 1 and isinstance(d.get("places"), list), "Schéma places.json invalide"
print(f"OK places.json : {len(d['places'])} lieux/POI")
PY

echo ""
echo "TOUTES LES VÉRIFICATIONS OFFLINE MAPS ONT RÉUSSI."
