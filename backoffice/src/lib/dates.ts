/** L'API renvoie des dates UTC sans « Z » : on l'ajoute pour que le navigateur les lise en UTC. */
export function parseUtc(iso: string): Date {
  return new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : `${iso}Z`);
}
