# Spec mobile : enregistrement vidéo par participant

Destinataire : Bouhmid (app Flutter). Remplace l'ancien enregistrement « salle entière ».

## Principe
- Un fichier vidéo **par personne**. Le sportif décide : **lui seul** démarre son enregistrement.
- Le coach peut **demander** l'enregistrement et peut **l'arrêter**. Il ne peut jamais le démarrer.
- Pendant l'enregistrement, l'app affiche en permanence « Vous êtes enregistré » (point rouge + durée).

## API (authentification Firebase habituelle)
`identity` = l'identité LiveKit du sportif (son uid, ou `uid:web` côté web).

| Appel | Qui | Résultat |
|---|---|---|
| `POST /mobile/rooms/{room}/recording/start?participant=<identity>` | la personne filmée uniquement | 200 ; 403 si autre personne ; 409 si déjà en cours ; 422 si `participant` absent ; 502 si la caméra n'est pas publiée |
| `POST /mobile/rooms/{room}/recording/stop?participant=<identity>` | la personne ou le coach | 200 ; 403 sinon ; 409 si rien en cours |
| `GET /mobile/rooms/{room}/recordings` | tout participant | `{recordings:[{participant_identity, status, ...}]}` ; un sportif ne voit que le sien |

Le paramètre `participant` est **obligatoire**. La caméra doit être publiée dans la room avant `start`.
Un enregistrement s'arrête seul après `RECORDING_MAX_DURATION_SECONDS`.

## Messages LiveKit (canal de données, `reliable`, JSON UTF-8)
Coach → sportif, topic `recording_request` :
`{"v":1,"type":"recording_request","id":"<id>","ts":<ms>}`

Sportif → coach, topic `recording_response` (envoyé à l'identité du coach, `destinationIdentities`) :
`{"v":1,"request_id":"<id>","accepted":true|false}`

## Comportement attendu de l'app
1. Bouton « Enregistrer ma séance » : appelle `start?participant=<mon identité>`.
2. Réception de `recording_request` : fenêtre « Votre coach souhaite enregistrer cette séance » avec **Accepter** / **Refuser**.
   - Accepter : appeler `start`, puis publier `recording_response` avec `accepted:true`.
   - Refuser : publier `recording_response` avec `accepted:false`. Sans réponse en 60 s, le portail affiche « Pas de réponse ».
3. Tant que `GET /recordings` montre mon enregistrement actif (statut `starting` ou `recording`) : afficher l'indicateur « Vous êtes enregistré » et un bouton « Arrêter ».
4. Si le coach arrête l'enregistrement, l'indicateur disparaît (relire `/recordings` toutes les 5 s, ou à la réception d'un événement).
