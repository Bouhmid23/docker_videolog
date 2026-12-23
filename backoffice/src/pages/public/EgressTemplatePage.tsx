import { useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { Room, RoomEvent, Track, type RemoteParticipant, type RemoteTrack } from "livekit-client";

/**
 * Page ouverte par l'enregistreur LiveKit (jamais par une personne) : le sportif à gauche,
 * son coach à droite. `layout=duo|<identité sportif>|<identité coach>`, `url` et `token` viennent de LiveKit.
 * L'enregistreur attend « START_RECORDING » et « END_RECORDING » dans la console.
 */
export function EgressTemplatePage() {
  const [params] = useSearchParams();
  const url = params.get("url") ?? "";
  const token = params.get("token") ?? "";
  const [, athlete = "", coach = ""] = (params.get("layout") ?? "").split("|");
  const athleteRef = useRef<HTMLVideoElement>(null);
  const coachRef = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    if (!url || !token || !athlete) return;
    const room = new Room();
    const audios: HTMLMediaElement[] = [];
    let ended = false;
    const end = () => {
      if (ended) return;
      ended = true;
      console.log("END_RECORDING");
    };

    // Seuls ces deux-là apparaissent : les autres personnes présentes ne sont ni vues ni entendues.
    room
      .on(RoomEvent.TrackSubscribed, (track: RemoteTrack, _pub, participant: RemoteParticipant) => {
        if (participant.identity !== athlete && participant.identity !== coach) return;
        if (track.kind === Track.Kind.Audio) {
          audios.push(track.attach());
          return;
        }
        const el = participant.identity === athlete ? athleteRef.current : coachRef.current;
        if (el) track.attach(el);
      })
      .on(RoomEvent.ParticipantDisconnected, (participant) => {
        if (participant.identity === athlete) end();
      })
      .on(RoomEvent.Disconnected, end);

    void room.connect(url, token).catch((err) => console.error("Connexion impossible", err));

    return () => {
      audios.forEach((el) => el.remove());
      void room.disconnect();
    };
  }, [url, token, athlete, coach]);

  const half = { width: "50%", height: "100%", objectFit: "contain" } as const;
  return (
    <div style={{ position: "fixed", inset: 0, display: "flex", background: "#000" }}>
      {/* L'enregistrement commence à la première image du sportif. */}
      <video ref={athleteRef} autoPlay playsInline muted style={half} onPlaying={() => console.log("START_RECORDING")} />
      <video ref={coachRef} autoPlay playsInline muted style={half} />
    </div>
  );
}
