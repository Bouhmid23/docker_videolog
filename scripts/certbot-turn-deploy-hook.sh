#!/usr/bin/env bash
set -euo pipefail

# Hook de déploiement Certbot pour recharger le certificat TLS TURN de wk-livekit
# sans jamais toucher aux conteneurs VideoLog (vl-*).
#
# Installation sur la VPS :
#   sudo cp /opt/waykoo/scripts/certbot-turn-deploy-hook.sh /etc/letsencrypt/renewal-hooks/deploy/reload-waykoo-turn.sh
#   sudo chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-waykoo-turn.sh
#
# Test à blanc :
#   sudo RENEWED_DOMAINS="turn.waykoo.app" /etc/letsencrypt/renewal-hooks/deploy/reload-waykoo-turn.sh

RENEWED="${RENEWED_DOMAINS:-}"
LIVEKIT_CONTAINER="${WAYKOO_LIVEKIT_CONTAINER:-wk-livekit}"

if [[ " ${RENEWED} " == *" turn.waykoo.app "* ]] || [[ -z "${RENEWED}" ]]; then
  if docker ps --format '{{.Names}}' | grep -qx "${LIVEKIT_CONTAINER}"; then
    echo "[waykoo-turn-hook] Certificat turn.waykoo.app renouvelé — redémarrage de ${LIVEKIT_CONTAINER}..."
    docker restart "${LIVEKIT_CONTAINER}" >/dev/null
    echo "[waykoo-turn-hook] ${LIVEKIT_CONTAINER} redémarré avec succès."
  else
    echo "[waykoo-turn-hook] Conteneur ${LIVEKIT_CONTAINER} non actif, aucune action."
  fi
fi
