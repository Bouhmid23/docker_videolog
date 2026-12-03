import { Tooltip } from "@mantine/core";
import { CircleHelp } from "lucide-react";

/** Petit « ? » qui explique un terme au survol, au clavier ou au toucher. */
export function Help({ text }: { text: string }) {
  return (
    <Tooltip label={text} multiline w={260} withArrow events={{ hover: true, focus: true, touch: true }}>
      <span
        tabIndex={0}
        role="img"
        aria-label={text}
        style={{ display: "inline-flex", verticalAlign: "middle", marginLeft: 4, cursor: "help", color: "#98a3b0" }}
      >
        <CircleHelp size={14} aria-hidden />
      </span>
    </Tooltip>
  );
}
