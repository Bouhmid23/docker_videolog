import { Card, Group, Paper, Stack, Text, ThemeIcon, Title, Tooltip } from "@mantine/core";
import { CircleHelp, Flame, Mountain, Rocket, Zap } from "lucide-react";

// Quatre types d'effort, au lieu d'une valeur pour chaque durée mesurée.
const KINDS = [
  { seconds: "5", name: "Sprint", detail: "sur 5 secondes : démarrer, finir", icon: Zap, color: "yellow" },
  { seconds: "60", name: "Effort court", detail: "sur 1 minute : une côte, une relance", icon: Flame, color: "orange" },
  { seconds: "300", name: "Effort long", detail: "sur 5 minutes : un gros fractionné", icon: Rocket, color: "grape" },
  { seconds: "1200", name: "Endurance", detail: "sur 20 minutes : l'allure qu'il peut tenir", icon: Mountain, color: "teal" },
];

export function PowerRecords({ records }: { records: Record<string, number> }) {
  const rows = KINDS.filter((k) => records[k.seconds] != null);
  const help = "La puissance (en watts, W) est la force mise dans l'effort. Voici sa meilleure moyenne pour chaque type d'effort.";
  return (
    <Card withBorder radius="md" p="md">
      <Group gap={6} mb="sm" wrap="nowrap">
        <Title order={5}>Ses meilleurs efforts</Title>
        <Tooltip label={help} multiline w={250} events={{ hover: true, focus: true, touch: true }}>
          <CircleHelp size={14} tabIndex={0} aria-label={help} style={{ opacity: 0.6, flexShrink: 0 }} />
        </Tooltip>
      </Group>
      {rows.length === 0 ? (
        <Text size="sm" c="dimmed">
          Il faut un capteur de puissance pour les mesurer.
        </Text>
      ) : (
        <Stack gap="xs">
          {rows.map(({ seconds, name, detail, icon: Icon, color }) => (
            <Paper key={seconds} withBorder radius="md" p="sm">
              <Group gap="sm" wrap="nowrap">
                <ThemeIcon variant="light" color={color} radius="md" size={36}>
                  <Icon size={19} />
                </ThemeIcon>
                <div style={{ flex: 1 }}>
                  <Text size="sm" fw={700}>
                    {name}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {detail}
                  </Text>
                </div>
                <Text fw={700} size="lg" style={{ whiteSpace: "nowrap" }}>
                  {Math.round(records[seconds])} W
                </Text>
              </Group>
            </Paper>
          ))}
        </Stack>
      )}
    </Card>
  );
}
