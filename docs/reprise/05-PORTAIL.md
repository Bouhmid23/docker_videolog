# Portail web (`backoffice/`)

## Pile
React 18 + TypeScript + Vite, Mantine 7 (thème sombre), TanStack Query (appels API), TanStack Table 8 (tableaux), React Router, Firebase Auth, lucide-react (icônes), `@mantine/modals` (confirmations), `@mantine/notifications` (toasts).

## Organisation du code (`backoffice/src`)
| Dossier | Contenu |
|---|---|
| `App.tsx` | fournisseurs (Mantine, Modals, Query, Router, Auth) et toutes les routes |
| `auth/` | `AuthProvider` (utilisateur Firebase, profil `/v1/me`, organisation active), `Guards` (`RequireAuth`, `RequireRole`) |
| `pages/public/` | connexion, inscription, mot de passe oublié, confirmation d'e-mail (`VerifyEmailPage`, `AuthActionPage` sur `/auth/action`), invitation |
| `pages/onboarding/` | création de la première organisation |
| `pages/app/` | une page par rubrique (tableau de bord, membres, invitations, groupes, sessions, activités, calendrier, séances, plans, performance, organisation, profil) |
| `components/AppLayout.tsx` | en-tête (organisation, notifications, menu du compte), barre latérale, fil d'Ariane, titres de page |
| `components/live/` | page de séance live (LiveKit, avatar, télémétrie, ballons du coach, rejeu de la pose) |
| `components/analysis/`, `planning/`, `profile/` | graphiques, carte GPS, vidéo synchronisée, constructeur de séances |
| `components/ui/` | composants communs : `MultiSelect`, `DataTable`, `Skeletons`, `confirm` |
| `lib/` | `api.ts` (client HTTP avec jeton), `constants.ts` (sports, rôles), `firebase.ts`, utilitaires |
| `styles/videolog.css`, `theme.ts` | identité visuelle et réglages Mantine |

## Conventions d'expérience utilisateur (adoptées en décembre 2026)
- **Sélecteurs multiples** : toujours le composant `components/ui/MultiSelect` (jetons, recherche, chevron qui ouvre et ferme, effacement). Ne pas importer `MultiSelect` de Mantine directement.
- **Suppression, retrait, révocation** : toujours derrière `confirmAction(...)` (`components/ui/confirm.tsx`), avec un bouton nommé selon l'action (« Supprimer le plan »).
- **Tableaux de liste** : `components/ui/DataTable` (tri, recherche, colonnes affichables, pagination, défilement horizontal sur mobile). Définir les colonnes avec `ColumnDef` de TanStack Table.
- **Chargement** : `ListSkeleton` et `PageSkeleton` (pas de texte « Chargement… » ni de roue seule).
- **Icônes d'action** : toujours un `aria-label`.
- **Navigation** : le nom de l'utilisateur ouvre un menu (profil, organisation active, déconnexion) ; la barre latérale ne contient que les rubriques.
- Modales en plein écran sous 576 px, animations coupées si `prefers-reduced-motion`.

## Tableau de bord coach et fiche athlète (refaits le 3 décembre 2026)
- **Tableau de bord** (`DashboardPage`) : en haut, sessions à venir/en cours, invitations en attente et athlètes actifs ; puis la liste des athlètes triée par priorité (`components/dashboard/athleteStatus.ts` : `getAthleteStatus`, `sortByPriority`, `formatLastActivity`). Source des chiffres : `GET /v1/orgs/{org}/coach/overview` (`routers/analytics.py`, `coach_overview`).
- **Fiche athlète** (`AthleteDetailPage`) : statut + raison, 4 chiffres (condition physique = CTL, fatigue récente = ATL, forme du jour = TSB, charge 7 jours), courbe PMC 90 jours, dernières séances, séances prévues sur 14 jours, objectifs, sessions auxquelles l'athlète a participé, profil sportif (message neutre s'il est vide, plus de badge « données de santé »), carte des seuils. Elle réutilise la requête `["coach-overview", orgId]` du tableau de bord : mêmes chiffres partout.
- **Vocabulaire grand public** : jamais « CTL/ATL/TSB/TSS » à l'écran. Chaque chiffre a un « ? » (`components/ui/Help.tsx`) qui l'explique en une phrase.
- **Calcul** : score d'effort (TSS) par séance (puissance, sinon allure, sinon cardio, sinon ressenti) ; condition = moyenne lissée sur 42 jours, fatigue = sur 7 jours, forme = condition − fatigue. Alertes : forme < −25 (surcharge), condition qui monte de plus de 8 par semaine, fatigue déclarée, séances prévues non faites.

## Authentification côté portail
- Inscription : compte Firebase créé, puis e-mail de confirmation envoyé par notre SMTP (`POST /v1/me/verification-email`) ; repli sur l'e-mail Firebase si l'API est indisponible. Le lien ouvre `/auth/action` avec un bouton « Confirmer mon adresse » (le code n'est consommé qu'au clic, ce qui évite qu'un scanner de messagerie l'invalide).
- Les e-mails de réinitialisation de mot de passe passent encore par la page Firebase par défaut (non personnalisée).
- L'organisation active est mémorisée dans `localStorage` (`videolog_active_org_id`).

## Commandes
```bash
cd backoffice
npm ci
npm run dev        # serveur local, port 5173
npm run build      # tsc -b puis vite build : c'est la vérification de types réelle
npm run lint
```
**Piège :** `npm run typecheck` (`tsc --noEmit`) ne contrôle pas le dossier `src` avec la configuration actuelle ; une erreur de type ne remonte qu'avec `npm run build`. La CI lance les deux : seul le build protège réellement.
Après un `npm run build`, annuler les changements de `tsconfig.app.tsbuildinfo` (fichier généré versionné par erreur) avec `git checkout backoffice/tsconfig.app.tsbuildinfo`.

## Tests
Peu de tests côté portail (`backoffice/tests/` : codecs live, rejeu de pose, lancés par `node --test`). Pas de tests de composants : à ajouter (Vitest + Testing Library) en priorité pour `MultiSelect`, `DataTable` et `confirm`.
