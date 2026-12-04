import {
  Badge,
  Button,
  Card,
  Group,
  Paper,
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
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
import type {
  CalendarResponse,
  CoachOverviewRow,
  InvitationItem,
  OrgMember,
  SessionItem,
} from "../../types";

export function DashboardPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id;
  const role = activeMembership?.role ?? "athlete";
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const navigate = useNavigate();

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
    enabled: Boolean(orgId && !isStaff),
  });

  const { data: membersData } = useQuery({
    queryKey: ["members", orgId],
    queryFn: () => apiFetch<{ members: OrgMember[]; count: number }>(`/v1/orgs/${orgId}/members`),
    enabled: Boolean(orgId && isStaff),
  });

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
  const liveSessions = (sessionsData?.sessions ?? []).filter(
    (x) => !x.finished && x.joinable !== false
  );

  const athletesCount =
    membersData?.members.filter((m) => m.role === "athlete").length ?? 0;
  const pendingInvites =
    invitesData?.invitations.filter((i) => i.status === "pending").length ?? 0;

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
        return <Text size="xs">{iso ? new Date(iso).toLocaleDateString("fr-FR") : "—"}</Text>;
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

      {isStaff && (pendingRequests > 0 || pendingInvites > 0 || liveSessions.length > 0) && (
        <Paper withBorder radius="md" p="md">
          <Title order={4} mb="sm">
            À traiter
          </Title>
          <Stack gap="xs">
            {pendingRequests > 0 && (
              <Group justify="space-between">
                <Text size="sm">
                  <strong>{pendingRequests}</strong> demande{pendingRequests > 1 ? "s" : ""} d&apos;adhésion en attente
                </Text>
                <Button size="compact-sm" variant="light" onClick={() => navigate("/app/invitations?tab=requests")}>
                  Traiter
                </Button>
              </Group>
            )}
            {pendingInvites > 0 && (
              <Group justify="space-between">
                <Text size="sm">
                  <strong>{pendingInvites}</strong> invitation{pendingInvites > 1 ? "s" : ""} envoyée{pendingInvites > 1 ? "s" : ""}, pas encore acceptée{pendingInvites > 1 ? "s" : ""}
                </Text>
                <Button size="compact-sm" variant="subtle" onClick={() => navigate("/app/invitations")}>
                  Voir
                </Button>
              </Group>
            )}
            {liveSessions.slice(0, 3).map((x) => (
              <Group key={x.room_name} justify="space-between">
                <Text size="sm">
                  Session <strong>{x.title || x.room_name}</strong> {x.recording ? "(enregistrement en cours)" : "ouverte"}
                </Text>
                <Button
                  size="compact-sm"
                  variant="light"
                  color="cyan"
                  onClick={() => navigate(`/app/live/${encodeURIComponent(x.room_name)}`)}
                >
                  Rejoindre
                </Button>
              </Group>
            ))}
          </Stack>
        </Paper>
      )}

      {isStaff && (
        <Paper withBorder radius="md" p="md">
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

      {isStaff ? (
        <SimpleGrid cols={{ base: 1, xs: 2 }} spacing="md">
          <Card
            withBorder
            radius="md"
            p="md"
            className="vl-card"
            style={{ cursor: "pointer" }}
            onClick={() => navigate("/app/members")}
          >
            <Text size="xs" c="#98a3b0" tt="uppercase" fw={700} style={{ letterSpacing: "0.08em" }}>
              Membres
              <Help text="Toutes les personnes de votre organisation : athlètes, coachs et administrateurs." />
            </Text>
            <Text className="vl-kpi" fz={34} fw={700} mt={4} c="#3ddc97">
              {membersData?.count ?? 0}
            </Text>
            <Text size="xs" c="dimmed">
              dont {athletesCount} athlète{athletesCount > 1 ? "s" : ""}
            </Text>
          </Card>
          <Card
            withBorder
            radius="md"
            p="md"
            className="vl-card"
            style={{ cursor: "pointer" }}
            onClick={() => navigate("/app/sessions")}
          >
            <Text size="xs" c="#98a3b0" tt="uppercase" fw={700} style={{ letterSpacing: "0.08em" }}>
              Sessions
              <Help text="Séances en direct créées dans l'organisation, passées, en cours ou à venir." />
            </Text>
            <Text className="vl-kpi" fz={34} fw={700} mt={4} c="#3ddc97">
              {sessionsData?.count ?? 0}
            </Text>
            <Text size="xs" c="dimmed">
              {liveSessions.length === 0
                ? "aucune ouverte en ce moment"
                : `dont ${liveSessions.length} ouverte${liveSessions.length > 1 ? "s" : ""} en ce moment`}
            </Text>
          </Card>
        </SimpleGrid>
      ) : (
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
