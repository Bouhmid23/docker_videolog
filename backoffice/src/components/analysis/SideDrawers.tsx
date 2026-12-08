import { useState, type ReactNode } from "react";
import "./sideDrawers.css";

export interface SideDrawer {
  id: string;
  label: string;
  content: ReactNode;
}

const STORAGE_KEY = "vl_session_drawer";

/** Volets cachés au bord droit, comme sur la page en direct : un onglet chacun, un seul ouvert. */
export function SideDrawers({ drawers, children }: { drawers: SideDrawer[]; children: ReactNode }) {
  const [openId, setOpenId] = useState<string | null>(() => localStorage.getItem(STORAGE_KEY));
  const isOpen = drawers.some((d) => d.id === openId);

  const toggle = (id: string) => {
    const next = openId === id ? null : id;
    setOpenId(next);
    if (next) localStorage.setItem(STORAGE_KEY, next);
    else localStorage.removeItem(STORAGE_KEY);
  };

  return (
    <div className="vl-drawers-page">
      {children}
      <div className={`vl-drawers${isOpen ? " open" : ""}`}>
        <div className="vl-drawers-tabs">
          {drawers.map((d) => (
            <button
              key={d.id}
              type="button"
              className="vl-drawers-tab"
              aria-expanded={openId === d.id}
              onClick={() => toggle(d.id)}
            >
              {d.label}
            </button>
          ))}
        </div>
        <aside className="vl-drawers-body">
          {/* Tous restent montés : la carte garde sa taille et son zoom. */}
          {drawers.map((d) => (
            <div key={d.id} className={`vl-drawers-panel${openId === d.id ? " on" : ""}`}>
              {d.content}
            </div>
          ))}
        </aside>
      </div>
    </div>
  );
}
