# Prompt pour la prochaine session Claude (portail VideoLog)

Copier-coller ce texte au début de la session.

---

Tu reprends le portail VideoLog (`C:\Users\unabomber\Desktop\docker_videolog`, dépôt GitHub Bouhmid23/docker_videolog ; prod https://portal.videolog.app). Je suis Aziz, responsable du portail. Réponds en français, court et simple, sans jargon.

Lis d'abord `docs/reprise/README.md`, puis `05-PORTAIL.md`, `06-WORKFLOWS.md` (section « Boucle séance et objectif »), `08-DETTE-ET-BACKLOG.md` et `docs/BONNES-PRATIQUES-UX-PORTAIL.md`.

## Règles de travail
- Analyser et proposer un plan avant de coder ; attendre mon accord. Une modification à la fois.
- Commit, push et déploiement seulement quand je dis « push et pull sur la vps » (je vérifie en ligne ensuite).
- Déploiement : depuis WSL en shell interactif (`wsl -e bash -ic "ssh ubuntu@vps-5cee6133.vps.ovh.net '…'"`), dans `~/docker_videolog` : `git pull --ff-only && docker compose up -d --build backoffice dashboard-api worker` (l'API est `dashboard-api`, le `worker` partage son image ; seulement les services touchés).
- Mon portail local (`npx vite --config vite.local.config.ts`, localhost:5173) utilise l'API de PRODUCTION : une route serveur nouvelle n'y marche qu'après déploiement.
- Tests : `cd mongo-writer && python -m pytest` ; portail : `npx tsc --noEmit -p tsconfig.app.json` et `npx eslint <fichiers>` dans `backoffice/`.
- L'organisation « boussa3 club » me sert de démo (données fictives).
- Mobile (Flutter) géré par Bouhmid : on ne le touche pas ; tout besoin mobile passe par une spec.

## État au 8 décembre 2026
Revue UX page par page. Faites et déployées : Membres, Invitations, Groupes (menu regroupé), Calendrier étapes 1 et 2. Dernier déploiement : commit 570f571 (portail, API et worker reconstruits).

Calendrier, ce qui a changé le 8 décembre :
- depuis le menu, rien n'est sélectionné : le coach choisit un sportif ou un groupe ;
- les liens (fiche athlète, tableau de bord) ouvrent le bon sportif et la bonne semaine (`?uid=…&date=…`) ;
- vue groupe : une ligne par sportif × 7 jours (`?group=…`, `GET /calendar?group_id=…`), semaine seulement, sans boutons d'ajout.

Toutes les données (local et serveur) sont fictives : on peut tester dessus.

## Suite
1. Vérifier en ligne : vue groupe (ouvrir une séance, clic sur un nom, confirmation depuis le bandeau), question de fin de live, affichage sur téléphone.
2. Pages suivantes dans l'ordre : Séances, Plans, Sessions, Activités, Performance, Organisation.
3. Revoir le Tableau de bord (je ne suis toujours pas content) avec les bonnes pratiques écrites.
4. À la toute fin : revoir les modèles d'e-mails (invitation, confirmation…).
5. Plus tard : lien objectif ↔ plans, cible chiffrée d'un objectif, sauvegarde MongoDB quotidienne, DKIM/DMARC (Walid).

Commence par me confirmer que tu as tout lu, puis propose le plan de la page Séances.
