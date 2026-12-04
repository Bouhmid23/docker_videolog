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
- Ne pas modifier ni supprimer les données de démo de l'organisation « boussa3 club » (je les montre en démo).
- Mobile (Flutter) géré par Bouhmid : on ne le touche pas ; tout besoin mobile passe par une spec.

## État au 4 décembre 2026
Revue UX page par page. Faites et déployées : Membres, Invitations, Groupes (menu regroupé), Calendrier étape 1 (semaine et mois, fenêtre de détail, « À confirmer », résultat des objectifs, bandeaux séparés Séances / Objectifs, fin de live, durée corrigeable). Dernier déploiement : commit 9308132. **Non déployé** : un correctif du calendrier (la fenêtre de liste ne se rouvre plus après « Enregistrer », elle se ferme avec le reste) ; il est déployé si je l'ai demandé en fin de session précédente, vérifier `git log` et `git status`.

## Suite
1. Vérifier en ligne ce que j'ai testé : bandeaux, listes, enregistrement d'un résultat d'objectif, question de fin de live.
2. Calendrier étape 2 : vue groupe ou club (une ligne par sportif × 7 jours, pastilles prévue / faite / en retard), filtre groupe côté serveur, limite de 500 à relever.
3. Pages suivantes dans l'ordre : Séances, Plans, Sessions, Activités, Performance, Organisation.
4. Revoir le Tableau de bord (je ne suis toujours pas content) avec les bonnes pratiques écrites.
5. À la toute fin : revoir les modèles d'e-mails (invitation, confirmation…).
6. Plus tard : lien objectif ↔ plans, cible chiffrée d'un objectif, sauvegarde MongoDB quotidienne, DKIM/DMARC (Walid).

Commence par me confirmer que tu as tout lu, puis propose le plan de l'étape 2 du calendrier.
