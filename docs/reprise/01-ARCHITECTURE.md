# Architecture

## Vue d'ensemble
```
Mobile Flutter ─┐                       ┌─ LiveKit (visio, DataTracks)
Portail web ────┼─► nginx (HTTPS) ─────►├─ dashboard-api (FastAPI, port 8000)
Page live web ──┘                       ├─ backoffice (nginx, fichiers statiques)
                                        └─ MinIO (enregistrements, liens signés)

LiveKit ─► telemetry-agent ─► Redis Streams ─► mongo-writer ─► MongoDB
LiveKit ─► egress ─► MinIO ; webhooks LiveKit ─► egress-webhook et dashboard-api
dashboard-api ─► Redis (file Arq) ─► worker (finalisation de session, métriques)
```

## Services (docker-compose.yml)
| Conteneur | Rôle | Image / code |
|---|---|---|
| `vl-caddy` (profil `proxy`) | **non utilisé en production** (nginx hôte à la place) | `caddy/Caddyfile` |
| `vl-livekit` | serveur visio (signalisation 7880 via nginx, média 7881/tcp 7882/udp publics) | `livekit/livekit-server:v1.7.2` |
| `vl-redis` | file de tâches, streams de télémétrie et de pose, limites de débit | `redis:7.2` |
| `vl-mongo` | base de données | `mongo:7.0` |
| `vl-minio`, `vl-minio-init` | stockage des enregistrements (version Community épinglée, construite depuis les sources) | `minio-server/`, `minio-init/` |
| `vl-egress`, `vl-egress-webhook`, `egress-ctl` | enregistrement vidéo LiveKit, réaction aux webhooks | `egress/` |
| `vl-telemetry-agent` | se connecte aux rooms LiveKit, lit les DataTracks `telemetry` et `posture`, publie dans Redis | `telemetry-agent/agent.py` |
| `vl-mongo-writer` | consomme les streams Redis et écrit en lot dans MongoDB | `mongo-writer/writer.py` |
| `vl-dashboard-api` | API principale (FastAPI) | `mongo-writer/api.py`, `routers/` |
| `vl-worker` | tâches asynchrones Arq (même image que l'API) | `mongo-writer/worker/main.py` |
| `vl-backoffice` | portail React servi par nginx | `backoffice/` |
| `dashboard` (profil `legacy`) | ancien tableau de bord, protégé par Basic Auth, non utilisé | — |

`mongo-writer/` contient donc trois programmes : l'API (`api.py`), le writer (`writer.py`) et le worker (`worker/main.py`).

## Frontal HTTPS : nginx sur l'hôte en production (et non Caddy)
Le dépôt contient un `caddy/Caddyfile` (profil `proxy`) prévu à l'origine, **mais la production utilise nginx installé directement sur le VPS**, avec certificats Let's Encrypt gérés par Certbot. Les sites sont dans `/etc/nginx/sites-enabled/` (hors dépôt, à sauvegarder) :

| Nom de domaine | Destination |
|---|---|
| `portal.videolog.app` | portail : `/` vers `127.0.0.1:3002` (conteneur `backoffice`), `/api/` vers l'API `127.0.0.1:8001` (préfixe `/api` retiré), `/landing/` page d'accueil statique dans `/var/www/frontend` ; `/register` redirige vers `/signup` |
| `api.videolog.app` | API pour le mobile (`127.0.0.1:8001`) ; Basic Auth sur la racine, désactivée pour `/token`, `/health`, `/mobile/`, `/v1/`, `/rooms/` (fichier `/etc/nginx/.htpasswd-videolog`) |
| `livekit.videolog.app` | signalisation LiveKit |
| `s3.videolog.app` et `minio.videolog.app` | MinIO (`MINIO_PUBLIC_URL=https://s3.videolog.app`) |
| `meet.videolog.app` | ancien POC de Bouhmid, **inutile** : site nginx désactivé le 3 décembre 2026 (lien retiré de `sites-enabled`, fichier conservé dans `sites-available`) ; le serveur Next.js qui écoutait sur le port 3001 tourne encore et peut être arrêté |
| `vroom.videolog.app` | banc de test de l'avatar (dossier `/var/www/vroom`), hors périmètre de ce dépôt |

Autres écarts avec le dépôt, constatés sur le VPS :
- `docker-compose.override.yml` (non versionné, dans `~/docker_videolog`) : republie le conteneur `backoffice` sur `127.0.0.1:3002` pour nginx.
- `.env` : `DOMAIN=dashboard.videolog.app` (donc les noms `app.`, `api.`… du Caddyfile ne correspondent pas à la réalité), `APP_PUBLIC_URL=https://portal.videolog.app`.
- Fichiers non suivis par git à la racine du dépôt sur le VPS : `HTTP`, `web-dashboard/` (reliquats, à nettoyer après vérification).
- Le Caddyfile du dépôt est donc **un modèle, pas la production** : à supprimer ou à aligner, selon la décision d'architecture (voir le backlog).

## Technologies
- Backend : Python 3.12, FastAPI, Motor (MongoDB asynchrone), Arq, firebase-admin, aiosmtplib, LiveKit API.
- Portail : React 18, TypeScript, Vite, Mantine 7, TanStack Query, TanStack Table 8, React Router, Firebase Auth, LiveKit client.
- Tests : pytest (avec mongomock-motor) côté Python ; `node --test` pour quelques fichiers TypeScript du portail.

## Ce qui circule dans LiveKit (DataTracks)
| Topic | Contenu | Fiabilité |
|---|---|---|
| `telemetry` | mesures capteurs (cardio, puissance, vitesse…) | fiable |
| `posture` | paquet binaire v7 de pose du corps (275 ou 281 octets) pour l'avatar | non fiable (perte tolérée) |
| `marker` | ballons et marqueurs du coach | fiable |
| `engo_message` | web → mobile, ciblé sur le sportif : texte (70 car.), picto (`icon`) et chrono du coach (`chrono` : start/pause/resume/stop) affichés sur ses lunettes Engo | fiable |
| `engo_status` | mobile → web : `{"v":1,"connected":bool,"ts"}` à chaque changement et toutes les 10 s ; pastille sur le bouton lunettes, masquage avec `?engoGate=1` | fiable |

Contrat Engo détaillé et prompt pour l'app mobile : dépôt Videolog-OnAir, `docs/ENGO.md` §7 et `docs/ENGO-PROMPT-BOUHMID.md` ; côté portail : `backoffice/src/components/live/codecs/engo.ts` et `CoachPaletteOverlay.tsx`. Non essayé sur de vraies lunettes (décembre 2026).

La télémétrie est enregistrée dans MongoDB. La pose l'est aussi depuis décembre 2026 (conservation 30 jours), ce qui permet de rejouer l'avatar à côté de la vidéo.
