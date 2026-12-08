import { useEffect, useMemo, useRef, type ReactNode, type RefObject } from "react";
import { Card, Text } from "@mantine/core";
import {
  buildPoseWorldMessage,
  findPacketIndexAt,
  indicesToSend,
  type ReplayPacket,
} from "../../lib/postureReplay";

interface ReplayAvatarPanelProps {
  packets: ReplayPacket[];
  videoRef: RefObject<HTMLVideoElement>;
  note?: ReactNode;
}

/** Avatar du live (avatar-v2) piloté par la lecture de la vidéo : un message poseWorld par paquet enregistré. */
export function ReplayAvatarPanel({ packets, videoRef, note }: ReplayAvatarPanelProps) {
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const readyRef = useRef(false);
  const packetsRef = useRef<ReplayPacket[]>(packets);
  const lastIdxRef = useRef(-1);

  const src = useMemo(() => {
    let saved = "";
    try {
      saved = localStorage.getItem("glbModel") || "";
    } catch {
      // ignore
    }
    return `/live/avatar-v2/avatar.html?embed=1&exp=zlp${saved ? `&model=${encodeURIComponent(saved)}` : ""}`;
  }, []);

  useEffect(() => {
    packetsRef.current = packets;
    lastIdxRef.current = -1;   // nouvelle liste : on renvoie la pose courante
  }, [packets]);

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const d = e.data as { type?: string } | undefined;
      if (d?.type === "avatar-ready" && e.source === frameRef.current?.contentWindow) {
        readyRef.current = true;
      }
    };
    window.addEventListener("message", onMessage);

    let raf = 0;
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const video = videoRef.current;
      const win = frameRef.current?.contentWindow;
      const list = packetsRef.current;
      if (!video || !win || !readyRef.current || list.length === 0) return;
      const idx = findPacketIndexAt(list, video.currentTime * 1000);
      const playing = !video.paused && !video.seeking;
      for (const i of indicesToSend(lastIdxRef.current, idx, playing)) {
        const msg = buildPoseWorldMessage(list[i].bytes);
        if (msg) win.postMessage(msg, "*");
      }
      lastIdxRef.current = idx;
    };
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("message", onMessage);
      readyRef.current = false;
    };
  }, [videoRef]);

  return (
    <Card withBorder radius="md" p="md" h="100%">
      <Text fw={600} size="sm" mb="xs">
        Avatar
      </Text>
      <iframe
        ref={frameRef}
        src={src}
        title="Avatar de la session"
        style={{ display: "block", width: "100%", flex: 1, minHeight: 320, border: 0, borderRadius: 8, background: "#000" }}
      />
      {note ? (
        <div style={{ marginTop: 8 }}>{note}</div>
      ) : null}
    </Card>
  );
}
