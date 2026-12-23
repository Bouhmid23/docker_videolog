import { useRef, useState, type PointerEvent } from "react";

/** Déplacement à la souris ou au doigt d'une fenêtre flottante, gardée dans l'écran. */
export function useDrag() {
  const [dragging, setDragging] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const offsetRef = useRef<{ dx: number; dy: number } | null>(null);

  return {
    dragging,
    style: pos ? { left: pos.left, top: pos.top, right: "auto", bottom: "auto" } : undefined,
    handlers: {
      onPointerDown: (e: PointerEvent<HTMLElement>) => {
        const rect = e.currentTarget.getBoundingClientRect();
        offsetRef.current = { dx: e.clientX - rect.left, dy: e.clientY - rect.top };
        setDragging(true);
        e.currentTarget.setPointerCapture(e.pointerId);
      },
      onPointerMove: (e: PointerEvent<HTMLElement>) => {
        if (!offsetRef.current) return;
        const { offsetWidth: w, offsetHeight: h } = e.currentTarget;
        setPos({
          left: Math.max(8, Math.min(e.clientX - offsetRef.current.dx, window.innerWidth - w - 8)),
          top: Math.max(64, Math.min(e.clientY - offsetRef.current.dy, window.innerHeight - h - 8)),
        });
      },
      onPointerUp: () => {
        offsetRef.current = null;
        setDragging(false);
      },
    },
  };
}
