import { Anchor, Avatar, Badge, Button, Drawer, Group, Paper, Stack, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronRight, Mail, X } from "lucide-react";
import { Link } from "react-router-dom";
import { apiFetch, ApiError } from "../../lib/api";
import { parseUtc } from "../../lib/dates";
import type { CoachOverviewRow, GoalItem, PlannedWorkout } from "../../types";

/** Ce que le panneau montre : la ligne du tableau de bord sur laquelle on a cliqué. */
export type Panel =
  | { type: "day"; title: string; workouts: PlannedWorkout[] }
  | { type: "confirm" }
  | { type: "tired"; uids: string[] }
  | { type: "news"; uids: string[] }
  | { type: "goals" };

const TITLES = {
  confirm: "Ces séances ont-elles eu lieu ?",
  tired: "Alléger les prochaines séances",
  news: "Prendre des nouvelles",
  goals: "Résultats à noter",
};

const STATE: Record<string, { label: string; color: string }> = {
  done: { label: "Faite", color: "teal" },
  partial: { label: "Faite en partie", color: "teal" },
  missed: { label: "Manquée", color: "red" },
  cancelled: { label: "Annulée", color: "gray" },
  planned: { label: "Pas encore faite", color: "gray" },
};

const initials = (name: string) => name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
const day = (iso: string) => parseUtc(iso).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
const calendarOf = (uid: string, date?: string) => `/app/calendar?uid=${uid}${date ? `&date=${date}` : ""}`;

function Person({ name }: { name: string }) {
  return (
    <Group gap="xs" wrap="nowrap">
      <Avatar size={30} radius="xl" color="blue">
        {initials(name)}
      </Avatar>
      <Text fw={700} size="sm">
        {name}
      </Text>
    </Group>
  );
}

/** Une ligne qui mène au calendrier. */
function Go({ to, children, aside }: { to: string; children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <Anchor component={Link} to={to} underline="never" c="inherit">
      <Paper withBorder radius="md" p="sm" className="vl-row">
        <Group justify="space-between" wrap="nowrap" gap="sm">
          <div style={{ minWidth: 0 }}>{children}</div>
          <Group gap={6} wrap="nowrap">
            {aside}
            <ChevronRight size={16} style={{ opacity: 0.5, flexShrink: 0 }} />
          </Group>
        </Group>
      </Paper>
    </Anchor>
  );
}

const Empty = ({ children }: { children: React.ReactNode }) => (
  <Text size="sm" c="dimmed">
    {children}
  </Text>
);

export function ActionPanel({
  orgId,
  panel,
  onClose,
  nameOf,
  emailOf,
  toConfirm,
  upcoming,
  overview,
  pendingGoals,
}: {
  orgId: string;
  panel: Panel | null;
  onClose: () => void;
  nameOf: (uid: string) => string;
  emailOf: (uid: string) => string | null;
  toConfirm: PlannedWorkout[];
  upcoming: PlannedWorkout[];
  overview: CoachOverviewRow[];
  pendingGoals: GoalItem[];
}) {
  const queryClient = useQueryClient();
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "done" | "missed" }) =>
      apiFetch(`/v1/orgs/${orgId}/workouts/planned/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: () =>
      Promise.all(
        ["dashboard-week", "dashboard-today", "coach-overview", "athletes-kpis", "calendar"].map((key) =>
          queryClient.invalidateQueries({ queryKey: [key] }),
        ),
      ),
    onError: (err) =>
      notifications.show({
        color: "red",
        message: err instanceof ApiError ? err.detail : "Impossible d'enregistrer la réponse.",
      }),
  });

  const content = () => {
    if (!panel) return null;

    if (panel.type === "day")
      return panel.workouts.map((w) => {
        const state = STATE[w.status] ?? STATE.planned;
        return (
          <Go
            key={w.id}
            // Faite avec une sortie reçue : on va à ce qui a été réalisé ; sinon au calendrier.
            to={w.activity_id ? `/app/activities/${w.activity_id}` : calendarOf(w.uid, w.date)}
            aside={
              <Badge variant="light" color={state.color}>
                {state.label}
              </Badge>
            }
          >
            <Person name={nameOf(w.uid)} />
          </Go>
        );
      });

    if (panel.type === "confirm") {
      if (toConfirm.length === 0) return <Empty>Tout est confirmé.</Empty>;
      const uids = [...new Set(toConfirm.map((w) => w.uid))].sort((a, b) => nameOf(a).localeCompare(nameOf(b), "fr"));
      return uids.map((uid) => (
        <Stack key={uid} gap={6}>
          <Person name={nameOf(uid)} />
          {toConfirm
            .filter((w) => w.uid === uid)
            .map((w) => (
              <Paper key={w.id} withBorder radius="md" p="sm">
                <Text size="sm" fw={600}>
                  {w.title}
                </Text>
                <Text size="xs" c="dimmed" mb={8}>
                  {day(w.date)}
                </Text>
                <Group gap="xs" grow>
                  {(["done", "missed"] as const).map((status) => (
                    <Button
                      key={status}
                      size="xs"
                      variant="light"
                      color={STATE[status].color}
                      leftSection={status === "done" ? <Check size={14} /> : <X size={14} />}
                      loading={setStatus.isPending && setStatus.variables?.id === w.id && setStatus.variables.status === status}
                      disabled={setStatus.isPending}
                      onClick={() => setStatus.mutate({ id: w.id, status })}
                    >
                      {STATE[status].label}
                    </Button>
                  ))}
                </Group>
              </Paper>
            ))}
        </Stack>
      ));
    }

    if (panel.type === "tired")
      return panel.uids.map((uid) => {
        const next = upcoming.filter((w) => w.uid === uid);
        return (
          <Stack key={uid} gap={6}>
            <Person name={nameOf(uid)} />
            {next.length === 0 && <Empty>Aucune séance prévue dans les 7 prochains jours.</Empty>}
            {next.map((w) => (
              <Go key={w.id} to={calendarOf(uid, w.date)}>
                <Text size="sm" fw={600} truncate>
                  {w.title}
                </Text>
                <Text size="xs" c="dimmed">
                  {day(w.date)} · {Math.round(w.estimated_duration_s / 60)} min
                </Text>
              </Go>
            ))}
          </Stack>
        );
      });

    if (panel.type === "news")
      return panel.uids.map((uid) => {
        const w = overview.find((a) => a.uid === uid)?.latest_wellness;
        const email = emailOf(uid);
        return (
          <Paper key={uid} withBorder radius="md" p="sm">
            <Stack gap={8}>
              <Person name={nameOf(uid)} />
              {w && (
                <>
                  <Text size="xs" c="dimmed">
                    Signalé le {day(w.date)}
                  </Text>
                  <Group gap="xs">
                    {w.fatigue != null && (
                      <Badge variant="light" color={w.fatigue >= 4 ? "red" : "gray"}>
                        Fatigue {w.fatigue} / 5
                      </Badge>
                    )}
                    {w.sleep_quality != null && (
                      <Badge variant="light" color={w.sleep_quality <= 2 ? "red" : "gray"}>
                        Sommeil {w.sleep_quality} / 5
                      </Badge>
                    )}
                  </Group>
                  {w.notes && <Text size="sm">« {w.notes} »</Text>}
                </>
              )}
              {email && (
                <Button size="xs" variant="light" component="a" href={`mailto:${email}`} leftSection={<Mail size={14} />}>
                  Écrire un e-mail
                </Button>
              )}
              <Button size="xs" variant="subtle" component={Link} to={`/app/athletes/${uid}`}>
                Voir sa fiche
              </Button>
            </Stack>
          </Paper>
        );
      });

    if (pendingGoals.length === 0) return <Empty>Tous les résultats sont notés.</Empty>;
    return pendingGoals.map((g) => (
      <Go key={g.id} to={calendarOf(g.uid, g.date)}>
        <Text size="sm" fw={600} truncate>
          {nameOf(g.uid)} · {g.title}
        </Text>
        <Text size="xs" c="dimmed">
          {day(g.date)}
        </Text>
      </Go>
    ));
  };

  return (
    <Drawer
      opened={panel !== null}
      onClose={onClose}
      position="right"
      title={<Text fw={700}>{panel?.type === "day" ? panel.title : panel ? TITLES[panel.type] : ""}</Text>}
    >
      <Stack gap="md">{content()}</Stack>
    </Drawer>
  );
}
