import { Badge, Group, SimpleGrid, Stack, Text, ThemeIcon } from "@mantine/core";
import { Clock, Flame, Route } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { effortLevel } from "../../lib/effort";
import { formatSportLabel } from "../../lib/constants";
import { parseUtc } from "../../lib/dates";
import { sportVisual } from "../../lib/sportVisual";
import type { ActivitySummary } from "../../types";

function relativeDay(iso: string): string {
  const d = parseUtc(iso);
  const now = new Date();
  const a = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const b = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const days = Math.round((b - a) / 86_400_000);
  if (days <= 0) return "Aujourd'hui";
  if (days === 1) return "Hier";
  if (days <= 14) return `Il y a ${days} jours`;
  return d.toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
}

function fmtDuration(s: number): string {
  const total = Math.round(s / 60);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

/** Dernières séances sous forme de cartes : sport reconnaissable, durée, distance, effort en mots. */
export function SessionCards({ items, max = 6 }: { items: ActivitySummary[]; max?: number }) {
  const navigate = useNavigate();
  return (
    <SimpleGrid cols={{ base: 1, sm: 2, xl: 3 }} spacing="sm">
      {items.slice(0, max).map((a) => {
        const { icon: Icon, color } = sportVisual(a.sport);
        const effort = effortLevel(a.metrics?.tss, a.duration_s);
        return (
          <Group
            key={a.id}
            className="vl-row vl-row-bordered"
            wrap="nowrap"
            align="center"
            gap="sm"
            p="sm"
            onClick={() => navigate(`/app/activities/${a.id}`)}
          >
            <ThemeIcon
              size={46}
              radius="md"
              variant="light"
              style={{ color, backgroundColor: `${color}22`, flexShrink: 0 }}
            >
              <Icon size={24} aria-hidden />
            </ThemeIcon>
            <Stack gap={4} style={{ minWidth: 0, flex: 1 }}>
              <Text size="sm" fw={700} truncate>
                {a.title}
              </Text>
              <Text size="xs" c="dimmed" truncate>
                {relativeDay(a.start_time)} · {formatSportLabel(a.sport)}
              </Text>
              <Group gap={10} wrap="wrap">
                <Group gap={4} wrap="nowrap">
                  <Clock size={13} aria-hidden color="#98a3b0" />
                  <Text size="xs" fw={600}>
                    {fmtDuration(a.duration_s)}
                  </Text>
                </Group>
                {a.distance_m > 0 && (
                  <Group gap={4} wrap="nowrap">
                    <Route size={13} aria-hidden color="#98a3b0" />
                    <Text size="xs" fw={600}>
                      {(a.distance_m / 1000).toFixed(1).replace(".", ",")} km
                    </Text>
                  </Group>
                )}
                {effort && (
                  <Badge
                    size="sm"
                    variant="light"
                    style={{ color: effort.color, backgroundColor: `${effort.color}22` }}
                    leftSection={
                      <span style={{ display: "inline-flex" }} aria-hidden>
                        {Array.from({ length: effort.flames }).map((_, i) => (
                          <Flame key={i} size={11} fill={effort.color} />
                        ))}
                      </span>
                    }
                  >
                    {effort.label}
                  </Badge>
                )}
              </Group>
            </Stack>
          </Group>
        );
      })}
    </SimpleGrid>
  );
}
