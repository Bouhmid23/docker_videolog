# Spec mobile : lien public d'une session en direct

Destinataire : Bouhmid (app Flutter).

## Principe
- **Seul le sportif autorise le partage**, depuis son téléphone. Toute personne ayant le lien peut alors regarder, sans compte.
- Réservé aux **sessions solo** (un seul sportif parmi les participants).
- Le visiteur voit la session de la diffusion du sportif à sa clôture : vidéo et son du sportif, cardio, cadence, vitesse, altitude, carte, avatar, séance prévue. Il ne peut rien publier ni rien commander.
- La position en direct et le cardio sont visibles de tous ceux qui ont le lien : le dire clairement à l'écran avant d'autoriser.

## API (authentification Firebase habituelle)

| Appel | Qui | Résultat |
|---|---|---|
| `GET /mobile/rooms/{room}/share` | tout participant | `{available, athlete_uid, enabled, url}` |
| `POST /mobile/rooms/{room}/share` | le sportif uniquement | même réponse, avec `url` ; 403 si autre personne ; 422 si la session n'est pas solo ; 409 si terminée |
| `DELETE /mobile/rooms/{room}/share` | le sportif ou le coach | `{enabled:false}` ; le lien ne marche plus et les visiteurs sont déconnectés |

Autoriser de nouveau après un retrait crée un **nouveau lien**.

## Comportement attendu de l'app
1. Bouton « Partager ma séance », affiché seulement si `available` est vrai.
2. Confirmation (« Toute personne ayant ce lien verra votre vidéo, votre position et votre cardio »), puis `POST`, puis feuille de partage ou copie de `url`.
3. Tant que `enabled` est vrai : indicateur « Partage actif » visible et bouton « Arrêter le partage » (`DELETE`).

## Coach connecté depuis l'application mobile
Les visiteurs ne doivent ni voir ni entendre le coach. Le portail web s'en charge tout seul. Si un **coach** publie caméra ou micro depuis l'application pendant que `enabled` est vrai, l'application doit faire de même :

`localParticipant.setTrackSubscriptionPermissions(allParticipantsAllowed: false, trackPermissions: [...])`

avec une entrée `allTracksAllowed: true` pour chaque participant visible de la room et pour chaque `egress_id` d'enregistrement en cours (`GET /mobile/rooms/{room}/recordings`), à mettre à jour quand quelqu'un arrive. Les visiteurs sont invisibles : ils ne figurent donc jamais dans la liste. Le sportif, lui, n'a rien à faire.
