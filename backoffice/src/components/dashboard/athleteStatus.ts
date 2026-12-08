// Quand le sportif s'est entraîné pour la dernière fois.
const DAY_MS = 86_400_000;

export function daysSince(iso?: string | null): number | null {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((Date.now() - t) / DAY_MS));
}

export function formatLastActivity(iso?: string | null): string {
  const d = daysSince(iso);
  if (d === null) return "Aucune séance";
  if (d === 0) return "Aujourd'hui";
  if (d === 1) return "Hier";
  return `Il y a ${d} jours`;
}
