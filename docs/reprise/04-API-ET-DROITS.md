# API et droits d'accès

Documentation interactive : route `/docs` de l'API (Swagger), par exemple `https://portal.videolog.app/api/docs` ; `api.videolog.app` est derrière un Basic Auth sur la racine. Le code est dans `mongo-writer/routers/`. Toutes les routes (sauf l'aperçu d'invitation, l'annuaire public et le webhook LiveKit) exigent un jeton Firebase (`Authorization: Bearer <idToken>`).

## Rôles
| Rôle | Portée |
|---|---|
| `owner` | propriétaire de l'organisation : tout |
| `admin` | gère membres, invitations, réglages |
| `coach` | gère ses athlètes, séances, sessions live ; limité à ses groupes si l'organisation est un club |
| `athlete` | voit ses propres activités, calendrier, sessions auxquelles il participe |
| `platform_admin` | *custom claim* Firebase : accès à toutes les organisations (équipe Videolog) |

Garde-fous dans `mongo-writer/auth_firebase.py` :
- `current_account` : valide le jeton, charge l'utilisateur et ses appartenances.
- `require_verified_email` : refuse (403) si l'adresse n'est pas confirmée.
- `require_org_role("owner", "admin", …)` : exige un de ces rôles dans l'organisation de l'URL (`/v1/orgs/{org_id}/…`).
- `can_join_room` : propriétaire/admin de l'organisation, participant désigné, créateur de la room, ou coach du groupe concerné.
- `can_control_recording` : propriétaire/admin, ou coach créateur/opérateur désigné de la room.

Côté portail, les mêmes règles masquent les pages (`RequireRole` dans `App.tsx`) ; **la vraie protection est celle de l'API**.

## Routes par domaine
| Domaine | Préfixe | Principales routes |
|---|---|---|
| Compte | `/v1/me` | `GET` profil, `POST /onboarding`, `PATCH`, `PUT /athlete-profile`, `PUT /coach-profile`, `DELETE /health-consent`, `GET /export`, `POST /verification-email` |
| Notifications | `/v1/me/notifications` | liste, `read-all`, `{id}/read` |
| Organisation | `/v1/orgs/{org_id}` | réglages, membres (`/members`), groupes (`/groups`), fiche athlète |
| Invitations | `/v1/orgs/{org_id}/invitations`, `/v1/invitations/{token}`, `/v1/me/invitations` | créer, renvoyer, révoquer, aperçu public, accepter, refuser |
| Demandes d'adhésion | `/v1/orgs/{org_id}/join-requests`, `/v1/me/join-requests` | créer (mobile), approuver, rejeter, annuler |
| Annuaire | `/v1/directory/organizations`, `/v1/sports` | clubs et coachs publics pour le mobile |
| Sessions live | `/v1/orgs/{org_id}/sessions` | créer, lire, `PATCH /{room}/participants` (ajouter/retirer, organisateur toujours conservé, refusé si terminée), `finish`, `telemetry`, `posture`, `alerts`, `markers` |
| Live (mobile et web) | `/token`, `/rooms/{room}/lobby`, `/mobile/rooms` | jeton LiveKit, salle d'attente, liste des rooms |
| Enregistrement | `/mobile/rooms/{room}/recording/start|stop?participant=<identity>`, `/mobile/rooms/{room}/recordings`, `/webhook/livekit` | pilotés par le mobile et par la page live du portail |
| Activités | `/v1/orgs/{org_id}/activities` | import `.fit/.gpx/.tcx`, liste, détail, flux, recalcul, partage, commentaires, `convert-live/{room}` |
| Planification | `/v1/orgs/{org_id}/workouts`, `/plans`, `/goals`, `/calendar` | modèles, séances planifiées, plans, objectifs |
| Analyse | `/v1/orgs/{org_id}/analytics/*`, `/wellness`, `/coach/overview` | charge (PMC), meilleures puissances, bilans PDF |
| Seuils | `/v1/me/thresholds`, `/v1/orgs/{org_id}/athletes/{uid}/thresholds` | FTP, zones, historique |
| Exploitation | `/health`, `/stats`, `/alerts`, `/events`, `/egress/status`, `/minio/status` | état du système |

## Conventions
- Erreurs : `{"detail": "message en français"}` avec le code HTTP adapté (le portail affiche `detail`). 429 pour les limites (envoi d'e-mail : 1 par minute ; demandes d'adhésion : 10 par heure).
- Dates en UTC ISO 8601.
- Enregistrement **par participant** (LiveKit ParticipantEgress), **avec consentement** : `recording/start?participant=<identity>` n'est autorisé que pour la personne filmée elle-même (403 pour le coach) ; `stop` l'est pour elle-même ou pour le staff (`can_control_recording`). Le coach envoie une demande au mobile (message LiveKit `recording_request`), le sportif accepte ou refuse (`recording_response`) et c'est son mobile qui appelle `start`. Un verrou par participant (`recording_locks`) évite les doublons (409). `GET /mobile/rooms/{room}/recordings` renvoie le dernier enregistrement de chaque participant (un sportif ne voit que le sien). Spec mobile : `docs/SPEC-MOBILE-ENREGISTREMENT.md`.
- Tout changement d'API doit être couvert par un test dans `mongo-writer/tests/` (MongoDB simulé).
