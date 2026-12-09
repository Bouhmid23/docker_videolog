# Prompt pour Gemini (Bouhmid) : pictos, chrono du coach et état des lunettes Engo

À coller tel quel dans Gemini, avec le code de l'app mobile `videolog_coach` (au moins `lib/viewmodels/room_viewmodel.dart`, `lib/data/glasses_message.dart`, `lib/core/ble_telemetry_service.dart`, `lib/core/beep_service.dart`) et la doc de l'API ActiveLook (fichier `ActiveLook_API.md`, publique et gratuite : https://raw.githubusercontent.com/ActiveLook/Activelook-API-Documentation/main/ActiveLook_API.md, environ 111 Ko, à coller en entier). Les codes de commande utiles sont déjà recopiés au §3.3 pour vérification. Contrat de référence côté web (dépôt docker_videolog, portail) : ce document et `backoffice/src/components/live/codecs/engo.ts` ; tests du contrat dans `backoffice/tests/engo.test.ts`.

---

Tu es un développeur Flutter senior. Je travaille sur l'app mobile `videolog_coach` (Flutter, LiveKit, BLE) qui relaie des messages du coach vers des lunettes Engo (ActiveLook). Le texte fonctionne déjà : topic LiveKit `engo_message`, validé par `GlassesMessage.tryParse`, affiché par `showMessage` dans `ble_telemetry_service.dart`. Le web envoie maintenant de nouveaux types de messages et attend un nouveau topic de retour. Je te demande d'implémenter la partie mobile, avec des tests unitaires. Lis d'abord le code existant et reste cohérent avec son style ; ne casse pas l'affichage du texte, déjà validé sur les lunettes (centrage, rotation 4, `emPx = 39`).

## 1. Contrat des messages reçus (topic `engo_message`, fiable, JSON UTF-8, 1 Ko au plus)

Enveloppe commune : `{"v":1,"id":"…","type":"…","ts":<ms epoch>}`. `v` doit valoir 1. Tout message invalide ou de type inconnu est **ignoré sans erreur** (comme aujourd'hui). Seul le rôle sportif (trainee) traite ces messages ; le téléphone du coach ignore le topic.

1. `type:"text"` : inchangé (70 caractères au plus, `ttl` 1 à 10 s, 5 s par défaut).
2. `type:"icon"` : `{"v":1,"id":"…","type":"icon","icon":"congrats","ttl":5000,"ts":…}`. `icon` vaut l'un de ces noms, associé à une ressource de la configuration ActiveLook `ALooK` (dépôt Activelook-Visual-Assets, version 11) :

| icon | ressource ALooK |
|---|---|
| `congrats` | image 66 `66_congrats_80x79` |
| `pause` | image 67 `67_pause-full_55x72` |
| `heart` | image 44 `44_heart-beat_40x40` |
| `fire` | image 39 `39_calories-burned_40x40` |
| `chrono` | image 40 `40_chrono_40x40` |
| `success` | animation 4 `4_successfull_x_76_y_112` |
| `target` | animation 10 `10_overlay_targetReached_1_x_73_y_92` |
| `end` | animation 11 `11_overlay_sessionEnded_x_85_y_88` |

   Affichage centré sur l'afficheur (304 × 256 px, rotation 4 comme pour le texte : à vérifier sur les lunettes), pendant `ttl` ms (5 s par défaut, 1 à 10 s), avec le même petit bip que pour le texte. Un nom inconnu : ignoré. Si l'animation n'est pas affichable avec les commandes disponibles, afficher l'image la plus proche ou ignorer, sans erreur.
3. `type:"chrono"` : **chrono du coach, totalement indépendant du chrono de la séance**, que le coach peut lancer à tout moment :
   - `{"…","type":"chrono","action":"start","mode":"down"|"up","valueMs":90000}` : démarre. `mode:"down"` décompte depuis `valueMs` jusqu'à 0 ; `mode:"up"` **compte toujours depuis 0** (le web envoie `valueMs:0` ; ignorer `valueMs` dans ce mode, même s'il est non nul). `valueMs` est un entier entre 0 et 5 999 000 (99:59). Un nouveau `start` remplace entièrement le chrono en cours.
   - `{"…","type":"chrono","action":"pause"}` : fige la valeur. `action:"resume"` : reprend. `action:"stop"` : arrête et efface le chrono des lunettes. Ces trois actions n'ont pas d'autre champ.
   - Fin d'un décompte : le chrono s'arrête à `00:00`, reste affiché, et le bip retentit une fois.
   - Le temps est tenu **par le mobile** (horloge monotone, pas `ts`), l'affichage est rafraîchi toutes les secondes au format `mm:ss`. Utiliser le layout ActiveLook 11 `chrono_full` (ou 43 `chrono_half`) s'il se prête à une valeur texte, sinon dessiner le texte avec la même mise en page centrée que le message.
   - Priorité d'affichage : un texte ou un picto s'affiche **devant** le chrono (le chrono continue de tourner en arrière-plan), puis le chrono est redessiné. Le tableau de bord (distance, rythme cardiaque, etc.) reste suspendu pendant un message, puis reprend ; avec un chrono actif, le chrono prend la place du tableau de bord (à toi de proposer la mise en page la plus lisible).
   - Les lunettes déconnectées ou la session arrêtée : les messages sont ignorés, et un chrono en cours est abandonné proprement.
4. Un seul affichage à la fois, comme aujourd'hui : un texte ou picto arrivé moins de 500 ms après le précédent est ignoré ; sinon le dernier remplace l'affichage.

## 2. Nouveau topic de retour `engo_status` (mobile → web)

Publier sur le topic LiveKit `engo_status`, `reliable: true`, sans `destinationIdentities` (le web lit l'identité de l'expéditeur) :
`{"v":1,"connected":true,"ts":<ms epoch>}`

- À **chaque changement** d'état de connexion des lunettes (connectées = liaison BLE établie et prête à recevoir des commandes).
- **Toutes les 10 secondes** tant que la session LiveKit est active (battement : sans nouvelle depuis 30 s, le web considère l'état inconnu).
- Dès l'entrée dans la room (état courant, même si les lunettes n'ont jamais été connectées : `connected:false`).
- Seulement pour le rôle sportif.

## 3. À faire (dans cet ordre, un commit par étape)

1. Étendre `GlassesMessage` (`lib/data/glasses_message.dart`) : types `icon` et `chrono`, validation stricte comme pour le texte, classes ou enums nommés, sans casser `tryParse` pour le texte.
2. Un `GlassesChrono` pur (sans BLE ni Flutter) : états `stopped / running / paused / done`, `value(now)`, `start`, `pause`, `resume`, `stop`, avec une horloge injectable pour les tests. Règles : décompte plafonné à 0 puis `done`, compte plafonné à 99:59 et toujours démarré à 0, `start` en décompte à 0 = `done` tout de suite.
3. `ble_telemetry_service.dart` : affichage d'un picto, affichage et rafraîchissement du chrono, priorité texte/picto sur le chrono, reprise du chrono après un message. Utiliser uniquement les commandes décrites dans `ActiveLook_API.md` ; ne pas inventer de codes. Codes relevés dans cette doc (à revérifier dans le fichier collé, en cas d'écart c'est lui qui fait foi) :

| Commande | Code | Paramètres |
|---|---|---|
| `txt` | 0x37 | `s16 x, s16 y, u8 rotation, u8 police, u8 gris, str texte` |
| `imgDisplay` | 0x42 | `u8 id, s16 x, s16 y` (l'image doit exister dans la configuration active) |
| `animDisplay` | 0x97 | `u8 handlerId, u8 id, u16 delay (ms entre images), u8 repeat (0xFF = en boucle), s16 x, s16 y` ; `handlerId` choisi par nous, sert à l'arrêter |
| `layoutDisplay` | 0x62 | `u8 id, str texte` (valeur affichée selon les paramètres du layout) |
| `cfgSet` | 0xD2 | `str nom (2 à 12 caractères)` : choisit la configuration active (ici `ALooK`) |
| `cfgList` | 0xD3 | sans paramètre ; renvoie nom, taille, version de chaque configuration |

   Les identifiants d'images, d'animations et de layouts du tableau du §1 et du layout 11 (`chrono_full`) ne valent que si `ALooK` est la configuration active : d'où la vérification du §4 avant tout le reste.
4. `room_viewmodel.dart` : brancher les nouveaux types sur `_handleGlassesMessage`, et publier `engo_status` (changements, battement de 10 s, entrée dans la room).
5. Tests dans `test/` (dans le style de `glasses_message_test.dart`) : validation de chaque type (valeurs limites, champs manquants, type inconnu, nom de picto inconnu, JSON de plus de 1 Ko), toute la logique de `GlassesChrono` avec horloge fausse, format `mm:ss`, et le contenu du message `engo_status`.

## 4. Vérification sur les lunettes (test d'une dizaine de commandes, avant de coder le reste)

Côté web, personne n'a de lunettes sous la main : **rien de ce qui précède n'a été vérifié sur du vrai matériel**. Avant l'étape 3, écris un petit écran ou un test manuel qui exécute, sur les lunettes de Bouhmid, et note le résultat de chacun :
1. Lecture de la configuration (`cfgList` ou équivalent) : la configuration `ALooK` est-elle présente et en version 11 ? Sinon, comment la charger (`cfgSet("ALooK")`) sans effacer notre configuration actuelle ?
2. Activer `ALooK` change-t-il les polices ? Le README décrit des polices SourceSansPro de 24, 38, 64, 75 et 82 px ; notre centrage validé suppose les polices 0 à 3 (24, 24, 35, 49 px). Le message texte reste-t-il centré ? Sinon, quelle valeur d'`emPx` ?
3. Affichage de chaque image du tableau ci-dessus (position centrée, orientation correcte avec la rotation 4 ?) et de chaque animation.
4. Affichage de `"01:30"` avec le layout 11 (`layoutDisplay`), puis mise à jour toutes les secondes : le rendu est-il fluide, sans clignotement ? Combien de millisecondes prend une mise à jour BLE ?
5. Un texte affiché pendant que le chrono tourne, puis retour au chrono.

Réponds-moi d'abord avec ton plan de modifications (fichiers touchés, nouvelles classes, risques), puis implémente étape par étape.
