// Les mêmes mots pour la forme sur toutes les pages.
import type { AthleteKpiRow } from "../../types";

export type StatusKey = "tired" | "rested" | "normal" | "none";

export const STATUS: Record<StatusKey, { label: string; face: string; color: string; advice: string }> = {
  tired: { label: "Très fatigué", face: "😫", color: "red", advice: "Allégez ses prochaines séances." },
  rested: { label: "Reposé", face: "😄", color: "teal", advice: "Prêt pour une grosse séance ou une compétition." },
  normal: { label: "Entraînement normal", face: "🙂", color: "blue", advice: "Rien à changer pour le moment." },
  none: { label: "Pas assez de données", face: "😶", color: "gray", advice: "Il faut des activités avec cardio ou puissance pour juger sa forme." },
};

export function statusOf(hasData: boolean, freshness: number): StatusKey {
  if (!hasData) return "none";
  if (freshness < -25) return "tired";
  return freshness > 5 ? "rested" : "normal";
}

export const rowStatus = (r: AthleteKpiRow) => statusOf(r.tss_28d > 0 || r.ctl >= 1, r.tsb);
