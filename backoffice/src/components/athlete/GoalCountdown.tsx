import { Badge, Group, RingProgress, Stack, Text } from "@mantine/core";
import { daysUntil } from "./NextWorkout";

export interface GoalLike {
  id: string;
  title: string;
  date: string;
  priority: string;
}

const PRIORITY: Record<string, { label: string; color: string }> = {
  A: { label: "Objectif principal", color: "red" },
  B: { label: "Objectif important", color: "orange" },
  C: { label: "Objectif secondaire", color: "gray" },
};

function longDate(dateStr: string): string {
  return new Date(`${dateStr}T00:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
}

/** Le prochain objectif en compte à rebours, puis les suivants en petit. */
export function GoalCountdown({ goals }: { goals: GoalLike[] }) {
  const upcoming = goals.filter((g) => daysUntil(g.date) >= 0).sort((a, b) => a.date.localeCompare(b.date));
  const [main, ...rest] = upcoming;
  if (!main) return null;
  const days = daysUntil(main.date);
  const pr = PRIORITY[main.priority] ?? PRIORITY.C;
  // L'anneau se remplit à l'approche de l'échéance (fenêtre de 6 mois)
  const value = 100 - (Math.min(days, 180) / 180) * 100;
  const ringColor = days <= 14 ? "#fa5252" : days <= 45 ? "#ff922b" : "#18abf8";
  return (
    <Stack gap="sm">
      <Group wrap="nowrap" gap="md" p="md" className="vl-row-bordered" style={{ borderRadius: 8, border: "1px solid var(--vl-line)" }}>
        <RingProgress
          size={92}
          thickness={9}
          roundCaps
          sections={[{ value: Math.max(value, 3), color: ringColor }]}
          label={
            <Stack gap={0} align="center">
              <Text fz={24} fw={800} lh={1}>
                {days}
              </Text>
              <Text size="10px" c="dimmed" tt="uppercase" fw={700}>
                {days <= 1 ? "jour" : "jours"}
              </Text>
            </Stack>
          }
        />
        <Stack gap={4} style={{ minWidth: 0, flex: 1 }}>
          <Badge color={pr.color} variant="light" size="sm" w="fit-content">
            {pr.label}
          </Badge>
          <Text fz={18} fw={700} lh={1.2}>
            {main.title}
          </Text>
          <Text size="xs" c="dimmed">
            {days === 0 ? "C'est aujourd'hui !" : days === 1 ? "C'est demain · " : ""}
            {longDate(main.date)}
          </Text>
        </Stack>
      </Group>
      {rest.length > 0 && (
        <Stack gap={4}>
          {rest.slice(0, 3).map((g) => (
            <Group key={g.id} justify="space-between" wrap="nowrap" px="xs">
              <Text size="sm" fw={600} truncate>
                {g.title}
              </Text>
              <Text size="xs" c="dimmed" style={{ flexShrink: 0 }}>
                dans {daysUntil(g.date)} jours
              </Text>
            </Group>
          ))}
        </Stack>
      )}
    </Stack>
  );
}
