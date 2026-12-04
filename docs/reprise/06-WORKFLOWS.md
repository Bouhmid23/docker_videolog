# Workflows (parcours)

Chaque parcours décrit l'état **réel du code** au 3 décembre 2026. Les défauts constatés sont repris, classés, dans [08-DETTE-ET-BACKLOG.md](08-DETTE-ET-BACKLOG.md). Les fichiers cités sont les points d'entrée.

## 1. Inscription d'un club ou d'un coach (portail)
1. `SignupPage` : choix club / coach privé, deux cases (15 ans révolus, CGU), e-mail + mot de passe (12 caractères minimum) ou Google. Le type choisi est mis dans `localStorage` (`videolog_signup_type`).
2. Création du compte **Firebase** (`createUserWithEmailAndPassword`) ; l'utilisateur est connecté tout de suite.
3. Envoi de l'e-mail de confirmation : `POST /v1/me/verification-email` (`routers/accounts.py`). L'API génère le lien via Firebase Admin, en extrait le code, et envoie par SMTP un lien vers `https://portal.videolog.app/auth/action?mode=verifyEmail&oobCode=…`. Limite : 1 envoi par minute et par compte. Si l'API échoue : repli sur l'e-mail Firebase (page Firebase par défaut).
4. `VerifyEmailPage` : message d'attente, boucle de vérification toutes les 3 s, boutons « J'ai vérifié mon e-mail » et « Renvoyer le lien ».
5. L'utilisateur clique sur le lien : `AuthActionPage` affiche le bouton « Confirmer mon adresse » ; au clic, `applyActionCode`. Puis « Continuer » rafraîchit le jeton et mène à l'onboarding.
6. `OnboardingPage` : `POST /v1/me/onboarding` crée le profil, l'organisation (type, nom, sports, ville) et l'appartenance `owner`. Refusé (409) si le compte a déjà une organisation.
7. Arrivée sur `/app`.
Connexion Google : l'adresse est considérée vérifiée par Firebase, on passe directement à l'onboarding.
`RequireAuth` (`auth/Guards.tsx`) impose l'ordre : connecté, puis e-mail vérifié, puis onboarding terminé.

## 2. Invitation d'un coach ou d'un athlète
1. Un propriétaire/admin crée l'invitation (`POST /v1/orgs/{org}/invitations`) : rôle, groupes, e-mail. Un jeton aléatoire est généré, seul son hachage est stocké. Valable 7 jours.
2. Envoi par SMTP (`mailer.send_invitation_email`) ; **sans SMTP configuré, le portail affiche le lien à transmettre à la main**.
3. L'invité ouvre `/invite/<jeton>` (`InvitePage`) : l'aperçu public donne l'adresse invitée (préremplie et verrouillée) et `account_exists` (présélectionne « J'ai déjà un compte »). Connecté avec une autre adresse : message et « Changer de compte ». Un sportif voit ensuite « Téléchargez l'application Android » (lien `VITE_ANDROID_APP_URL`) ; un coach arrive sur le portail. L'app mobile affiche aussi les invitations en attente à la connexion (`GET /v1/me/invitations`) : `docs/SPEC-MOBILE-INVITATIONS.md`.
4. `POST /v1/invitations/{jeton}/accept` : l'adresse du compte doit être **la même** que celle invitée (sinon 403). L'e-mail est marqué vérifié, l'appartenance est créée avec le rôle et les groupes.
5. Si l'utilisateur a déjà un compte, l'invitation apparaît aussi en bannière dans `AppLayout` (`/v1/me/invitations`, accepter ou refuser).
6. Le propriétaire peut renvoyer ou révoquer une invitation en attente (confirmation par modale).

## 3. Demande d'adhésion (mobile)
Un sportif de l'application mobile cherche un club dans l'annuaire (`/v1/directory/organizations`, uniquement les organisations publiques qui acceptent les demandes) et envoie une demande (`POST /v1/orgs/{org}/join-requests`, 10 par heure, 10 en attente maximum). Le staff est notifié (notification + e-mail), puis approuve ou rejette depuis « Invitations & Demandes ». L'approbation crée l'appartenance ; le sportif est notifié.

## 4. Session live (visio coachée)
0. Règles : l'organisateur est toujours participant (ajouté automatiquement, pas proposé dans la liste de choix). Les participants se modifient après création depuis la liste des sessions (menu « ⋯ » → Participants) tant que la session n'est pas terminée. « Clôturer » ferme la session pour tous (plus personne ne peut la rejoindre) et la convertit en activités ; c'est possible depuis la liste ou la page de fin.
1. Un coach/admin/propriétaire crée une session (`POST /v1/orgs/{org}/sessions`) : titre, groupe, participants, date et durée, éventuellement une séance planifiée. Une room est créée dans MongoDB (`room_state`) avec un identifiant du type `<org>-<date>-<suffixe>`.
2. Les participants rejoignent depuis le mobile ou le portail (`/app/live/<room>`). Le client demande un jeton LiveKit (`POST /token`) : l'API vérifie que la room existe, n'est ni terminée ni expirée et que l'utilisateur a le droit de la rejoindre (`can_join_room`). Le jeton porte le rôle dans ses métadonnées ; l'identité web est suffixée `:web`.
3. Pendant la séance : le mobile publie `telemetry` et `posture` (DataTracks) ; l'agent de télémétrie les lit et les met dans Redis ; le writer les enregistre ; le portail affiche cardio, puissance, avatar et ballons du coach (`marker`).
4. Enregistrement vidéo, **par participant et avec consentement** : le sportif lance lui-même son enregistrement depuis son mobile ; le coach peut le demander (bouton « Demander l'enregistrement » dans la tuile du sportif, message `recording_request`, le sportif accepte ou refuse) et peut l'arrêter. Un fichier par personne ; au replay (détail de session) on choisit la personne et seuls sa vidéo, sa télémétrie et son avatar s'affichent. Arrêt serveur automatique après `RECORDING_MAX_DURATION_SECONDS`. Les anciennes vidéos « salle entière » ne sont rattachées à personne (POC).
5. Fin : `POST /sessions/{room}/finish` ferme la room LiveKit et convertit la séance en **activités** (une par participant) via `services/live_to_activity.py` (le worker peut refaire cette étape).
6. Ensuite : page `SessionDetailPage` (vidéo synchronisée, courbes, carte, marqueurs, **rejeu de l'avatar** à côté de la vidéo tant que la pose est conservée, soit 30 jours).

## 5. Import et analyse d'une activité
`POST /v1/orgs/{org}/activities/upload` (`.fit`, `.gpx`, `.tcx`) → `services/ingestion.py` (analyse du fichier, dédoublonnage par empreinte) → calcul des métriques (puissance normalisée, TSS, zones) selon les seuils de l'athlète → mise à jour de la charge (PMC, `services/pmc.py`). Un changement de seuils recalcule les activités récentes (tâche Arq).

## 6. Planification
Bibliothèque de séances (`workout_templates`) → séance planifiée à une date pour un athlète (`planned_workouts`, déplacement par fenêtre de détail dans `CalendarPage`, plus de glisser-déposer) → réalisation (liée à une activité, statut `done`) → commentaires coach/athlète avec e-mail de notification. Les plans d'entraînement se « déploient » en séances (`/plans/{id}/apply`). Les objectifs apparaissent dans le calendrier.

### Boucle séance et objectif (décembre 2026)
Principe : **c'est le coach qui décide**, le serveur ne devine pas.
- Séance : `planned` → `done` (sortie reçue et rapprochée automatiquement, ou décision du coach) ; `partial` (sortie hors 80–120 % de la durée) ; `missed` (décision du coach, motif facultatif écrit dans `coach_note` sous la forme `Motif : …`). Une séance passée, sans sortie, encore `planned` s'affiche « À confirmer » (pas de statut serveur propre) et compte dans `missed_workouts_7d` du tableau de bord (7 derniers jours, statut `planned` seulement).
- Durée d'une séance sans modèle : corrigeable après coup (`PATCH` avec `steps`, estimation recalculée). Une séance validée à la main compte pour sa durée prévue dans le total « faites ».
- Fin de session live : l'écran de fin demande au coach si la séance prévue a eu lieu (`planned_workout_id` renvoyé par le lobby) ; `PATCH` du statut.
- Ressenti du sportif (`rpe` 1–10, `feeling` 1–5) : envoyé par le mobile, affiché dans le détail de la séance. Aucun changement mobile.
- Objectif : après sa date, `PATCH /goals/{id}/result` (`achieved` / `partial` / `missed`, résultat libre, note ; 409 si la date n'est pas passée). `GET /goals?pending_result=true` liste les objectifs passés sans résultat. Visible dans le calendrier (bandeaux séparés « Séances » et « Objectifs »), le tableau de bord (« À traiter ») et la fiche athlète (« Objectifs passés »).
- Pas encore fait : lien objectif ↔ plans, cible chiffrée sur un objectif (pour proposer « atteint ? » automatiquement).

## 7. Notifications
Créées par l'API (commentaire, demande d'adhésion, décision…), lues par `GET /v1/me/notifications` (le portail relit toutes les 30 s). Certaines doublent par e-mail.

## 8. Suppression et données personnelles
- Retrait d'un membre, suppression de plan, séance, groupe, activité : confirmation puis `DELETE`.
- Retrait du consentement santé : efface les données de santé de l'utilisateur.
- Export des données : `GET /v1/me/export`.
- Il n'existe **pas** de suppression de compte en libre-service ni d'outil d'administration : les suppressions de comptes se font aujourd'hui à la main (MongoDB + console Firebase).
