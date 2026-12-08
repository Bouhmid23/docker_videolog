import { useEffect, useMemo, useRef, useState } from "react";
import { Group, Paper, Stack, Text } from "@mantine/core";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import type { DailyMetricPoint } from "../../types";

export interface PmcChartProps {
  items: DailyMetricPoint[];
}

export function PmcChart({ items }: PmcChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const plotRef = useRef<uPlot | null>(null);
  const [hover, setHover] = useState<{ i: number; left: number; flip: boolean } | null>(null);

  const data = useMemo<uPlot.AlignedData>(() => {
    const ts: number[] = [];
    const ctl: number[] = [];
    const atl: number[] = [];
    const tsb: number[] = [];
    for (const p of items) {
      ts.push(Math.floor(new Date(`${p.date}T00:00:00Z`).getTime() / 1000));
      ctl.push(p.ctl);
      atl.push(p.atl);
      tsb.push(p.tsb);
    }
    return [ts, ctl, atl, tsb];
  }, [items]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || items.length === 0) return;

    const width = Math.max(320, container.clientWidth || 720);
    const opts: uPlot.Options = {
      width,
      height: 260,
      padding: [12, 12, 0, 0],
      legend: { show: false },
      scales: {
        x: { time: true },
        y: { auto: true },
      },
      axes: [
        {
          stroke: "#6b7280",
          grid: { stroke: "#1f2937", width: 1 },
          space: 70,
          // Dates à la française : jour/mois (uPlot affiche mois/jour par défaut)
          values: (_u, splits) =>
            splits.map((t) => {
              const d = new Date(t * 1000);
              const dd = String(d.getUTCDate()).padStart(2, "0");
              const mm = String(d.getUTCMonth() + 1).padStart(2, "0");
              return `${dd}/${mm}`;
            }),
        },
        {
          stroke: "#98a3b0",
          grid: { stroke: "#1f2937", width: 1 },
          size: 46,
        },
      ],
      cursor: { drag: { x: false, y: false } },
      hooks: {
        setCursor: [
          (u) => {
            const i = u.cursor.idx;
            const left = u.cursor.left ?? -1;
            if (i == null || left < 0) return setHover(null);
            setHover({ i, left: u.over.offsetLeft + left, flip: left > u.over.clientWidth / 2 });
          },
        ],
        // Trait « aujourd'hui » : à droite, ce n'est qu'une estimation.
        draw: [
          (u) => {
            const x = u.valToPos(Date.now() / 1000, "x", true);
            if (x < u.bbox.left || x > u.bbox.left + u.bbox.width) return;
            u.ctx.save();
            u.ctx.strokeStyle = "#fcc419";
            u.ctx.lineWidth = 2 * devicePixelRatio;
            u.ctx.beginPath();
            u.ctx.moveTo(x, u.bbox.top);
            u.ctx.lineTo(x, u.bbox.top + u.bbox.height);
            u.ctx.stroke();
            u.ctx.restore();
          },
        ],
      },
      series: [
        {},
        { label: "Forme de fond", stroke: "#18abf8", width: 2.2 },
        { label: "Fatigue récente", stroke: "#ff922b", width: 1.8 },
        { label: "Fraîcheur", stroke: "#3ddc97", width: 1.8 },
      ],
    };

    const plot = new uPlot(opts, data, container);
    plotRef.current = plot;

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.floor(entry.contentRect.width);
        if (w > 100 && plotRef.current) {
          plotRef.current.setSize({ width: w, height: 260 });
        }
      }
    });
    ro.observe(container);

    return () => {
      ro.disconnect();
      plot.destroy();
      plotRef.current = null;
    };
  }, [data, items.length]);

  return (
    <Stack gap="xs">
      <Group gap="md">
        <Group gap={6}>
          <div style={{ width: 12, height: 3, backgroundColor: "#18abf8", borderRadius: 2 }} />
          <Text size="xs" c="dimmed">Niveau</Text>
        </Group>
        <Group gap={6}>
          <div style={{ width: 12, height: 3, backgroundColor: "#ff922b", borderRadius: 2 }} />
          <Text size="xs" c="dimmed">Fatigue</Text>
        </Group>
        <Group gap={6}>
          <div style={{ width: 12, height: 3, backgroundColor: "#3ddc97", borderRadius: 2 }} />
          <Text size="xs" c="dimmed">Fraîcheur</Text>
        </Group>
        <Group gap={6}>
          <div style={{ width: 3, height: 12, backgroundColor: "#fcc419", borderRadius: 2 }} />
          <Text size="xs" c="dimmed">Aujourd&apos;hui (après : estimation)</Text>
        </Group>
      </Group>

      <Paper
        withBorder
        p="xs"
        radius="md"
        style={{ backgroundColor: "#10141a", overflow: "hidden" }}
      >
        <div style={{ position: "relative" }}>
          <div ref={containerRef} style={{ width: "100%" }} />
          {hover && items[hover.i] && (
            <Paper
              withBorder
              shadow="md"
              px="xs"
              py={4}
              radius="sm"
              style={{
                position: "absolute",
                top: 8,
                left: hover.left,
                transform: hover.flip ? "translateX(calc(-100% - 10px))" : "translateX(10px)",
                pointerEvents: "none",
                whiteSpace: "nowrap",
                zIndex: 5,
              }}
            >
              <Text size="xs" fw={700}>
                {new Date(`${items[hover.i].date}T00:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}
              </Text>
              <Text size="xs" c="#18abf8">Niveau : {Math.round(items[hover.i].ctl)}</Text>
              <Text size="xs" c="#ff922b">Fatigue : {Math.round(items[hover.i].atl)}</Text>
              <Text size="xs" c="#3ddc97">Fraîcheur : {Math.round(items[hover.i].tsb)}</Text>
            </Paper>
          )}
        </div>
      </Paper>
    </Stack>
  );
}
