import { useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { Alert, Button, Card, Center, Container, Grid, Loader, Stack, Text, Title } from "@mantine/core";
import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import { LiveTrackMap } from "../../components/analysis/LiveTrackMap";
import { StreamChart } from "../../components/analysis/StreamChart";
import { TelemetryStats } from "../../components/analysis/SyncedVideoPlayer";
import { extractGpsFromTelemetry } from "../../components/analysis/gpsUtils";
import { formatPts } from "../../components/analysis/timeUtils";
import { flattenWorkoutSteps } from "../../components/live/codecs/workoutUtils";
import { buildPoseWorldMessage } from "../../lib/postureReplay";
import type { TelemetryPoint } from "../../types";

interface PublicSession {
  state: "waiting" | "live" | "ended" | "gone";
  title?: string;
  athlete_uid?: string;
  workout?: { title?: string; steps: unknown[] } | null;
}

/** Suivi en direct d'un sportif par toute personne ayant le lien. Lecture seule, sans compte. */
export function PublicLivePage() {
  const { token = "" } = useParams<{ token: string }>();
  const api = `/api/public/live/${encodeURIComponent(token)}`;
  const [session, setSession] = useState<PublicSession | null>(null);
  const live = session?.state === "live";

  useEffect(() => {
    // Un lien privé n'a pas à être référencé par les moteurs de recherche.
    const meta = document.createElement("meta");
    meta.name = "robots";
    meta.content = "noindex";
    document.head.appendChild(meta);
    return () => meta.remove();
  }, []);

  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      try {
        const res = await fetch(api);
        if (stopped) return;
        if (res.status === 404) setSession({ state: "gone" });
        else if (res.ok) setSession((await res.json()) as PublicSession);
      } catch {
        // réseau coupé : on réessaie au tour suivant
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 3000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [api]);

  if (!session) {
    return (
      <Center h="100vh">
        <Loader />
      </Center>
    );
  }

  return (
    <Container size="lg" py="md">
      <Title order={2} mb="md">
        {session.title || "VideoLog en direct"}
      </Title>
      {live ? (
        <LiveView api={api} athleteUid={session.athlete_uid ?? ""} workout={session.workout ?? null} />
      ) : (
        <Alert color={session.state === "waiting" ? "blue" : "gray"}>
          {session.state === "waiting"
            ? "Pas en direct pour le moment. La page se met à jour toute seule."
            : session.state === "ended"
              ? "La session est terminée."
              : "Ce lien n'est plus valide."}
        </Alert>
      )}
    </Container>
  );
}

function LiveView({ api, athleteUid, workout }: { api: string; athleteUid: string; workout: PublicSession["workout"] }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const audioRef = useRef<HTMLAudioElement>(null);
  const avatarRef = useRef<HTMLIFrameElement>(null);
  const roomRef = useRef<Room | null>(null);
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [error, setError] = useState("");
  const [points, setPoints] = useState<(TelemetryPoint & { server_ts: number })[]>([]);

  useEffect(() => {
    let cancelled = false;
    const room = new Room({ adaptiveStream: true });
    roomRef.current = room;
    let avatarReady = false;
    const onAvatar = (e: MessageEvent) => {
      if ((e.data as { type?: string })?.type === "avatar-ready" && e.source === avatarRef.current?.contentWindow) {
        avatarReady = true;
      }
    };
    window.addEventListener("message", onAvatar);

    // Seules les pistes du sportif sont affichées.
    const isAthlete = (identity?: string) => identity?.split(":", 1)[0] === athleteUid;
    room
      .on(RoomEvent.TrackSubscribed, (track: RemoteTrack, _pub, participant) => {
        if (!isAthlete(participant.identity)) return;
        const el = track.kind === Track.Kind.Video ? videoRef.current : audioRef.current;
        if (el) track.attach(el);
      })
      .on(RoomEvent.DataReceived, (payload, participant, _kind, topic) => {
        if (topic !== "posture" || !avatarReady || !isAthlete(participant?.identity)) return;
        const msg = buildPoseWorldMessage(payload);
        if (msg) avatarRef.current?.contentWindow?.postMessage(msg, "*");
      })
      .on(RoomEvent.AudioPlaybackStatusChanged, () => setSoundBlocked(!room.canPlaybackAudio));

    void (async () => {
      try {
        const res = await fetch(`${api}/token`, { method: "POST" });
        if (!res.ok) return;
        const data = (await res.json()) as { url: string; token: string };
        if (cancelled) return;
        await room.connect(data.url, data.token);
        setSoundBlocked(!room.canPlaybackAudio);
      } catch {
        setError("La vidéo n'a pas pu être chargée. Rechargez la page.");
      }
    })();

    return () => {
      cancelled = true;
      window.removeEventListener("message", onAvatar);
      void room.disconnect();
    };
  }, [api, athleteUid]);

  // Tout l'historique au premier appel, puis seulement les nouvelles mesures.
  useEffect(() => {
    let stopped = false;
    let after = 0;
    let busy = false;
    setPoints([]);
    const poll = async () => {
      if (busy) return;
      busy = true;
      try {
        const res = await fetch(`${api}/telemetry?after=${after}`);
        if (res.ok && !stopped) {
          const rows = (await res.json()) as (TelemetryPoint & { server_ts: number })[];
          if (rows.length) {
            after = rows[rows.length - 1].server_ts;
            setPoints((prev) => [...prev, ...rows]);
          }
        }
      } catch {
        // on réessaie au tour suivant
      } finally {
        busy = false;
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 2000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [api]);

  const telemetry = useMemo(
    () => points.map((p) => ({ ...p, pts_ms: p.server_ts - points[0].server_ts })),
    [points],
  );
  const track = useMemo(() => extractGpsFromTelemetry(telemetry), [telemetry]);
  const last = telemetry[telemetry.length - 1] ?? null;
  const steps = useMemo(() => flattenWorkoutSteps(workout?.steps), [workout]);

  return (
    <Stack gap="md">
      {error && <Alert color="red">{error}</Alert>}
      {soundBlocked && (
        <Button onClick={() => void roomRef.current?.startAudio().then(() => setSoundBlocked(false))}>
          Activer le son
        </Button>
      )}
      <Grid gutter="md">
        <Grid.Col span={{ base: 12, md: 8 }}>
          <video
            ref={videoRef}
            autoPlay
            playsInline
            muted
            style={{ width: "100%", aspectRatio: "16 / 9", background: "#000", borderRadius: 8, objectFit: "contain" }}
          />
          <audio ref={audioRef} autoPlay />
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 4 }}>
          <iframe
            ref={avatarRef}
            src="/live/avatar-v2/avatar.html?embed=1&exp=zlp"
            title="Avatar du sportif"
            style={{ width: "100%", height: "100%", minHeight: 280, border: 0, borderRadius: 8, background: "#000" }}
          />
        </Grid.Col>
      </Grid>
      <TelemetryStats closestTelemetry={last} currentTimeMs={last?.pts_ms ?? 0} />
      {telemetry.length > 0 && (
        <StreamChart telemetry={telemetry} currentTimeMs={-1} durationMs={last?.pts_ms ?? 0} onSeek={() => {}} live />
      )}
      {track.length > 0 && <LiveTrackMap track={track} />}
      {steps.length > 0 && (
        <Card withBorder radius="md" p="md">
          <Text fw={600} mb="xs">
            {workout?.title || "Séance prévue"}
          </Text>
          {steps.map((s, i) => (
            <Text key={i} size="sm">
              {s.name} · {formatPts(s.duration_s * 1000)}
            </Text>
          ))}
        </Card>
      )}
    </Stack>
  );
}
