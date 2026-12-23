import { useEffect, useState, type MutableRefObject } from "react";
import { RoomEvent, type Room } from "livekit-client";
import { apiFetch } from "../../../lib/api";

export interface ShareState {
  athlete_uid: string | null;
  enabled: boolean;
  url: string | null;
}

/**
 * Pendant qu'une session est partagée, quiconque n'est pas le sportif réserve son micro et sa
 * caméra aux participants visibles (et aux enregistreurs) : les visiteurs, invisibles, en sont exclus.
 */
export function useShareGuard(
  roomRef: MutableRefObject<Room | null>,
  connected: boolean,
  roomName: string,
  myUid: string,
  egressIdsRef: MutableRefObject<Set<string>>,
): string | null {
  const [share, setShare] = useState<ShareState | null>(null);

  useEffect(() => {
    if (!connected || !roomName) return;
    const load = () =>
      void apiFetch<ShareState>(`/mobile/rooms/${encodeURIComponent(roomName)}/share`)
        .then(setShare)
        .catch(() => {});
    load();
    const timer = window.setInterval(load, 5000);
    return () => {
      window.clearInterval(timer);
      setShare(null);
    };
  }, [connected, roomName]);

  const guard = Boolean(share?.enabled && myUid && share.athlete_uid !== myUid);

  useEffect(() => {
    const room = roomRef.current;
    if (!room || !connected || !guard) return;
    let applied = "";
    const apply = () => {
      const allowed = [...[...room.remoteParticipants.values()].map((p) => p.identity), ...egressIdsRef.current].sort();
      if (applied === allowed.join()) return;
      applied = allowed.join();
      room.localParticipant.setTrackSubscriptionPermissions(
        false,
        allowed.map((participantIdentity) => ({ participantIdentity, allowAll: true })),
      );
    };
    const reapply = () => {
      applied = "";
      apply();
    };
    apply();
    const timer = window.setInterval(apply, 1000);
    room.on(RoomEvent.ParticipantConnected, apply).on(RoomEvent.Reconnected, reapply);
    return () => {
      window.clearInterval(timer);
      room.off(RoomEvent.ParticipantConnected, apply).off(RoomEvent.Reconnected, reapply);
      room.localParticipant.setTrackSubscriptionPermissions(true);
    };
  }, [roomRef, connected, guard, egressIdsRef]);

  return share?.url ?? null;
}
