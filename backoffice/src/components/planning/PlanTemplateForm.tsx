import { useState } from "react";
import { Button, Group, Select, Stack, Text, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "../../lib/api";
import type { OrgMember, WorkoutTemplate } from "../../types";

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Planifier une séance type pour un sportif ou pour tous les sportifs d'un groupe. */
export function PlanTemplateForm({
  orgId,
  template,
  onCancel,
  onDone,
}: {
  orgId: string;
  template: WorkoutTemplate;
  onCancel: () => void;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [who, setWho] = useState<string | null>(null);
  const [day, setDay] = useState(today);
  const [time, setTime] = useState("18:00");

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
  const uids =
    kind === "a" ? [id] : kind === "g" ? athletes.filter((a) => a.group_ids?.includes(id)).map((a) => a.uid) : [];

  const mutation = useMutation({
    mutationFn: async () => {
      const results = await Promise.allSettled(
        uids.map((uid) =>
          apiFetch(`/v1/orgs/${orgId}/workouts/planned`, {
            method: "POST",
            body: JSON.stringify({ uid, date: day, start_time: time || null, template_id: template.id }),
          })
        )
      );
      return results.filter((r) => r.status === "rejected").length;
    },
    onSuccess: (failed) => {
      queryClient.invalidateQueries({ queryKey: ["calendar", orgId] });
      const done = uids.length - failed;
      notifications.show({
        color: failed ? "red" : "teal",
        message: failed
          ? `Séance planifiée pour ${done} sportif(s) sur ${uids.length}. Vérifiez le calendrier avant de recommencer.`
          : `Séance planifiée pour ${done} sportif${done > 1 ? "s" : ""}.`,
      });
      onDone();
    },
  });

  return (
    <Stack gap="sm">
      <Select
        label="Pour qui ?"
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
      {kind === "g" && (
        <Text size="sm" c="dimmed">
          {uids.length
            ? `La séance sera ajoutée au calendrier de ${uids.length} sportif${uids.length > 1 ? "s" : ""}.`
            : "Aucun sportif dans ce groupe."}
        </Text>
      )}
      <Group grow>
        <TextInput label="Jour" type="date" value={day} onChange={(e) => setDay(e.currentTarget.value)} />
        <TextInput label="Heure" type="time" value={time} onChange={(e) => setTime(e.currentTarget.value)} />
      </Group>
      <Group justify="flex-end" gap="xs">
        <Button variant="default" size="xs" onClick={onCancel}>
          Retour
        </Button>
        <Button size="xs" disabled={!uids.length || !day} loading={mutation.isPending} onClick={() => mutation.mutate()}>
          Planifier
        </Button>
      </Group>
    </Stack>
  );
}
