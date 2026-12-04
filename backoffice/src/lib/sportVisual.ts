import {
  Activity,
  Bike,
  CircleDot,
  Dumbbell,
  Flower2,
  Footprints,
  Mountain,
  Sailboat,
  Swords,
  Waves,
  type LucideIcon,
} from "lucide-react";

export interface SportVisual {
  icon: LucideIcon;
  color: string;
}

const VISUALS: Record<string, SportVisual> = {
  cyclisme: { icon: Bike, color: "#18abf8" },
  home_trainer: { icon: Bike, color: "#18abf8" },
  "course à pied": { icon: Footprints, color: "#ff922b" },
  tapis_course: { icon: Footprints, color: "#ff922b" },
  natation: { icon: Waves, color: "#22b8cf" },
  triathlon: { icon: Waves, color: "#22b8cf" },
  aviron: { icon: Sailboat, color: "#3ddc97" },
  aviron_indoor: { icon: Sailboat, color: "#3ddc97" },
  skierg: { icon: Sailboat, color: "#3ddc97" },
  musculation: { icon: Dumbbell, color: "#be4bdb" },
  cross_training: { icon: Dumbbell, color: "#be4bdb" },
  yoga_pilates: { icon: Flower2, color: "#f783ac" },
  boxe_combat: { icon: Swords, color: "#fa5252" },
  escalade: { icon: Mountain, color: "#a9876a" },
  football: { icon: CircleDot, color: "#82c91e" },
  rugby: { icon: CircleDot, color: "#82c91e" },
};

/** Icône et couleur d'un sport, pour reconnaître une séance au premier regard. */
export function sportVisual(sport: string | null | undefined): SportVisual {
  return VISUALS[sport ?? ""] ?? { icon: Activity, color: "#98a3b0" };
}
