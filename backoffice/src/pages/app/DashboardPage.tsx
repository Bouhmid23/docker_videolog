import { useState } from "react";
import {
  Avatar,
  Badge,
  Button,
  Card,
  Grid,
  Group,
  Paper,
  Stack,
  Text,
  ThemeIcon,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import {
  CalendarClock,
  ChevronRight,
  ClipboardCheck,
  HeartPulse,
  MoonStar,
  Radio,
  SlidersHorizontal,
  Trophy,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ActionPanel, type Panel } from "../../components/dashboard/ActionPanel";
import { SideDrawers, type SideDrawer } from "../../components/analysis/SideDrawers";
import { rowStatus, STATUS, type StatusKey } from "../../components/athlete/form";
import { daysUntil } from "../../components/athlete/NextWorkout";
import { CoachInfoList } from "../../components/profile/CoachInfoList";
import { DataTable } from "../../components/ui/DataTable";
import { PageSkeleton } from "../../components/ui/Skeletons";
import { apiFetch } from "../../lib/api";
import { parseUtc } from "../../lib/dates";
import type {
  ActivitySummary,
  AthletesKpisResponse,
  CalendarResponse,
  CoachOverviewRow,
  GoalItem,
  NotificationItem,
  OrgMember,
  PlannedWorkout,
  SessionItem,
} from "../../types";

const MAX_TODOS = 4;

const plural = (n: number, word: string) => `${n} ${word}${n > 1 ? "s" : ""}`;
const initials = (name: string) => name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
const day = (iso: string) => parseUtc(iso).toLocaleDateString("fr-FR", { weekday: "short", day: "numeric", month: "short" });
const time = (iso: string) => parseUtc(iso).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const namesOf = (names: string[]) =>
  names.length <= 2 ? names.join(" et ") : `${names[0]}, ${names[1]} et ${plural(names.length - 2, "autre")}`;

/** Une ligne cliquable d'un menu coulissant. */
function Line({ to, title, detail, onClick }: { to: string; title: string; detail: string; onClick?: () => void }) {
  return (
    <UnstyledButton component={Link} to={to} onClick={onClick}>
      <Paper withBorder radius="md" p="sm" className="vl-row">
        <Group justify="space-between" wrap="nowrap">
          <div style={{ minWidth: 0 }}>
            <Text size="sm" fw={600} truncate>
              {title}
            </Text>
            <Text size="xs" c="dimmed" lineClamp={2}>
              {detail}
            </Text>
          </div>
          <ChevronRight size={16} style={{ opacity: 0.5, flexShrink: 0 }} />
        </Group>
      </Paper>
    </UnstyledButton>
  );
}

function DrawerList({ title, empty, children }: { title: string; empty: string; children: React.ReactNode[] }) {
  return (
    <Stack gap="xs">
      <Title order={5}>{title}</Title>
      {children.length > 0 ? (
        children
      ) : (
        <Text size="sm" c="dimmed">
          {empty}
        </Text>
      )}
    </Stack>
  );
}

/** Une ligne mène soit à une page, soit à un panneau pour agir sur place. */
type Todo = { key: string; icon: LucideIcon; color: string; text: string } & ({ to: string } | { panel: Panel });

function CoachDashboard({ orgId, sessions }: { orgId: string; sessions: SessionItem[] }) {
  const { me } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [allTodos, setAllTodos] = useState(false);
  const todayIso = new Date().toISOString().slice(0, 10);

  const { data: kpis } = useQuery<AthletesKpisResponse>({
    queryKey: ["athletes-kpis", orgId],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/analytics/athletes-kpis`),
  });
  const { data: overview } = useQuery<{ athletes: CoachOverviewRow[] }>({
    queryKey: ["coach-overview", orgId],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/coach/overview`),
  });
  const { data: todayCal } = useQuery<CalendarResponse>({
    queryKey: ["dashboard-today", orgId, todayIso],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/calendar?from=${todayIso}&to=${todayIso}`),
  });
  const isoIn = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
  const { data: week } = useQuery<CalendarResponse>({
    queryKey: ["dashboard-week", orgId, todayIso],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/calendar?from=${isoIn(-7)}&to=${isoIn(7)}`),
  });
  const { data: members } = useQuery<{ members: OrgMember[] }>({
    queryKey: ["members", orgId, "athlete"],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/members?role=athlete`),
  });
  const [panel, setPanel] = useState<Panel | null>(null);
  const { data: goalsData } = useQuery<{ items: GoalItem[] }>({
    queryKey: ["goals", orgId, "all"],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/goals`),
  });
  const { data: recent } = useQuery<{ items: ActivitySummary[] }>({
    queryKey: ["dashboard-activities", orgId],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/activities?limit=8`),
  });
  const { data: requests } = useQuery<{ pending_count: number }>({
    queryKey: ["join-requests-pending", orgId],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/join-requests?status=pending`),
  });
  const { data: notifs } = useQuery<{ items: NotificationItem[] }>({
    queryKey: ["my-notifications", me?.uid],
    queryFn: () => apiFetch("/v1/me/notifications"),
    enabled: Boolean(me?.uid),
    refetchInterval: 30000,
  });
  const markRead = useMutation({
    mutationFn: (id: string) => apiFetch(`/v1/me/notifications/${id}/read`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["my-notifications"] }),
  });

  const loading = !kpis || !overview || !todayCal || !week;
  const team = kpis?.athletes ?? [];
  const names = new Map(team.map((a) => [a.uid, a.name]));
  const nameOf = (uid: string) => names.get(uid) ?? "Sportif";

  // Séances du jour : une ligne par séance, avec tous les sportifs concernés.
  const groups = new Map<string, PlannedWorkout[]>();
  [...(todayCal?.planned_workouts ?? [])]
    .sort((x, y) => (x.start_time ?? "99:99").localeCompare(y.start_time ?? "99:99"))
    .forEach((w) => {
      const key = `${w.start_time ?? ""}|${w.title}`;
      groups.set(key, [...(groups.get(key) ?? []), w]);
    });

  const open = sessions.filter(
    (x) =>
      !x.finished &&
      x.joinable !== false &&
      (x.count > 0 || x.recording || !x.scheduled_at || parseUtc(x.scheduled_at).getTime() - Date.now() <= 30 * 60 * 1000),
  );
  const openRooms = new Set(open.map((x) => x.room_name));
  const upcoming = sessions
    .filter((x) => !x.finished && !openRooms.has(x.room_name) && x.scheduled_at && parseUtc(x.scheduled_at).getTime() > Date.now())
    .sort((x, y) => x.scheduled_at!.localeCompare(y.scheduled_at!));
  const past = sessions
    .filter((x) => x.finished)
    .sort((x, y) => (y.scheduled_at ?? "").localeCompare(x.scheduled_at ?? ""))
    .slice(0, 5);
  const todaySessions = upcoming.filter((x) => x.scheduled_at!.slice(0, 10) === todayIso);

  const goals = goalsData?.items ?? [];
  const nextGoals = goals.filter((g) => daysUntil(g.date) >= 0).sort((a, b) => a.date.localeCompare(b.date));
  const pendingGoals = goals.filter((g) => daysUntil(g.date) < 0 && !g.result_status);
  const messages = (notifs?.items ?? []).filter(
    (n) => !n.read && (n.type === "activity_comment" || n.type === "workout_comment") && (!n.org_id || n.org_id === orgId),
  );

  const rows = overview?.athletes ?? [];
  const tired = team.filter((a) => rowStatus(a) === "tired");
  const complaining = rows.filter((a) => a.flags.includes("high_fatigue"));
  const toConfirm = rows.filter((a) => (a.missed_workouts_7d ?? 0) > 0);
  const toConfirmTotal = toConfirm.reduce((n, a) => n + a.missed_workouts_7d, 0);
  const noThresholds = rows.filter((a) => a.has_thresholds === false && (a.activities_7d ?? 0) > 0);
  const weekWorkouts = [...(week?.planned_workouts ?? [])]
    .filter((w) => names.has(w.uid))
    .sort((x, y) => x.date.localeCompare(y.date));
  // La même règle que le compteur du serveur : passée, sans sortie reçue, et sans réponse du coach.
  const unconfirmed = weekWorkouts.filter((w) => w.date < todayIso && w.status === "planned" && !w.activity_id);
  const athletePage = (list: { uid: string }[]) => (list.length === 1 ? `/app/athletes/${list[0].uid}` : "/app/performance");

  // Du plus urgent au moins urgent.
  const todos: Todo[] = [];
  if (tired.length)
    todos.push({
      key: "tired",
      icon: HeartPulse,
      color: "red",
      text: `Alléger les séances de ${namesOf(tired.map((a) => a.name))} (très fatigué${tired.length > 1 ? "s" : ""})`,
      panel: { type: "tired", uids: tired.map((a) => a.uid) },
    });
  if (complaining.length)
    todos.push({
      key: "sleep",
      icon: MoonStar,
      color: "orange",
      text: `Prendre des nouvelles de ${namesOf(complaining.map((a) => a.name))} (fatigue ou mauvais sommeil signalé)`,
      panel: { type: "news", uids: complaining.map((a) => a.uid) },
    });
  if (requests?.pending_count)
    todos.push({
      key: "requests",
      icon: UserPlus,
      color: "blue",
      text: `Répondre à ${plural(requests.pending_count, "demande")} d'adhésion`,
      to: "/app/invitations?tab=requests",
    });
  if (toConfirmTotal)
    todos.push({
      key: "confirm",
      icon: ClipboardCheck,
      color: "yellow",
      text: `Dire si ${plural(toConfirmTotal, "séance")} passée${toConfirmTotal > 1 ? "s ont" : " a"} eu lieu (${plural(toConfirm.length, "sportif")})`,
      panel: { type: "confirm" },
    });
  if (pendingGoals.length)
    todos.push({
      key: "goals",
      icon: Trophy,
      color: "grape",
      text: `Noter le résultat de ${plural(pendingGoals.length, "objectif")}`,
      panel: { type: "goals" },
    });
  if (noThresholds.length)
    todos.push({
      key: "thresholds",
      icon: SlidersHorizontal,
      color: "gray",
      text: `Renseigner les réglages de ${namesOf(noThresholds.map((a) => a.name))}, pour des chiffres fiables`,
      to: athletePage(noThresholds),
    });

  const order: StatusKey[] = ["tired", "rested", "normal", "none"];
  const byStatus = order.map((k) => ({ key: k, list: team.filter((a) => rowStatus(a) === k) }));

  const drawers: SideDrawer[] = [
    {
      id: "dash-goals",
      label: `Objectifs (${nextGoals.length})`,
      content: (
        <DrawerList title="Prochaines compétitions" empty="Aucun objectif à venir.">
          {nextGoals.slice(0, 10).map((g) => (
            <Line
              key={g.id}
              to={`/app/athletes/${g.uid}`}
              title={`${nameOf(g.uid)} · ${g.title}`}
              detail={daysUntil(g.date) === 0 ? "aujourd'hui" : `dans ${plural(daysUntil(g.date), "jour")}`}
            />
          ))}
        </DrawerList>
      ),
    },
    {
      id: "dash-messages",
      label: `Messages (${messages.length})`,
      content: (
        <DrawerList title="Messages non lus" empty="Aucun message en attente.">
          {messages.map((n) => (
            <Line key={n.id} to={n.link || "/app"} title={n.title} detail={n.body} onClick={() => markRead.mutate(n.id)} />
          ))}
        </DrawerList>
      ),
    },
    {
      id: "dash-activities",
      label: "Activités",
      content: (
        <DrawerList title="Dernières séances réalisées" empty="Aucune activité pour le moment.">
          {(recent?.items ?? []).map((a) => (
            <Line
              key={a.id}
              to={`/app/activities/${a.id}`}
              title={`${a.athlete_name || nameOf(a.uid)} · ${a.title}`}
              detail={`${day(a.start_time)} · ${Math.round(a.duration_s / 60)} min`}
            />
          ))}
        </DrawerList>
      ),
    },
    {
      id: "dash-sessions",
      label: "Sessions",
      content: (
        <Stack gap="md">
          <DrawerList title="À venir" empty="Aucune session prévue.">
            {upcoming.slice(0, 5).map((x) => (
              <Line
                key={x.room_name}
                to={`/app/sessions/${x.room_name}`}
                title={x.title || "Session"}
                detail={`${day(x.scheduled_at!)} à ${time(x.scheduled_at!)}`}
              />
            ))}
          </DrawerList>
          <DrawerList title="Dernières" empty="Aucune session passée.">
            {past.map((x) => (
              <Line
                key={x.room_name}
                to={`/app/sessions/${x.room_name}`}
                title={x.title || "Session"}
                detail={x.scheduled_at ? day(x.scheduled_at) : "terminée"}
              />
            ))}
          </DrawerList>
        </Stack>
      ),
    },
  ];

  if (loading) return <PageSkeleton />;

  return (
    <SideDrawers drawers={drawers}>
      <Stack gap="md">
        <Title order={2}>Bonjour{me?.user?.first_name ? ` ${me.user.first_name}` : ""}</Title>

        {open.slice(0, 2).map((x) => (
          <Paper key={x.room_name} withBorder radius="md" p="sm" style={{ borderColor: "var(--mantine-color-red-7)" }}>
            <Group justify="space-between" wrap="nowrap">
              <Group gap="sm" wrap="nowrap">
                <ThemeIcon color="red" variant="light" radius="xl" size={36}>
                  <Radio size={18} />
                </ThemeIcon>
                <Text fw={700} size="sm">
                  En direct : {x.title || "Session"}
                </Text>
              </Group>
              <Button size="xs" color="red" onClick={() => navigate(`/app/live/${encodeURIComponent(x.room_name)}`)}>
                Rejoindre
              </Button>
            </Group>
          </Paper>
        ))}

        <Paper withBorder radius="md" p="md">
          <Group justify="space-between" mb="sm">
            <Group gap="xs">
              <CalendarClock size={18} />
              <Title order={4}>L&apos;équipe aujourd&apos;hui</Title>
            </Group>
            <Button size="compact-xs" variant="subtle" onClick={() => navigate("/app/performance")}>
              Voir le détail
            </Button>
          </Group>
          {team.length === 0 ? (
            <Text size="sm" c="dimmed">
              Aucun sportif pour le moment. Invitez-en un depuis « Invitations ».
            </Text>
          ) : (
            <Grid gutter="sm">
              {byStatus.map(({ key, list }) => (
                <Grid.Col key={key} span={{ base: 6, md: 3 }}>
                  <Paper
                    withBorder
                    radius="md"
                    p="sm"
                    h="100%"
                    style={{ borderTop: `3px solid var(--mantine-color-${STATUS[key].color}-6)` }}
                  >
                    <Group gap="xs" wrap="nowrap">
                      <Text fz={26} lh={1} aria-hidden>
                        {STATUS[key].face}
                      </Text>
                      <Text fz={26} fw={700} lh={1}>
                        {list.length}
                      </Text>
                      <Text size="sm" fw={600} lh={1.2}>
                        {STATUS[key].label}
                      </Text>
                    </Group>
                    <Avatar.Group mt={8} spacing={4}>
                      {list.slice(0, 5).map((a) => (
                        <Tooltip key={a.uid} label={a.name}>
                          <Avatar
                            component={Link}
                            to={`/app/performance?uid=${a.uid}`}
                            size={30}
                            radius="xl"
                            color={STATUS[key].color}
                          >
                            {initials(a.name)}
                          </Avatar>
                        </Tooltip>
                      ))}
                      {list.length > 5 && (
                        <Avatar size={30} radius="xl">
                          +{list.length - 5}
                        </Avatar>
                      )}
                    </Avatar.Group>
                  </Paper>
                </Grid.Col>
              ))}
            </Grid>
          )}
        </Paper>

        <Grid gutter="md">
          <Grid.Col span={{ base: 12, lg: 6 }}>
            <Paper withBorder radius="md" p="md" h="100%">
              <Group justify="space-between" mb="sm">
                <Title order={4}>Aujourd&apos;hui</Title>
                <Button size="compact-xs" variant="subtle" onClick={() => navigate("/app/calendar")}>
                  Calendrier
                </Button>
              </Group>
              <Stack gap="xs">
                {groups.size === 0 && todaySessions.length === 0 && (
                  <Text size="sm" c="dimmed">
                    Rien de prévu aujourd&apos;hui.
                  </Text>
                )}
                {todaySessions.map((x) => (
                  <Line
                    key={x.room_name}
                    to={`/app/sessions/${x.room_name}`}
                    title={`${time(x.scheduled_at!)} · ${x.title || "Session"}`}
                    detail="Session en direct"
                  />
                ))}
                {[...groups.entries()].map(([key, list]) => {
                  const done = list.filter((w) => w.status === "done" || w.status === "partial").length;
                  return (
                    <UnstyledButton
                      key={key}
                      onClick={() => setPanel({ type: "day", title: list[0].title, workouts: list })}
                    >
                      <Paper withBorder radius="md" p="sm" className="vl-row">
                        <Group justify="space-between" wrap="nowrap" gap="sm">
                          <div style={{ minWidth: 0 }}>
                            <Text size="sm" fw={700} truncate>
                              {list[0].start_time ? `${list[0].start_time} · ` : ""}
                              {list[0].title}
                            </Text>
                            <Avatar.Group mt={6} spacing={4}>
                              {list.slice(0, 5).map((w) => (
                                <Tooltip key={w.id} label={nameOf(w.uid)}>
                                  <Avatar size={28} radius="xl" color="blue">
                                    {initials(nameOf(w.uid))}
                                  </Avatar>
                                </Tooltip>
                              ))}
                              {list.length > 5 && (
                                <Avatar size={28} radius="xl">
                                  +{list.length - 5}
                                </Avatar>
                              )}
                            </Avatar.Group>
                          </div>
                          <Badge color={done === list.length ? "teal" : "gray"} variant="light" style={{ flexShrink: 0 }}>
                            {done} / {list.length} faite{done > 1 ? "s" : ""}
                          </Badge>
                        </Group>
                      </Paper>
                    </UnstyledButton>
                  );
                })}
              </Stack>
            </Paper>
          </Grid.Col>

          <Grid.Col span={{ base: 12, lg: 6 }}>
            <Paper withBorder radius="md" p="md" h="100%">
              <Title order={4} mb="sm">
                À faire
              </Title>
              <Stack gap="xs">
                {todos.length === 0 && (
                  <Text size="sm" c="dimmed">
                    Rien en attente. Tout est à jour.
                  </Text>
                )}
                {(allTodos ? todos : todos.slice(0, MAX_TODOS)).map(({ key, icon: Icon, color, text, ...action }) => (
                  <UnstyledButton
                    key={key}
                    onClick={() => ("panel" in action ? setPanel(action.panel) : navigate(action.to))}
                  >
                    <Paper withBorder radius="md" p="sm" className="vl-row">
                      <Group gap="sm" wrap="nowrap">
                        <ThemeIcon variant="light" color={color} radius="md" size={34}>
                          <Icon size={18} />
                        </ThemeIcon>
                        <Text size="sm" style={{ flex: 1 }}>
                          {text}
                        </Text>
                        <ChevronRight size={16} style={{ opacity: 0.5, flexShrink: 0 }} />
                      </Group>
                    </Paper>
                  </UnstyledButton>
                ))}
                {todos.length > MAX_TODOS && (
                  <Button size="compact-xs" variant="subtle" onClick={() => setAllTodos((v) => !v)}>
                    {allTodos ? "Réduire" : todos.length - MAX_TODOS === 1 ? "Voir l'autre" : `Voir les ${todos.length - MAX_TODOS} autres`}
                  </Button>
                )}
              </Stack>
            </Paper>
          </Grid.Col>
        </Grid>
      </Stack>
      <ActionPanel
        orgId={orgId}
        panel={panel}
        onClose={() => setPanel(null)}
        nameOf={nameOf}
        emailOf={(uid) => members?.members.find((m) => m.uid === uid)?.email ?? null}
        toConfirm={unconfirmed}
        upcoming={weekWorkouts.filter((w) => w.date >= todayIso && w.status === "planned")}
        overview={rows}
        pendingGoals={pendingGoals}
      />
    </SideDrawers>
  );
}

export function DashboardPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id;
  const isStaff = (activeMembership?.role ?? "athlete") !== "athlete";
  const navigate = useNavigate();
  const todayIso = new Date().toISOString().slice(0, 10);

  const { data: sessionsData } = useQuery({
    queryKey: ["sessions", orgId],
    queryFn: () => apiFetch<{ sessions: SessionItem[]; count: number }>(`/v1/orgs/${orgId}/sessions`),
    enabled: Boolean(orgId),
  });
  const { data: todayCal } = useQuery<CalendarResponse>({
    queryKey: ["dashboard-today", orgId, todayIso],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/calendar?from=${todayIso}&to=${todayIso}`),
    enabled: Boolean(orgId && !isStaff),
  });

  if (isStaff) return orgId ? <CoachDashboard orgId={orgId} sessions={sessionsData?.sessions ?? []} /> : null;

  type SessionRow = SessionItem;
  const sessionColumns: ColumnDef<SessionRow, unknown>[] = [
    {
      id: "Titre",
      header: "Titre",
      accessorFn: (s) => s.title || s.room_name,
      cell: ({ row }) => (
        <Text size="sm" fw={600}>
          {row.original.title || row.original.room_name}
        </Text>
      ),
    },
    {
      id: "Date",
      header: "Date",
      accessorFn: (s) => s.scheduled_at || s.created_at || "",
      cell: ({ row }) => {
        const iso = row.original.scheduled_at || row.original.created_at;
        return <Text size="xs">{iso ? parseUtc(iso).toLocaleDateString("fr-FR") : "—"}</Text>;
      },
    },
    {
      id: "Statut",
      header: "Statut",
      accessorFn: (s) =>
        s.finished ? "Terminée" : s.joinable === false ? "Expirée" : s.recording ? "Enregistrement" : "Active",
      cell: ({ row }) => {
        const s = row.original;
        return s.finished ? (
          <Badge color="gray">Terminée</Badge>
        ) : s.joinable === false ? (
          <Badge color="orange">Expirée</Badge>
        ) : s.recording ? (
          <Badge color="red">Enregistrement</Badge>
        ) : (
          <Badge color="green">Active</Badge>
        );
      },
    },
    {
      id: "Rejoindre",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => {
        const s = row.original;
        if (s.finished || s.joinable === false) return null;
        return (
          <Button
            size="compact-xs"
            variant="light"
            color="cyan"
            onClick={(e) => {
              e.stopPropagation();
              navigate(`/app/live/${encodeURIComponent(s.room_name)}`);
            }}
          >
            Rejoindre
          </Button>
        );
      },
    },
  ];

  return (
    <Stack gap="lg">
      <Title order={2}>Tableau de bord</Title>

      {!isStaff && (
        <Card withBorder radius="md" p="md" className="vl-card">
          <Text size="xs" c="#98a3b0" tt="uppercase" fw={700} style={{ letterSpacing: "0.08em" }}>
            Sessions
          </Text>
          <Text className="vl-kpi" fz={34} fw={700} mt={4} c="#3ddc97">
            {sessionsData?.count ?? 0}
          </Text>
        </Card>
      )}

      {!isStaff && activeMembership?.coaches && activeMembership.coaches.length > 0 && (
        <Paper withBorder radius="md" p="md">
          <Title order={4} mb="sm">
            Mon entraîneur
          </Title>
          <CoachInfoList coaches={activeMembership.coaches} />
        </Paper>
      )}

      {!isStaff && (
        <Paper withBorder radius="md" p="md">
          <Group justify="space-between" mb="sm">
            <Title order={4}>Ma séance du jour</Title>
            <Button size="xs" variant="light" onClick={() => navigate("/app/calendar")}>
              Voir mon calendrier
            </Button>
          </Group>
          {(todayCal?.planned_workouts?.length ?? 0) === 0 ? (
            <Text size="sm" c="dimmed">
              Aucune séance planifiée aujourd&apos;hui.
            </Text>
          ) : (
            <Stack gap="xs">
              {todayCal!.planned_workouts.map((w) => (
                <Group
                  key={w.id}
                  justify="space-between"
                  p="xs"
                  style={{
                    border: "1px solid #232b35",
                    borderRadius: 6,
                    cursor: "pointer",
                  }}
                  onClick={() => navigate("/app/calendar")}
                >
                  <Group gap="xs">
                    {w.start_time && <Badge color="gray">{w.start_time}</Badge>}
                    <Badge color="cyan">{w.sport}</Badge>
                    <Text fw={600} size="sm">{w.title}</Text>
                  </Group>
                  <Text size="xs" c="dimmed">
                    {Math.round(w.estimated_duration_s / 60)} min · {w.estimated_tss} pts d&apos;effort
                  </Text>
                </Group>
              ))}
            </Stack>
          )}
        </Paper>
      )}

      <Paper withBorder radius="md" p="md">
        <Group justify="space-between" mb="sm">
          <Title order={4}>Sessions récentes</Title>
          <Button size="xs" variant="subtle" onClick={() => navigate("/app/sessions")}>
            Toutes les sessions
          </Button>
        </Group>
        {sessionsData?.sessions.length ? (
          <DataTable
            data={sessionsData.sessions}
            columns={sessionColumns}
            searchPlaceholder="Rechercher une session"
            initialSorting={[{ id: "Date", desc: true }]}
            onRowClick={(s) => navigate(`/app/sessions/${s.room_name}`)}
            pageSize={5}
            minWidth={560}
          />
        ) : (
          <Text size="sm" c="dimmed">
            Aucune session créée pour le moment.
          </Text>
        )}
      </Paper>
    </Stack>
  );
}
