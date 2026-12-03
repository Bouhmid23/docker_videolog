interface TrendLineProps {
  values: number[];
  color?: string;
  width?: number;
  height?: number;
}

/** Petite courbe de tendance (sans axes) : la condition physique des 14 derniers jours. */
export function TrendLine({ values, color = "#18abf8", width = 84, height = 26 }: TrendLineProps) {
  if (values.length < 2) {
    return <span style={{ color: "#6c7887", fontSize: 12 }}>—</span>;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * (width - 2) + 1;
      const y = height - 2 - ((v - min) / span) * (height - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg width={width} height={height} role="img" aria-label="Tendance de la condition physique sur 14 jours">
      <polyline points={pts} fill="none" stroke={color} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
