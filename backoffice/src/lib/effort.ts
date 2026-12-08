export interface EffortLevel {
  label: "Facile" | "Modéré" | "Dur" | "Très dur";
  flames: 1 | 2 | 3 | 4;
  color: string;
}

/** Une seule échelle partout (barres, mots, formulaire) : intensité en % de l'effort seuil. */
export function levelOfPct(pct: number): EffortLevel {
  if (pct < 74) return { label: "Facile", flames: 1, color: "#3ddc97" };
  if (pct < 87) return { label: "Modéré", flames: 2, color: "#fcc419" };
  if (pct < 97) return { label: "Dur", flames: 3, color: "#ff922b" };
  return { label: "Très dur", flames: 4, color: "#fa5252" };
}

/**
 * Difficulté d'une séance prévue : celle de ses efforts, sans l'échauffement, la récupération ni le retour au calme.
 */
export function sessionEffort(blocks: { kind: string; duration_s: number; intensity_pct: number }[]): EffortLevel | null {
  const efforts = blocks.filter((b) => b.kind === "active");
  const used = efforts.length ? efforts : blocks;
  const total = used.reduce((n, b) => n + b.duration_s, 0);
  if (!total) return null;
  return levelOfPct(used.reduce((n, b) => n + b.intensity_pct * b.duration_s, 0) / total);
}

/**
 * Niveau d'effort en mots simples. On regarde l'intensité moyenne (points d'effort par heure :
 * 100 = une heure à son effort seuil), pas le total, pour qu'une longue sortie tranquille reste « facile ».
 */
export function effortLevel(tss: number | null | undefined, durationS: number): EffortLevel | null {
  if (tss == null || durationS < 300) return null;
  // intensité moyenne retrouvée à partir des points d'effort par heure
  return levelOfPct(Math.sqrt(tss / (durationS / 3600) / 100) * 100);
}
