export interface EffortLevel {
  label: "Facile" | "Modéré" | "Dur" | "Très dur";
  flames: 1 | 2 | 3 | 4;
  color: string;
}

/**
 * Niveau d'effort en mots simples. On regarde l'intensité moyenne (points d'effort par heure :
 * 100 = une heure à son effort seuil), pas le total, pour qu'une longue sortie tranquille reste « facile ».
 */
export function effortLevel(tss: number | null | undefined, durationS: number): EffortLevel | null {
  if (tss == null || durationS < 300) return null;
  const perHour = tss / (durationS / 3600);
  if (perHour < 55) return { label: "Facile", flames: 1, color: "#3ddc97" };
  if (perHour < 75) return { label: "Modéré", flames: 2, color: "#fcc419" };
  if (perHour < 95) return { label: "Dur", flames: 3, color: "#ff922b" };
  return { label: "Très dur", flames: 4, color: "#fa5252" };
}
