import { levelOfPct } from "../../lib/effort";
import type { WorkoutBlockPreview } from "../../types";

export interface WorkoutIntensityBarProps {
  blocks: WorkoutBlockPreview[];
  height?: number;
}

export function WorkoutIntensityBar({
  blocks,
  height = 36,
}: WorkoutIntensityBarProps) {
  if (!blocks || blocks.length === 0) return null;
  const totalDur = blocks.reduce((acc, b) => acc + Math.max(1, b.duration_s), 0);

  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-end",
        gap: 1,
        height,
        width: "100%",
        backgroundColor: "#0f1318",
        borderRadius: 4,
        padding: 2,
        overflow: "hidden",
      }}
    >
      {blocks.map((b) => {
        const wPct = (Math.max(1, b.duration_s) / totalDur) * 100;
        const hPct = 10 + levelOfPct(b.intensity_pct).flames * 22.5;
        return (
          <div
            key={b.index}
            style={{
              width: `${wPct}%`,
              height: `${hPct}%`,
              backgroundColor: levelOfPct(b.intensity_pct).color,
              borderRadius: 2,
            }}
          />
        );
      })}
    </div>
  );
}
