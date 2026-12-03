import { Skeleton, Stack } from "@mantine/core";

/** Lignes de tableau factices pendant le chargement. */
export function ListSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <Stack gap="xs" p="md" aria-busy="true" aria-label="Chargement">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} height={38} radius="md" />
      ))}
    </Stack>
  );
}

/** Page de détail factice pendant le chargement. */
export function PageSkeleton() {
  return (
    <Stack gap="md" aria-busy="true" aria-label="Chargement">
      <Skeleton height={34} width="40%" radius="md" />
      <Skeleton height={18} width="25%" radius="md" />
      <Skeleton height={160} radius="md" />
      <Skeleton height={260} radius="md" />
    </Stack>
  );
}
