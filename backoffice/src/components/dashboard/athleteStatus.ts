import type { CoachOverviewRow } from "../../types";

export type AthleteStatusKind = "overload" | "watch" | "no_data" | "ok";

export interface AthleteStatus {
  kind: AthleteStatusKind;
  label: string;
  color: string;
  /** Phrase simple expliquant le statut. */
  reasons: string[];
}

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

/** Statut en mots simples, calculé à partir des mêmes seuils que les alertes du serveur. */
export function getAthleteStatus(a: CoachOverviewRow): AthleteStatus {
  const sinceLast = daysSince(a.last_activity_at);
  if (sinceLast === null || sinceLast > 14) {
    return {
      kind: "no_data",
      label: "Pas de données",
      color: "gray",
      reasons: [sinceLast === null ? "Aucune séance enregistrée." : `Aucune séance depuis ${sinceLast} jours.`],
    };
  }
  if (a.tsb < -25) {
    return {
      kind: "overload",
      label: "Surcharge",
      color: "red",
      reasons: ["Très fatigué par rapport à sa condition : pensez à alléger les prochaines séances."],
    };
  }
  const reasons: string[] = [];
  if (a.flags.includes("high_ramp")) reasons.push("Sa charge augmente très vite cette semaine.");
  if (a.flags.includes("high_fatigue")) reasons.push("Il a signalé de la fatigue ou un mauvais sommeil.");
  if (a.flags.includes("missed_workouts")) reasons.push("Il a manqué des séances prévues cette semaine.");
  if (reasons.length > 0) return { kind: "watch", label: "À surveiller", color: "orange", reasons };
  return {
    kind: "ok",
    label: a.tsb >= 5 ? "Frais" : "Prêt",
    color: "teal",
    reasons: [a.tsb >= 5 ? "Bien reposé : prêt pour une séance exigeante." : "Rien à signaler."],
  };
}

const ORDER: Record<AthleteStatusKind, number> = { overload: 0, watch: 1, no_data: 2, ok: 3 };

export function statusPriority(a: CoachOverviewRow): number {
  return ORDER[getAthleteStatus(a).kind];
}

export function sortByPriority(rows: CoachOverviewRow[]): CoachOverviewRow[] {
  return [...rows].sort((x, y) => statusPriority(x) - statusPriority(y));
}
