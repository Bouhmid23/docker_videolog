import {
  Alert,
  Anchor,
  Avatar,
  Badge,
  Button,
  Card,
  Collapse,
  Group,
  Paper,
  SimpleGrid,
  Stack,
  Text,
  ThemeIcon,
  Title,
} from "@mantine/core";
import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowLeft,
  CalendarCheck,
  CalendarClock,
  CalendarDays,
  ChevronDown,
  CircleCheck,
  Info,
  Gauge,
  SlidersHorizontal,
  Target,
  TriangleAlert,
  Trophy,
  Zap,
  type LucideIcon,
} from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { GoalCountdown } from "../../components/athlete/GoalCountdown";
import { NextWorkout, daysUntil } from "../../components/athlete/NextWorkout";
import { SessionCards } from "../../components/athlete/SessionCards";
import { WeekStrip, mondayOfThisWeek, ymd } from "../../components/athlete/WeekStrip";
import { PmcChart } from "../../components/analysis/PmcChart";
import { ThresholdsCard } from "../../components/analysis/ThresholdsCard";
import { daysSince, formatLastActivity, getAthleteStatus } from "../../components/dashboard/athleteStatus";
import { Help } from "../../components/ui/Help";
import { PageSkeleton } from "../../components/ui/Skeletons";
import { ApiError, apiFetch } from "../../lib/api";
import { formatSportLabel } from "../../lib/constants";
import { parseUtc } from "../../lib/dates";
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
  result_status?: "achieved" | "partial" | "missed" | null;
  result_text?: string | null;
  result_note?: string | null;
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

function formatDate(iso: string): string {
  return parseUtc(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
}

function Kpi({
  icon: Icon,
  accent,
  label,
  help,
  value,
  sub,
  subColor,
  visual,
  valueColor = "#eef2f6",
}: {
  icon: LucideIcon;
  accent: string;
  label: string;
  help: string;
  value: string;
  sub: string;
  subColor?: string;
  visual?: ReactNode;
  valueColor?: string;
}) {
  return (
    <Card withBorder radius="md" p="sm" className="vl-card">
      <Group gap="sm" wrap="nowrap" align="center">
        <ThemeIcon variant="light" size={38} radius="md" style={{ color: accent, backgroundColor: `${accent}22`, flexShrink: 0 }}>
          <Icon size={20} aria-hidden />
        </ThemeIcon>
        <Text size="xs" c="#98a3b0" tt="uppercase" fw={700} lh={1.25} style={{ letterSpacing: "0.04em" }}>
          {label}
          <Help text={help} />
        </Text>
      </Group>
      <Text className="vl-kpi" fz={34} fw={700} mt="sm" c={valueColor} lh={1} ta="center">
        {value}
      </Text>
      <Text size="xs" c={subColor ?? "dimmed"} fw={subColor ? 600 : 400} mt={6} ta="center">
        {sub}
      </Text>
      {visual && <div style={{ marginTop: 10 }}>{visual}</div>}
    </Card>
  );
}

/** Bloc de la fiche : icône + titre, action à droite, contenu. */
function Section({
  icon: Icon,
  title,
  action,
  center,
  children,
}: {
  icon: LucideIcon;
  title: string;
  action?: ReactNode;
  /** Centre le contenu verticalement quand le bloc est plus haut que lui (blocs côte à côte). */
  center?: boolean;
  children: ReactNode;
}) {
  return (
    <Paper withBorder radius="md" p="md" style={{ display: "flex", flexDirection: "column" }}>
      <Group justify="space-between" mb="sm" wrap="nowrap">
        <Group gap="xs" wrap="nowrap">
          <ThemeIcon variant="light" size={28} radius="md">
            <Icon size={16} aria-hidden />
          </ThemeIcon>
          <Title order={4}>{title}</Title>
        </Group>
        {action}
      </Group>
      <div style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: center ? "center" : "flex-start" }}>
        {children}
      </div>
    </Paper>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <Text size="sm" c="dimmed">
      {children}
    </Text>
  );
}

/** Échelle de la forme du jour : rouge (surcharge) → vert (reposé), avec un repère à la valeur actuelle. */
function FormScale({ value }: { value: number }) {
  const pct = Math.max(2, Math.min(98, ((value + 40) / 65) * 100));
  return (
    <div style={{ position: "relative", height: 10 }} aria-hidden>
      <div
        style={{
          position: "absolute",
          inset: "2px 0",
          borderRadius: 999,
          background:
            "linear-gradient(90deg,#fa5252 0 23%,#ff922b 23% 46%,#4a5868 46% 69%,#3ddc97 69% 100%)",
          opacity: 0.85,
        }}
      />
      <div
        style={{
          position: "absolute",
          top: 0,
          left: `${pct}%`,
          width: 10,
          height: 10,
          marginLeft: -5,
          borderRadius: "50%",
          background: "#fff",
          boxShadow: "0 0 0 2px #090b0e",
        }}
      />
    </div>
  );
}

function Bar({ pct, color }: { pct: number; color: string }) {
  return (
    <div style={{ height: 6, borderRadius: 999, background: "#232b35" }} aria-hidden>
      <div style={{ width: `${Math.max(0, Math.min(100, pct))}%`, height: "100%", borderRadius: 999, background: color }} />
    </div>
  );
}

const initials = (n: string) =>
  n
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

export function AthleteDetailPage() {
  const { uid } = useParams<{ uid: string }>();
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const enabled = Boolean(orgId && uid);
  const [seuilsOpen, setSeuilsOpen] = useState(false);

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

  const { data: week } = useQuery({
    queryKey: ["athlete-week", orgId, uid],
    queryFn: () =>
      apiFetch<CalendarResponse>(`/v1/orgs/${orgId}/calendar?from=${isoDay(-6)}&to=${isoDay(0)}&uid=${uid}`),
    enabled,
  });

  const weekStart = mondayOfThisWeek();
  const weekEnd = new Date(weekStart);
  weekEnd.setDate(weekStart.getDate() + 6);
  const { data: thisWeek } = useQuery({
    queryKey: ["athlete-thisweek", orgId, uid, ymd(weekStart)],
    queryFn: () =>
      apiFetch<CalendarResponse>(
        `/v1/orgs/${orgId}/calendar?from=${ymd(weekStart)}&to=${ymd(weekEnd)}&uid=${uid}`
      ),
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

  // Prévu / fait sur les 7 derniers jours (aujourd'hui compris)
  const today = isoDay(0);
  const weekPlanned = week?.planned_workouts ?? [];
  // Une séance prévue pour aujourd'hui et pas encore faite n'est pas « manquée » : on la compte à part.
  const weekToday = weekPlanned.filter((w) => w.status === "planned" && w.date >= today).length;
  const weekDue = weekPlanned.filter((w) => !(w.status === "planned" && w.date >= today));
  const weekTotal = weekDue.length;
  const weekDone = weekDue.filter((w) => w.status === "done" || w.status === "partial").length;
  const weekMissed = weekTotal - weekDone;
  const weekRatio = weekTotal > 0 ? weekDone / weekTotal : null;
  const weekColor = weekRatio === null ? "#98a3b0" : weekRatio >= 0.75 ? "#3ddc97" : weekRatio >= 0.5 ? "#ff922b" : "#fa5252";

  type Point = { color: string; icon: LucideIcon; text: string; action?: { label: string; onClick: () => void } };
  const points: Point[] = [];
  if (row) {
    const since = daysSince(row.last_activity_at);
    if (since === null) {
      points.push({
        color: "gray",
        icon: Info,
        text: "Aucune séance enregistrée pour le moment : les courbes et les chiffres apparaîtront après la première séance importée ou réalisée dans l'application.",
      });
    } else if (since > 14) {
      points.push({ color: "gray", icon: Info, text: `Aucune séance depuis ${since} jours.` });
    } else {
      if (row.tsb < -25) {
        points.push({
          color: "red",
          icon: TriangleAlert,
          text: "Très fatigué par rapport à sa condition : pensez à alléger les prochaines séances.",
        });
      }
      if (row.flags.includes("high_ramp")) {
        points.push({
          color: "orange",
          icon: TriangleAlert,
          text: `Sa charge augmente très vite (+${row.ramp_rate.toFixed(1)} points de condition par semaine).`,
        });
      }
      if (row.flags.includes("high_fatigue")) {
        const sleep = row.latest_wellness?.sleep_h;
        points.push({
          color: "orange",
          icon: TriangleAlert,
          text: `Il a signalé de la fatigue ou un mauvais sommeil${sleep ? ` (${sleep} h de sommeil la dernière nuit renseignée)` : ""}.`,
        });
      }
    }
    if (weekMissed > 0) {
      points.push({
        color: "orange",
        icon: TriangleAlert,
        text: `A manqué ${weekMissed} séance${weekMissed > 1 ? "s" : ""} sur ${weekTotal} prévue${weekTotal > 1 ? "s" : ""} ces 7 derniers jours.`,
      });
    }
    if (row.has_thresholds === false) {
      points.push({
        color: "yellow",
        icon: TriangleAlert,
        text: "Aucun seuil renseigné : l'estimation de l'effort est peu fiable.",
        action: {
          label: "Renseigner les seuils",
          onClick: () => {
            setSeuilsOpen(true);
            setTimeout(() => document.getElementById("seuils")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
          },
        },
      });
    }
    if (!points.some((p) => p.color === "red" || p.color === "orange")) {
      if (since !== null && since <= 14) {
        points.push({
          color: "teal",
          icon: CircleCheck,
          text: row.tsb >= 5 ? "Rien à signaler : bien reposé, prêt pour une séance exigeante." : "Rien à signaler.",
        });
      }
    }
  }
  if (upcomingWorkouts[0]) {
    points.push({
      color: "cyan",
      icon: CalendarClock,
      text: `Prochaine séance : ${upcomingWorkouts[0].title}, le ${formatDate(upcomingWorkouts[0].date)}`,
    });
  }

  const formLabel = row
    ? row.tsb < -25
      ? "Surcharge"
      : row.tsb >= 5
        ? "Bien reposé"
        : row.tsb >= -10
          ? "Équilibré"
          : "Un peu fatigué"
    : "";
  const pmcItems = pmc?.items ?? [];
  const ctlWeekAgo = pmcItems.length > 7 ? pmcItems[pmcItems.length - 8].ctl : null;
  const ctlDelta = row && ctlWeekAgo !== null ? Math.round(row.ctl - ctlWeekAgo) : null;
  const usualWeek = row ? row.ctl * 7 : 0;
  const loadRatio = row && usualWeek >= 35 ? row.tss_7d / usualWeek : null;
  const loadColor = loadRatio === null ? "#98a3b0" : loadRatio > 1.3 ? "#fa5252" : loadRatio >= 0.8 ? "#3ddc97" : "#98a3b0";
  const formColor = row ? (row.tsb < -25 ? "#fa5252" : row.tsb < -10 ? "#ff922b" : row.tsb >= 5 ? "#3ddc97" : "#eef2f6") : "#eef2f6";

  return (
    <Stack gap="md">
      <Group>
        <Button
          component={Link}
          to="/app/members"
          variant="subtle"
          size="compact-sm"
          leftSection={<ArrowLeft size={16} />}
        >
          Retour aux membres
        </Button>
      </Group>

      <div className="vl-athlete-top">
        <Card withBorder radius="md" p={0} className="vl-card vl-idcard">
          <div className="vl-idcard-banner">
            {status && (
              <Badge color={status.color} variant="filled" size="md" style={{ position: "absolute", top: 12, right: 12 }}>
                {status.label}
              </Badge>
            )}
          </div>
          <Stack align="center" gap={4} px="md" style={{ marginTop: -52 }}>
            <Avatar size={104} radius="50%" color="cyan" variant="filled" fz={34} fw={700} className="vl-idcard-avatar">
              {initials(name ?? "")}
            </Avatar>
            <Title order={3} ta="center" mt={6}>
              {name}
            </Title>
            {profile?.sport && (
              <Text size="sm" c="dimmed" ta="center">
                {formatSportLabel(profile.sport)}
                {profile.level ? ` · ${profile.level}` : ""}
              </Text>
            )}
            {user?.email && (
              <Text size="xs" c="dimmed" ta="center" maw="100%" truncate title={user.email}>
                {user.email}
              </Text>
            )}
            {groupNames.length > 0 && (
              <Group gap={6} justify="center" mt={4}>
                {groupNames.map((g) => (
                  <Badge key={g} color="gray" variant="outline">
                    {g}
                  </Badge>
                ))}
              </Group>
            )}
          </Stack>

          <Stack gap={0} p="md" pt="md">
            {([
              ["Âge", age !== null ? `${age} ans` : "—"],
              [
                "Naissance",
                profile?.birth_date
                  ? new Date(profile.birth_date).toLocaleDateString("fr-FR", {
                      day: "numeric",
                      month: "long",
                      year: "numeric",
                    })
                  : "—",
              ],
              ["Taille", profile?.height_cm ? `${profile.height_cm} cm` : "—"],
              ["Poids", profile?.weight_kg ? `${profile.weight_kg} kg` : "—"],
              ["FC max", profile?.hr_max ? `${profile.hr_max} bpm` : "—"],
              ["FC repos", profile?.hr_rest ? `${profile.hr_rest} bpm` : "—"],
              ["Dernière séance", formatLastActivity(row?.last_activity_at)],
              ...(athleteSessions[0]
                ? [
                    [
                      "Dernière session live",
                      <Group key="live" gap={8} justify="flex-end" wrap="nowrap">
                        {athleteSessions[0].scheduled_at && (
                          <Text size="sm" fw={600}>
                            {formatDate(athleteSessions[0].scheduled_at)}
                          </Text>
                        )}
                        <Anchor
                          component={Link}
                          to={`/app/sessions/${athleteSessions[0].room_name}`}
                          size="sm"
                          fw={700}
                          title={athleteSessions[0].title || athleteSessions[0].room_name}
                        >
                          Voir
                        </Anchor>
                      </Group>,
                    ] as [string, ReactNode],
                  ]
                : []),
            ] as [string, ReactNode][]).map(([label, value]) => (
              <div key={label} className="vl-idcard-row">
                <Text size="xs" c="dimmed" tt="uppercase" fw={700} style={{ letterSpacing: "0.04em" }}>
                  {label}
                </Text>
                <Text size="sm" fw={600} ta="right" style={{ wordBreak: "break-word" }}>
                  {value}
                </Text>
              </div>
            ))}
            {!profile && (
              <Text size="xs" c="dimmed" mt="sm">
                Profil sportif pas encore rempli par l&apos;athlète : ce n&apos;est pas bloquant, ses séances et ses
                courbes s&apos;affichent quand même.
              </Text>
            )}
          </Stack>
        </Card>

        <Stack gap="md" style={{ minWidth: 0 }}>
      {points.length > 0 && (
        <Section icon={Info} title="À retenir">
          <Stack gap={8}>
            {points.map((pt, i) => (
              <Group key={i} gap="sm" wrap="nowrap" align="flex-start">
                <ThemeIcon variant="light" color={pt.color} size={24} radius="xl" style={{ flexShrink: 0 }}>
                  <pt.icon size={14} aria-hidden />
                </ThemeIcon>
                <Text size="sm" style={{ flex: 1 }} pt={2}>
                  {pt.text}
                </Text>
                {pt.action && (
                  <Button size="compact-xs" variant="light" color={pt.color} onClick={pt.action.onClick}>
                    {pt.action.label}
                  </Button>
                )}
              </Group>
            ))}
          </Stack>
        </Section>
      )}

      {row && (
        <SimpleGrid cols={{ base: 1, xs: 2, xl: 4 }} spacing="md">
          <Kpi
            icon={Gauge}
            accent={formColor}
            label="Forme du jour"
            value={row.tsb.toFixed(0)}
            valueColor={formColor}
            sub={formLabel}
            subColor={formColor}
            visual={<FormScale value={row.tsb} />}
            help="Condition moins fatigue. Positif : bien reposé. Très négatif (sous -25) : surcharge, pensez à alléger. Le point blanc montre où il se situe."
          />
          <Kpi
            icon={CalendarCheck}
            accent={weekColor}
            label="Prévu / fait"
            value={weekTotal > 0 ? `${weekDone}/${weekTotal}` : "—"}
            valueColor={weekColor === "#98a3b0" ? "#eef2f6" : weekColor}
            sub={
              weekTotal === 0
                ? weekToday > 0
                  ? `${weekToday} prévue${weekToday > 1 ? "s" : ""} aujourd'hui`
                  : "Rien de prévu ces 7 jours"
                : weekMissed > 0
                  ? `${weekMissed} manquée${weekMissed > 1 ? "s" : ""} · 7 derniers jours`
                  : weekToday > 0
                    ? `Tout fait · +${weekToday} aujourd'hui`
                    : "Tout fait · 7 derniers jours"
            }
            visual={weekTotal > 0 ? <Bar pct={(weekDone / weekTotal) * 100} color={weekColor} /> : undefined}
            help="Séances prévues dans le calendrier ces 7 derniers jours, et combien ont été réalisées (une séance partielle compte comme faite)."
          />
          <Kpi
            icon={Activity}
            accent="#18abf8"
            label="Condition physique"
            value={row.ctl.toFixed(0)}
            valueColor="#18abf8"
            sub={
              ctlDelta === null
                ? "Forme de fond"
                : ctlDelta === 0
                  ? "Stable sur 7 jours"
                  : `${ctlDelta > 0 ? "▲ +" : "▼ "}${ctlDelta} en 7 jours`
            }
            subColor={ctlDelta === null || ctlDelta === 0 ? undefined : ctlDelta > 0 ? "#3ddc97" : "#ff922b"}
            help="Forme de fond accumulée sur environ 6 semaines. Elle monte avec un entraînement régulier et baisse après des semaines sans séances. La flèche compare à il y a 7 jours."
          />
          <Kpi
            icon={Zap}
            accent="#be4bdb"
            label="Charge 7 jours"
            value={String(Math.round(row.tss_7d))}
            sub={
              loadRatio === null
                ? `Points d'effort · fatigue ${row.atl.toFixed(0)}`
                : `${Math.round(loadRatio * 100)} % de sa charge habituelle`
            }
            subColor={loadRatio === null ? undefined : loadColor}
            visual={loadRatio === null ? undefined : <Bar pct={(loadRatio / 1.5) * 100} color={loadColor} />}
            help="Somme des scores d'effort des 7 derniers jours (une heure à l'effort seuil = 100 points), comparée à sa semaine habituelle. Au-dessus de 130 % : charge inhabituelle."
          />
        </SimpleGrid>
      )}


        {(pmc?.items?.length ?? 0) > 0 && !nothingYet && (
          <Section icon={Activity} title="Évolution sur 90 jours">
            <PmcChart items={pmc!.items} />
          </Section>
        )}

        </Stack>
      </div>

      <Section icon={CalendarDays} title="Ma semaine">
        <WeekStrip data={thisWeek} uid={uid ?? ""} />
      </Section>

      <Section
        icon={Trophy}
        title="Dernières séances"
        action={
          <Button size="compact-xs" variant="subtle" component={Link} to="/app/activities">
            Toutes les activités
          </Button>
        }
      >
        {acts?.items.length ? (
          <SessionCards items={acts.items} />
        ) : (
          <Empty>Aucune séance pour le moment : elles apparaîtront ici dès la première séance importée ou réalisée.</Empty>
        )}
      </Section>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <Section
          icon={CalendarClock}
          title="Prochaine séance"
          action={
            <Button size="compact-xs" variant="subtle" component={Link} to={`/app/calendar?uid=${encodeURIComponent(uid ?? "")}`}>
              Calendrier
            </Button>
          }
        >
          {upcomingWorkouts.length ? (
            <NextWorkout workouts={upcomingWorkouts} />
          ) : (
            <Empty>Rien de prévu pour les 14 prochains jours. Planifiez une séance depuis le calendrier.</Empty>
          )}
        </Section>

        <Section icon={Target} title="Objectif" center>
          {goals?.items.some((g) => daysUntil(g.date) >= 0) ? (
            <GoalCountdown goals={goals.items} />
          ) : (
            <Empty>Pas d&apos;objectif en vue. Fixer une échéance (course, compétition…) donne un cap à l&apos;athlète.</Empty>
          )}
        </Section>
      </SimpleGrid>

      {(goals?.items ?? []).some((g) => daysUntil(g.date) < 0) && (
        <Paper withBorder radius="md" p="md">
          <Title order={4} mb="xs">
            Objectifs passés
          </Title>
          <Stack gap="xs">
            {(goals?.items ?? [])
              .filter((g) => daysUntil(g.date) < 0)
              .sort((x, y) => y.date.localeCompare(x.date))
              .map((g) => (
                <Group key={g.id} justify="space-between" wrap="wrap" gap="xs">
                  <div>
                    <Text size="sm" fw={600}>
                      {g.title}
                    </Text>
                    <Text size="xs" c="dimmed">
                      {new Date(`${g.date}T00:00:00Z`).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })}
                      {g.result_text ? ` · ${g.result_text}` : ""}
                    </Text>
                    {g.result_note && (
                      <Text size="xs" c="dimmed">
                        {g.result_note}
                      </Text>
                    )}
                  </div>
                  {g.result_status ? (
                    <Badge
                      variant="light"
                      color={g.result_status === "achieved" ? "teal" : g.result_status === "partial" ? "orange" : "red"}
                    >
                      {g.result_status === "achieved" ? "Atteint" : g.result_status === "partial" ? "En partie" : "Raté"}
                    </Badge>
                  ) : (
                    <Badge variant="light" color="yellow">
                      Résultat à renseigner
                    </Badge>
                  )}
                </Group>
              ))}
          </Stack>
        </Paper>
      )}

      {orgId && uid && (
        <Paper withBorder radius="md" p="md" id="seuils" style={{ scrollMarginTop: 80 }}>
          <Group justify="space-between" wrap="nowrap" gap="sm">
            <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
              <ThemeIcon variant="light" size={28} radius="md">
                <SlidersHorizontal size={16} aria-hidden />
              </ThemeIcon>
              <div style={{ minWidth: 0 }}>
                <Title order={4}>Réglages avancés</Title>
                <Text size="xs" c="dimmed">
                  Les seuils de l&apos;athlète rendent ses chiffres d&apos;effort plus justes. À régler une fois, puis de
                  temps en temps.
                </Text>
              </div>
            </Group>
            <Button
              size="compact-sm"
              variant="light"
              onClick={() => setSeuilsOpen((o) => !o)}
              rightSection={<ChevronDown size={14} style={{ transform: seuilsOpen ? "rotate(180deg)" : undefined }} />}
              style={{ flexShrink: 0 }}
            >
              {seuilsOpen ? "Masquer" : "Afficher"}
            </Button>
          </Group>
          <Collapse in={seuilsOpen}>
            <div style={{ marginTop: 12 }}>
              <ThresholdsCard orgId={orgId} uid={uid} showTitle={false} />
            </div>
          </Collapse>
        </Paper>
      )}
    </Stack>
  );
}
