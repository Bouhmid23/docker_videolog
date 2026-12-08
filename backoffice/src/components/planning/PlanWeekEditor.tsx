import { useState } from "react";
import { ActionIcon, Button, Group, Menu, Paper, ScrollArea, Stack, Text, Tooltip } from "@mantine/core";
import { Plus, X } from "lucide-react";
import { sportVisual } from "../../lib/sportVisual";
import type { WorkoutTemplate } from "../../types";

export interface PlanDraftItem {
  day_offset: number;
  template_id?: string | null;
  title: string;
  sport: string;
  description?: string | null;
  steps: unknown[];
}

const DAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];

/** Le plan se compose semaine par semaine : on ajoute une séance type sur un jour. */
export function PlanWeekEditor({
  weeks,
  items,
  templates,
  onChange,
}: {
  weeks: number;
  items: PlanDraftItem[];
  templates: WorkoutTemplate[];
  onChange: (items: PlanDraftItem[]) => void;
}) {
  const [selected, setSelected] = useState(0);
  const week = Math.min(selected, weeks - 1);

  const add = (day: number, t: WorkoutTemplate) =>
    onChange([
      ...items,
      {
        day_offset: week * 7 + day,
        template_id: t.id,
        title: t.name,
        sport: t.sport,
        description: t.description ?? null,
        steps: t.steps,
      },
    ]);

  return (
    <Stack gap="xs">
      <Group gap={4}>
        {Array.from({ length: weeks }, (_, i) => (
          <Button key={i} size="compact-sm" variant={i === week ? "filled" : "light"} onClick={() => setSelected(i)}>
            Semaine {i + 1}
          </Button>
        ))}
      </Group>

      {!templates.length && (
        <Text size="sm" c="dimmed">
          Créez d&apos;abord une séance type depuis la page Séances.
        </Text>
      )}

      {DAYS.map((name, day) => (
        <Paper key={name} withBorder radius="sm" px="xs" py={6}>
          <Group gap="xs" wrap="nowrap" align="center">
            <Text size="sm" fw={600} w={80} style={{ flexShrink: 0 }}>
              {name}
            </Text>
            <Group gap={6} style={{ flex: 1, minWidth: 0 }}>
              {items.map((it, idx) => {
                if (it.day_offset !== week * 7 + day) return null;
                const v = sportVisual(it.sport);
                return (
                  <Group
                    key={idx}
                    gap={6}
                    wrap="nowrap"
                    px={8}
                    py={2}
                    style={{ borderLeft: `3px solid ${v.color}`, background: `${v.color}1f`, borderRadius: 6 }}
                  >
                    <v.icon size={13} color={v.color} aria-hidden />
                    <Text size="xs" fw={600}>
                      {it.title}
                    </Text>
                    <ActionIcon
                      size="xs"
                      variant="subtle"
                      color="gray"
                      aria-label={`Retirer ${it.title}`}
                      onClick={() => onChange(items.filter((_, i) => i !== idx))}
                    >
                      <X size={12} />
                    </ActionIcon>
                  </Group>
                );
              })}
            </Group>
            <Menu position="bottom-end" withinPortal>
              <Menu.Target>
                <Tooltip withArrow label="Ajouter une séance">
                  <ActionIcon variant="light" size="sm" radius="xl" aria-label={`Ajouter une séance le ${name.toLowerCase()}`}>
                    <Plus size={14} />
                  </ActionIcon>
                </Tooltip>
              </Menu.Target>
              <Menu.Dropdown>
                <ScrollArea.Autosize mah={240}>
                  {templates.map((t) => (
                    <Menu.Item key={t.id} onClick={() => add(day, t)}>
                      {t.name}
                    </Menu.Item>
                  ))}
                </ScrollArea.Autosize>
              </Menu.Dropdown>
            </Menu>
          </Group>
        </Paper>
      ))}
    </Stack>
  );
}
