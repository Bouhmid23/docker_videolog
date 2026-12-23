import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import type { GpsTrackPoint } from "./gpsUtils";

/** Carte d'une sortie en cours : le tracé s'allonge et la carte suit, sans être recréée. */
export function LiveTrackMap({ track }: { track: GpsTrackPoint[] }) {
  const elRef = useRef<HTMLDivElement>(null);
  const layersRef = useRef<{ map: L.Map; line: L.Polyline; pin: L.CircleMarker } | null>(null);

  useEffect(() => {
    if (!elRef.current) return;
    const map = L.map(elRef.current, { scrollWheelZoom: false }).setView([0, 0], 16);
    map.attributionControl.setPrefix(false);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap",
    }).addTo(map);
    const line = L.polyline([], { color: "#18abf8", weight: 4 }).addTo(map);
    const pin = L.circleMarker([0, 0], { radius: 7, color: "#fff", fillColor: "#18abf8", fillOpacity: 1 }).addTo(map);
    layersRef.current = { map, line, pin };
    return () => {
      layersRef.current = null;
      map.remove();
    };
  }, []);

  useEffect(() => {
    const layers = layersRef.current;
    const last = track[track.length - 1];
    if (!layers || !last) return;
    layers.line.setLatLngs(track.map((p) => [p.lat, p.lng]));
    layers.pin.setLatLng([last.lat, last.lng]);
    layers.map.setView([last.lat, last.lng], layers.map.getZoom(), { animate: false });
  }, [track]);

  return <div ref={elRef} style={{ height: 320, borderRadius: 8, overflow: "hidden" }} />;
}
