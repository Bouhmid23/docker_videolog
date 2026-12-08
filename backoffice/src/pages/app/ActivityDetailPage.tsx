import { useMemo, useRef, useState, type ReactNode } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Divider,
  Grid,
  Group,
  Paper,
  Progress,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Textarea,
  Title,
  Tooltip,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CircleHelp, MessageSquare, RefreshCw, Trash2, Video } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { ActivityStreamsChart } from "../../components/analysis/ActivityStreamsChart";
import { formatPts } from "../../components/analysis/timeUtils";
import { ApiError, apiFetch } from "../../lib/api";
import { formatSportLabel } from "../../lib/constants";
import { AlertsPanel } from "../../components/analysis/AlertsPanel";
import { MarkersPanel } from "../../components/analysis/MarkersPanel";
import { ReplayAvatarPanel } from "../../components/analysis/ReplayAvatarPanel";
import { SideDrawers, type SideDrawer } from "../../components/analysis/SideDrawers";
import { SyncedGpsMap } from "../../components/analysis/SyncedGpsMap";
import { extractGpsFromTelemetry } from "../../components/analysis/gpsUtils";
import { findClosestTelemetry } from "../../components/analysis/timeUtils";
import { parseUtc } from "../../lib/dates";
import { usePostureReplay } from "../../lib/usePostureReplay";
import type {
  ActivityComment,
  ActivityDetail,
  ActivityStreams,
  CoachMarker,
  SessionAlert,
  SessionDetail,
  TelemetryPoint,
} from "../../types";
import { confirmAction } from "../../components/ui/confirm";
import { PageSkeleton } from "../../components/ui/Skeletons";

function formatDur(s: number): string {
  const sec = Math.max(0, Math.round(s));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const rem = sec % 60;
  return h > 0
    ? `${h}h${m.toString().padStart(2, "0")}m`
    : `${m}:${rem.toString().padStart(2, "0")}`;
}

// Ce que veut dire chaque zone, de la 1 à la dernière.
const HEART_ZONES = [
  "très facile, on récupère",
  "endurance, on peut parler",
  "modéré, on parle par phrases courtes",
  "dur, parler devient difficile",
  "très dur, on ne tient pas longtemps",
];
const POWER_ZONES = [
  "récupération",
  "endurance, tenable des heures",
  "allure soutenue",
  "limite tenable environ une heure",
  "tenable quelques minutes",
  "tenable moins de 2 minutes",
  "sprint, quelques secondes",
];

function durationWords(s: number): string {
  if (s < 60) return `${s} seconde${s > 1 ? "s" : ""}`;
  const min = Math.round(s / 60);
  return `${min} minute${min > 1 ? "s" : ""}`;
}

/** Un chiffre de la séance, avec un « ? » qui dit à quoi il sert. */
function Figure({ label, help, children }: { label: string; help: string; children: ReactNode }) {
  return (
    <Paper withBorder p="sm" radius="md">
      <Group gap={4} wrap="nowrap">
        <Text size="xs" c="dimmed">
          {label}
        </Text>
        <Tooltip label={help} multiline w={240} events={{ hover: true, focus: true, touch: true }}>
          <CircleHelp size={13} tabIndex={0} aria-label={help} style={{ opacity: 0.6 }} />
        </Tooltip>
      </Group>
      {children}
    </Paper>
  );
}

/** Temps passé dans chaque zone : une ligne par zone, avec ce qu'elle veut dire. */
function Zones({
  title,
  help,
  meanings,
  color,
  zones,
}: { title: string; help: string; meanings: string[]; color: string; zones: Record<string, number> }) {
  const total = Object.values(zones).reduce((a, b) => a + b, 0);
  return (
    <Card withBorder radius="md" p="md">
      <Title order={5}>{title}</Title>
      <Text size="xs" c="dimmed" mb="sm">
        {help}
      </Text>
      <Stack gap="sm">
        {Object.entries(zones).map(([z, sec]) => {
          const n = Number(z.replace(/\D/g, ""));
          return (
            <div key={z}>
              <Text size="sm">
                <Text span fw={700}>
                  {n ? `Zone ${n}` : z}
                </Text>
                {meanings[n - 1] ? ` : ${meanings[n - 1]}` : ""}
              </Text>
              <Group gap="xs" wrap="nowrap">
                <Progress value={(sec / total) * 100} color={color} size="sm" style={{ flex: 1 }} />
                <Text size="xs" c="dimmed" w={80} ta="right">
                  {formatPts(sec * 1000)} · {Math.round((sec / total) * 100)} %
                </Text>
              </Group>
            </div>
          );
        })}
      </Stack>
    </Card>
  );
}

export function ActivityDetailPage() {
  const { activityId = "" } = useParams<{ activityId: string }>();
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const videoRef = useRef<HTMLVideoElement>(null);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [commentBody, setCommentBody] = useState("");

  const {
    data: activity,
    isLoading,
    error,
  } = useQuery<ActivityDetail>({
    queryKey: ["activity-detail", orgId, activityId],
    queryFn: () =>
      apiFetch<ActivityDetail>(`/v1/orgs/${orgId}/activities/${activityId}`),
    enabled: Boolean(orgId && activityId),
  });

  const { data: streams } = useQuery<ActivityStreams>({
    queryKey: ["activity-streams", orgId, activityId],
    queryFn: () =>
      apiFetch<ActivityStreams>(
        `/v1/orgs/${orgId}/activities/${activityId}/streams`
      ),
    enabled: Boolean(orgId && activityId),
  });

  const { data: commentsData } = useQuery<{ items: ActivityComment[] }>({
    queryKey: ["activity-comments", orgId, activityId],
    queryFn: () =>
      apiFetch<{ items: ActivityComment[] }>(
        `/v1/orgs/${orgId}/activities/${activityId}/comments`
      ),
    enabled: Boolean(orgId && activityId),
  });

  const rpeMutation = useMutation({
    mutationFn: (rpe: number) =>
      apiFetch(`/v1/orgs/${orgId}/activities/${activityId}`, {
        method: "PATCH",
        body: JSON.stringify({ rpe }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["activity-detail", orgId, activityId],
      });
      notifications.show({ color: "teal", message: "Ressenti enregistré." });
    },
  });

  const recalcMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/activities/${activityId}/recalculate`, {
        method: "POST",
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["activity-detail", orgId, activityId],
      });
      notifications.show({ color: "teal", message: "Chiffres recalculés." });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/orgs/${orgId}/activities/${activityId}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["activities", orgId] });
      notifications.show({ color: "teal", message: "Activité supprimée." });
      navigate("/app/activities");
    },
  });

  const commentMutation = useMutation({
    mutationFn: (body: string) =>
      apiFetch(`/v1/orgs/${orgId}/activities/${activityId}/comments`, {
        method: "POST",
        body: JSON.stringify({ body }),
      }),
    onSuccess: () => {
      setCommentBody("");
      queryClient.invalidateQueries({
        queryKey: ["activity-comments", orgId, activityId],
      });
    },
  });

  // Une activité venue d'un direct reprend la vidéo, l'avatar, les repères et les alertes de sa session.
  const room = activity?.source === "live" ? (activity.room_name ?? "") : "";
  const uid = activity?.uid ?? "";
  const who = `?participant=${encodeURIComponent(uid)}`;
  const base = `/v1/orgs/${orgId}/sessions/${encodeURIComponent(room)}`;
  const enabled = Boolean(orgId && room && uid);

  const { data: session } = useQuery({
    queryKey: ["session-detail", orgId, room],
    queryFn: () => apiFetch<SessionDetail>(base),
    enabled,
  });
  const { data: telemetry = [] } = useQuery({
    queryKey: ["session-telemetry", orgId, room, uid],
    queryFn: () => apiFetch<TelemetryPoint[]>(`${base}/telemetry${who}`),
    enabled,
  });
  const { data: alerts = [] } = useQuery({
    queryKey: ["session-alerts", orgId, room, uid],
    queryFn: () => apiFetch<SessionAlert[]>(`${base}/alerts${who}`),
    enabled,
  });
  const { data: allMarkers = [] } = useQuery({
    queryKey: ["session-markers", orgId, room],
    queryFn: () => apiFetch<CoachMarker[]>(`${base}/markers`),
    enabled,
  });
  const markers = allMarkers.filter((x) => !x.participant_uid || x.participant_uid === uid);

  // La vidéo de la session est prise sur CE sportif ; sinon celle rattachée à l'activité.
  const recording = session?.recordings?.find((r) => r.mp4_url && r.participant_uid === uid);
  const asset = activity?.video_assets?.find((v) => Boolean(v.mp4_url));
  const videoUrl = room ? recording?.mp4_url : asset?.mp4_url;
  const videoStartMs = recording?.video_started_at ? parseUtc(recording.video_started_at).getTime() : null;
  const offsetMs =
    videoStartMs != null && activity ? videoStartMs - parseUtc(activity.start_time).getTime() : (asset?.offset_ms ?? 0);
  const videoTimeMs = Math.max(0, currentTimeMs - offsetMs);

  const seekVideo = (ms: number) => {
    if (videoRef.current) videoRef.current.currentTime = Math.max(0, ms / 1000);
    setCurrentTimeMs(Math.max(0, ms + offsetMs));
  };

  const posture = usePostureReplay({
    orgId,
    roomName: room,
    participant: uid || null,
    videoStartMs,
    currentTimeMs: videoTimeMs,
  });

  const track = useMemo(
    () =>
      extractGpsFromTelemetry(
        (streams?.t ?? []).map((t, i) => ({
          pts_ms: t * 1000,
          lat: streams!.lat?.[i],
          lng: streams!.lng?.[i],
          altitude: streams!.alt?.[i],
          speed: streams!.speed?.[i],
          heart_rate: streams!.hr?.[i],
        })) as TelemetryPoint[],
      ),
    [streams],
  );

  // Les mesures du direct, replacées sur le temps de la vidéo.
  const liveSamples = useMemo(
    () =>
      videoStartMs == null
        ? telemetry
        : telemetry
            .filter((x) => x.server_ts && x.server_ts >= videoStartMs - 2000)
            .map((x) => ({ ...x, pts_ms: Math.max(0, (x.server_ts as number) - videoStartMs) })),
    [telemetry, videoStartMs],
  );

  if (isLoading) {
    return <PageSkeleton />;
  }

  if (error || !activity) {
    return (
      <Alert color="red" title="Erreur">
        {error instanceof ApiError
          ? error.detail
          : "Impossible de charger l'activité."}
      </Alert>
    );
  }

  const m = activity.metrics || {};
  const powerZonesDist = m.time_in_power_zones || {};
  const hrZonesDist = m.time_in_hr_zones || {};
  const totalPowerZ = Object.values(powerZonesDist).reduce((a, b) => a + b, 0);
  const totalHrZ = Object.values(hrZonesDist).reduce((a, b) => a + b, 0);
  const comments = commentsData?.items ?? [];
  const hasPower = totalPowerZ > 0 || (m.avg_power ?? 0) > 0;
  const now = room ? findClosestTelemetry(liveSamples, videoTimeMs) : null;

  const drawers: SideDrawer[] = [
    ...(room
      ? [
          {
            id: "markers",
            label: `Repères (${markers.length})`,
            content: (
              <MarkersPanel
                markers={markers}
                canManageMarkers={false}
                onAddClick={() => {}}
                onSeek={seekVideo}
                onDelete={() => {}}
                deleting={false}
              />
            ),
          },
          { id: "alerts", label: `Alertes (${alerts.length})`, content: <AlertsPanel alerts={alerts} onSeek={seekVideo} /> },
        ]
      : []),
    ...(track.length > 0
      ? [{ id: "map", label: "Parcours", content: <SyncedGpsMap track={track} currentTimeMs={currentTimeMs} onSeek={(ms) => seekVideo(ms - offsetMs)} /> }]
      : []),
    ...(totalHrZ > 0
      ? [
          {
            id: "heart",
            label: "Cardio",
            content: (
              <Zones
                title="Comment le cœur a travaillé"
                help="Temps passé à chaque niveau d'effort du cœur."
                meanings={HEART_ZONES}
                color="red"
                zones={hrZonesDist}
              />
            ),
          },
        ]
      : []),
    ...(hasPower
      ? [
          {
            id: "power",
            label: "Puissance",
            content: (
              <Stack gap="md">
                <Text size="sm">Puissance moyenne : {m.avg_power != null ? `${Math.round(m.avg_power)} W` : "—"}</Text>
                {totalPowerZ > 0 && (
                  <Zones
                    title="Temps à chaque niveau de force"
                    help="La puissance, en watts (W), est la force que le sportif met dans l'effort."
                    meanings={POWER_ZONES}
                    color="grape"
                    zones={powerZonesDist}
                  />
                )}
                {m.mean_max_power && Object.keys(m.mean_max_power).length > 0 && (
              <Card withBorder radius="md" p="md">
                <Title order={5}>Ses records pendant la séance</Title>
                <Text size="xs" c="dimmed" mb="sm">
                  La plus grosse puissance moyenne gardée pendant une durée donnée. Plus la durée est longue, plus le chiffre baisse.
                </Text>
                <Stack gap={4}>
                  {Object.entries(m.mean_max_power).map(([dur, val]) => (
                    <Group key={dur} justify="space-between">
                      <Text size="sm">Pendant {durationWords(Number(dur))}</Text>
                      <Text size="sm" fw={700}>{Math.round(val)} W</Text>
                    </Group>
                  ))}
                </Stack>
              </Card>
            )}
              </Stack>
            ),
          },
        ]
      : []),
    {
      id: "comments",
      label: `Messages (${comments.length})`,
      content: (
        <Card withBorder radius="md" p="md">
              <Group gap="xs" mb="sm">
                <MessageSquare size={16} />
                <Title order={5}>Commentaires ({comments.length})</Title>
              </Group>
              <Divider mb="sm" />
              <Stack gap="xs" mb="sm">
                {comments.map((c) => (
                  <Paper key={c.id} withBorder p="xs" radius="sm">
                    <Group justify="space-between" mb={2}>
                      <Text size="xs" fw={600}>{c.author_name || c.author_uid}</Text>
                      <Text size="xs" c="dimmed">
                        {new Date(c.created_at).toLocaleDateString("fr-FR")}
                      </Text>
                    </Group>
                    <Text size="sm">{c.body}</Text>
                  </Paper>
                ))}
              </Stack>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!commentBody.trim()) return;
                  commentMutation.mutate(commentBody.trim());
                }}
              >
                <Stack gap="xs">
                  <Textarea
                    placeholder="Votre message..."
                    value={commentBody}
                    onChange={(e) => setCommentBody(e.currentTarget.value)}
                    rows={2}
                  />
                  <Button
                    type="submit"
                    size="xs"
                    loading={commentMutation.isPending}
                    disabled={!commentBody.trim()}
                  >
                    Publier
                  </Button>
                </Stack>
              </form>
            </Card>
      ),
    },
  ];

  return (
    <SideDrawers drawers={drawers}>
    <Stack gap="lg">
      <Group justify="space-between" align="center" wrap="wrap">
        <Button
          component={Link}
          to="/app/activities"
          variant="subtle"
          leftSection={<ArrowLeft size={16} />}
        >
          Retour aux activités
        </Button>

        <Group gap="xs">
          <Button
            size="xs"
            variant="light"
            leftSection={<RefreshCw size={14} />}
            loading={recalcMutation.isPending}
            onClick={() => recalcMutation.mutate()}
          >
            Recalculer
          </Button>
          <Button
            size="xs"
            variant="light"
            color="red"
            leftSection={<Trash2 size={14} />}
            loading={deleteMutation.isPending}
            onClick={() =>
 confirmAction({ title: "Supprimer l'activité", message: "Cette activité et ses données seront supprimées définitivement.", confirmLabel: "Supprimer l'activité", onConfirm: () => deleteMutation.mutate() })
}
          >
            Supprimer
          </Button>
        </Group>
      </Group>

      <div>
        <Title order={2}>{activity.title}</Title>
        <Text size="sm" c="dimmed">
          {activity.athlete_name || activity.uid} ·{" "}
          {parseUtc(activity.start_time).toLocaleString("fr-FR", { dateStyle: "full", timeStyle: "short" })}
          {activity.sport !== "autre" && ` · ${formatSportLabel(activity.sport)}`}
        </Text>
      </div>

      <Alert color="blue" variant="light" p="xs">
        <Group justify="space-between" gap="sm">
          <Text size="sm">
            {room
              ? "Ici, les résultats de ce sportif. La session montre le direct de tout le groupe."
              : "Ici, les résultats de ce sportif, importés de sa montre."}
          </Text>
          {room && (
            <Button
              size="xs"
              leftSection={<Video size={14} />}
              component={Link}
              to={`/app/sessions/${encodeURIComponent(room)}?uid=${encodeURIComponent(uid)}`}
            >
              Revoir la session
            </Button>
          )}
        </Group>
      </Alert>

      {activity.planned_workout_summary && (
        <Card withBorder radius="md" p="sm">
          <Group justify="space-between" wrap="wrap" gap="sm">
            <Group gap="xs">
              <Badge color="cyan" variant="light">
                PRÉVU / FAIT
              </Badge>
              <Text fw={600} size="sm">
                {activity.planned_workout_summary.title}
              </Text>
              {activity.planned_workout_summary.date && (
                <Text size="xs" c="dimmed">
                  prévue le{" "}
                  {new Date(`${activity.planned_workout_summary.date.slice(0, 10)}T00:00:00`).toLocaleDateString("fr-FR", {
                    day: "numeric",
                    month: "long",
                    year: "numeric",
                  })}
                </Text>
              )}
            </Group>
            <Group gap="md">
              <Text size="xs" c="dimmed">
                Durée prévue :{" "}
                <Text span fw={600} c="#eef2f6">
                  {formatDur(activity.planned_workout_summary.estimated_duration_s)}
                </Text>{" "}
                / réalisée :{" "}
                <Text span fw={600} c="#18abf8">
                  {formatDur(activity.duration_s)}
                </Text>
              </Text>
              <Text size="xs" c="dimmed">
                Charge prévue :{" "}
                <Text span fw={600} c="#eef2f6">
                  {Math.round(activity.planned_workout_summary.estimated_tss)} pts
                </Text>{" "}
                / réalisé :{" "}
                <Text span fw={600} c="grape">
                  {m.tss != null ? `${Math.round(m.tss)} pts` : "—"}
                </Text>
              </Text>
              {activity.planned_workout_summary.compliance && (
                <Badge
                  color={activity.planned_workout_summary.compliance.color || "teal"}
                  variant="filled"
                >
                  Respect du plan {Math.round(activity.planned_workout_summary.compliance.score)}%
                </Badge>
              )}
            </Group>
          </Group>
        </Card>
      )}

      <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }} spacing="xs">
        <Figure label="DURÉE" help="Temps total de l'entraînement.">
          <Text fw={700} size="lg">{formatDur(activity.duration_s)}</Text>
        </Figure>
        <Figure label="DISTANCE" help="Distance parcourue, mesurée par le GPS.">
          <Text fw={700} size="lg">
            {activity.distance_m > 0 ? `${(activity.distance_m / 1000).toFixed(2).replace(".", ",")} km` : "—"}
          </Text>
        </Figure>
        <Figure label="DÉNIVELÉ +" help="Toutes les montées additionnées. Exemple : monter 5 m, redescendre, puis monter 6 m donne 11 m. 0 veut dire terrain plat.">
          <Text fw={700} size="lg">
            {m.elevation_gain_m != null ? `${Math.round(m.elevation_gain_m)} m` : "—"}
          </Text>
        </Figure>
        <Figure label="CARDIO MOYEN / MAXI" help="Battements du cœur par minute : la moyenne de la séance, puis le plus haut atteint.">
          <Text fw={700} size="lg" c="#ff6b6b">
            {m.avg_hr != null ? `${Math.round(m.avg_hr)}` : "—"} / {m.max_hr != null ? `${m.max_hr}` : "—"}
          </Text>
        </Figure>
        <Figure label="CHARGE" help="La fatigue laissée par la séance. Elle monte si on s'entraîne longtemps ou fort. Moins de 30 : léger. De 30 à 70 : moyen. Plus de 70 : grosse séance, prévoir du repos.">
          <Text fw={700} size="lg" c="grape">
            {m.tss != null ? Math.round(m.tss) : "—"}
          </Text>
        </Figure>
        <Figure label="RESSENTI" help="La difficulté ressentie par le sportif, de 1 (très facile) à 10 (à fond).">
          <Select
            size="xs"
            placeholder="Noter"
            style={{ width: 90 }}
            value={activity.rpe != null ? String(activity.rpe) : null}
            onChange={(v) => v && rpeMutation.mutate(Number(v))}
            data={Array.from({ length: 10 }, (_, i) => ({ value: String(i + 1), label: `${i + 1}/10` }))}
          />
        </Figure>
      </SimpleGrid>

      {videoUrl && (
        <Grid gutter="md">
          <Grid.Col span={{ base: 12, lg: videoStartMs != null ? 8 : 12 }}>
            <Card withBorder radius="md" p={0} style={{ overflow: "hidden" }}>
              <video
                ref={videoRef}
                src={videoUrl}
                controls
                playsInline
                style={{ width: "100%", display: "block", maxHeight: 480, backgroundColor: "#000" }}
                onTimeUpdate={() => {
                  if (videoRef.current) {
                    setCurrentTimeMs(Math.max(0, videoRef.current.currentTime * 1000 + offsetMs));
                  }
                }}
              />
              {now && (
                <Group gap="lg" px="md" py={8}>
                  <Text size="xs" c="dimmed">
                    À cet instant de la vidéo :
                  </Text>
                  {now.speed != null && <Text size="sm">{Number(now.speed).toFixed(1).replace(".", ",")} km/h</Text>}
                  {now.heart_rate ? <Text size="sm" c="#ff6b6b">{now.heart_rate} battements/min</Text> : null}
                  {now.cadence ? <Text size="sm" c="#51cf66">cadence {now.cadence}</Text> : null}
                  {now.power_w ? <Text size="sm" c="#a855f7">{now.power_w} W</Text> : null}
                </Group>
              )}
            </Card>
          </Grid.Col>
          {videoStartMs != null && (
            <Grid.Col span={{ base: 12, lg: 4 }}>
              <ReplayAvatarPanel
                packets={posture.packets}
                videoRef={videoRef}
                note={
                  posture.packets.length === 0 && !posture.loading ? (
                    <Text size="xs" c="dimmed">
                      Pas de pose disponible pour ce moment.
                    </Text>
                  ) : null
                }
              />
            </Grid.Col>
          )}
        </Grid>
      )}

      <Card withBorder radius="md" p="md">
        <Title order={4} mb="sm">
          Courbes de la séance
        </Title>
        {streams && streams.t.length > 0 ? (
          <ActivityStreamsChart
            streams={streams}
            currentTimeMs={videoUrl ? currentTimeMs : undefined}
            onSeek={videoUrl ? (ms) => seekVideo(ms - offsetMs) : undefined}
          />
        ) : (
          <Text size="sm" c="dimmed">
            Pas de mesures pour cette activité.
          </Text>
        )}
      </Card>

            {activity.laps && activity.laps.length > 0 && (
        <Card withBorder radius="md" p="md">
          <Title order={4}>Moment par moment</Title>
          <Text size="sm" c="dimmed" mb="sm">
            La séance est coupée en {activity.laps.length} morceaux (un effort, une récupération, un tour…). Chaque ligne donne les
            moyennes d'un morceau.
          </Text>
          <Table.ScrollContainer minWidth={640}>
<Table striped>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Morceau</Table.Th>
                <Table.Th>De … à …</Table.Th>
                <Table.Th>Durée</Table.Th>
                <Table.Th>Distance</Table.Th>
                <Table.Th>Puissance</Table.Th>
                <Table.Th>Cardio</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {activity.laps.map((l, i, laps) => {
                const from = laps.slice(0, i).reduce((a, x) => a + x.duration_s, 0);
                return (
                <Table.Tr key={l.index}>
                  <Table.Td>{l.index}</Table.Td>
                  <Table.Td>{formatDur(from)} à {formatDur(from + l.duration_s)}</Table.Td>
                  <Table.Td>{formatDur(l.duration_s)}</Table.Td>
                  <Table.Td>{(l.distance_m / 1000).toFixed(2)} km</Table.Td>
                  <Table.Td>{l.avg_power != null ? `${l.avg_power} W` : "—"}</Table.Td>
                  <Table.Td>{l.avg_hr != null ? `${l.avg_hr} battements/min` : "—"}</Table.Td>
                </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
</Table.ScrollContainer>
        </Card>
      )}
    </Stack>
    </SideDrawers>
  );
}
