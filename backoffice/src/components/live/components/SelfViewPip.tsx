import { useEffect, useRef } from "react";
import type { LocalTrack } from "livekit-client";
import { useDrag } from "../hooks/useDrag";

interface SelfViewPipProps {
  track: LocalTrack | null;
}

export function SelfViewPip({ track }: SelfViewPipProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const { dragging, style, handlers } = useDrag();

  useEffect(() => {
    const vid = videoRef.current;
    if (!vid || !track) {
      if (vid) vid.srcObject = null;
      return;
    }
    track.attach(vid);
    return () => {
      track.detach(vid);
      vid.srcObject = null;
    };
  }, [track]);

  return (
    <div
      id="selfView"
      className={dragging ? "dragging" : undefined}
      hidden={!track}
      style={style}
      {...handlers}
    >
      <video ref={videoRef} autoPlay muted playsInline />
      <span>Vous</span>
    </div>
  );
}
