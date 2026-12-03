# Données

## MongoDB (base `videolog`)
Définies dans `mongo-writer/db.py` (collections et index créés au démarrage de l'API par `ensure_indexes`).

| Domaine | Collections | Contenu |
|---|---|---|
| Comptes et organisations | `users`, `organizations`, `memberships`, `groups`, `invitations`, `join_requests`, `notifications` | un utilisateur (id = uid Firebase), ses organisations (type `club` ou `solo_coach`), ses rôles (`owner`, `admin`, `coach`, `athlete`), groupes, invitations (jeton haché), demandes d'adhésion mobiles |
| Sessions live | `room_state` (rooms), `sessions`, `recordings`, `alerts`, `markers` | état d'une room (org, participants, statut terminée/expirée, enregistrement), balises du coach |
| Télémétrie et pose | `telemetry`, `postures` | mesures capteurs ; paquets de pose en tranches de 2 s (une ligne = 2 s d'un sportif), conservés `POSTURE_TTL_DAYS` jours |
| Activités et analyse | `activities`, `activity_streams`, `activity_comments`, `video_assets`, `threshold_history`, `daily_metrics`, `wellness_entries` | séances réalisées, courbes détaillées, commentaires, seuils (FTP, FC…), charge d'entraînement |
| Planification | `workout_templates`, `planned_workouts`, `workout_comments`, `training_plans`, `goals` | bibliothèque de séances, calendrier, plans, objectifs |
| Divers | `verification_emails` | dernier envoi d'e-mail de confirmation par utilisateur (limite 1 par minute) |

Particularités :
- `users.email` est unique (partiel) ; `invitations.token_hash` est unique : le jeton en clair n'est jamais stocké.
- Les athlètes sont rattachés à une organisation par une `membership` ; un utilisateur peut avoir plusieurs organisations (le portail mémorise l'organisation active dans le navigateur).
- Index TTL sur `postures` : les données de pose disparaissent seules après 30 jours ; le portail affiche une mention « temporaire » au-delà.

## Redis
| Clé | Usage |
|---|---|
| `telemetry:stream` | télémétrie brute, consommée par le groupe `mongo-writers` |
| `posture:stream` | pose brute (taille plafonnée par `POSTURE_STREAM_MAXLEN`) |
| `telemetry:alerts` | alertes sportives (seuils cardio, vitesse) |
| `telemetry:dlq` | messages en échec (reprise après 30 s) |
| `rl:join_req:<uid>` | compteur de limite horaire des demandes d'adhésion (10/heure) |
| files Arq | tâches du worker |
Redis tourne en AOF, 256 Mo maximum, sans éviction : une file qui grossit sans être consommée finit par bloquer les écritures. Surveiller si le writer s'arrête.

## MinIO
Bucket `recordings` : vidéos produites par Egress. L'API fournit des liens de lecture signés d'une heure. Les enregistrements ne sont pas publics.

## Données personnelles
- Données de santé : consentement explicite stocké sur `users.health_consent` ; route de retrait qui efface les données associées.
- Export des données d'un utilisateur : `GET /v1/me/export`.
- Ne jamais copier de données de production (images de personnes, exports) dans le dépôt.
