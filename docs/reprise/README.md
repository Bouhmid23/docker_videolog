# Reprise du projet Videolog

Dossier de passation : tout ce qu'il faut pour reprendre `docker_videolog` sans l'équipe d'origine.
Rédigé le 3 décembre 2026 à partir du code, du VPS de production et des interventions de la période.
Les guides plus anciens du dossier `docs/` (mobile, Flutter, déploiement VPS détaillé) restent valables et sont cités ici quand ils servent.

## Par où commencer
| Je veux… | Lire |
|---|---|
| comprendre le système | [01-ARCHITECTURE.md](01-ARCHITECTURE.md) |
| déployer, mettre à jour, sauvegarder | [02-DEPLOIEMENT-ET-EXPLOITATION.md](02-DEPLOIEMENT-ET-EXPLOITATION.md) |
| savoir où sont les données | [03-DONNEES.md](03-DONNEES.md) |
| trouver une route d'API ou un droit d'accès | [04-API-ET-DROITS.md](04-API-ET-DROITS.md) |
| modifier le portail web | [05-PORTAIL.md](05-PORTAIL.md) |
| comprendre un parcours (inscription, invitation, live…) | [06-WORKFLOWS.md](06-WORKFLOWS.md) |
| dépanner (mail, live, build…) | [07-PIEGES-ET-DEPANNAGE.md](07-PIEGES-ET-DEPANNAGE.md) |
| savoir ce qui reste à faire | [08-DETTE-ET-BACKLOG.md](08-DETTE-ET-BACKLOG.md) |
| reprendre en session Claude | [../PROMPT-PROCHAINE-SESSION.md](../PROMPT-PROCHAINE-SESSION.md) |

## Le projet en cinq lignes
- Plateforme de coaching sportif en visio : un coach et des athlètes en séance live, avec télémétrie (cardio, puissance…), pose du corps (avatar) et enregistrement vidéo.
- Trois clients : l'**application mobile** Flutter (dépôt `videolog_coach`), le **portail web** (`backoffice/`, `https://portal.videolog.app`) et la page live intégrée au portail.
- Un backend FastAPI (`mongo-writer/`), un agent de télémétrie, LiveKit pour la visio, MongoDB + Redis + MinIO pour les données, nginx (hôte) en frontal HTTPS.
- Authentification par Firebase (projet `videolog-on-air`). Un compte appartient à une ou plusieurs organisations (club ou coach privé) avec un rôle.
- Production : un VPS OVH, tout tourne en Docker Compose.

## Qui fait quoi (à la date de rédaction)
| Rôle | Périmètre |
|---|---|
| Application mobile | dépôt `videolog_coach` (Flutter) |
| Portail web et backend | ce dépôt |
| DNS, manager OVH, messagerie `videolog.app` | accès détenus par une seule personne de l'équipe d'origine (Walid) : à récupérer ou à documenter en priorité |

## Règles de travail adoptées
- Réponses et documentation en français.
- Une modification à la fois, mesurer avant de corriger.
- CI sur `main` : voir [05-PORTAIL.md](05-PORTAIL.md) et [02-DEPLOIEMENT-ET-EXPLOITATION.md](02-DEPLOIEMENT-ET-EXPLOITATION.md).
- Ne jamais commiter `.env`, le compte de service Firebase ni des données de personnes.
