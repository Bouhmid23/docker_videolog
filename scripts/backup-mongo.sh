#!/usr/bin/env bash
set -euo pipefail

# Sauvegarde compressée de MongoDB Waykoo avec rétention locale de 14 jours

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${ROOT_DIR}/backups/mongo"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"

if [[ -f "${ROOT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
  set +a
fi

MONGO_ROOT_USER="${MONGO_ROOT_USER:?MONGO_ROOT_USER requis}"
MONGO_ROOT_PASSWORD="${MONGO_ROOT_PASSWORD:?MONGO_ROOT_PASSWORD requis}"
MONGO_INITDB_DATABASE="${MONGO_INITDB_DATABASE:-videolog}"

mkdir -p "${BACKUP_DIR}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/waykoo_${MONGO_INITDB_DATABASE}_${STAMP}.archive.gz"

MONGO_CONTAINER="${CONTAINER_PREFIX:-vl}-mongo"
docker exec "${MONGO_CONTAINER}" mongodump \
  --username "${MONGO_ROOT_USER}" \
  --password "${MONGO_ROOT_PASSWORD}" \
  --authenticationDatabase admin \
  --db "${MONGO_INITDB_DATABASE}" \
  --archive --gzip > "${OUT_FILE}"

find "${BACKUP_DIR}" -type f -name "*.archive.gz" -mtime +"${RETENTION_DAYS}" -delete
echo "Backup créé : ${OUT_FILE}"
