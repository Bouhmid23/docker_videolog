# Pièges et dépannage

## E-mails non reçus
1. Vérifier que l'API tente l'envoi : `docker compose logs --since=10m dashboard-api | grep -i smtp`. Une ligne « SMTP non configuré » = variables `SMTP_*` absentes du `.env`.
2. Si l'envoi est accepté mais rien n'arrive : regarder les en-têtes d'un message reçu sur Gmail (« Afficher l'original ») : `spf=pass`, `dkim=pass`, `dmarc=` doivent passer. Aujourd'hui SPF et DKIM passent, DMARC échoue (enregistrement mal nommé).
3. Adresses de test : sur Gmail, l'astuce `nom+test@gmail.com` fonctionne ; une adresse avec un point ajouté qui n'existe pas est rejetée (550).
4. Un message accepté par OVH peut ne pas atterrir dans une boîte Zimbra (`opkodelabs.com`) : cause non établie, nécessite le manager OVH (journaux, quarantaine).
5. Le lien de confirmation est à usage unique : un antivirus de messagerie qui « visite » le lien peut l'avoir consommé. La page `/auth/action` à bouton limite ce risque. En cas d'échec : se reconnecter, « Renvoyer le lien ».

## « Un compte existe déjà avec cette adresse e-mail »
Le compte Firebase est créé dès la première étape, même si le mail n'est jamais confirmé : une inscription interrompue bloque une nouvelle tentative. Il faut supprimer le compte à la main :
- console Firebase → Authentication → supprimer l'utilisateur ;
- MongoDB : supprimer le document `users` (id = uid), ses `memberships`, et l'organisation créée si besoin.
(Détail de la procédure à outiller, voir le backlog.)

## Le portail affiche l'ancienne version
Recharger sans cache (Ctrl+Maj+R). Un onglet laissé ouvert garde l'ancien JavaScript tant qu'il n'est pas rechargé. Après un changement des variables `VITE_*`, reconstruire `backoffice`.

## Les ballons du coach disparaissent / se figent (live web)
Corrigé en décembre 2026 dans `components/live/components/CoachPaletteOverlay.tsx` (callback hors dépendances d'effet, nettoyage de l'animation). Non revérifié en conditions réelles avec le mobile.

## L'avatar s'agite dans le rejeu
Le rejeu rend ce que le mobile a détecté : un mouvement rapide produit de la détection bruitée. Un filtre de lissage des sauts impossibles n'est pas construit.

## Build, déploiement
- `npm run typecheck` ne voit pas les erreurs de type de `src` ; seul `npm run build` (`tsc -b`) les détecte.
- `docker compose up -d --build backoffice` seul ne met pas à jour `worker` : l'image Python est partagée par `dashboard-api` et `worker`.
- Le Caddyfile du dépôt n'est pas la production (nginx hôte) : modifier le routage = éditer `/etc/nginx/sites-available/`, pas `caddy/`.
- Windows : dans Git Bash, les doubles barres obliques inversées peuvent être réduites dans les scripts écrits en ligne (un fichier Python a été corrompu ainsi) ; préférer écrire les fichiers avec un éditeur et les exécuter. Un `git commit -m` avec guillemets imbriqués sous PowerShell échoue : utiliser `git commit -F fichier`. `Set-Content -Encoding utf8` ajoute un BOM.
- Exécuter un script Python dans un conteneur : le passer par `ssh … "bash -s" < script.sh` ; les guillemets imbriqués de `docker compose exec … sh -c` se cassent.

## Redis plein
`--maxmemory 256mb` sans éviction : si le writer est arrêté, `telemetry:stream` et `posture:stream` grossissent et Redis finit par refuser les écritures. Contrôler `docker compose ps` et les journaux du writer.

## Contacts et accès à retrouver
Voir [08-DETTE-ET-BACKLOG.md](08-DETTE-ET-BACKLOG.md), section « Accès ».
