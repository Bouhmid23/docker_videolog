# Prompt pour la prochaine session Claude (portail VideoLog)

Copier-coller ce texte au début de la session.

---

Tu reprends le portail VideoLog (`C:\Users\unabomber\Desktop\docker_videolog`, dépôt GitHub Bouhmid23/docker_videolog ; prod https://portal.videolog.app). Je m'appelle Aziz, je suis le responsable du portail. Réponds en français, court et simple, sans jargon.

Lis d'abord `docs/reprise/README.md`, puis `05-PORTAIL.md`, `06-WORKFLOWS.md` et `08-DETTE-ET-BACKLOG.md`.

## Règles de travail
- Analyser et proposer un plan avant de coder ; attendre mon accord. Une modification à la fois.
- Commit, push et déploiement seulement quand je dis « oui, déploie ».
- Déploiement : depuis WSL en shell interactif, `ssh ubuntu@vps-5cee6133.vps.ovh.net`, puis dans `~/docker_videolog` : `git pull --ff-only && docker compose up -d --build backoffice mongo-writer dashboard-api worker` (seulement les services touchés). Les scripts Python de l'API se lancent dans le conteneur `vl-dashboard-api`.
- Tests : `cd mongo-writer && python -m pytest` (dernier passage : 81 réussis) ; portail : `npm run lint` et `npm run build` dans `backoffice/`.
- Le mobile (Flutter, Android seulement, pas sur les stores, pas encore d'URL d'APK) est géré par Bouhmid : on ne compte pas sur ses modifications ; tout changement mobile passe par une spec (voir `docs/SPEC-MOBILE-*.md`).

## État au 3 décembre 2026
Déployé : enregistrement vidéo par participant avec consentement ; invitations (web) ; sécurité (routes d'exploitation réservées à l'admin plateforme, âge et CGU obligatoires côté serveur, organisations privées par défaut) ; demandes d'adhésion ; nouveau tableau de bord coach ; nouvelle fiche athlète (commit 65ce6e8).
Compte de démonstration : `lahkimi.maziz+test1@gmail.com` (données générées par `mongo-writer/scripts/seed_demo.py`, repérées par `seed: True`).

## Suite
1. Revue du portail page par page : Activités, Calendrier, Performance, Membres, Groupes, Organisation/Réglages (même méthode que le tableau de bord : lire ce que voit un coach, signaler ce qui est vide ou incompréhensible, proposer un plan, coder).
2. Vérifier à l'écran le tableau de bord et la fiche athlète avec un compte coach (pas encore vus).
3. Sauvegarde quotidienne de MongoDB sur le VPS (rien n'existe) : `mongodump` planifié, copie hors du VPS, test de restauration.
4. Plus tard : DKIM/DMARC (Walid), comptes Firebase orphelins, versionner les CGU, consentement sur `/v1/me/invitations/{id}/accept` (mobile), URL de l'APK (`VITE_ANDROID_APP_URL`).

Commence par me confirmer que tu as tout lu, puis propose le plan de la revue de la page Activités.
