import { useState } from "react";
import { Button, Group, Select, Stack, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../lib/api";
import type { CalendarResponse, OrgMember, TrainingPlan } from "../../types";

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Retirer d'un calendrier les séances à venir d'un plan appliqué par erreur. */
export function RemovePlanForm({
  orgId,
  plan,
  onCancel,
  onDone,
}: {
  orgId: string;
  plan: TrainingPlan;
  onCancel: () => void;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [who, setWho] = useState<string | null>(null);

  const { data: membersData } = useQuery<{ members: OrgMember[] }>({
    queryKey: ["members", orgId, "athlete"],
    queryFn: () => apiFetch<{ members: OrgMember[] }>(`/v1/orgs/${orgId}/members?role=athlete`),
  });
  const { data: groupsData } = useQuery<{ groups: { id: string; name: string }[] }>({
    queryKey: ["groups", orgId],
    queryFn: () => apiFetch<{ groups: { id: string; name: string }[] }>(`/v1/orgs/${orgId}/groups`),
  });
  const athletes = membersData?.members ?? [];
  const groups = groupsData?.groups ?? [];
  const [kind, id] = who?.split(":") ?? [];

  const today = iso(new Date());
  const inTwoYears = `${Number(today.slice(0, 4)) + 2}${today.slice(4, 7)}-01`;
  const { data: cal, isFetching } = useQuery<CalendarResponse>({
    queryKey: ["calendar", orgId, today, inTwoYears, kind === "a" ? id : "", kind === "g" ? id : ""],
    queryFn: () => {
      const q = new URLSearchParams({ from: today, to: inTwoYears, [kind === "a" ? "uid" : "group_id"]: id });
      return apiFetch<CalendarResponse>(`/v1/orgs/${orgId}/calendar?${q.toString()}`);
    },
    enabled: Boolean(who),
  });
  // seulement ce qui n'a pas encore été fait ni jugé
  const found = who
    ? (cal?.planned_workouts ?? []).filter((w) => w.plan_id === plan.id && w.status === "planned" && !w.activity_id)
    : [];
  const people = new Set(found.map((w) => w.uid)).size;

  const mutation = useMutation({
    mutationFn: async () => {
      const results = await Promise.allSettled(
        found.map((w) => apiFetch(`/v1/orgs/${orgId}/workouts/planned/${w.id}`, { method: "DELETE" }))
      );
      return results.filter((r) => r.status === "rejected").length;
    },
    onSuccess: (failed) => {
      queryClient.invalidateQueries({ queryKey: ["calendar", orgId] });
      notifications.show({
        color: failed ? "red" : "teal",
        message: failed
          ? `${found.length - failed} séances retirées sur ${found.length}. Recommencez pour les autres.`
          : `${found.length} séance${found.length > 1 ? "s retirées" : " retirée"} du calendrier.`,
      });
      onDone();
    },
  });

  return (
    <Stack gap="sm">
      <Select
        label="Retirer du calendrier de"
        placeholder="Choisir un sportif ou un groupe"
        searchable
        value={who}
        onChange={setWho}
        data={[
          { group: "Groupes", items: groups.map((g) => ({ value: `g:${g.id}`, label: g.name })) },
          {
            group: "Sportifs",
            items: athletes.map((m) => ({
              value: `a:${m.uid}`,
              label: `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim() || m.email || m.uid,
            })),
          },
        ]}
      />
      {who && !isFetching && (
        <Text size="sm">
          {found.length ? (
            <>
              <b>
                {found.length} séance{found.length > 1 ? "s" : ""} à venir
              </b>{" "}
              {people > 1 ? `chez ${people} sportifs ` : ""}
              {found.length > 1 ? "seront supprimées" : "sera supprimée"}. Les séances passées ou déjà faites restent.
            </>
          ) : (
            "Aucune séance à venir de ce plan."
          )}
        </Text>
      )}
      <Group justify="flex-end" gap="xs">
        <Button variant="default" size="xs" onClick={onCancel}>
          Retour
        </Button>
        <Button
          size="xs"
          color="red"
          disabled={!found.length || isFetching}
          loading={mutation.isPending}
          onClick={() => mutation.mutate()}
        >
          Retirer
        </Button>
      </Group>
    </Stack>
  );
}
