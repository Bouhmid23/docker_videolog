import { Group, Stack, Text } from "@mantine/core";
import { Check, Circle } from "lucide-react";
import { PASSWORD_RULES } from "../../lib/password";

/** La liste des règles, cochée au fil de la saisie. */
export function PasswordRules({ password }: { password: string }) {
  return (
    <Stack gap={2}>
      {PASSWORD_RULES.map((rule) => {
        const ok = rule.ok(password);
        const Icon = ok ? Check : Circle;
        return (
          <Group key={rule.label} gap={6} wrap="nowrap">
            <Icon size={13} color={ok ? "#3ddc97" : "#98a3b0"} aria-hidden />
            <Text size="xs" c={ok ? "teal" : "dimmed"}>
              {rule.label}
            </Text>
          </Group>
        );
      })}
    </Stack>
  );
}
