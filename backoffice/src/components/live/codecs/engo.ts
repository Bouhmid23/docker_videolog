/**
 * Lunettes Engo (ActiveLook) : contrat des messages et logique pure, sans DOM ni React.
 *
 * Topics LiveKit (fiables, ciblés sur l'identité du sportif) :
 *   engo_message (web -> mobile) : texte, picto, chrono du coach. Toujours {"v":1,"id","type",...,"ts"}.
 *   engo_status  (mobile -> web) : {"v":1,"connected":true|false,"ts":…}, publié à chaque changement et toutes les 10 s.
 *
 * Même contrat que le salon (dépôt Videolog-OnAir, js/engo.js) : le mobile n'a qu'une seule version à gérer.
 * Syntaxe volontairement « effaçable » (pas d'enum) : ce fichier est importé tel quel par les tests node.
 */

export const ENGO_MESSAGE_TOPIC = "engo_message";
export const ENGO_STATUS_TOPIC = "engo_status";
export const ENGO_TEXT_MAX = 70;
/** Durée d'affichage d'un texte ou d'un picto : un seul à la fois, envoi bloqué pendant ce temps. */
export const ENGO_SHOW_MS = 5000;
/** Sans nouvelle du mobile depuis 30 s (3 battements manqués) : état inconnu. */
export const ENGO_STATUS_STALE_MS = 30000;
export const ENGO_CHRONO_MAX_MS = 99 * 60000 + 59000;

export type EngoChronoAction = "start" | "pause" | "resume" | "stop";
export type EngoChronoMode = "up" | "down";

export interface EngoIcon {
  name: string;
  label: string;
  /** Visuel ActiveLook affiché sur le bouton web : public/engo/<file>.png (copie des images par défaut des lunettes). */
  file: string;
  /** Animation (public/engo/<file>.gif), jouée au survol du bouton. */
  animated?: boolean;
  /** Visuel gris sombre sur fond sombre : à éclaircir à l'affichage. */
  dim?: boolean;
  /** Ressource de la configuration ActiveLook « ALooK » (Activelook-Visual-Assets). */
  kind: "img" | "anim";
  id: number;
}

export const ENGO_ICONS: EngoIcon[] = [
  { name: "congrats", label: "Bravo", file: "congrats", kind: "img", id: 66 },
  { name: "pause", label: "Pause", file: "pause", dim: true, kind: "img", id: 67 },
  { name: "heart", label: "Cœur", file: "heart", dim: true, kind: "img", id: 44 },
  { name: "fire", label: "On brûle !", file: "fire", dim: true, kind: "img", id: 39 },
  { name: "chrono", label: "Chrono", file: "chrono", dim: true, kind: "img", id: 40 },
  { name: "target", label: "Objectif", file: "target", animated: true, kind: "anim", id: 10 },
  { name: "end", label: "Fin de séance", file: "end", animated: true, kind: "anim", id: 11 },
];

export const engoIconByName = (name: string): EngoIcon | null =>
  ENGO_ICONS.find((i) => i.name === name) ?? null;

export interface EngoMessage {
  v: 1;
  id: string;
  type: "text" | "icon" | "chrono";
  ts: number;
  ttl?: number;
  text?: string;
  icon?: string;
  action?: EngoChronoAction;
  mode?: EngoChronoMode;
  valueMs?: number;
}

let seq = 0;
const newId = (from: string) => `${from}-${Date.now().toString(36)}${(seq++).toString(36)}`;

/** Arrondit à la seconde et borne entre 0 et 99:59. */
export function clampMs(ms: number): number {
  const n = Math.round(Number(ms));
  if (!Number.isFinite(n)) return 0;
  return Math.min(ENGO_CHRONO_MAX_MS, Math.max(0, Math.round(n / 1000) * 1000));
}

export function buildTextMessage(from: string, text: string): EngoMessage {
  return {
    v: 1,
    id: newId(from),
    type: "text",
    text: String(text).slice(0, ENGO_TEXT_MAX),
    ttl: ENGO_SHOW_MS,
    ts: Date.now(),
  };
}

export function buildIconMessage(from: string, name: string): EngoMessage {
  if (!engoIconByName(name)) throw new Error("picto inconnu : " + name);
  return { v: 1, id: newId(from), type: "icon", icon: name, ttl: ENGO_SHOW_MS, ts: Date.now() };
}

/** start : mode "up" (compte depuis 0, valueMs envoyé à 0) ou "down" (décompte depuis valueMs) ; pause, resume, stop : aucun autre champ. */
export function buildChronoMessage(
  from: string,
  action: EngoChronoAction,
  mode?: EngoChronoMode,
  valueMs?: number
): EngoMessage {
  if (!["start", "pause", "resume", "stop"].includes(action)) {
    throw new Error("action de chrono inconnue : " + action);
  }
  const msg: EngoMessage = { v: 1, id: newId(from), type: "chrono", action, ts: Date.now() };
  if (action === "start") {
    if (mode !== "up" && mode !== "down") throw new Error("mode de chrono inconnu : " + mode);
    msg.mode = mode;
    msg.valueMs = mode === "up" ? 0 : clampMs(valueMs ?? 0);   // compte : toujours depuis 0, la valeur ne sert qu'au décompte
  }
  return msg;
}

/** "mm:ss" (minutes sur 2 chiffres au moins, 99:59 au plus). */
export function formatEngoMs(ms: number): string {
  const s = Math.floor(clampMs(ms) / 1000);
  return String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
}

/** "1:30", "90", "01:30" -> millisecondes ; null si illisible. */
export function parseEngoDuration(text: string): number | null {
  const m = /^\s*(?:(\d{1,2}):)?(\d{1,2})\s*$/.exec(String(text));
  if (!m) return null;
  const mins = m[1] === undefined ? 0 : +m[1];
  const secs = +m[2];
  if (m[1] !== undefined && secs > 59) return null;
  return clampMs((mins * 60 + secs) * 1000);
}

export type EngoChronoState = "stopped" | "running" | "paused" | "done";

export interface EngoChrono {
  readonly state: EngoChronoState;
  readonly mode: EngoChronoMode;
  value(): number;
  start(mode: EngoChronoMode, valueMs: number): void;
  pause(): void;
  resume(): void;
  stop(): void;
  apply(msg: EngoMessage): void;
}

/** Chrono du coach : mêmes règles que sur le mobile (le temps y est tenu par une horloge monotone). */
export function createEngoChrono(now: () => number = () => Date.now()): EngoChrono {
  let state: EngoChronoState = "stopped";
  let mode: EngoChronoMode = "up";
  let base = 0;
  let startedAt = 0;
  const raw = () =>
    state === "running" ? (mode === "up" ? base + (now() - startedAt) : base - (now() - startedAt)) : base;
  const value = () => {
    const v = raw();
    if (mode === "down" && v <= 0) {
      if (state === "running") state = "done";
      return 0;
    }
    return Math.min(ENGO_CHRONO_MAX_MS, Math.max(0, v));
  };
  const chrono: EngoChrono = {
    get state() {
      value();
      return state;
    },
    get mode() {
      return mode;
    },
    value,
    start(m, valueMs) {
      mode = m;
      base = m === "up" ? 0 : clampMs(valueMs);
      startedAt = now();
      state = mode === "down" && base === 0 ? "done" : "running";
    },
    pause() {
      if (state === "running") {
        base = value();
        if (state === "running") state = "paused";
      }
    },
    resume() {
      if (state === "paused") {
        startedAt = now();
        state = "running";
      }
    },
    stop() {
      state = "stopped";
      base = 0;
    },
    apply(msg) {
      if (msg.action === "start" && msg.mode) chrono.start(msg.mode, msg.valueMs ?? 0);
      else if (msg.action === "pause") chrono.pause();
      else if (msg.action === "resume") chrono.resume();
      else if (msg.action === "stop") chrono.stop();
    },
  };
  return chrono;
}

// ----- État des lunettes (topic engo_status) -----

const statuses = new Map<string, { connected: boolean; at: number }>();
const listeners = new Set<(identity: string) => void>();

export function parseEngoStatus(
  payload: Uint8Array | ArrayBuffer
): { connected: boolean; ts: number | null } | null {
  try {
    const bytes = payload instanceof Uint8Array ? payload : new Uint8Array(payload);
    if (bytes.length > 1024) return null;
    const o = JSON.parse(new TextDecoder().decode(bytes)) as {
      v?: unknown;
      connected?: unknown;
      ts?: unknown;
    } | null;
    if (!o || o.v !== 1 || typeof o.connected !== "boolean") return null;
    return { connected: o.connected, ts: typeof o.ts === "number" && Number.isFinite(o.ts) ? o.ts : null };
  } catch {
    return null;
  }
}

export function setEngoStatus(identity: string, connected: boolean, at: number = Date.now()): void {
  statuses.set(identity, { connected, at });
  listeners.forEach((fn) => fn(identity));
}

/** true = connectées, false = non connectées, null = aucune nouvelle récente du mobile (inconnu). */
export function getEngoStatus(identity: string, at: number = Date.now()): boolean | null {
  const s = statuses.get(identity);
  if (!s || at - s.at > ENGO_STATUS_STALE_MS) return null;
  return s.connected;
}

export function onEngoStatus(fn: (identity: string) => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function clearEngoStatus(identity: string): void {
  statuses.delete(identity);
}

/**
 * Quand l'affichage conditionnel est actif, tout ce qui touche aux lunettes n'apparaît que si elles sont connectées.
 * Désactivé par défaut pour pouvoir déboguer : ajouter ?engoGate=1 à l'adresse de la salle.
 */
export function isEngoGating(search?: string): boolean {
  try {
    const s = search ?? (typeof location !== "undefined" ? location.search : "");
    return new URLSearchParams(s).get("engoGate") === "1";
  } catch {
    return false;
  }
}
