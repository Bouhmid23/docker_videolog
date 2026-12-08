/** Les règles d'un mot de passe, communes à tous les écrans où l'on en choisit un. */
export const PASSWORD_RULES = [
  { label: "12 caractères au moins", ok: (p: string) => p.length >= 12 },
  { label: "Une majuscule et une minuscule", ok: (p: string) => /\p{Lu}/u.test(p) && /\p{Ll}/u.test(p) },
  { label: "Un chiffre", ok: (p: string) => /\d/.test(p) },
  { label: "Un symbole (! ? @ # …)", ok: (p: string) => /[^\p{L}\p{N}\s]/u.test(p) },
];

export const isStrongPassword = (password: string) => PASSWORD_RULES.every((r) => r.ok(password));

export const WEAK_PASSWORD = "Le mot de passe ne respecte pas encore toutes les règles.";
