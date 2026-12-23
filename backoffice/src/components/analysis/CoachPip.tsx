import { useEffect, useRef, useState, type RefObject } from "react";
import { useDrag } from "../live/hooks/useDrag";

interface CoachPipProps {
  mainRef: RefObject<HTMLVideoElement>;
  src: string;
  /** Début de la vidéo du coach moins début de la vidéo lue, en secondes. */
  offsetS: number;
  name: string;
}

/** La vidéo du coach en mini-fenêtre déplaçable, calée sur la vidéo du sportif. */
export function CoachPip({ mainRef, src, offsetS, name }: CoachPipProps) {
  const ref = useRef<HTMLVideoElement>(null);
  const [inRange, setInRange] = useState(false);
  const drag = useDrag();

  useEffect(() => {
    const main = mainRef.current;
    const pip = ref.current;
    if (!main || !pip) return;
    const sync = () => {
      const t = main.currentTime - offsetS;
      const visible = t >= 0 && t < pip.duration;
      setInRange(visible);
      pip.muted = main.muted;
      pip.volume = main.volume;
      pip.playbackRate = main.playbackRate;
      if (visible && Math.abs(pip.currentTime - t) > 0.3) pip.currentTime = t;
      if (!visible || main.paused) pip.pause();
      else if (pip.paused) void pip.play().catch(() => {});
    };
    const events = ["play", "pause", "seeked", "timeupdate", "ratechange", "volumechange", "waiting", "playing"];
    events.forEach((e) => main.addEventListener(e, sync));
    pip.addEventListener("loadedmetadata", sync);
    sync();
    return () => {
      events.forEach((e) => main.removeEventListener(e, sync));
      pip.removeEventListener("loadedmetadata", sync);
    };
  }, [mainRef, src, offsetS]);

  return (
    <div
      {...drag.handlers}
      style={{
        position: "fixed",
        right: 60,
        bottom: 16,
        zIndex: 20,
        width: "min(220px, 36vw)",
        aspectRatio: "4 / 3",
        visibility: inRange ? "visible" : "hidden",
        overflow: "hidden",
        borderRadius: 12,
        border: "1px solid var(--vl-line)",
        background: "#000",
        boxShadow: "0 8px 28px rgba(0,0,0,.45)",
        cursor: drag.dragging ? "grabbing" : "grab",
        touchAction: "none",
        userSelect: "none",
        ...drag.style,
      }}
    >
      <video
        ref={ref}
        src={src}
        playsInline
        preload="auto"
        style={{ width: "100%", height: "100%", objectFit: "cover", pointerEvents: "none" }}
      />
      <span
        style={{
          position: "absolute",
          left: 8,
          top: 8,
          padding: "1px 8px",
          borderRadius: 999,
          background: "rgba(9,11,14,.75)",
          color: "#fff",
          fontSize: 10,
          fontWeight: 700,
        }}
      >
        {name}
      </span>
    </div>
  );
}
