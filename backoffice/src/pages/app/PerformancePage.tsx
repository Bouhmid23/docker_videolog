import { useState, type ReactNode } from "react";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  Card,
  Group,
  Paper,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  ThemeIcon,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, BatteryCharging, CalendarCheck, ChevronRight, CircleHelp, Dumbbell, Flame, Download, type LucideIcon } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { PowerRecords } from "../../components/analysis/PowerRecords";
import { PmcChart } from "../../components/analysis/PmcChart";
import { GoalCountdown } from "../../components/athlete/GoalCountdown";
import { daysUntil } from "../../components/athlete/NextWorkout";
import { SideDrawers, type SideDrawer } from "../../components/analysis/SideDrawers";
import { PageSkeleton } from "../../components/ui/Skeletons";
import { ApiError, apiDownloadBlob, apiFetch } from "../../lib/api";
import { formatSportLabel } from "../../lib/constants";
import { parseUtc } from "../../lib/dates";
import type {
  ActivitySummary,
  GoalItem,
  AthleteKpiRow,
  AthleteReport,
  AthletesKpisResponse,
  DailyMetricPoint,
  MeanMaxAggregate,
  WellnessEntry,
} from "../../types";

type StatusKey = "tired" | "rested" | "normal" | "none";

const STATUS: Record<StatusKey, { label: string; face: string; color: string; advice: string }> = {
  tired: { label: "Très fatigué", face: "😫", color: "red", advice: "Allégez ses prochaines séances." },
  rested: { label: "Reposé", face: "😄", color: "teal", advice: "Prêt pour une grosse séance ou une compétition." },
  normal: { label: "Entraînement normal", face: "🙂", color: "blue", advice: "Rien à changer pour le moment." },
  none: { label: "Pas assez de données", face: "😶", color: "gray", advice: "Il faut des activités avec cardio ou puissance pour juger sa forme." },
};

function statusOf(hasData: boolean, freshness: number): StatusKey {
  if (!hasData) return "none";
  if (freshness < -25) return "tired";
  return freshness > 5 ? "rested" : "normal";
}

const rowStatus = (r: AthleteKpiRow) => statusOf(r.tss_28d > 0 || r.ctl >= 1, r.tsb);
const signed = (v: number) => `${v > 0 ? "+" : ""}${Math.round(v)}`;
const plural = (n: number, word: string) => `${n} ${word}${n > 1 ? "s" : ""}`;

// Repères indicatifs, pour que le chiffre parle.
function levelHint(level: number): string {
  if (level < 20) return "débute ou reprend";
  if (level < 50) return "sportif régulier";
  return level < 80 ? "bien entraîné" : "très gros volume";
}

function fatigueHint(fatigue: number, level: number): string {
  if (fatigue < level * 0.8) return "moins que d'habitude";
  return fatigue > level * 1.3 ? "plus que d'habitude" : "comme d'habitude";
}

function hours(seconds: number): string {
  const min = Math.round(seconds / 60);
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")}`;
}

function Help({ text }: { text: string }) {
  return (
    <Tooltip label={text} multiline w={250} events={{ hover: true, focus: true, touch: true }}>
      <CircleHelp size={14} tabIndex={0} aria-label={text} style={{ opacity: 0.6, flexShrink: 0 }} />
    </Tooltip>
  );
}

function Figure({
  label,
  help,
  icon: Icon,
  color,
  hint,
  children,
}: { label: string; help: string; icon: LucideIcon; color: string; hint: string; children: ReactNode }) {
  return (
    <Paper withBorder p="md" radius="md">
      <Group gap="xs" wrap="nowrap" mb={6}>
        <ThemeIcon variant="light" color={color} radius="md" size={30}>
          <Icon size={17} />
        </ThemeIcon>
        <Text size="sm" c="dimmed" style={{ flex: 1 }}>
          {label}
        </Text>
        <Help text={help} />
      </Group>
      <Text size="xl" fw={700}>
        {children}
      </Text>
      <Text size="sm" c="dimmed">
        {hint}
      </Text>
    </Paper>
  );
}

/** Toute l'équipe : qui va bien, qui est trop fatigué. */
function Team({ orgId, onPick }: { orgId: string; onPick: (uid: string) => void }) {
  const { data, isLoading, error } = useQuery<AthletesKpisResponse>({
    queryKey: ["athletes-kpis", orgId],
    queryFn: () => apiFetch<AthletesKpisResponse>(`/v1/orgs/${orgId}/analytics/athletes-kpis`),
    enabled: Boolean(orgId),
  });

  if (isLoading) return <PageSkeleton />;
  if (error) return <Alert color="red">Impossible de charger l&apos;équipe.</Alert>;

  const order: StatusKey[] = ["tired", "rested", "normal", "none"];
  const rows = [...(data?.athletes ?? [])].sort(
    (a, b) => order.indexOf(rowStatus(a)) - order.indexOf(rowStatus(b)) || a.name.localeCompare(b.name),
  );

  return (
    <Stack gap="md">
      <div>
        <Title order={2}>Forme de l&apos;équipe</Title>
        <Text size="sm" c="dimmed">
          Qui est reposé, qui est trop fatigué. Cliquez sur un sportif pour voir son évolution.
        </Text>
      </div>
      {rows.length === 0 && (
        <Alert color="blue" variant="light">
          Aucun sportif pour le moment. Invitez-en un depuis la page Invitations.
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="sm">
        {rows.map((r) => {
          const status = STATUS[rowStatus(r)];
          const planned = r.planned_total_28d;
          return (
            <UnstyledButton key={r.uid} onClick={() => onPick(r.uid)}>
              <Paper
                withBorder
                p="md"
                radius="md"
                h="100%"
                style={{ borderLeft: `4px solid var(--mantine-color-${status.color}-6)` }}
              >
                <Group justify="space-between" wrap="nowrap" mb={8}>
                  <Group gap="sm" wrap="nowrap">
                    <Avatar radius="xl" color={status.color} size={40}>
                      {r.name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase()}
                    </Avatar>
                    <Text fw={700}>{r.name}</Text>
                  </Group>
                  <ChevronRight size={16} style={{ opacity: 0.5 }} />
                </Group>
                <Group gap={6} mb={8} wrap="nowrap">
                  <Text size="xl" lh={1} aria-hidden>
                    {status.face}
                  </Text>
                  <Badge color={status.color} variant="light">
                    {status.label}
                  </Badge>
                </Group>
                <Text size="sm" c="dimmed">
                  {plural(r.activities_count_7d, "activité")} sur les 7 derniers jours
                </Text>
                {planned != null && (
                  <Text size="sm" c="dimmed">
                    {planned > 0
                      ? `${r.planned_done_28d} séances faites sur ${planned} prévues (4 semaines)`
                      : "Aucune séance prévue (4 semaines)"}
                  </Text>
                )}
              </Paper>
            </UnstyledButton>
          );
        })}
      </SimpleGrid>
    </Stack>
  );
}

/** La fiche d'un sportif. */
function Athlete({ orgId, uid, name, onBack }: { orgId: string; uid: string; name: string; onBack?: () => void }) {
  const [days, setDays] = useState("90");
  const [pdfLoading, setPdfLoading] = useState(false);
  const fromIso = new Date(Date.now() - Number(days) * 86400 * 1000).toISOString().slice(0, 10);
  const query = new URLSearchParams({ uid, from: fromIso }).toString();

  const { data: pmc, isLoading } = useQuery<{ items: DailyMetricPoint[] }>({
    queryKey: ["pmc", orgId, uid, fromIso],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/analytics/pmc?${query}&include_projected=true`),
    enabled: Boolean(orgId && uid),
  });
  const { data: records } = useQuery<MeanMaxAggregate>({
    queryKey: ["mean-max", orgId, uid, fromIso],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/analytics/mean-max?${query}`),
    enabled: Boolean(orgId && uid),
  });
  const { data: wellness } = useQuery<{ items: WellnessEntry[] }>({
    queryKey: ["wellness", orgId, uid],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/wellness?uid=${encodeURIComponent(uid)}`),
    enabled: Boolean(orgId && uid),
  });

  const { data: report } = useQuery<AthleteReport>({
    queryKey: ["athlete-report", orgId, uid, days],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/analytics/report?${new URLSearchParams({ uid, days })}`),
    enabled: Boolean(orgId && uid),
  });
  const sports = report?.by_sport ?? [];
  const planned = report?.compliance;
  const { data: goals } = useQuery<{ items: GoalItem[] }>({
    queryKey: ["athlete-goals", orgId, uid],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/goals?uid=${encodeURIComponent(uid)}`),
    enabled: Boolean(orgId && uid),
  });
  const { data: recent } = useQuery<{ items: ActivitySummary[] }>({
    queryKey: ["athlete-recent", orgId, uid],
    queryFn: () => apiFetch(`/v1/orgs/${orgId}/activities?uid=${encodeURIComponent(uid)}&limit=5`),
    enabled: Boolean(orgId && uid),
  });
  const activities = recent?.items ?? [];

  const downloadPdf = async () => {
    setPdfLoading(true);
    try {
      const q = new URLSearchParams({ days, uid });
      await apiDownloadBlob(`/v1/orgs/${orgId}/analytics/report/pdf?${q.toString()}`, `bilan_${days}j.pdf`);
    } catch (err) {
      notifications.show({ color: "red", message: err instanceof ApiError ? err.detail : "Impossible de générer le PDF." });
    } finally {
      setPdfLoading(false);
    }
  };

  const items = pmc?.items ?? [];
  const today = new Date().toISOString().slice(0, 10);
  const now = items.filter((i) => i.date <= today).slice(-1)[0];
  const hasData = items.some((i) => i.date <= today && i.tss > 0) || (now?.ctl ?? 0) >= 1;
  const status = STATUS[statusOf(hasData, now?.tsb ?? 0)];
  const entries = wellness?.items ?? [];

  const drawers: SideDrawer[] = [
    {
      id: "records",
      label: "Records",
      content: <PowerRecords records={records?.power ?? {}} />,
    },
    {
      id: "wellness",
      label: `Journal (${entries.length})`,
      content: (
        <Stack gap="xs">
          <Group gap={6}>
            <Title order={5}>Ce que dit le sportif (30 jours)</Title>
            <Help text="Ses notes des 30 derniers jours, de 1 à 5." />
          </Group>
          {entries.length === 0 && <Text size="sm" c="dimmed">Aucune saisie sur les 30 derniers jours.</Text>}
          {entries.map((w) => (
            <Paper key={w.date} withBorder p="sm" radius="md">
              <Text size="sm" fw={700} mb={4}>
                {new Date(`${w.date}T00:00:00`).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}
              </Text>
              {w.sleep_h != null && <Text size="sm">Sommeil : {w.sleep_h} h</Text>}
              {w.sleep_quality != null && <Text size="sm">Qualité du sommeil : {w.sleep_quality}/5</Text>}
              {w.fatigue != null && <Text size="sm">Fatigue : {w.fatigue}/5</Text>}
              {w.soreness != null && <Text size="sm">Courbatures : {w.soreness}/5</Text>}
              {w.stress != null && <Text size="sm">Stress : {w.stress}/5</Text>}
            </Paper>
          ))}
        </Stack>
      ),
    },
  ];

  return (
    <SideDrawers drawers={drawers}>
      <Stack gap="md">
        <Group justify="space-between" wrap="wrap">
          {onBack ? (
            <Button variant="subtle" leftSection={<ArrowLeft size={16} />} onClick={onBack}>
              Toute l&apos;équipe
            </Button>
          ) : (
            <span />
          )}
          <Group gap="sm">
            <Text size="sm" c="dimmed">
              Période
            </Text>
            <SegmentedControl
              size="xs"
              value={days}
              onChange={setDays}
              data={[
                { value: "30", label: "1 mois" },
                { value: "90", label: "3 mois" },
                { value: "180", label: "6 mois" },
                { value: "365", label: "1 an" },
              ]}
            />
            <Button size="xs" variant="light" leftSection={<Download size={14} />} loading={pdfLoading} onClick={downloadPdf}>
              Télécharger le bilan (PDF)
            </Button>
          </Group>
        </Group>

        <Title order={2}>{name}</Title>

        {isLoading ? (
          <PageSkeleton />
        ) : (
          <>
            <SimpleGrid cols={{ base: 1, md: 3 }} spacing="sm">
              <Alert color={status.color} variant="light" title={`${status.face} ${status.label}`} radius="md">
                {status.advice}
              </Alert>
              {goals?.items.some((g) => daysUntil(g.date) >= 0) ? (
                <GoalCountdown goals={goals.items} />
              ) : (
                <Paper withBorder radius="md" p="md">
                  <Text size="sm" c="dimmed">
                    Aucun objectif à venir.
                  </Text>
                </Paper>
              )}
              {planned && (
                <Paper withBorder radius="md" p="md">
                  <Group gap="sm" wrap="nowrap" h="100%">
                    <ThemeIcon variant="light" color="cyan" radius="md" size={44}>
                      <CalendarCheck size={22} />
                    </ThemeIcon>
                    {planned.planned_total > 0 ? (
                      <div>
                        <Text size="xl" fw={700}>
                          {planned.planned_done} / {planned.planned_total}
                        </Text>
                        <Text size="sm" c="dimmed">
                          séances prévues faites sur la période
                        </Text>
                      </div>
                    ) : (
                      <Text size="sm" c="dimmed">
                        Aucune séance prévue sur la période.
                      </Text>
                    )}
                  </Group>
                </Paper>
              )}
            </SimpleGrid>

            {hasData && now && <Text fw={700}>Aujourd&apos;hui</Text>}
            {hasData && now && (
              <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="sm">
                <Figure
                  label="Niveau"
                  icon={Dumbbell}
                  color="blue"
                  hint={levelHint(now.ctl)}
                  help="L'effort moyen par jour sur les 6 dernières semaines (une heure à fond = 100). Moins de 20 : débute ou reprend. 20 à 50 : régulier. 50 à 80 : bien entraîné. Pas de maximum."
                >
                  {Math.round(now.ctl)}
                </Figure>
                <Figure
                  label="Fatigue"
                  icon={Flame}
                  color="orange"
                  hint={fatigueHint(now.atl, now.ctl)}
                  help="Le même calcul sur les 7 derniers jours. À comparer au niveau : bien au-dessus, il force plus que d'habitude ; en dessous, il récupère."
                >
                  {Math.round(now.atl)}
                </Figure>
                <Figure
                  label="Fraîcheur"
                  icon={BatteryCharging}
                  color="teal"
                  hint={status.label.toLowerCase()}
                  help="Niveau moins fatigue (d'après la veille). Au-dessus de +5 : reposé. De -25 à +5 : normal. En dessous de -25 : très fatigué."
                >
                  {signed(now.tsb)}
                </Figure>
              </SimpleGrid>
            )}

            {hasData && (
              <Card withBorder radius="md" p="md">
                <Group justify="space-between" mb="sm" wrap="wrap">
                  <Title order={4}>Son évolution</Title>
                </Group>
                <PmcChart items={items} />
                <Text size="xs" c="dimmed" mt="xs">
                  À droite du trait jaune : ce qui se passera s&apos;il suit son calendrier. Une journée sans séance prévue
                  compte comme du repos.
                </Text>
              </Card>
            )}

            {activities.length > 0 && (
              <Card withBorder radius="md" p="md">
                <Title order={4} mb="sm">
                  Ses dernières activités
                </Title>
                <Stack gap="xs">
                  {activities.map((a) => (
                    <UnstyledButton key={a.id} component={Link} to={`/app/activities/${a.id}`}>
                      <Paper withBorder radius="md" p="sm">
                        <Group justify="space-between" wrap="nowrap">
                          <div>
                            <Text size="sm" fw={600}>
                              {a.title}
                            </Text>
                            <Text size="xs" c="dimmed">
                              {parseUtc(a.start_time).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}
                              {" · "}
                              {hours(a.duration_s)}
                            </Text>
                          </div>
                          <ChevronRight size={16} style={{ opacity: 0.5 }} />
                        </Group>
                      </Paper>
                    </UnstyledButton>
                  ))}
                </Stack>
              </Card>
            )}

            {sports.length > 0 && (
              <Card withBorder radius="md" p="md">
                <Group gap={6} mb="sm">
                  <Title order={4}>Répartition par discipline</Title>
                  <Help text="Ce qu'il a fait sur la période choisie, sport par sport. La charge est la somme des efforts de ses séances." />
                </Group>
                <Table.ScrollContainer minWidth={480}>
                  <Table striped>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>Discipline</Table.Th>
                        <Table.Th>Séances</Table.Th>
                        <Table.Th>Durée</Table.Th>
                        <Table.Th>Distance</Table.Th>
                        <Table.Th>Charge</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {sports.map((row) => (
                        <Table.Tr key={row.sport}>
                          <Table.Td fw={600}>{formatSportLabel(row.sport)}</Table.Td>
                          <Table.Td>{row.count}</Table.Td>
                          <Table.Td>{hours(row.duration_s)}</Table.Td>
                          <Table.Td>{row.distance_km > 0 ? `${row.distance_km.toFixed(1).replace(".", ",")} km` : "—"}</Table.Td>
                          <Table.Td>{Math.round(row.tss)}</Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
              </Card>
            )}
          </>
        )}
      </Stack>
    </SideDrawers>
  );
}

export function PerformancePage() {
  const { me, activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const isStaff = (activeMembership?.role ?? "athlete") !== "athlete";
  const [params, setParams] = useSearchParams();
  const uid = isStaff ? (params.get("uid") ?? "") : (me?.uid ?? "");

  const { data } = useQuery<AthletesKpisResponse>({
    queryKey: ["athletes-kpis", orgId],
    queryFn: () => apiFetch<AthletesKpisResponse>(`/v1/orgs/${orgId}/analytics/athletes-kpis`),
    enabled: Boolean(orgId && isStaff),
  });

  if (!uid) return <Team orgId={orgId} onPick={(u) => setParams({ uid: u })} />;

  const name = isStaff ? (data?.athletes.find((a) => a.uid === uid)?.name ?? "") : "Ma forme";
  return <Athlete key={uid} orgId={orgId} uid={uid} name={name} onBack={isStaff ? () => setParams({}) : undefined} />;
}
