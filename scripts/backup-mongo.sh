#!/usr/bin/env bash
set -euo pipefail

# Sauvegarde compressée de MongoDB Waykoo avec :
# - rétention locale (14 jours par défaut)
# - chiffrement optionnel (age via BACKUP_AGE_RECIPIENT ou gpg via BACKUP_GPG_PASSPHRASE)
# - réplication hors-site optionnelle via rclone (BACKUP_RCLONE_REMOTE, ex. r2:waykoo-backups/mongo)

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
MONGO_CONTAINER="${CONTAINER_PREFIX:-wk}-mongo"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RAW_FILE="${BACKUP_DIR}/waykoo_${MONGO_INITDB_DATABASE}_${STAMP}.archive.gz"
FINAL_FILE="${RAW_FILE}"

docker exec "${MONGO_CONTAINER}" mongodump \
  --username "${MONGO_ROOT_USER}" \
  --password "${MONGO_ROOT_PASSWORD}" \
  --authenticationDatabase admin \
  --db "${MONGO_INITDB_DATABASE}" \
  --archive --gzip > "${RAW_FILE}"
chmod 600 "${RAW_FILE}"

# Chiffrement optionnel avant transfert hors-site
if [[ -n "${BACKUP_AGE_RECIPIENT:-}" ]]; then
  if ! command -v age >/dev/null 2>&1; then
    echo "Erreur : BACKUP_AGE_RECIPIENT est défini mais 'age' n'est pas installé." >&2
    exit 1
  fi
  FINAL_FILE="${RAW_FILE}.age"
  age -r "${BACKUP_AGE_RECIPIENT}" -o "${FINAL_FILE}" "${RAW_FILE}"
  chmod 600 "${FINAL_FILE}"
  rm -f "${RAW_FILE}"
elif [[ -n "${BACKUP_GPG_PASSPHRASE:-}" ]]; then
  if ! command -v gpg >/dev/null 2>&1; then
    echo "Erreur : BACKUP_GPG_PASSPHRASE est défini mais 'gpg' n'est pas installé." >&2
    exit 1
  fi
  FINAL_FILE="${RAW_FILE}.gpg"
  gpg --batch --yes --symmetric --cipher-algo AES256 \
    --passphrase "${BACKUP_GPG_PASSPHRASE}" \
    -o "${FINAL_FILE}" "${RAW_FILE}"
  chmod 600 "${FINAL_FILE}"
  rm -f "${RAW_FILE}"
fi

# Réplication hors-site optionnelle (Cloudflare R2, OVH Object Storage, S3...) via rclone
if [[ -n "${BACKUP_RCLONE_REMOTE:-}" ]]; then
  if ! command -v rclone >/dev/null 2>&1; then
    echo "Erreur : BACKUP_RCLONE_REMOTE est défini mais 'rclone' n'est pas installé." >&2
    exit 1
  fi
  rclone copyto "${FINAL_FILE}" "${BACKUP_RCLONE_REMOTE%/}/$(basename "${FINAL_FILE}")"
  echo "Backup hors-site envoyé : ${BACKUP_RCLONE_REMOTE%/}/$(basename "${FINAL_FILE}")"
fi

# Purge locale des sauvegardes expirées
find "${BACKUP_DIR}" -type f \( -name "*.archive.gz" -o -name "*.archive.gz.age" -o -name "*.archive.gz.gpg" \) -mtime +"${RETENTION_DAYS}" -delete
echo "Backup créé : ${FINAL_FILE}"
