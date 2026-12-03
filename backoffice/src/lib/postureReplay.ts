import { decodePosture } from "../components/live/codecs/postureCodec.ts";

/** Paquet de pose renvoyé par GET /v1/orgs/{org}/sessions/{room}/posture. */
export interface PosturePacket {
  server_ts: number;
  participant: string;
  packet_b64: string;
}

export interface PostureResponse {
  retention_days: number;
  expires_at: string | null;
  expired: boolean;
  packets: PosturePacket[];
}

/** Paquet prêt à rejouer : t = millisecondes depuis le début de la vidéo. */
export interface ReplayPacket {
  t: number;
  bytes: Uint8Array;
}

/** Durée d'une tranche de pose chargée à la fois (temps de vidéo). */
export const POSTURE_CHUNK_MS = 60_000;
const POSE_DELAY_MS = 90;
const MAX_CATCHUP = 8;

export function decodeBase64(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** Aligne sur le début de la vidéo (comme alignedTelemetry) : t = server_ts − video_started_at. */
export function alignPosturePackets(packets: PosturePacket[], videoStartMs: number): ReplayPacket[] {
  const out: ReplayPacket[] = [];
  for (const p of packets) {
    const t = p.server_ts - videoStartMs;
    if (t < 0) continue;
    out.push({ t, bytes: decodeBase64(p.packet_b64) });
  }
  return out.sort((a, b) => a.t - b.t);
}

/** Dernier paquet dont t <= tMs (recherche dichotomique), -1 s'il n'y en a pas. */
export function findPacketIndexAt(packets: ReplayPacket[], tMs: number): number {
  let lo = 0;
  let hi = packets.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (packets[mid].t <= tMs) {
      found = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return found;
}

/** Indices à envoyer à l'avatar : tous les nouveaux paquets en lecture normale, le seul courant après un saut ou en pause. */
export function indicesToSend(lastIdx: number, idx: number, playing: boolean): number[] {
  if (idx < 0 || idx === lastIdx) return [];
  if (playing && idx > lastIdx && idx - lastIdx <= MAX_CATCHUP) {
    return Array.from({ length: idx - lastIdx }, (_, i) => lastIdx + 1 + i);
  }
  return [idx];
}

/** Message « poseWorld » attendu par avatar-v2, ou null si le paquet est perdu / sans mètres (v6). */
export function buildPoseWorldMessage(bytes: Uint8Array) {
  const pkt = decodePosture(bytes);
  if (!pkt || pkt.lost || !pkt.pts.world) return null;
  const world: Array<[number, number, number]> = new Array(33);
  for (let i = 0; i < 33; i++) {
    world[i] = [pkt.pts.world[i * 3], pkt.pts.world[i * 3 + 1], pkt.pts.world[i * 3 + 2]];
  }
  return {
    type: "poseWorld",
    parse: true,
    world,
    vis: Array.from({ length: 33 }, (_, i) => pkt.pts[i * 3 + 2]),
    label: pkt.label,
    lag: 0,
    delay: POSE_DELAY_MS,
  };
}
