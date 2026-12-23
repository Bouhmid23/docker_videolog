import type { CoachMarker, SessionAlert, SessionRecording } from "../../types";

/**
 * Les alertes prises pendant la vidéo affichée, datées depuis son début.
 * `ts` est l'heure de la mesure en millisecondes ; `pts_ms` du serveur compte depuis le début de la session.
 */
export function alertsForVideo(alerts: SessionAlert[], videoStartMs: number | null, durationMs: number): SessionAlert[] {
  if (videoStartMs == null) return alerts;
  return alerts.flatMap((a) => {
    if (!a.ts) return [];
    const pts = a.ts - videoStartMs;
    // Même marge de 2 s que la télémétrie pour les mesures prises juste avant la première image.
    if (pts < -2000 || (durationMs > 0 && pts > durationMs)) return [];
    return [{ ...a, pts_ms: Math.max(0, pts) }];
  });
}

/** Les repères de la vidéo affichée ; ceux sans vidéo (anciens, ou pour tout le groupe) restent partout. */
export function markersForVideo(markers: CoachMarker[], recordingId: string | undefined): CoachMarker[] {
  return markers.filter((m) => !m.recording_id || m.recording_id === recordingId);
}

const span = (r: SessionRecording) => {
  const start = r.video_started_at ? new Date(r.video_started_at).getTime() : NaN;
  return [start, start + (r.duration_s ?? 0) * 1000] as const;
};

/**
 * La vidéo du coach qui accompagne la vidéo lue : celle liée à elle, sinon (anciens
 * enregistrements, sans lien) celle d'un coach filmé pendant la même période.
 */
export function coachVideoFor(
  recordings: SessionRecording[],
  active: SessionRecording | null,
  coachUids: ReadonlySet<string>,
): SessionRecording | undefined {
  if (!active?.video_started_at) return undefined;
  const linked = recordings.find((r) => r.linked_egress_id && r.linked_egress_id === active.egress_id);
  if (linked) return linked;
  if (active.participant_uid && coachUids.has(active.participant_uid)) return undefined;
  const [start, end] = span(active);
  return recordings.find((r) => {
    if (r.linked_egress_id || !r.participant_uid || !coachUids.has(r.participant_uid)) return false;
    const [from, to] = span(r);
    return from < end && to > start;
  });
}
