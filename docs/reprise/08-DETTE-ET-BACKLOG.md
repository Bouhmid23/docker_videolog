# Dette technique, constats et backlog

Classement : **P1** à traiter en premier (sécurité, perte de données, accès), **P2** important, **P3** confort.
« Constat » = vérifié dans le code ou en production ; « à vérifier » = suspecté, non confirmé.

## Accès à récupérer (P1)
Rien de tout cela n'est dans le dépôt ; à lister dans un coffre de mots de passe partagé de l'équipe.
| Accès | État |
|---|---|
| Manager OVH (DNS `videolog.app`, messagerie, VPS) | détenu par une seule personne de l'équipe d'origine |
| Console Firebase, projet `videolog-on-air` | à confirmer qui est propriétaire |
| GitHub `Bouhmid23/docker_videolog` et `videolog_coach` | propriétaire à confirmer, ajouter les nouveaux responsables |
| VPS (clé SSH `ubuntu@vps-5cee6133.vps.ovh.net`) | clé sur un poste de développement uniquement |
| Secrets de production (`.env`, compte de service Firebase, mot de passe SMTP, `.htpasswd-videolog`) | uniquement sur le VPS |

## Sécurité et conformité
- ~~P1 : routes d'exploitation de `admin_ops.py` ouvertes à tout compte~~ **Corrigé (3 déc. 2026)** : `require_platform_admin` sur `/stats`, `/alerts`, `/events`, `/egress/status`, `/minio/status` (`/health` reste public).
- ~~P1 : âge et CGU contrôlés seulement dans le navigateur~~ **Corrigé (3 déc. 2026)** : `age_confirmed` et `terms_accepted` sont obligatoires sans valeur par défaut (`/v1/me/onboarding` et `/v1/invitations/{jeton}/accept`) et horodatés (`users.age_confirmed_at`, `terms_accepted_at`). Reste à faire : versionner le texte des CGU, et le consentement de l'acceptation via `/v1/me/invitations/{id}/accept` (mobile).
- **P2** : `api.videolog.app` a un Basic Auth sur la racine (fichier hors dépôt) ; vérifier que seuls les chemins utiles au mobile sont ouverts.
- **P2 à vérifier** : revue complète des droits route par route (la protection réelle est dans l'API, le portail ne fait que masquer des pages).
- **P2** : alertes `npm audit` sur le portail (dépendances) à examiner.

## Workflows à revoir (demande de l'équipe : « les workflows sont mal faits »)
Méthode proposée : pour chaque parcours de [06-WORKFLOWS.md](06-WORKFLOWS.md), le dérouler pas à pas dans le portail et sur mobile, noter les ruptures, puis décider avant de coder.
- **P1 constat** : inscription fragile. Le compte Firebase est créé avant toute confirmation ; une inscription interrompue laisse un compte orphelin qui bloque la ré-inscription (« Un compte existe déjà »). Pas de suppression de compte en libre-service ni d'outil d'administration (suppression manuelle MongoDB + Firebase). À prévoir : reprise d'une inscription interrompue, outil d'administration de comptes.
- **P1** : délivrabilité des e-mails de confirmation (DMARC, boîtes Zimbra) : voir « Accès » et [07-PIEGES-ET-DEPANNAGE.md](07-PIEGES-ET-DEPANNAGE.md).
- **P2 constat** : les e-mails de réinitialisation de mot de passe et le repli de confirmation passent par la page Firebase par défaut (anglais, non personnalisée). Étendre `AuthActionPage` au mode `resetPassword`, et personnaliser le modèle dans la console Firebase.
- **P2 constat** : le type de structure choisi à l'inscription est mémorisé dans `localStorage` : perdu si l'utilisateur confirme son e-mail depuis un autre navigateur ou appareil (l'onboarding propose alors le choix par défaut).
- **P2** : l'invitation exige que l'adresse du compte soit identique à l'adresse invitée ; aucun message guidant l'utilisateur qui a un compte avec une autre adresse.
- **P2** : sans SMTP, l'invitation n'est « envoyée » qu'en affichant un lien à copier : la distinguer clairement dans l'interface.
- **P3** : une organisation active par navigateur (`localStorage`) ; pas de mémorisation côté serveur.

## Infrastructure
- **P1 constat** : écart entre le dépôt et la production : le dépôt décrit Caddy, la production utilise nginx + Certbot avec des fichiers hors dépôt (`/etc/nginx/sites-available/*`), un `docker-compose.override.yml` et un `.env` non versionnés, et des fichiers non suivis (`HTTP`, `web-dashboard/`). Décider : documenter nginx dans le dépôt (copie des sites sans secrets) ou migrer vers Caddy.
- **P1** : pas de sauvegarde automatique de MongoDB ni de MinIO. Mettre en place un `mongodump` planifié avec copie hors du VPS, et un test de restauration.
- **P2** : CI : le lint Python (`ruff`) ne couvre que quelques fichiers ; `npm run typecheck` ne vérifie pas `src`. Corriger le script (`tsc -b --noEmit` ou équivalent) pour que la CI attrape les erreurs de types.
- **P2** : `backoffice/tsconfig.app.tsbuildinfo` est versionné alors qu'il est généré : le retirer du dépôt.
- **P2** : le déploiement est manuel (pull + build sur le VPS). Documenter une procédure de retour arrière testée ; envisager un déploiement par la CI.
- **P3** : `meet.videolog.app` désactivé ; reste à arrêter le serveur Next.js du port 3001, supprimer le fichier de site et le certificat Certbot.
- **P3** : le service `dashboard` (profil `legacy`) et le dossier `caddy/` sont probablement morts.

## Tests
- **P2** : aucun test de composants côté portail. Ajouter Vitest + Testing Library, en commençant par `MultiSelect`, `DataTable`, `confirm`.
- **P2** : le comportement réel des ballons du coach avec un mobile n'a pas été revérifié après correction.
- **P3** : couverture des routes Python correcte pour les comptes et les sessions ; à compléter pour l'analyse (PMC) et l'ingestion.

## Revue du portail page par page (en cours, 3 décembre 2026)
Méthode : ouvrir chaque page avec le compte de démonstration (`lahkimi.maziz+test1@gmail.com`, données `seed_demo.py`), noter ce qui est illisible ou vide, proposer un plan, coder après accord.
- Fait : tableau de bord coach, fiche athlète.
- **À faire, dans l'ordre** : Activités, Calendrier, Performance, Membres, Groupes, Organisation/Réglages. Vérifier chaque page à l'écran (à 375 px et 1280 px) : la fiche athlète et le tableau de bord n'ont pas encore été vus à l'écran avec un compte coach.
- Même exigence partout : français simple, pas de sigles, un « ? » qui explique chaque chiffre, état vide qui explique quoi faire.

## Portail (expérience utilisateur)
Fait en décembre 2026 : sélecteurs multiples, menu du compte, fil d'Ariane, confirmations, squelettes, tableaux Activités / Membres / Sessions, accessibilité de base. Reste :
- **P2** : `DataTable` à appliquer aux autres tableaux (Invitations, Groupes, Plans, Séances types, Seuils) ; sur téléphone, présenter les longues listes en cartes.
- **P2** : formulaires avec `useForm` (erreurs par champ, avertissement avant de quitter un formulaire modifié).
- **P2** : le fil d'Ariane affiche « Détail » ; remplacer par le nom de l'élément (athlète, activité, session).
- **P3** : page live (`components/live/`) non auditée ; contraste du texte gris sur fond sombre à contrôler ; `Select` avec recherche pour les longues listes.

## Produit
- **P2** : calendrier étape 2 : vue groupe ou club (une ligne par sportif × 7 jours, pastilles prévue / faite / en retard) ; filtre par groupe côté serveur et limite de 500 éléments à relever.
- **P3** : objectifs : lien avec les plans, cible chiffrée facultative.
- **P3** : lissage du rejeu de l'avatar (sauts impossibles).
- **P3** : conservation de la pose limitée à 30 jours (choix assumé) ; prévoir un export si les coachs veulent garder des séances.
