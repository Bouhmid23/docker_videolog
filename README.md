# Waykoo Infrastructure (`waykoo-infra`)

Infrastructure backend 100 % dédiée à l'application mobile **Waykoo** (Kotlin Multiplatform — salons audio/vidéo WebRTC et suivi GPS multi-véhicules avec bascule hybride **4G/5G ↔ LoRa Mesh**).

## Services déployés (`docker-compose.yml`)

- **`dashboard-api`** (`port 8001`) : API FastAPI Waykoo (`/v1/convoy/*`, authentification rapide `wk1.*` + Firebase, création/accès aux salons par code unique à 6 caractères, synchronisation GPS hors-ligne par lots dédupliqués, alertes SOS et contrôle d'enregistrement).
- **`livekit`** (`ports 7880/tcp, 7881/tcp, 7882/udp`) : Serveur SFU WebRTC audio/vidéo et `DataTracks` temps réel (`topic="telemetry"`).
- **`telemetry-agent`** : Décodeur temps réel du protocole binaire Waykoo `v4` (`26 octets`), relais inter-véhicules LoRa Mesh (`source_participant`) et détection d'alertes Convoi (`SOS_CONVOY`, survitesse `> 110 km/h`, batterie `< 11.5 V`).
- **`mongo-writer`** : Consommateur Redis Streams écrivant par lots les traces GPS et alertes dans MongoDB.
- **`egress` + `egress-webhook` + `minio`** : Cycle de vie temps réel des salons LiveKit et enregistrement vidéo MP4 optionnel.
- **`redis` & `mongo`** : Bus temps réel et persistance MongoDB.

## Démarrage rapide

```powershell
docker compose up -d --build
```

## Exécution des tests

```powershell
cd mongo-writer; .\.venv\Scripts\pytest.exe tests -q
cd ..\telemetry-agent; ..\mongo-writer\.venv\Scripts\pytest.exe tests -q
```

## Guides Mobile KMP (`D:\Projets\waykoo`)

- [Guide d'architecture KMP en 6 étapes](docs/GUIDE_WAYKOO_KMP_ANDROID_STUDIO.md)
- [Prompts Agent Android Studio — Volets 2 & 3](docs/PROMPTS_ANDROID_STUDIO_VOLETS_2_3.md)
