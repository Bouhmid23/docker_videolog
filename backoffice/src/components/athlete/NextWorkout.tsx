import { Badge, Group, Stack, Text, ThemeIcon } from "@mantine/core";
import { ArrowUpRight, Clock } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { formatSportLabel } from "../../lib/constants";
import { sportVisual } from "../../lib/sportVisual";
import type { PlannedWorkout } from "../../types";

export function daysUntil(dateStr: string): number {
  const [y, m, d] = dateStr.split("-").map(Number);
  const target = new Date(y, m - 1, d).getTime();
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return Math.round((target - today) / 86_400_000);
}

function whenLabel(dateStr: string): string {
  const n = daysUntil(dateStr);
  if (n <= 0) return "Aujourd'hui";
  if (n === 1) return "Demain";
  if (n < 7) {
    const day = new Date(`${dateStr}T00:00:00`).toLocaleDateString("fr-FR", { weekday: "long" });
    return `${day.charAt(0).toUpperCase()}${day.slice(1)} · dans ${n} jours`;
  }
  return `Dans ${n} jours`;
}

function shortDate(dateStr: string): string {
  return new Date(`${dateStr}T00:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
}

function fmtDuration(s: number): string {
  const total = Math.round(s / 60);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

/** La prochaine séance en grand, puis les suivantes en petit. */
export function NextWorkout({ workouts }: { workouts: PlannedWorkout[] }) {
  const navigate = useNavigate();
  const [next, ...rest] = workouts;
  const openInCalendar = (w: PlannedWorkout) => navigate(`/app/calendar?uid=${encodeURIComponent(w.uid)}&date=${w.date}`);
  if (!next) return null;
  const { icon: Icon, color } = sportVisual(next.sport);
  return (
    <Stack gap="sm">
      <Group
        className="vl-row vl-row-bordered"
        wrap="nowrap"
        gap="md"
        p="md"
        onClick={() => openInCalendar(next)}
        style={{ background: `linear-gradient(135deg, ${color}18, transparent 60%)` }}
      >
        <ThemeIcon size={60} radius="lg" variant="light" style={{ color, backgroundColor: `${color}26`, flexShrink: 0 }}>
          <Icon size={30} aria-hidden />
        </ThemeIcon>
        <Stack gap={4} style={{ minWidth: 0, flex: 1 }}>
          <Text size="xs" fw={700} tt="uppercase" c={color} style={{ letterSpacing: "0.06em" }}>
            {whenLabel(next.date)}
            {next.start_time ? ` · ${next.start_time}` : ""}
          </Text>
          <Text fz={20} fw={700} lh={1.2} truncate>
            {next.title}
          </Text>
          <Group gap="sm" wrap="wrap">
            <Text size="xs" c="dimmed">
              {formatSportLabel(next.sport)}
            </Text>
            {next.estimated_duration_s ? (
              <Group gap={4} wrap="nowrap">
                <Clock size={13} aria-hidden color="#98a3b0" />
                <Text size="xs" fw={600}>
                  {fmtDuration(next.estimated_duration_s)}
                </Text>
              </Group>
            ) : null}
          </Group>
        </Stack>
        <ArrowUpRight size={18} aria-hidden color="#98a3b0" style={{ flexShrink: 0, alignSelf: "flex-start" }} />
      </Group>

      {rest.length > 0 && (
        <Stack gap={4}>
          <Text size="xs" c="dimmed" fw={700} tt="uppercase" style={{ letterSpacing: "0.06em" }}>
            Ensuite
          </Text>
          {rest.slice(0, 3).map((w) => {
            const v = sportVisual(w.sport);
            return (
              <Group
                key={w.id}
                className="vl-row"
                justify="space-between"
                wrap="nowrap"
                p="xs"
                onClick={() => openInCalendar(w)}
              >
                <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
                  <v.icon size={16} color={v.color} aria-hidden style={{ flexShrink: 0 }} />
                  <Text size="sm" fw={600} truncate>
                    {w.title}
                  </Text>
                </Group>
                <Badge color="gray" variant="light" style={{ flexShrink: 0 }}>
                  {daysUntil(w.date) === 1 ? "Demain" : shortDate(w.date)}
                </Badge>
              </Group>
            );
          })}
        </Stack>
      )}
    </Stack>
  );
}
