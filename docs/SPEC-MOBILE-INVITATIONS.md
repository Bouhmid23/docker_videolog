# Spec mobile : invitations reçues par un sportif

Destinataire : Bouhmid (app Flutter, Android). À ajouter avec la spec `SPEC-MOBILE-ENREGISTREMENT.md`.

## Contexte
Un coach invite un sportif par e-mail. Le lien du mail ouvre la page web `portal.videolog.app/invite/<jeton>` : le sportif y crée son compte (ou se connecte), l'invitation est acceptée, puis la page lui propose de télécharger l'app. L'invitation est liée à **l'adresse e-mail**, pas à l'appareil.

L'app doit donc aussi gérer le cas d'un sportif qui a déjà l'app et un compte avec cette adresse : à la connexion, il voit ses invitations en attente et les accepte ou les refuse sans lien ni formulaire.

## API (authentification Firebase habituelle, aucune nouvelle route)
| Appel | Résultat |
|---|---|
| `GET /v1/me/invitations` | `{"invitations":[{"id","org_name","org_type","role","inviter_name","expires_at","status", ...}]}` : invitations en attente et non expirées pour l'adresse du compte |
| `POST /v1/me/invitations/{id}/accept` | 200 `{"status":"accepted","org_id","role"}` ; 403 si l'adresse ne correspond pas ; 4xx si expirée ou déjà utilisée |
| `POST /v1/me/invitations/{id}/decline` | 200 ; refuse l'invitation |

Accepter rattache le compte à l'organisation avec le rôle et les groupes prévus, et marque l'adresse comme vérifiée.

## Comportement attendu
1. Après chaque connexion, et à l'ouverture de l'app, appeler `GET /v1/me/invitations`.
2. S'il y a au moins une invitation : afficher un écran (ou une carte en haut de l'accueil) « *{inviter_name}* vous invite à rejoindre *{org_name}* » avec **Accepter** et **Refuser**. Une carte par invitation.
3. Accepter : appeler `accept`, puis recharger les données de l'utilisateur (ses organisations) et ouvrir son espace.
4. Refuser : appeler `decline` et retirer la carte.
5. Messages d'erreur en français : expirée (« Cette invitation a expiré, demandez-en une nouvelle à votre coach »), adresse différente, réseau.
6. Un sportif sans compte qui s'inscrit dans l'app avec l'adresse invitée voit l'invitation dès sa première connexion.

## Livrable
Le code Flutter modifié, la liste des fichiers touchés et un scénario de test manuel : invitation reçue puis acceptée, refusée, expirée.
