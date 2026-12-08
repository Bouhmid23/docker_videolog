/* Une couleur par plan (différente des couleurs de statut), la même dans le calendrier et sur la page Plans */
const PLAN_COLORS = ["#9775fa", "#f783ac", "#66d9e8", "#a9e34b", "#748ffc", "#e599f7"];

/** `plans` dans l'ordre de l'API (le plus récent d'abord) : l'ordre de création donne une couleur stable. */
export function planColor(plans: { id: string }[], id: string): string {
  const i = plans.length - 1 - plans.findIndex((p) => p.id === id);
  return PLAN_COLORS[i % PLAN_COLORS.length];
}
