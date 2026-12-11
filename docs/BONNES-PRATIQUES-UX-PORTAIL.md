# Bonnes pratiques UX du portail coach (acquises page par page)

Notées le 4 décembre 2026 après les pages Membres et Fiche athlète. À appliquer aux pages suivantes **et à revoir sur le Tableau de bord** (l'utilisateur n'en est toujours pas content).

## Principe général
- Le portail s'adresse au grand public, pas à des habitués des tableaux : aucune présentation « académique ».
- L'information doit être comprise au premier regard : chiffre ou mot clair, couleur, icône, puis seulement le détail.
- Mots simples en français : pas de FC, FTP, TSS, zone, plage, seuil… Si un terme technique est utile, un mot courant d'abord (« Cœur en effort », « Condition physique », « Niveaux d'effort »), l'explication dans une infobulle.
- Peu mais suffisamment de blanc : ni cartes vides ni trous sur le côté droit ; les blocs remplissent la largeur.
- Dates au format jour/mois (jamais mois/jour) ; jours en toutes lettres avec le numéro et le mois (« lundi 4 déc. »).

## Listes et tableaux
- Filtres (select) alignés à côté de la recherche, dans la carte (`toolbar` de `DataTable`).
- Pagination par défaut avec « N résultats · page X sur Y ».
- Survol sur chaque ligne (`.vl-dt`), ligne entière cliquable quand elle mène à une page ; les boutons d'action font `stopPropagation`.
- Colonne Actions épinglée à droite avec fond opaque qui suit la ligne (rayée / survol).
- Badges colorés par catégorie (rôle, niveau, sport), jamais gris par défaut ; état vide explicite (« Sport non renseigné »).
- Bouton « Modifier » = vrai bouton léger avec icône, pas un lien.

## Modales
- Petites (`size="sm"`), peu de blanc, titre avec le nom de la personne.
- Annuler + action principale ; la confirmation de suppression reste compacte.

## Fiche / profil
- Carte d'identité en haut : bannière, avatar, puis lignes « libellé / valeur » en deux colonnes, pas des données en horizontal.
- Bloc « À retenir » en phrases courtes avant les chiffres.
- Tuiles de chiffres : icône, couleur d'accent, un mot d'aide en infobulle.
- « Prévu / fait » : ne pas compter en retard les séances d'aujourd'hui ou à venir.

## Formulaires
- Étapes numérotées (1. Pour quel sport ? 2. Ses repères).
- Champs courts, alignés sur une seule ligne en desktop, avec l'unité à droite (W, bpm, /km).
- Les explications vont dans une infobulle « i » à côté du libellé, pas sous le champ.
- Libellés courts, sans retour à la ligne (`white-space: nowrap`) ; le bouton d'enregistrement est dans la même ligne que les champs.
- Une aide automatique (« Calculer ses repères ») est présentée comme un calcul, avec un message clair avant et après, et rien n'est enregistré avant le clic sur Enregistrer.
- Ce qui ne peut pas être calculé (cœur au repos) est dit explicitement.

## Calendrier et décisions du coach
- Depuis le menu, rien n'est présélectionné : un message dit de choisir un sportif ou un groupe. Un lien depuis une fiche ouvre le bon sportif et la bonne semaine.
- Pas de glisser-déposer caché : on change le jour ou l'heure dans la fenêtre de détail.
- Un seul bouton « Enregistrer » en bas de la fenêtre : les choix (a eu lieu / n'a pas eu lieu, durée, jour) sont gardés en attente et « Enregistrer » devient cliquable dès qu'on change quelque chose. Après l'enregistrement, tout se ferme.
- Les options rares (durée, difficulté) sont dans « Options avancées », repliées par défaut, mais restent modifiables après coup.
- Ce qui attend une décision du coach est signalé par un bandeau par sujet (un bandeau « Séances », un autre « Objectifs »), jamais mélangés ; chaque bandeau ouvre une liste à choisir.
- Les textes du portail vouvoient (« Indiquez si elle a bien eu lieu »), pas de ton familier.
- Toujours dire sur quoi porte un total (« Cette semaine : … faites sur … prévues »).
- Les fenêtres défilent à l'intérieur et gardent leurs coins arrondis.

## Graphiques
- Axe des dates en jj/mm.
- Couleurs sémantiques (très facile → sprint) et libellés de niveau en mots.

## Façon de travailler
- Une page à la fois, dans l'ordre du menu ; on retouche en local (localhost:5173), puis on commit, push et déploie une seule fois quand l'utilisateur dit que la page est finie.
- Données de test : `mongo-writer/scripts/seed_demo.py`.
