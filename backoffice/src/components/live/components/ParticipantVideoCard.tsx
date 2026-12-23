import { useEffect, useRef, useState } from "react";
import type { ConnectionQuality, RemoteVideoTrack, Room } from "livekit-client";
import { getWebPoseConfig, startWebPoseDetection } from "../codecs/webPoseLoader";
import type { VideoSlotRef } from "../hooks/useLiveKitRoom";
import type {
  CoachIaMessage,
  MicInfo,
  NetSample,
  PostureDisplay,
  WebPoseResult,
} from "../types";
import { AvatarBabylonPanel } from "./AvatarBabylonPanel";
import { CoachIaPanel } from "./CoachIaPanel";
import { useDrag } from "../hooks/useDrag";
import { CoachPaletteOverlay } from "./CoachPaletteOverlay";
import { TraineeHeaderBar } from "./TraineeHeaderBar";

interface ParticipantVideoCardProps {
  identity: string;
  displayName?: string;
  canAnnotate?: boolean;
  track: RemoteVideoTrack;
  trackSid: string;
  role?: string;
  mic?: MicInfo;
  quality?: ConnectionQuality;
  posture?: PostureDisplay;
  avatarActive: boolean;
  avatarPage: string;
  avatarExp: string;
  mirrorVideo: boolean;
  roomRef: React.MutableRefObject<Room | null>;
  videoSlotsRef: React.MutableRefObject<Map<string, VideoSlotRef>>;
  netListenersRef: React.MutableRefObject<
    Map<string, Set<(s: NetSample) => void>>
  >;
  iaListenersRef: React.MutableRefObject<
    Map<string, Set<(m: CoachIaMessage) => void>>
  >;
  statusListenersRef: React.MutableRefObject<
    Map<string, Set<(txt: string) => void>>
  >;
  onSentMarker: (bytes: Uint8Array, text: string, topic?: string) => void;
  onWebPoseWorld: (id: string, r: WebPoseResult) => void;
  canRecord?: boolean;
  recording?: boolean;
  recordingBusy?: boolean;
  requestState?: "pending" | "declined" | "timeout";
  onRequestRecording?: (identity: string, withMe: boolean) => void;
  /** Caméra du coach active : condition pour figurer sur la vidéo. */
  camEnabled?: boolean;
  onStopRecording?: (identity: string) => void;
  /** Mode grille : la vidéo devient une mini-fenêtre déplaçable ; le rang les empile. */
  miniIndex?: number;
}

export function ParticipantVideoCard({
  identity,
  displayName,
  canAnnotate = true,
  track,
  trackSid,
  role,
  mic,
  quality,
  posture,
  avatarActive,
  avatarPage,
  avatarExp,
  mirrorVideo,
  roomRef,
  videoSlotsRef,
  netListenersRef,
  iaListenersRef,
  statusListenersRef,
  onSentMarker,
  onWebPoseWorld,
  canRecord = false,
  recording = false,
  recordingBusy = false,
  requestState,
  onRequestRecording,
  onStopRecording,
  camEnabled = false,
  miniIndex,
}: ParticipantVideoCardProps) {
  const drag = useDrag();
  const [asking, setAsking] = useState(false);
  const [withMe, setWithMe] = useState(false);
  const mini = miniIndex !== undefined;
  const stageRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const [avatarOpen, setAvatarOpen] = useState(() => {
    try {
      return localStorage.getItem("avatarCollapsed") === "0";
    } catch {
      return false;
    }
  });
  const [iaOpen, setIaOpen] = useState(() => {
    try {
      return localStorage.getItem("coachIaOpen") === "1";
    } catch {
      return false;
    }
  });

  useEffect(() => {
    const vid = videoRef.current;
    const cv = canvasRef.current;
    if (!vid || !cv) return;

    const slots = videoSlotsRef.current;
    track.attach(vid);
    vid.dataset.sid = trackSid;

    const slot = slots.get(identity);
    if (slot) {
      slot.video = vid;
      slot.canvas = cv;
    }

    let stopWebPose: (() => void) | null = null;
    let cancelled = false;

    if (getWebPoseConfig().enabled) {
      startWebPoseDetection(
        vid,
        (res) => onWebPoseWorld(identity, res),
        (err) => {
          const s = slots.get(identity);
          if (s) s.webPoseError = err.message;
        }
      )
        .then((stop) => {
          if (cancelled) stop();
          else {
            stopWebPose = stop;
            const s = slots.get(identity);
            if (s) s.stopWebPose = stop;
          }
        })
        .catch((err) => {
          const s = slots.get(identity);
          if (s) {
            s.webPoseError = err instanceof Error ? err.message : String(err);
          }
        });
    }

    return () => {
      cancelled = true;
      stopWebPose?.();
      try {
        track.detach(vid);
      } catch {
        // ignore
      }
      const s = slots.get(identity);
      if (s && s.video === vid) {
        s.video = null;
        s.canvas = null;
      }
    };
  }, [identity, onWebPoseWorld, track, trackSid, videoSlotsRef]);

  const showPanel = avatarActive && avatarOpen;

  return (
    <div
      className={`video-card${showPanel ? "" : " avatar-off"}${iaOpen ? "" : " ia-off"}${mini ? " mini" : ""}${
        mini && drag.dragging ? " dragging" : ""
      }`}
      style={mini ? { ["--mini-index" as string]: miniIndex, ...drag.style } : undefined}
      {...(mini ? drag.handlers : {})}
    >
      <TraineeHeaderBar
        identity={identity}
        displayName={displayName}
        role={role}
        mic={mic}
        quality={quality}
        posture={posture}
        defaultSyncText="Posture en attente : aucun flux de posture reçu."
        showAvatarButton={avatarActive}
        avatarOpen={avatarOpen}
        onToggleAvatar={() => {
          const next = !avatarOpen;
          setAvatarOpen(next);
          try {
            localStorage.setItem("avatarCollapsed", next ? "0" : "1");
          } catch {
            // ignore
          }
        }}
        iaOpen={iaOpen}
        onToggleIa={() => {
          const next = !iaOpen;
          setIaOpen(next);
          try {
            localStorage.setItem("coachIaOpen", next ? "1" : "0");
          } catch {
            // ignore
          }
        }}
        netListenersRef={netListenersRef}
        statusListenersRef={statusListenersRef}
      />

      {canRecord && onRequestRecording && onStopRecording && (
        <div className="tile-rec">
          {recording && <span className="tile-rec-dot">● REC</span>}
          {!recording && requestState === "pending" && (
            <span className="tile-rec-note">En attente de la réponse du sportif…</span>
          )}
          {!recording && requestState === "declined" && (
            <span className="tile-rec-note">Le sportif a refusé.</span>
          )}
          {!recording && requestState === "timeout" && (
            <span className="tile-rec-note">Pas de réponse.</span>
          )}
          {recording ? (
            <button
              type="button"
              className="secondary"
              disabled={recordingBusy}
              onClick={() => onStopRecording(identity)}
            >
              Arrêter l'enregistrement
            </button>
          ) : asking ? (
            <>
              <label className="tile-rec-me">
                <input type="checkbox" checked={withMe} onChange={(e) => setWithMe(e.target.checked)} />
                Me filmer aussi
              </label>
              {withMe && !camEnabled && (
                <span className="tile-rec-warn" role="alert">
                  Votre caméra est fermée ou non branchée : seul le sportif sera filmé.
                </span>
              )}
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setAsking(false);
                  onRequestRecording(identity, withMe);
                }}
              >
                Envoyer la demande
              </button>
              <button type="button" className="secondary" onClick={() => setAsking(false)}>
                Annuler
              </button>
            </>
          ) : (
            <button
              type="button"
              className="secondary"
              disabled={requestState === "pending"}
              onClick={() => {
                setWithMe(false);
                setAsking(true);
              }}
            >
              Demander l'enregistrement
            </button>
          )}
        </div>
      )}

      {mini && <span className="mini-name">{displayName}</span>}
      <div className="vwrap">
        <div ref={stageRef} className="video-stage">
          <video ref={videoRef} autoPlay playsInline />
          <canvas ref={canvasRef} className="overlay" />
          {canAnnotate && (
            <CoachPaletteOverlay
              identity={identity}
              stageRef={stageRef}
              videoRef={videoRef}
              roomRef={roomRef}
              mirrorVideo={mirrorVideo}
              onSent={onSentMarker}
            />
          )}
        </div>

        {avatarActive && (
          <AvatarBabylonPanel
            identity={identity}
            avatarPage={avatarPage}
            avatarExp={avatarExp}
            slotRef={videoSlotsRef}
          />
        )}

        <CoachIaPanel identity={identity} iaListenersRef={iaListenersRef} />
      </div>
    </div>
  );
}
