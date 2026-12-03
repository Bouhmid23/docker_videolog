import { useEffect, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { apiFetch } from "./api";
import {
  alignPosturePackets,
  POSTURE_CHUNK_MS,
  type PostureResponse,
  type ReplayPacket,
} from "./postureReplay";

interface Options {
  orgId: string;
  roomName: string;
  participant: string | null;
  videoStartMs: number | null;
  currentTimeMs: number;
}

interface Combined {
  packets: ReplayPacket[];
  expired: boolean;
  expiresAt: string | null;
  retentionDays: number | null;
  loading: boolean;
  failed: boolean;
}

/** Charge les postures par tranches de 60 s de vidéo (la tranche courante et la suivante), alignées sur la vidéo. */
export function usePostureReplay({ orgId, roomName, participant, videoStartMs, currentTimeMs }: Options): Combined {
  const enabled = Boolean(orgId && roomName && videoStartMs != null);
  const key = `${roomName}|${participant ?? ""}|${videoStartMs ?? ""}`;
  const current = Math.floor(currentTimeMs / POSTURE_CHUNK_MS);
  const [visited, setVisited] = useState<{ key: string; list: number[] }>({ key, list: [] });

  useEffect(() => {
    setVisited((prev) => {
      const base = prev.key === key ? prev.list : [];
      const merged = [...new Set([...base, current, current + 1])].sort((a, b) => a - b);
      return prev.key === key && merged.length === base.length ? prev : { key, list: merged };
    });
  }, [key, current]);

  const chunks = visited.key === key ? visited.list : [];

  return useQueries({
    queries: chunks.map((chunk) => ({
      queryKey: ["session-posture", orgId, roomName, participant, videoStartMs, chunk],
      queryFn: () => {
        const from = (videoStartMs ?? 0) + chunk * POSTURE_CHUNK_MS;
        const who = participant ? `&participant=${encodeURIComponent(participant)}` : "";
        return apiFetch<PostureResponse>(
          `/v1/orgs/${orgId}/sessions/${roomName}/posture?from_ts=${from}&to_ts=${from + POSTURE_CHUNK_MS - 1}${who}`
        );
      },
      enabled,
      staleTime: Infinity,
    })),
    combine: (results): Combined => {
      const first = results.find((r) => r.data)?.data;
      const raw = results.flatMap((r) => r.data?.packets ?? []);
      return {
        packets: alignPosturePackets(raw, videoStartMs ?? 0),
        expired: first?.expired ?? false,
        expiresAt: first?.expires_at ?? null,
        retentionDays: first?.retention_days ?? null,
        loading: results.some((r) => r.isLoading),
        failed: results.length > 0 && results.every((r) => r.isError),
      };
    },
  });
}
