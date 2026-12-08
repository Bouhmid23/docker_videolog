import { Group, Text, Tooltip } from "@mantine/core";
import { Check, X } from "lucide-react";
import { useNavigate } from "react-router-dom";
import type { CalendarResponse } from "../../types";

export function ymd(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

/** Lundi de la semaine en cours (heure locale). */
export function mondayOfThisWeek(now = new Date()): Date {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d;
}

type DayState = "done" | "missed" | "planned" | "rest";

const COLORS: Record<DayState, { fg: string; bg: string; border: string }> = {
  done: { fg: "#3ddc97", bg: "rgba(61,220,151,0.14)", border: "rgba(61,220,151,0.45)" },
  missed: { fg: "#fa5252", bg: "rgba(250,82,82,0.14)", border: "rgba(250,82,82,0.45)" },
  planned: { fg: "#18abf8", bg: "rgba(24,171,248,0.08)", border: "rgba(24,171,248,0.45)" },
  rest: { fg: "#6b7684", bg: "transparent", border: "#232b35" },
};

function fmtDuration(s: number): string {
  const total = Math.round(s / 60);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

/** La semaine de l'athlète en 7 pastilles : fait, manqué, prévu, repos. */
export function WeekStrip({ data, uid }: { data: CalendarResponse | undefined; uid: string }) {
  const navigate = useNavigate();
  const monday = mondayOfThisWeek();
  const todayStr = ymd(new Date());
  const days = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(monday);
    d.setDate(monday.getDate() + i);
    const text = d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "short" });
    return { date: ymd(d), text: text.charAt(0).toUpperCase() + text.slice(1) };
  });

  const planned = data?.planned_workouts ?? [];
  const activities = data?.activities ?? [];

  const cells = days.map((day) => {
    const acts = activities.filter((a) => a.date === day.date);
    const plans = planned.filter((w) => w.date === day.date);
    let state: DayState = "rest";
    if (acts.length > 0 || plans.some((w) => w.status === "done" || w.status === "partial")) state = "done";
    else if (plans.some((w) => w.status === "missed" || (w.status === "planned" && day.date < todayStr))) state = "missed";
    else if (plans.some((w) => w.status === "planned")) state = "planned";
    const label = acts[0]?.title ?? plans[0]?.title ?? "";
    return { ...day, state, label, activityId: acts[0]?.id, isToday: day.date === todayStr };
  });

  const weekActs = activities.filter((a) => a.date >= days[0].date && a.date <= days[6].date);
  const totalS = weekActs.reduce((n, a) => n + (a.duration_s || 0), 0);
  const totalKm = weekActs.reduce((n, a) => n + (a.distance_m || 0), 0) / 1000;
  const left = cells.filter((c) => c.state === "planned").length;

  const summary =
    weekActs.length === 0
      ? "Pas encore de séance cette semaine."
      : [
          `${weekActs.length} séance${weekActs.length > 1 ? "s" : ""}`,
          fmtDuration(totalS),
          totalKm >= 0.1 ? `${totalKm.toFixed(1).replace(".", ",")} km` : null,
        ]
          .filter(Boolean)
          .join(" · ");

  return (
    <div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(7, minmax(76px, 1fr))", gap: 8, overflowX: "auto", paddingBottom: 2 }}>
        {cells.map((c) => {
          const col = COLORS[c.state];
          const open = () => {
            if (c.activityId) navigate(`/app/activities/${c.activityId}`);
            else if (c.state !== "rest") navigate(`/app/calendar?uid=${encodeURIComponent(uid)}&date=${c.date}`);
          };
          return (
            <Tooltip key={c.date} label={c.label || "Repos"} withArrow openDelay={150}>
              <div
                className={c.state !== "rest" ? "vl-row" : undefined}
                onClick={open}
                style={{
                  textAlign: "center",
                  padding: "10px 4px 8px",
                  borderRadius: 12,
                  border: `1px solid ${c.isToday ? "#18abf8" : col.border}`,
                  background: col.bg,
                  boxShadow: c.isToday ? "0 0 0 1px #18abf8" : undefined,
                  minWidth: 0,
                }}
              >
                <Text size="xs" fw={700} c={c.isToday ? "#18abf8" : "#eef2f6"} lh={1.3} mb={6}>
                  {c.text}
                </Text>
                <div
                  style={{
                    margin: "2px auto 0",
                    width: 26,
                    height: 26,
                    borderRadius: "50%",
                    display: "grid",
                    placeItems: "center",
                    color: col.fg,
                    border: c.state === "planned" ? `2px dashed ${col.fg}` : c.state === "rest" ? "none" : `2px solid ${col.fg}`,
                  }}
                  aria-label={c.state === "done" ? "Fait" : c.state === "missed" ? "Manqué" : c.state === "planned" ? "Prévu" : "Repos"}
                >
                  {c.state === "done" && <Check size={15} strokeWidth={3} />}
                  {c.state === "missed" && <X size={15} strokeWidth={3} />}
                  {c.state === "rest" && <span style={{ width: 6, height: 2, background: col.fg, borderRadius: 2 }} />}
                </div>
                <Text size="10px" c="dimmed" lh={1.2} mt={6} truncate style={{ minHeight: 12 }}>
                  {c.label}
                </Text>
              </div>
            </Tooltip>
          );
        })}
      </div>
      <Group justify="space-between" mt="sm" gap="xs">
        <Text size="sm" fw={600}>
          {summary}
        </Text>
        <Text size="xs" c="dimmed">
          {left > 0 ? `${left} encore à venir` : weekActs.length > 0 ? "Plus rien de prévu cette semaine" : ""}
        </Text>
      </Group>
    </div>
  );
}
