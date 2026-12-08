/* Déroulé d'une séance en mots simples (calendrier et séances types) */
import type { WorkoutBlockPreview } from "../types";

/** Toujours en minutes : 45 secondes s'écrit « 0,75 min ». */
const minutes = (sec: number) => `${(sec / 60).toLocaleString("fr-FR", { maximumFractionDigits: 2 })} min`;

function intensityWord(pct: number): string {
  if (pct < 76) return "allure facile";
  if (pct < 91) return "allure soutenue";
  if (pct < 106) return "dur";
  return "très dur";
}

function blockLabel(b: WorkoutBlockPreview): string {
  const base =
    b.kind === "warmup"
      ? "échauffement"
      : b.kind === "cooldown"
        ? "retour au calme"
        : b.kind === "recovery"
          ? "récupération"
          : b.kind === "rest"
            ? "repos"
            : intensityWord(b.intensity_pct);
  return `${minutes(b.duration_s)} ${base}`;
}

/** Regroupe les répétitions : « 6 fois : 3 min dur + 2 min récupération ». */
export function summarizeBlocks(blocks: WorkoutBlockPreview[]): string[] {
  const same = (a: WorkoutBlockPreview, b: WorkoutBlockPreview) =>
    a.kind === b.kind && a.duration_s === b.duration_s && Math.abs(a.intensity_pct - b.intensity_pct) < 3;
  const out: string[] = [];
  let i = 0;
  while (i < blocks.length) {
    let done = false;
    for (const len of [2, 1]) {
      if (i + len > blocks.length) continue;
      let k = 1;
      while (
        i + (k + 1) * len <= blocks.length &&
        Array.from({ length: len }).every((_, j) => same(blocks[i + j], blocks[i + k * len + j]))
      ) {
        k += 1;
      }
      if (k >= 2) {
        out.push(`${k} fois : ${blocks.slice(i, i + len).map(blockLabel).join(" + ")}`);
        i += k * len;
        done = true;
        break;
      }
    }
    if (!done) {
      out.push(blockLabel(blocks[i]));
      i += 1;
    }
  }
  return out;
}
