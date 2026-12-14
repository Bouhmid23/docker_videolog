#!/usr/bin/env bash
set -euo pipefail

# Prépare les données OSRM pour la Tunisie (Geofabrik) dans ./osrm-data
# puis permet de lancer : docker compose --profile osrm up -d osrm-tunisia

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA_DIR="${ROOT_DIR}/osrm-data"
OSRM_IMAGE="ghcr.io/project-osrm/osrm-backend:v5.27.1"
PBF_URL="https://download.geofabrik.de/africa/tunisia-latest.osm.pbf"

mkdir -p "${DATA_DIR}"

echo "[1/4] Téléchargement de tunisia-latest.osm.pbf..."
curl -fL "${PBF_URL}" -o "${DATA_DIR}/tunisia-latest.osm.pbf"

echo "[2/4] osrm-extract (profil car.lua)..."
docker run --rm -t -v "${DATA_DIR}:/data" "${OSRM_IMAGE}" \
  osrm-extract -p /opt/car.lua /data/tunisia-latest.osm.pbf

echo "[3/4] osrm-partition..."
docker run --rm -t -v "${DATA_DIR}:/data" "${OSRM_IMAGE}" \
  osrm-partition /data/tunisia-latest.osrm

echo "[4/4] osrm-customize..."
docker run --rm -t -v "${DATA_DIR}:/data" "${OSRM_IMAGE}" \
  osrm-customize /data/tunisia-latest.osrm

echo "OSRM Tunisie prêt dans ${DATA_DIR}."
echo "Configurer ROUTING_OSRM_BASE_URL=http://osrm-tunisia:5000 dans .env puis exécuter :"
echo "  docker compose --profile osrm up -d osrm-tunisia dashboard-api"
