import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Grid,
  Group,
  Modal,
  NumberInput,
  Select,
  Slider,
  Stack,
  Text,
  TextInput,
  Textarea,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowLeft, ChevronDown, ChevronRight, RefreshCw, Video } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { CoachPip } from "../../components/analysis/CoachPip";
import { AlertsPanel } from "../../components/analysis/AlertsPanel";
import { MarkersPanel } from "../../components/analysis/MarkersPanel";
import { StreamChart } from "../../components/analysis/StreamChart";
import { ReplayAvatarPanel } from "../../components/analysis/ReplayAvatarPanel";
import { SyncedGpsMap } from "../../components/analysis/SyncedGpsMap";
import { SyncedVideoPlayer, TelemetryStats } from "../../components/analysis/SyncedVideoPlayer";
import { SideDrawers, type SideDrawer } from "../../components/analysis/SideDrawers";
import { extractGpsFromTelemetry } from "../../components/analysis/gpsUtils";
import { alertsForVideo, coachVideoFor, markersForVideo } from "../../components/analysis/videoScope";
import {
  findClosestTelemetry,
  formatPtsWithTenths,
} from "../../components/analysis/timeUtils";
import { ApiError, apiFetch } from "../../lib/api";
import { parseUtc } from "../../lib/dates";
import { usePostureReplay } from "../../lib/usePostureReplay";
import type {
  CoachMarker,
  GroupItem,
  SessionAlert,
  SessionDetail,
  SessionRecording,
  TelemetryPoint,
} from "../../types";
import { PageSkeleton } from "../../components/ui/Skeletons";
import { confirmAction } from "../../components/ui/confirm";
import { CopyLinkButton } from "../../components/ui/CopyLinkButton";

export function SessionDetailPage() {
  const { roomName = "" } = useParams<{ roomName: string }>();
  const { activeMembership, me } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const role = activeMembership?.role ?? "athlete";
  const canManageMarkers =
    role === "owner" || role === "admin" || role === "coach";
  const queryClient = useQueryClient();

  const videoRef = useRef<HTMLVideoElement>(null);
  const [selectedRecordingIndex, setSelectedRecordingIndex] = useState(0);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [videoDurationMs, setVideoDurationMs] = useState(0);
  const [chartOpen, setChartOpen] = useState(true);
  const [avatarOpen, setAvatarOpen] = useState(() => localStorage.getItem("replayAvatarOpen") === "1");
  const [searchParams] = useSearchParams();
  const [chosenUid, setChosenUid] = useState<string | null>(searchParams.get("uid"));

  const [modalOpened, { open: openModal, close: closeModal }] =
    useDisclosure(false);
  const [markerPtsMs, setMarkerPtsMs] = useState<number>(0);
  const [markerLabel, setMarkerLabel] = useState("");
  const [markerCategory, setMarkerCategory] = useState("technique");
  const [markerNote, setMarkerNote] = useState("");
  const [markerForAll, setMarkerForAll] = useState(false);

  const {
    data: session,
    isLoading: sessionLoading,
    error: sessionError,
  } = useQuery({
    queryKey: ["session-detail", orgId, roomName],
    queryFn: () =>
      apiFetch<SessionDetail>(`/v1/orgs/${orgId}/sessions/${roomName}`),
    enabled: Boolean(orgId && roomName),
  });

  // Les athlètes n'ont pas à lister les groupes : la ligne du groupe est alors omise.
  const { data: groupsData } = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: GroupItem[] }>(`/v1/orgs/${orgId}/groups`),
    enabled: Boolean(orgId && canManageMarkers && session?.group_id),
  });

  const { data: share } = useQuery({
    queryKey: ["session-share", roomName],
    queryFn: () => apiFetch<{ url: string | null }>(`/mobile/rooms/${encodeURIComponent(roomName)}/share`),
    enabled: Boolean(roomName && session && !session.finished),
  });

  const { data: allMarkers = [] } = useQuery<CoachMarker[]>({
    queryKey: ["session-markers", orgId, roomName],
    queryFn: () =>
      apiFetch<CoachMarker[]>(
        `/v1/orgs/${orgId}/sessions/${roomName}/markers`
      ),
    enabled: Boolean(orgId && roomName),
  });

  const createMarkerMutation = useMutation({
    mutationFn: (body: {
      pts_ms: number;
      label: string;
      category: string;
      note?: string | null;
      participant_uid: string | null;
      recording_id: string | null;
    }) =>
      apiFetch<CoachMarker>(`/v1/orgs/${orgId}/sessions/${roomName}/markers`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["session-markers", orgId, roomName],
      });
      closeModal();
      setMarkerLabel("");
      setMarkerNote("");
      notifications.show({
        color: "teal",
        message: "Repère ajouté.",
      });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message:
          err instanceof ApiError
            ? err.detail
            : "Impossible d'ajouter le repère.",
      });
    },
  });

  const finishSessionMutation = useMutation({
    mutationFn: () =>
      apiFetch<{
        status: string;
        room_name: string;
        converted_count?: number;
        activity_ids?: string[];
      }>(`/v1/orgs/${orgId}/sessions/${roomName}/finish`, {
        method: "POST",
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({
        queryKey: ["session-detail", orgId, roomName],
      });
      queryClient.invalidateQueries({ queryKey: ["sessions", orgId] });
      queryClient.invalidateQueries({ queryKey: ["activities", orgId] });
      queryClient.invalidateQueries({ queryKey: ["calendar", orgId] });
      const count = res?.converted_count ?? 0;
      notifications.show({
        color: "teal",
        message:
          count > 0
            ? `Session clôturée. ${count} activité(s) ajoutée(s) à l'historique.`
            : "Session clôturée : plus personne ne peut la rejoindre.",
      });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message:
          err instanceof ApiError
            ? err.detail
            : "Clôture impossible.",
      });
    },
  });

  const convertLiveMutation = useMutation({
    mutationFn: () =>
      apiFetch<{
        converted_count: number;
        activities: Array<{ id: string; title?: string }>;
      }>(`/v1/orgs/${orgId}/activities/convert-live/${roomName}`, {
        method: "POST",
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["session-detail", orgId, roomName] });
      queryClient.invalidateQueries({ queryKey: ["activities", orgId] });
      queryClient.invalidateQueries({ queryKey: ["calendar", orgId] });
      notifications.show({
        color: res.converted_count > 0 ? "teal" : "blue",
        message:
          res.converted_count > 0
            ? `${res.converted_count} activité(s) ajoutée(s) à l'historique.`
            : "Rien à ajouter : pas assez de mesures, ou l'activité existe déjà.",
      });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message:
          err instanceof ApiError
            ? err.detail
            : "Impossible de créer l'activité.",
      });
    },
  });

  const deleteMarkerMutation = useMutation({
    mutationFn: (markerId: string) =>
      apiFetch(
        `/v1/orgs/${orgId}/sessions/${roomName}/markers/${markerId}`,
        { method: "DELETE" }
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: ["session-markers", orgId, roomName],
      });
      notifications.show({
        color: "teal",
        message: "Repère supprimé.",
      });
    },
    onError: (err) => {
      notifications.show({
        color: "red",
        message:
          err instanceof ApiError
            ? err.detail
            : "Erreur lors de la suppression.",
      });
    },
  });

  const playable: SessionRecording[] = useMemo(() => {
    return session?.recordings?.filter((r) => Boolean(r.mp4_url)) ?? [];
  }, [session]);
  // Les vidéos du coach liées à un sportif ne se choisissent pas : elles accompagnent la sienne.
  const allRecordings = useMemo(() => playable.filter((r) => !r.linked_egress_id), [playable]);

  // Un seul choix, « le sportif » : vidéo, courbe, carte, avatar et alertes le suivent.
  const people = useMemo(
    () =>
      (session?.participants ?? []).filter(
        (p) => !p.role || p.role === "athlete" || allRecordings.some((r) => r.participant_uid === p.uid),
      ),
    [session, allRecordings],
  );
  const defaultPerson =
    people.find((p) => allRecordings.some((r) => r.participant_uid === p.uid)) ?? people[0];
  const personUid = canManageMarkers ? (chosenUid ?? defaultPerson?.uid ?? null) : (me?.uid ?? null);

  const recordings = useMemo(
    () => allRecordings.filter((r) => !r.participant_uid || r.participant_uid === personUid),
    [allRecordings, personUid],
  );

  const { data: telemetry = [], isLoading: telemetryLoading } = useQuery<TelemetryPoint[]>({
    queryKey: ["session-telemetry", orgId, roomName, personUid],
    queryFn: () => {
      const q = personUid
        ? `?participant=${encodeURIComponent(personUid)}`
        : "";
      return apiFetch<TelemetryPoint[]>(
        `/v1/orgs/${orgId}/sessions/${roomName}/telemetry${q}`
      );
    },
    enabled: Boolean(orgId && roomName && session),
  });

  const { data: personAlerts = [] } = useQuery<SessionAlert[]>({
    queryKey: ["session-alerts", orgId, roomName, personUid],
    queryFn: () => {
      const q = personUid
        ? `?participant=${encodeURIComponent(personUid)}`
        : "";
      return apiFetch<SessionAlert[]>(
        `/v1/orgs/${orgId}/sessions/${roomName}/alerts${q}`
      );
    },
    enabled: Boolean(orgId && roomName && session),
  });

  const activeRecording = recordings[selectedRecordingIndex] ?? null;

  const coachVideo = useMemo(() => {
    const coachUids = new Set(
      (session?.participants ?? []).filter((p) => p.role && p.role !== "athlete").map((p) => p.uid ?? ""),
    );
    return coachVideoFor(playable, activeRecording, coachUids);
  }, [session, playable, activeRecording]);

  // Les repères du sportif affiché et de la vidéo lue, plus ceux de tout le groupe.
  const markers = useMemo(
    () =>
      markersForVideo(
        allMarkers.filter((m) => !m.participant_uid || m.participant_uid === personUid),
        activeRecording?.egress_id,
      ),
    [allMarkers, personUid, activeRecording?.egress_id],
  );

  const effectiveDurationMs = useMemo(() => {
    if (videoDurationMs > 0 && Number.isFinite(videoDurationMs)) {
      return Math.round(videoDurationMs);
    }
    if (activeRecording?.duration_s && activeRecording.duration_s > 0) {
      return Math.round(activeRecording.duration_s * 1000);
    }
    return 0;
  }, [videoDurationMs, activeRecording?.duration_s]);

  const handleSelectRecording = useCallback((index: number) => {
    setSelectedRecordingIndex(index);
    setVideoDurationMs(0);
    setCurrentTimeMs(0);
  }, []);

  const alignedTelemetry: TelemetryPoint[] = useMemo(() => {
    const startIso = activeRecording?.video_started_at;
    if (!startIso) return telemetry;
    const startMs = new Date(startIso).getTime();
    if (!Number.isFinite(startMs)) return telemetry;

    const hasServerTs = telemetry.some((p) => p.server_ts && p.server_ts > 0);
    if (!hasServerTs) return telemetry;

    const mapped = telemetry
      .filter((p) => p.server_ts && p.server_ts >= startMs - 2000)
      .map((p) => ({
        ...p,
        pts_ms: Math.max(0, (p.server_ts as number) - startMs),
      }));
    return mapped.length > 0 ? mapped : telemetry;
  }, [telemetry, activeRecording?.video_started_at]);

  const gpsTrack = useMemo(
    () => extractGpsFromTelemetry(alignedTelemetry),
    [alignedTelemetry]
  );

  const handleTimeUpdate = useCallback(() => {
    if (!videoRef.current) return;
    setCurrentTimeMs(videoRef.current.currentTime * 1000);
  }, []);

  const handleLoadedMetadata = useCallback(() => {
    if (!videoRef.current) return;
    setVideoDurationMs(videoRef.current.duration * 1000);
  }, []);

  const seekToMs = useCallback((ptsMs: number) => {
    const targetSeconds = Math.max(0, ptsMs / 1000);
    if (videoRef.current) {
      videoRef.current.currentTime = targetSeconds;
    }
    setCurrentTimeMs(ptsMs);
  }, []);

  const setMarkerAt = (ms: number) =>
    setMarkerPtsMs(effectiveDurationMs > 0 ? Math.min(ms, effectiveDurationMs) : ms);

  const handleOpenAddMarker = useCallback(() => {
    const raw = Math.round(currentTimeMs);
    const clamped =
      effectiveDurationMs > 0 ? Math.min(raw, effectiveDurationMs) : raw;
    setMarkerPtsMs(Math.max(0, clamped));
    setMarkerLabel("");
    setMarkerCategory("technique");
    setMarkerNote("");
    setMarkerForAll(false);
    openModal();
  }, [currentTimeMs, effectiveDurationMs, openModal]);

  const closestTelemetry = useMemo(() => {
    return findClosestTelemetry(alignedTelemetry, currentTimeMs);
  }, [alignedTelemetry, currentTimeMs]);

  const hasPower = useMemo(
    () => alignedTelemetry.some((p) => p.power_w != null && p.power_w > 0),
    [alignedTelemetry]
  );

  const videoStartMs = useMemo(() => {
    const ms = activeRecording?.video_started_at
      ? new Date(activeRecording.video_started_at).getTime()
      : NaN;
    return Number.isFinite(ms) ? ms : null;
  }, [activeRecording?.video_started_at]);
  const alerts = useMemo(
    () => alertsForVideo(personAlerts, videoStartMs, effectiveDurationMs),
    [personAlerts, videoStartMs, effectiveDurationMs],
  );
  const posture = usePostureReplay({
    orgId,
    roomName,
    participant: personUid,
    videoStartMs,
    currentTimeMs,
  });

  let postureNote: ReactNode = null;
  if (videoStartMs == null) {
    postureNote = <Text size="xs" c="dimmed">Pose indisponible : début de la vidéo inconnu.</Text>;
  } else if (posture.packets.length === 0 && posture.expired) {
    postureNote = (
      <Alert color="orange" p="xs">
        Les données de pose sont temporaires ({posture.retentionDays ?? 30} jours) : ce délai est dépassé,
        l'avatar n'est plus disponible pour cette session.
      </Alert>
    );
  } else if (posture.packets.length === 0 && !posture.loading) {
    postureNote = (
      <Text size="xs" c="dimmed">
        {posture.failed ? "Impossible de charger la pose." : "Aucune pose enregistrée pour cette session."}
      </Text>
    );
  } else if (posture.expiresAt) {
    postureNote = (
      <Text size="xs" c="dimmed">
        Données de pose temporaires : conservées {posture.retentionDays ?? 30} jours, jusqu'au{" "}
        {new Date(posture.expiresAt).toLocaleDateString("fr-FR")}.
      </Text>
    );
  }

  if (sessionLoading) {
    return <PageSkeleton />;
  }

  if (sessionError || !session) {
    return (
      <Stack gap="md">
        <Button
          component={Link}
          to="/app/sessions"
          variant="subtle"
          leftSection={<ArrowLeft size={16} />}
          style={{ alignSelf: "flex-start" }}
        >
          Retour aux sessions
        </Button>
        <Alert color="red" title="Erreur">
          {sessionError instanceof ApiError
            ? sessionError.detail
            : "Impossible de charger la session."}
        </Alert>
      </Stack>
    );
  }

  const personName = people.find((p) => p.uid === personUid)?.display_name;
  const personActivity = session.activities?.find((a) => a.uid === personUid);
  const whenIso = session.scheduled_at ?? session.created_at;
  const when = whenIso ? parseUtc(whenIso) : null;
  const groupName = groupsData?.groups.find((g) => g.id === session.group_id)?.name;
  const invited = (session.participants ?? []).filter((p) => p.uid !== session.owner_uid);
  const names = invited.map((p) => p.display_name || p.email || "Sans nom").join(", ");

  // Un bloc sans donnée n'est pas affiché ; l'avatar a besoin d'une vidéo pour se caler.
  const hasChart = alignedTelemetry.length > 0;
  const hasMap = gpsTrack.length > 0;
  const hasAvatar = videoStartMs != null;
  const nothingRecorded =
    !telemetryLoading && allRecordings.length === 0 && telemetry.length === 0 && allMarkers.length === 0 && personAlerts.length === 0;

  const drawers: SideDrawer[] = nothingRecorded
    ? []
    : [
        {
          id: "markers",
          label: `Repères (${markers.length})`,
          content: (
            <MarkersPanel
              markers={markers}
              canManageMarkers={canManageMarkers}
              onAddClick={handleOpenAddMarker}
              onSeek={seekToMs}
              onDelete={(id) => deleteMarkerMutation.mutate(id)}
              deleting={deleteMarkerMutation.isPending}
            />
          ),
        },
        { id: "alerts", label: `Alertes (${alerts.length})`, content: <AlertsPanel alerts={alerts} onSeek={seekToMs} /> },
        ...(hasMap
          ? [{ id: "map", label: "Carte", content: <SyncedGpsMap track={gpsTrack} currentTimeMs={currentTimeMs} onSeek={seekToMs} /> }]
          : []),
      ];

  return (
    <SideDrawers drawers={drawers}>
    <Stack gap="lg">
      <Stack gap="xs">
        <Group justify="space-between" align="center">
          <Button
            component={Link}
            to="/app/sessions"
            variant="subtle"
            leftSection={<ArrowLeft size={16} />}
          >
            Retour aux sessions
          </Button>

          {canManageMarkers && people.length > 1 && !nothingRecorded && (
            <Select
              size="xs"
              style={{ width: 260 }}
              aria-label="Sportif affiché"
              allowDeselect={false}
              value={personUid}
              onChange={(val) => {
                setChosenUid(val);
                handleSelectRecording(0);
              }}
              data={people.map((p) => ({
                value: p.uid ?? "",
                label: `${p.display_name || p.email || "Sans nom"}${
                  allRecordings.some((r) => r.participant_uid === p.uid) ? "" : " (pas de vidéo)"
                }`,
              }))}
            />
          )}
        </Group>

        <Group justify="space-between" align="flex-start" wrap="wrap">
          <div>
            <Title order={2}>{session.title || session.room_name}</Title>
            {when && (
              <Text size="sm" c="dimmed" mt={4}>
                {when.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}
                {" à "}
                {when.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}
                {groupName && ` · ${groupName}`}
              </Text>
            )}
            <Text size="sm">
              {invited.length === 0
                ? "Aucun participant"
                : `${invited.length} participant${invited.length > 1 ? "s" : ""} : ${names}`}
            </Text>
          </div>

          <Group gap="xs">
            {!session.finished && session.joinable !== false && share?.url && <CopyLinkButton url={share.url} />}
            {!session.finished && session.joinable !== false && (
              <Button
                size="xs"
                color="cyan"
                leftSection={<Video size={14} />}
                component="a"
                href={`/app/live/${encodeURIComponent(session.room_name)}`}
                target="_blank"
                rel="noreferrer"
              >
                Rejoindre en direct
              </Button>
            )}
            {!session.finished && session.joinable !== false && canManageMarkers && (
              <Button
                size="xs"
                color="red"
                variant="light"
                loading={finishSessionMutation.isPending}
                onClick={() =>
                  confirmAction({
                    title: "Clôturer la session",
                    message:
                      "La session est fermée pour tous : plus personne ne peut la rejoindre et elle est convertie en activités. Cette action est définitive.",
                    confirmLabel: "Clôturer la session",
                    onConfirm: () => finishSessionMutation.mutate(),
                  })
                }
              >
                Clôturer la session
              </Button>
            )}
            {personActivity ? (
              <Button size="xs" variant="light" color="teal" component={Link} to={`/app/activities/${personActivity.id}`}>
                Voir l&apos;activité
              </Button>
            ) : (
              canManageMarkers &&
              telemetry.length > 0 && (
                <Tooltip label="Ajoute cette session à l'historique d'entraînement.">
                  <Button
                    size="xs"
                    color="teal"
                    variant="light"
                    leftSection={<RefreshCw size={14} />}
                    loading={convertLiveMutation.isPending}
                    onClick={() => convertLiveMutation.mutate()}
                  >
                    Créer l&apos;activité
                  </Button>
                </Tooltip>
              )
            )}
            {session.finished ? (
              <Badge color="gray">Terminée</Badge>
            ) : session.joinable === false ? (
              <Badge color="orange">Expirée</Badge>
            ) : (
              <Badge color="green">Active</Badge>
            )}
          </Group>
        </Group>
      </Stack>

      {nothingRecorded ? (
        <Alert color="gray">
          Rien n&apos;a été enregistré pendant cette session : ni vidéo, ni mesures.
        </Alert>
      ) : (
        <Stack gap="md">
          {hasChart && (
            <TelemetryStats closestTelemetry={closestTelemetry} hasPower={hasPower} currentTimeMs={currentTimeMs} />
          )}

          <Grid gutter="md">
            <Grid.Col span={{ base: 12, lg: hasAvatar && avatarOpen ? 8 : 12 }}>
              <SyncedVideoPlayer
                videoRef={videoRef}
                recordings={recordings}
                selectedRecordingIndex={selectedRecordingIndex}
                onSelectRecording={handleSelectRecording}
                onTimeUpdate={handleTimeUpdate}
                onLoadedMetadata={handleLoadedMetadata}
                currentTimeMs={currentTimeMs}
                durationMs={effectiveDurationMs}
                markers={markers}
                onSeek={seekToMs}
              />
            </Grid.Col>
            {hasAvatar && (
              <Grid.Col span={{ base: 12, lg: avatarOpen ? 4 : 12 }}>
                <ReplayAvatarPanel
                  packets={posture.packets}
                  videoRef={videoRef}
                  note={postureNote}
                  open={avatarOpen}
                  onToggle={() => {
                    setAvatarOpen(!avatarOpen);
                    localStorage.setItem("replayAvatarOpen", avatarOpen ? "0" : "1");
                  }}
                />
              </Grid.Col>
            )}
          </Grid>

          {hasChart && (
            <Card withBorder radius="md" p="md">
              <Button
                variant="subtle"
                color="gray"
                size="compact-sm"
                style={{ alignSelf: "flex-start" }}
                aria-expanded={chartOpen}
                leftSection={chartOpen ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                rightSection={<Activity size={16} />}
                onClick={() => setChartOpen((o) => !o)}
              >
                Courbe vitesse, cardio et altitude
              </Button>
              {chartOpen && (
                <StreamChart
                  telemetry={alignedTelemetry}
                  currentTimeMs={currentTimeMs}
                  durationMs={effectiveDurationMs}
                  onSeek={seekToMs}
                />
              )}
            </Card>
          )}
        </Stack>
      )}

      {coachVideo?.mp4_url && videoStartMs != null && coachVideo.video_started_at && (
        <CoachPip
          mainRef={videoRef}
          src={coachVideo.mp4_url}
          offsetS={(new Date(coachVideo.video_started_at).getTime() - videoStartMs) / 1000}
          name={coachVideo.participant_name || "Coach"}
        />
      )}

      <Modal
        opened={modalOpened}
        onClose={closeModal}
        title={`Ajouter un repère${personName ? ` pour ${personName}` : ""}`}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!markerLabel.trim()) return;
            const clampedPts =
              effectiveDurationMs > 0
                ? Math.min(Math.max(0, markerPtsMs), effectiveDurationMs)
                : Math.max(0, markerPtsMs);
            createMarkerMutation.mutate({
              pts_ms: clampedPts,
              label: markerLabel.trim(),
              category: markerCategory,
              note: markerNote.trim() || null,
              participant_uid: markerForAll ? null : personUid,
              recording_id: markerForAll ? null : (activeRecording?.egress_id ?? null),
            });
          }}
        >
          <Stack gap="sm">
            {effectiveDurationMs > 0 && (
              <Stack gap={4}>
                <Group justify="space-between">
                  <Text size="sm" fw={500}>
                    Position sur la vidéo
                  </Text>
                  <Text size="xs" ff="monospace" c="dimmed">
                    {formatPtsWithTenths(markerPtsMs)} /{" "}
                    {formatPtsWithTenths(effectiveDurationMs)}
                  </Text>
                </Group>
                <Slider
                  min={0}
                  max={effectiveDurationMs}
                  step={100}
                  value={Math.min(markerPtsMs, effectiveDurationMs)}
                  onChange={(val) => setMarkerPtsMs(val)}
                  label={(val) => formatPtsWithTenths(val)}
                />
              </Stack>
            )}
            <Group grow>
              <NumberInput
                label="Minutes"
                value={Math.floor(markerPtsMs / 60000)}
                onChange={(val) => setMarkerAt(Math.max(0, Number(val) || 0) * 60000 + (markerPtsMs % 60000))}
                min={0}
                allowDecimal={false}
              />
              <NumberInput
                label="Secondes"
                value={Math.floor((markerPtsMs % 60000) / 1000)}
                onChange={(val) =>
                  setMarkerAt(Math.floor(markerPtsMs / 60000) * 60000 + Math.max(0, Number(val) || 0) * 1000)
                }
                min={0}
                max={59}
                allowDecimal={false}
              />
            </Group>
            <TextInput
              label="Titre"
              placeholder="Ex : Sprint virage, Décrochage, Relance..."
              value={markerLabel}
              onChange={(e) => setMarkerLabel(e.currentTarget.value)}
              required
            />
            <Select
              label="Catégorie"
              value={markerCategory}
              onChange={(val) => setMarkerCategory(val ?? "technique")}
              data={[
                { value: "technique", label: "Technique" },
                { value: "sprint", label: "Sprint" },
                { value: "incident", label: "Incident" },
                { value: "general", label: "Général" },
              ]}
              required
            />
            <Textarea
              label="Commentaire (facultatif)"
              placeholder="Commentaires pour l'athlète..."
              value={markerNote}
              onChange={(e) => setMarkerNote(e.currentTarget.value)}
              rows={3}
            />
            {personName && (
              <Checkbox
                label="Pour tout le groupe"
                checked={markerForAll}
                onChange={(e) => setMarkerForAll(e.currentTarget.checked)}
              />
            )}
            <Group justify="flex-end" mt="md">
              <Button variant="default" onClick={closeModal}>
                Annuler
              </Button>
              <Button
                type="submit"
                loading={createMarkerMutation.isPending}
                disabled={!markerLabel.trim()}
              >
                Ajouter le repère
              </Button>
            </Group>
          </Stack>
        </form>
      </Modal>
    </Stack>
    </SideDrawers>
  );
}
