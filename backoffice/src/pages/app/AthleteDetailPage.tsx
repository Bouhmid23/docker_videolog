import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Paper,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { PmcChart } from "../../components/analysis/PmcChart";
import { ThresholdsCard } from "../../components/analysis/ThresholdsCard";
import { formatLastActivity, getAthleteStatus } from "../../components/dashboard/athleteStatus";
import { Help } from "../../components/ui/Help";
import { PageSkeleton } from "../../components/ui/Skeletons";
import { ApiError, apiFetch } from "../../lib/api";
import { formatSportLabel } from "../../lib/constants";
import type {
  ActivitySummary,
  CalendarResponse,
  CoachOverviewRow,
  DailyMetricPoint,
  SessionItem,
  UserProfile,
} from "../../types";

interface AthleteDetailResponse {
  uid: string;
  role: string;
  group_ids: string[];
  user: UserProfile | null;
}

interface GoalItem {
  id: string;
  title: string;
  date: string;
  sport: string;
  priority: string;
}

const DAY_MS = 86_400_000;

function isoDay(offsetDays: number): string {
  return new Date(Date.now() + offsetDays * DAY_MS).toISOString().slice(0, 10);
}

function ageFromBirthDate(raw?: string | null): number | null {
  if (!raw) return null;
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return null;
  const now = new Date();
  let age = now.getFullYear() - d.getFullYear();
  if (now.getMonth() < d.getMonth() || (now.getMonth() === d.getMonth() && now.getDate() < d.getDate())) age -= 1;
  return age >= 0 && age < 120 ? age : null;
}

function formatDuration(s: number): string {
  const total = Math.round(s / 60);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
}

function Kpi({ label, value, help, color }: { label: string; value: string; help: string; color?: string }) {
  return (
    <Card withBorder radius="md" p="md" className="vl-card">
      <Text size="xs" c="#98a3b0" tt="uppercase" fw={700} style={{ letterSpacing: "0.08em" }}>
        {label}
        <Help text={help} />
      </Text>
      <Text className="vl-kpi" fz={30} fw={700} mt={4} c={color ?? "#eef2f6"}>
        {value}
      </Text>
    </Card>
  );
}

export function AthleteDetailPage() {
  const { uid } = useParams<{ uid: string }>();
  const { activeMembership } = useAuth();
  const navigate = useNavigate();
  const orgId = activeMembership?.org_id ?? "";
  const enabled = Boolean(orgId && uid);

  const { data, isLoading, error } = useQuery({
    queryKey: ["athlete", orgId, uid],
    queryFn: () => apiFetch<AthleteDetailResponse>(`/v1/orgs/${orgId}/athletes/${uid}`),
    enabled,
  });

  const { data: overview } = useQuery({
    queryKey: ["coach-overview", orgId],
    queryFn: () => apiFetch<{ athletes: CoachOverviewRow[] }>(`/v1/orgs/${orgId}/coach/overview`),
    enabled,
  });

  const { data: pmc } = useQuery({
    queryKey: ["athlete-pmc", orgId, uid],
    queryFn: () =>
      apiFetch<{ items: DailyMetricPoint[] }>(
        `/v1/orgs/${orgId}/analytics/pmc?uid=${uid}&include_projected=false&from=${isoDay(-90)}&to=${isoDay(0)}`
      ),
    enabled,
  });

  const { data: acts } = useQuery({
    queryKey: ["athlete-activities", orgId, uid],
    queryFn: () =>
      apiFetch<{ items: ActivitySummary[]; total: number }>(`/v1/orgs/${orgId}/activities?uid=${uid}&limit=8`),
    enabled,
  });

  const { data: upcoming } = useQuery({
    queryKey: ["athlete-upcoming", orgId, uid],
    queryFn: () =>
      apiFetch<CalendarResponse>(`/v1/orgs/${orgId}/calendar?from=${isoDay(0)}&to=${isoDay(14)}&uid=${uid}`),
    enabled,
  });

  const { data: goals } = useQuery({
    queryKey: ["athlete-goals", orgId, uid],
    queryFn: () => apiFetch<{ items: GoalItem[] }>(`/v1/orgs/${orgId}/goals?uid=${uid}`),
    enabled,
  });

  const { data: sessionsData } = useQuery({
    queryKey: ["sessions", orgId],
    queryFn: () => apiFetch<{ sessions: SessionItem[]; count: number }>(`/v1/orgs/${orgId}/sessions`),
    enabled,
  });

  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: { id: string; name: string }[] }>(`/v1/orgs/${orgId}/groups`),
    enabled,
  });

  if (isLoading) return <PageSkeleton />;
  if (error) {
    return (
      <Alert color="red">
        {error instanceof ApiError ? error.detail : "Impossible de charger la fiche."}
      </Alert>
    );
  }

  const user = data?.user;
  const profile = user?.athlete_profile;
  const row = overview?.athletes.find((a) => a.uid === uid);
  const status = row ? getAthleteStatus(row) : null;
  const age = ageFromBirthDate(profile?.birth_date);
  const groupNames = (data?.group_ids ?? [])
    .map((id) => groupsData?.groups.find((g) => g.id === id)?.name)
    .filter(Boolean) as string[];
  const name =
    user?.first_name || user?.last_name
      ? `${user.first_name ?? ""} ${user.last_name ?? ""}`.trim()
      : user?.email ?? uid;
  const athleteSessions = (sessionsData?.sessions ?? [])
    .filter((s) => uid && s.participant_uids.includes(uid))
    .slice(0, 5);
  const upcomingWorkouts = (upcoming?.planned_workouts ?? [])
    .filter((w) => w.status === "planned")
    .sort((a, b) => a.date.localeCompare(b.date))
    .slice(0, 6);
  const nothingYet = (acts?.total ?? 0) === 0;

  return (
    <Stack gap="md">
      <Group>
        <Button component={Link} to="/app/members" variant="subtle" leftSection={<ArrowLeft size={16} />}>
          Retour aux membres
        </Button>
      </Group>

      <Group justify="space-between" align="flex-start">
        <Stack gap={4}>
          <Title order={2}>{name}</Title>
          <Group gap="xs">
            {profile?.sport && <Badge variant="light">{formatSportLabel(profile.sport)}</Badge>}
            {age !== null && (
              <Text size="sm" c="dimmed">
                {age} ans
              </Text>
            )}
            {groupNames.map((g) => (
              <Badge key={g} color="gray" variant="outline">
                {g}
              </Badge>
            ))}
          </Group>
        </Stack>
        {status && (
          <Stack gap={2} align="flex-end">
            <Badge color={status.color} variant="light" size="lg">
              {status.label}
            </Badge>
            <Text size="xs" c="dimmed" ta="right" maw={320}>
              {status.reasons[0]}
            </Text>
            <Text size="xs" c="dimmed">
              Dernière séance : {formatLastActivity(row?.last_activity_at)}
            </Text>
          </Stack>
        )}
      </Group>

      {row && row.has_thresholds === false && (
        <Alert color="yellow" variant="light">
          Aucun seuil renseigné : l&apos;estimation de l&apos;effort est peu fiable. Renseignez-les dans la carte
          « Seuils » plus bas.
        </Alert>
      )}

      {row && (
        <SimpleGrid cols={{ base: 2, md: 4 }} spacing="md">
          <Kpi
            label="Condition physique"
            value={row.ctl.toFixed(0)}
            color="#18abf8"
            help="Condition accumulée sur environ 6 semaines. Elle monte avec un entraînement régulier et baisse après des semaines sans séances."
          />
          <Kpi
            label="Fatigue récente"
            value={row.atl.toFixed(0)}
            color="#ff922b"
            help="Fatigue des derniers jours (environ 7 jours). Elle grimpe après plusieurs séances dures et redescend en quelques jours de repos."
          />
          <Kpi
            label="Forme du jour"
            value={row.tsb.toFixed(0)}
            color={row.tsb < -25 ? "#fa5252" : row.tsb >= 0 ? "#3ddc97" : "#eef2f6"}
            help="Condition moins fatigue. Positif : bien reposé. Très négatif (sous -25) : surcharge, pensez à alléger."
          />
          <Kpi
            label="Charge 7 jours"
            value={String(Math.round(row.tss_7d))}
            help="Somme des scores d'effort des séances des 7 derniers jours. Une séance d'une heure à son effort seuil vaut 100 points."
          />
        </SimpleGrid>
      )}

      {nothingYet && (
        <Alert color="blue" variant="light">
          Aucune séance enregistrée pour le moment : les courbes et les chiffres apparaîtront après la première
          séance importée ou réalisée dans l&apos;application.
        </Alert>
      )}

      {(pmc?.items?.length ?? 0) > 0 && !nothingYet && (
        <Paper withBorder radius="md" p="md">
          <Title order={4} mb="sm">
            Évolution sur 90 jours
          </Title>
          <PmcChart items={pmc!.items} />
        </Paper>
      )}

      <Paper withBorder radius="md" p="md">
        <Group justify="space-between" mb="sm">
          <Title order={4}>Dernières séances</Title>
          <Button size="xs" variant="subtle" component={Link} to="/app/activities">
            Toutes les activités
          </Button>
        </Group>
        {acts?.items.length ? (
          <Table.ScrollContainer minWidth={560}>
            <Table striped highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Date</Table.Th>
                  <Table.Th>Séance</Table.Th>
                  <Table.Th>Durée</Table.Th>
                  <Table.Th>Distance</Table.Th>
                  <Table.Th>
                    Effort
                    <Help text="Score de la séance : 100 points = une heure à son effort seuil." />
                  </Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {acts.items.map((a) => (
                  <Table.Tr key={a.id} style={{ cursor: "pointer" }} onClick={() => navigate(`/app/activities/${a.id}`)}>
                    <Table.Td>{formatDate(a.start_time)}</Table.Td>
                    <Table.Td>
                      <Text size="sm" fw={600}>
                        {a.title}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {formatSportLabel(a.sport)}
                      </Text>
                    </Table.Td>
                    <Table.Td>{formatDuration(a.duration_s)}</Table.Td>
                    <Table.Td>{a.distance_m > 0 ? `${(a.distance_m / 1000).toFixed(1)} km` : "—"}</Table.Td>
                    <Table.Td>{a.metrics?.tss != null ? Math.round(a.metrics.tss) : "—"}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        ) : (
          <Text size="sm" c="dimmed">
            Aucune séance pour le moment.
          </Text>
        )}
      </Paper>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <Paper withBorder radius="md" p="md">
          <Group justify="space-between" mb="sm">
            <Title order={4}>À venir (14 jours)</Title>
            <Button size="xs" variant="subtle" component={Link} to="/app/calendar">
              Calendrier
            </Button>
          </Group>
          {upcomingWorkouts.length ? (
            <Stack gap="xs">
              {upcomingWorkouts.map((w) => (
                <Group key={w.id} justify="space-between" wrap="nowrap">
                  <Text size="sm">
                    <strong>{formatDate(w.date)}</strong> · {w.title}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {w.estimated_duration_s ? formatDuration(w.estimated_duration_s) : ""}
                  </Text>
                </Group>
              ))}
            </Stack>
          ) : (
            <Text size="sm" c="dimmed">
              Aucune séance prévue. Planifiez-en depuis le calendrier.
            </Text>
          )}
        </Paper>

        <Paper withBorder radius="md" p="md">
          <Title order={4} mb="sm">
            Objectifs
          </Title>
          {goals?.items.length ? (
            <Stack gap="xs">
              {goals.items.slice(0, 5).map((g) => (
                <Group key={g.id} justify="space-between" wrap="nowrap">
                  <Text size="sm">
                    <strong>{g.title}</strong> · {formatDate(g.date)}
                  </Text>
                  <Badge size="sm" variant="light" color={g.priority === "A" ? "red" : g.priority === "B" ? "orange" : "gray"}>
                    Priorité {g.priority}
                  </Badge>
                </Group>
              ))}
            </Stack>
          ) : (
            <Text size="sm" c="dimmed">
              Aucun objectif défini.
            </Text>
          )}
        </Paper>
      </SimpleGrid>

      <Paper withBorder radius="md" p="md">
        <Title order={4} mb="sm">
          Sessions en direct
        </Title>
        {athleteSessions.length ? (
          <Stack gap="xs">
            {athleteSessions.map((s) => (
              <Group key={s.room_name} justify="space-between">
                <Text size="sm">
                  <strong>{s.title || s.room_name}</strong>
                  {s.scheduled_at ? ` · ${formatDate(s.scheduled_at)}` : ""}
                </Text>
                <Button size="compact-xs" variant="subtle" component={Link} to={`/app/sessions/${s.room_name}`}>
                  Voir
                </Button>
              </Group>
            ))}
          </Stack>
        ) : (
          <Text size="sm" c="dimmed">
            Cet athlète n&apos;a participé à aucune session pour le moment.
          </Text>
        )}
      </Paper>

      <Paper withBorder radius="md" p="md">
        <Title order={4} mb="sm">
          Profil sportif
        </Title>
        {profile ? (
          <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
            <div>
              <Text size="xs" c="dimmed">Sport</Text>
              <Text fw={500}>{formatSportLabel(profile.sport)}</Text>
            </div>
            <div>
              <Text size="xs" c="dimmed">Niveau</Text>
              <Text fw={500}>{profile.level}</Text>
            </div>
            <div>
              <Text size="xs" c="dimmed">Date de naissance</Text>
              <Text fw={500}>{profile.birth_date}</Text>
            </div>
            <div>
              <Text size="xs" c="dimmed">Taille</Text>
              <Text fw={500}>{profile.height_cm ? `${profile.height_cm} cm` : "—"}</Text>
            </div>
            <div>
              <Text size="xs" c="dimmed">Poids</Text>
              <Text fw={500}>{profile.weight_kg ? `${profile.weight_kg} kg` : "—"}</Text>
            </div>
            <div>
              <Text size="xs" c="dimmed">FC max / FC repos</Text>
              <Text fw={500}>
                {profile.hr_max ?? "—"} / {profile.hr_rest ?? "—"} bpm
              </Text>
            </div>
          </SimpleGrid>
        ) : (
          <Text size="sm" c="dimmed">
            L&apos;athlète n&apos;a pas encore rempli son profil dans l&apos;application. Ce n&apos;est pas bloquant :
            ses séances et ses courbes s&apos;affichent quand même.
          </Text>
        )}
      </Paper>

      {orgId && uid && <ThresholdsCard orgId={orgId} uid={uid} />}
    </Stack>
  );
}
