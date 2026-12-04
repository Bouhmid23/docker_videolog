import {
  Badge,
  Button,
  Card,
  Group,
  Paper,
  SimpleGrid,
  Stack,
  Text,
  ThemeIcon,
  Title,
  Tooltip,
} from "@mantine/core";
import { ArrowUpRight, CalendarCheck, TriangleAlert, Users, Video } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import type { LucideIcon } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { TrendLine } from "../../components/dashboard/TrendLine";
import {
  formatLastActivity,
  getAthleteStatus,
  statusPriority,
} from "../../components/dashboard/athleteStatus";
import { DataTable } from "../../components/ui/DataTable";
import { Help } from "../../components/ui/Help";
import { CoachInfoList } from "../../components/profile/CoachInfoList";
import { apiFetch } from "../../lib/api";
import { parseUtc } from "../../lib/dates";
import type {
  CalendarResponse,
  CoachOverviewRow,
  InvitationItem,
  NotificationItem,
  SessionItem,
} from "../../types";

/** L'API renvoie des dates UTC sans « Z » : sans ce correctif le navigateur les lit en heure locale. */
const MAX_TODAY_ROWS = 6;

function KpiTile({
  icon: Icon,
  accent,
  label,
  help,
  value,
  sub,
  valueColor = "#eef2f6",
  onClick,
}: {
  icon: LucideIcon;
  accent: string;
  label: string;
  help: string;
  value: string;
  sub: string;
  valueColor?: string;
  onClick: () => void;
}) {
  return (
    <Card
      withBorder
      radius="md"
      p="sm"
      className="vl-card vl-tile"
      style={{ ["--tile-accent" as string]: accent }}
      role="link"
      tabIndex={0}
      aria-label={`${label} : ${value} ${sub}`}
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onClick();
        }
      }}
    >
      <Group justify="space-between" align="center" wrap="nowrap" gap="xs">
        <Group gap="sm" wrap="nowrap" align="center" style={{ minWidth: 0 }}>
          <ThemeIcon variant="light" size={38} radius="md" style={{ color: accent, backgroundColor: `${accent}22`, flexShrink: 0 }}>
            <Icon size={20} aria-hidden />
          </ThemeIcon>
          <Text size="xs" c="#98a3b0" tt="uppercase" fw={700} lh={1.25} style={{ letterSpacing: "0.04em" }}>
            {label}
            <span onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
              <Help text={help} />
            </span>
          </Text>
        </Group>
        <ArrowUpRight size={18} className="vl-tile-arrow" aria-hidden style={{ flexShrink: 0, alignSelf: "flex-start" }} />
      </Group>
      <Text className="vl-kpi" fz={34} fw={700} mt="sm" c={valueColor} lh={1} ta="center">
        {value}
      </Text>
      <Text size="xs" c="dimmed" mt={6} lineClamp={2} ta="center">
        {sub}
      </Text>
    </Card>
  );
}

export function DashboardPage() {
  const { me, activeMembership } = useAuth();
  const orgId = activeMembership?.org_id;
  const role = activeMembership?.role ?? "athlete";
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: overviewData } = useQuery({
    queryKey: ["coach-overview", orgId],
    queryFn: () =>
      apiFetch<{ athletes: CoachOverviewRow[] }>(
        `/v1/orgs/${orgId}/coach/overview`
      ),
    enabled: Boolean(orgId && isStaff),
  });

  const todayIso = new Date().toISOString().slice(0, 10);
  const { data: todayCal } = useQuery<CalendarResponse>({
    queryKey: ["dashboard-today", orgId, todayIso],
    queryFn: () =>
      apiFetch<CalendarResponse>(
        `/v1/orgs/${orgId}/calendar?from=${todayIso}&to=${todayIso}`
      ),
    enabled: Boolean(orgId),
  });

  const { data: pendingGoalsData } = useQuery<{ items: { id: string; uid: string; title: string }[] }>({
    queryKey: ["goals", orgId, "pending"],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/goals?pending_result=true`),
    enabled: Boolean(orgId && isStaff),
  });
  const pendingGoals = pendingGoalsData?.items ?? [];

  // Retours des athlètes : commentaires non lus (mêmes données que la cloche).
  const { data: notifsData } = useQuery<{ items: NotificationItem[]; unread_count: number }>({
    queryKey: ["my-notifications", me?.uid],
    queryFn: () =>
      apiFetch<{ items: NotificationItem[]; unread_count: number }>("/v1/me/notifications"),
    enabled: Boolean(me?.uid && isStaff),
    refetchInterval: 30000,
  });
  const markRead = useMutation({
    mutationFn: (id: string) => apiFetch(`/v1/me/notifications/${id}/read`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["my-notifications"] }),
  });
  const feedback = (notifsData?.items ?? []).filter(
    (n) =>
      !n.read &&
      (n.type === "activity_comment" || n.type === "workout_comment") &&
      (!n.org_id || n.org_id === orgId)
  );

  const { data: invitesData } = useQuery({
    queryKey: ["invitations", orgId],
    queryFn: () =>
      apiFetch<{ invitations: InvitationItem[] }>(`/v1/orgs/${orgId}/invitations`),
    enabled: Boolean(orgId && isStaff),
  });

  const { data: sessionsData } = useQuery({
    queryKey: ["sessions", orgId],
    queryFn: () =>
      apiFetch<{ sessions: SessionItem[]; count: number }>(`/v1/orgs/${orgId}/sessions`),
    enabled: Boolean(orgId),
  });

  const { data: requestsData } = useQuery({
    queryKey: ["join-requests-pending", orgId],
    queryFn: () =>
      apiFetch<{ pending_count: number }>(`/v1/orgs/${orgId}/join-requests?status=pending`),
    enabled: Boolean(orgId && isStaff),
  });
  const pendingRequests = requestsData?.pending_count ?? 0;
  // « Ouverte maintenant » : pas terminée, joignable, et déjà commencée (ou sur le point de l'être).
  const liveSessions = (sessionsData?.sessions ?? []).filter(
    (x) =>
      !x.finished &&
      x.joinable !== false &&
      (x.count > 0 ||
        x.recording ||
        !x.scheduled_at ||
        parseUtc(x.scheduled_at).getTime() - Date.now() <= 30 * 60 * 1000)
  );

  // Chiffres de la semaine (tuiles) et séances du jour.
  const overviewAthletes = overviewData?.athletes ?? [];
  const activeAthletes = overviewAthletes.filter((a) => (a.activities_7d ?? 0) > 0).length;
  const doneWeek = overviewAthletes.reduce((n, a) => n + (a.activities_7d ?? 0), 0);
  const plannedWeek = overviewAthletes.reduce((n, a) => n + (a.planned_7d ?? 0), 0);
  const toWatch = overviewAthletes.filter((a) => {
    const k = getAthleteStatus(a).kind;
    return k === "overload" || k === "watch";
  }).length;
  const nowMs = Date.now();
  const nextSession = (sessionsData?.sessions ?? [])
    .filter((x) => !x.finished && x.scheduled_at && parseUtc(x.scheduled_at).getTime() > nowMs)
    .sort((x, y) => parseUtc(x.scheduled_at!).getTime() - parseUtc(y.scheduled_at!).getTime())[0];
  const athleteNames = new Map(overviewAthletes.map((a) => [a.uid, a.name]));
  const todayWorkouts = [...(todayCal?.planned_workouts ?? [])].sort((x, y) =>
    (x.start_time ?? "99:99").localeCompare(y.start_time ?? "99:99")
  );
  const pendingInvites =
    invitesData?.invitations.filter((i) => i.status === "pending").length ?? 0;

  const scrollToTable = () =>
    document.getElementById("suivi-athletes")?.scrollIntoView({ behavior: "smooth" });
  const namesOf = (rows: CoachOverviewRow[]) => {
    const n = rows.map((a) => a.name);
    return n.length <= 2 ? n.join(" et ") : `${n[0]}, ${n[1]} et ${n.length - 2} autre${n.length - 2 > 1 ? "s" : ""}`;
  };
  const openAthleteOrTable = (rows: CoachOverviewRow[]) =>
    rows.length === 1 ? navigate(`/app/athletes/${rows[0].uid}`) : scrollToTable();
  const overloaded = overviewAthletes.filter((a) => getAthleteStatus(a).kind === "overload");
  const tired = overviewAthletes.filter((a) => a.flags.includes("high_fatigue"));
  const missed = overviewAthletes.filter((a) => (a.missed_workouts_7d ?? 0) > 0);
  const missedTotal = missed.reduce((n, a) => n + (a.missed_workouts_7d ?? 0), 0);
  const noThresholds = overviewAthletes.filter(
    (a) => a.has_thresholds === false && getAthleteStatus(a).kind !== "no_data"
  );
  const plural = (n: number, one: string, many: string) => (n > 1 ? many : one);

  type Todo = { key: string; node: React.ReactNode; label: string; color?: string; onClick: () => void };
  const todos: Todo[] = [];
  if (pendingRequests > 0)
    todos.push({
      key: "requests",
      node: (
        <>
          <strong>{pendingRequests}</strong> demande{plural(pendingRequests, "", "s")} d&apos;adhésion en attente
        </>
      ),
      label: "Traiter",
      onClick: () => navigate("/app/invitations?tab=requests"),
    });
  if (overloaded.length > 0)
    todos.push({
      key: "overload",
      node: (
        <>
          <strong>{namesOf(overloaded)}</strong> {plural(overloaded.length, "est", "sont")} très fatigué
          {plural(overloaded.length, "", "s")} : pensez à alléger les prochaines séances
        </>
      ),
      label: "Voir",
      color: "red",
      onClick: () => openAthleteOrTable(overloaded),
    });
  if (tired.length > 0)
    todos.push({
      key: "tired",
      node: (
        <>
          <strong>{namesOf(tired)}</strong> {plural(tired.length, "a", "ont")} signalé de la fatigue ou un mauvais
          sommeil
        </>
      ),
      label: "Voir",
      color: "orange",
      onClick: () => openAthleteOrTable(tired),
    });
  if (missedTotal > 0)
    todos.push({
      key: "missed",
      node: (
        <>
          <strong>
            {missedTotal} séance{plural(missedTotal, "", "s")}
          </strong>{" "}
          passée{plural(missedTotal, "", "s")} à confirmer : a-t-elle eu lieu ? ({namesOf(missed)})
        </>
      ),
      label: "Voir",
      color: "orange",
      onClick: () => {
        if (missed.length === 1) localStorage.setItem("videolog_calendar_uid", missed[0].uid);
        navigate("/app/calendar");
      },
    });
  if (pendingGoals.length > 0)
    todos.push({
      key: "goals",
      node: (
        <>
          <strong>
            {pendingGoals.length} objectif{plural(pendingGoals.length, "", "s")}
          </strong>{" "}
          passé{plural(pendingGoals.length, "", "s")} sans résultat : a-t-il été atteint ?
        </>
      ),
      label: "Renseigner",
      color: "orange",
      onClick: () => {
        if (pendingGoals.length === 1) localStorage.setItem("videolog_calendar_uid", pendingGoals[0].uid);
        navigate("/app/calendar");
      },
    });
  if (noThresholds.length > 0)
    todos.push({
      key: "thresholds",
      node: (
        <>
          <strong>{namesOf(noThresholds)}</strong> : seuils à renseigner, sinon l&apos;estimation de l&apos;effort est peu
          fiable
        </>
      ),
      label: "Renseigner",
      color: "gray",
      onClick: () => openAthleteOrTable(noThresholds),
    });
  if (pendingInvites > 0)
    todos.push({
      key: "invites",
      node: (
        <>
          <strong>{pendingInvites}</strong> invitation{plural(pendingInvites, "", "s")} envoyée
          {plural(pendingInvites, "", "s")}, pas encore acceptée{plural(pendingInvites, "", "s")}
        </>
      ),
      label: "Voir",
      color: "gray",
      onClick: () => navigate("/app/invitations"),
    });
  liveSessions.slice(0, 3).forEach((x) =>
    todos.push({
      key: `live-${x.room_name}`,
      node: (
        <>
          Session <strong>{x.title || x.room_name}</strong> {x.recording ? "(enregistrement en cours)" : "ouverte"}
        </>
      ),
      label: "Rejoindre",
      color: "cyan",
      onClick: () => navigate(`/app/live/${encodeURIComponent(x.room_name)}`),
    })
  );

  const todayDone = todayWorkouts.filter((w) => w.status === "done" || w.status === "partial").length;
  const todaySessions = (sessionsData?.sessions ?? []).filter(
    (x) => !x.finished && x.scheduled_at && x.scheduled_at.slice(0, 10) === todayIso
  );
  const WORKOUT_STATUS: Record<string, { label: string; color: string }> = {
    planned: { label: "À faire", color: "gray" },
    done: { label: "Faite", color: "teal" },
    partial: { label: "Partielle", color: "orange" },
    missed: { label: "Manquée", color: "red" },
  };


  const athleteRows = overviewData?.athletes ?? [];
  const athleteColumns: ColumnDef<CoachOverviewRow, unknown>[] = [
    {
      id: "Athlète",
      header: "Athlète",
      accessorFn: (a) => a.name,
      cell: ({ row }) => (
        <Text size="sm" fw={600}>
          {row.original.name}
        </Text>
      ),
    },
    {
      id: "État",
      header: () => (
        <>
          État
          <Help text="Résumé de la charge d'entraînement récente : fatigué ou non, séances manquées, signalements de l'athlète. Survolez un état pour voir le détail." />
        </>
      ),
      accessorFn: (a) => getAthleteStatus(a).label,
      // Tri par priorité (surcharge d'abord), pas par ordre alphabétique.
      sortingFn: (x, y) => statusPriority(x.original) - statusPriority(y.original),
      cell: ({ row }) => {
        const a = row.original;
        const st = getAthleteStatus(a);
        return (
          <Tooltip
            multiline
            w={280}
            withArrow
            label={
              <div>
                {st.reasons.map((r) => (
                  <div key={r}>{r}</div>
                ))}
                <div style={{ marginTop: 6, opacity: 0.8 }}>
                  Condition {a.ctl.toFixed(0)} · Fatigue {a.atl.toFixed(0)} · Forme du jour {a.tsb.toFixed(0)}
                </div>
              </div>
            }
          >
            <Group gap={6} wrap="wrap">
              <Badge color={st.color} variant="light" style={{ flexShrink: 0, maxWidth: "none" }} styles={{ label: { overflow: "visible", textOverflow: "clip" } }}>
                {st.label}
              </Badge>
              {a.has_thresholds === false && st.kind !== "no_data" && (
                <Badge color="gray" variant="outline" size="xs" style={{ flexShrink: 0, maxWidth: "none" }} styles={{ label: { overflow: "visible", textOverflow: "clip" } }}>
                  Seuils manquants
                </Badge>
              )}
            </Group>
          </Tooltip>
        );
      },
    },
    {
      id: "Dernière séance",
      header: "Dernière séance",
      accessorFn: (a) => formatLastActivity(a.last_activity_at),
      sortingFn: (x, y) =>
        (x.original.last_activity_at ? Date.parse(x.original.last_activity_at) : 0) -
        (y.original.last_activity_at ? Date.parse(y.original.last_activity_at) : 0),
      cell: ({ row }) => <Text size="sm">{formatLastActivity(row.original.last_activity_at)}</Text>,
    },
    {
      id: "Cette semaine",
      header: () => (
        <>
          Cette semaine
          <Help text="Séances réalisées sur les 7 derniers jours, comparées aux séances prévues au calendrier." />
        </>
      ),
      accessorFn: (a) => a.activities_7d ?? 0,
      cell: ({ row }) => {
        const done = row.original.activities_7d ?? 0;
        const planned = row.original.planned_7d ?? 0;
        return (
          <Text size="sm">
            {done} faite{done > 1 ? "s" : ""}
            {planned > 0 ? ` sur ${planned} prévue${planned > 1 ? "s" : ""}` : ""}
          </Text>
        );
      },
    },
    {
      id: "Condition physique",
      header: () => (
        <>
          Condition physique
          <Help text="Évolution sur 14 jours de sa condition physique : elle monte avec un entraînement régulier et baisse après des semaines sans séances." />
        </>
      ),
      accessorFn: (a) => a.ctl,
      cell: ({ row }) => <TrendLine values={row.original.ctl_trend ?? []} />,
    },
  ];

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

  const todayRows = todaySessions.length + Math.min(todayWorkouts.length, MAX_TODAY_ROWS - todaySessions.length);
  const blocks = [
    { key: "todos", size: todos.length, el: (
          <Paper key="todos" withBorder radius="md" p="md">
            <Title order={4} mb="sm">
              À traiter
            </Title>
            <Stack gap={4}>
              {todos.map((t) => (
                <Group
                  key={t.key}
                  className="vl-row"
                  justify="space-between"
                  wrap="nowrap"
                  align="center"
                  py={4}
                  px="xs"
                  onClick={t.onClick}
                >
                  <Text size="sm">{t.node}</Text>
                  <Button
                    size="compact-sm"
                    variant="light"
                    color={t.color ?? "blue"}
                    style={{ flexShrink: 0 }}
                  >
                    {t.label}
                  </Button>
                </Group>
              ))}
            </Stack>
          </Paper>
    ) },
    { key: "today", size: Math.max(todayRows, 1), el: (
        <Paper key="today" withBorder radius="md" p="md">
          <Group justify="space-between" mb="sm">
            <Title order={4}>Aujourd&apos;hui</Title>
            <Group gap="xs">
              {todayWorkouts.length > 0 && (
                <Text size="xs" c="dimmed">
                  {todayDone} faite{todayDone > 1 ? "s" : ""} sur {todayWorkouts.length} prévue
                  {todayWorkouts.length > 1 ? "s" : ""}
                </Text>
              )}
              <Button size="compact-xs" variant="subtle" onClick={() => navigate("/app/calendar")}>
                Calendrier
              </Button>
            </Group>
          </Group>
          {todayWorkouts.length === 0 && todaySessions.length === 0 ? (
            <Text size="sm" c="dimmed">
              Rien de prévu aujourd&apos;hui. Planifiez une séance depuis le calendrier.
            </Text>
          ) : (
            <Stack gap={6}>
              {todaySessions.map((x) => (
                <Group
                  key={x.room_name}
                  className="vl-row vl-row-bordered"
                  justify="space-between"
                  wrap="nowrap"
                  p="xs"
                  onClick={() => navigate(`/app/sessions/${x.room_name}`)}
                >
                  <Group gap="xs" wrap="nowrap">
                    <Badge color="cyan" variant="light">
                      {parseUtc(x.scheduled_at!).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}
                    </Badge>
                    <Text size="sm" fw={600}>
                      Session live : {x.title || x.room_name}
                    </Text>
                  </Group>
                </Group>
              ))}
              {todayWorkouts.slice(0, MAX_TODAY_ROWS - todaySessions.length).map((w) => {
                const st = WORKOUT_STATUS[w.status] ?? WORKOUT_STATUS.planned;
                return (
                  <Group
                    key={w.id}
                    className="vl-row vl-row-bordered"
                    justify="space-between"
                    wrap="nowrap"
                    p="xs"
                    onClick={() => navigate(`/app/athletes/${w.uid}`)}
                  >
                    <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
                      {w.start_time && <Badge color="gray">{w.start_time}</Badge>}
                      <Text size="sm" fw={600} truncate>
                        {athleteNames.get(w.uid) ?? "Athlète"}
                      </Text>
                      <Text size="sm" c="dimmed" truncate>
                        {w.title}
                      </Text>
                    </Group>
                    <Badge color={st.color} variant="light" style={{ flexShrink: 0 }}>
                      {st.label}
                    </Badge>
                  </Group>
                );
              })}
              {todayWorkouts.length > MAX_TODAY_ROWS - todaySessions.length && (
                <Text size="xs" c="dimmed" ta="center">
                  + {todayWorkouts.length - (MAX_TODAY_ROWS - todaySessions.length)} autre
                  {todayWorkouts.length - (MAX_TODAY_ROWS - todaySessions.length) > 1 ? "s" : ""} dans le calendrier
                </Text>
              )}
            </Stack>
          )}
        </Paper>
    ) },
    { key: "feedback", size: Math.min(feedback.length, 3), el: (
          <Paper key="feedback" withBorder radius="md" p="md">
            <Group justify="space-between" mb="sm">
              <Title order={4}>Retours des athlètes</Title>
              <Text size="xs" c="dimmed">
                {feedback.length} message{plural(feedback.length, "", "s")} non lu{plural(feedback.length, "", "s")}
              </Text>
            </Group>
            <Stack gap={6}>
              {feedback.slice(0, 3).map((n) => (
                <Group
                  key={n.id}
                  className="vl-row vl-row-bordered"
                  justify="space-between"
                  wrap="nowrap"
                  p="xs"
                  onClick={() => {
                    markRead.mutate(n.id);
                    if (n.link) navigate(n.link);
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <Text size="sm" fw={600} truncate>
                      {n.title}
                    </Text>
                    <Text size="xs" c="dimmed" lineClamp={2}>
                      {n.body}
                    </Text>
                  </div>
                  <Button size="compact-xs" variant="light" style={{ flexShrink: 0 }}>
                    Lire
                  </Button>
                </Group>
              ))}
            </Stack>
            {feedback.length > 3 && (
              <Text size="xs" c="dimmed" mt="xs">
                + {feedback.length - 3} autre{plural(feedback.length - 3, "", "s")} dans la cloche en haut à droite.
              </Text>
            )}
          </Paper>
    ) },
  ]
    .filter((b) => (b.key === "todos" ? todos.length > 0 : b.key === "feedback" ? feedback.length > 0 : true))
    // Le bloc le plus fourni passe en pleine largeur, les autres se partagent la ligne suivante.
    .sort((a, b) => b.size - a.size);

  return (
    <Stack gap="lg">
      <Title order={2}>Tableau de bord</Title>

      {isStaff && (
        <SimpleGrid cols={{ base: 2, sm: 4 }} spacing="md">
          <KpiTile
            icon={Users}
            accent="#18abf8"
            label="Athlètes actifs"
            help="Athlètes qui ont fait au moins une séance sur les 7 derniers jours."
            value={`${activeAthletes}`}
            sub={`sur ${overviewAthletes.length} cette semaine`}
            onClick={() => navigate("/app/members")}
          />
          <KpiTile
            icon={CalendarCheck}
            accent="#3ddc97"
            label="Séances"
            help="Séances réalisées sur les 7 derniers jours par vos athlètes, comparées aux séances prévues au calendrier."
            value={`${doneWeek}`}
            sub={`faite${doneWeek > 1 ? "s" : ""} · ${plannedWeek} prévue${plannedWeek > 1 ? "s" : ""}`}
            onClick={() => navigate("/app/calendar")}
          />
          <KpiTile
            icon={TriangleAlert}
            accent={toWatch > 0 ? "#ffa94d" : "#3ddc97"}
            label="À surveiller"
            help="Athlètes en surcharge ou avec un signalement : fatigue, séances manquées, charge qui monte vite."
            value={`${toWatch}`}
            valueColor={toWatch > 0 ? "#ffa94d" : "#eef2f6"}
            sub={toWatch > 0 ? `athlète${toWatch > 1 ? "s" : ""} à voir` : "rien à signaler"}
            onClick={() => document.getElementById("suivi-athletes")?.scrollIntoView({ behavior: "smooth" })}
          />
          <KpiTile
            icon={Video}
            accent={liveSessions.length > 0 ? "#ff6b6b" : "#98a3b0"}
            label="Sessions live"
            help="Séances en direct ouvertes en ce moment, ou la prochaine planifiée."
            value={`${liveSessions.length}`}
            sub={
              liveSessions.length > 0
                ? `ouverte${liveSessions.length > 1 ? "s" : ""} en ce moment`
                : nextSession
                  ? `prochaine : ${parseUtc(nextSession.scheduled_at!).toLocaleString("fr-FR", { weekday: "short", hour: "2-digit", minute: "2-digit" })}`
                  : "aucune prévue"
            }
            onClick={() => navigate("/app/sessions")}
          />
        </SimpleGrid>
      )}

      {isStaff && (
        <Stack gap="md">
          {blocks[0].el}
          {blocks.length > 1 && (
            <SimpleGrid cols={{ base: 1, md: blocks.length - 1 }} spacing="md">
              {blocks.slice(1).map((b) => b.el)}
            </SimpleGrid>
          )}
        </Stack>
      )}

      {isStaff && (
        <Paper withBorder radius="md" p="md" id="suivi-athletes">
          <Title order={4} mb={4}>
            Suivi des athlètes
          </Title>
          <Text size="xs" c="dimmed" mb="sm">
            Les athlètes à surveiller sont en premier. Cliquez sur une ligne pour voir sa fiche.
          </Text>
          {(overviewData?.athletes?.length ?? 0) === 0 ? (
            <Text size="sm" c="dimmed">
              Aucun athlète pour le moment. Invitez-en un depuis « Invitations ».
            </Text>
          ) : (
            <DataTable
              data={athleteRows}
              columns={athleteColumns}
              searchPlaceholder="Rechercher un athlète"
              initialSorting={[{ id: "État", desc: false }]}
              onRowClick={(a) => navigate(`/app/athletes/${a.uid}`)}
              pageSize={10}
              minWidth={720}
            />
          )}
          {overviewData?.athletes.some((x) => x.has_thresholds === false) && (
            <Text size="xs" c="dimmed" mt="sm">
              « Seuils manquants » : sans seuils renseignés (puissance, allure, fréquence cardiaque), l&apos;estimation de
              l&apos;effort est peu fiable. Renseignez-les sur la fiche de l&apos;athlète.
            </Text>
          )}
        </Paper>
      )}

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
