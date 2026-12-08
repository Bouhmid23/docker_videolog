import { useState } from "react";
import { Alert, Button, Group, List, Select, Stack, Text, TextInput } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import { ApiError, apiFetch } from "../../lib/api";
import type { CalendarResponse, OrgMember, TrainingPlan } from "../../types";

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const shift = (day: string, n: number) => {
  const d = new Date(`${day}T12:00:00`);
  d.setDate(d.getDate() + n);
  return iso(d);
};
/* Les jours d'un plan sont des jours de semaine : il commence toujours un lundi */
const mondayOf = (day: string) => shift(day, -((new Date(`${day}T12:00:00`).getDay() + 6) % 7));
const nextMonday = () => shift(mondayOf(iso(new Date())), 7);
const label = (day: string) =>
  new Date(`${day}T12:00:00`).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
const memberName = (m: OrgMember) => `${m.first_name ?? ""} ${m.last_name ?? ""}`.trim() || m.email || m.uid;
const listNames = (names: string[]) => {
  if (names.length > 3) return `${names.slice(0, 3).join(", ")} et ${names.length - 3} autres`;
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} et ${names[names.length - 1]}` : (names[0] ?? "");
};

/** Appliquer un plan : rien de présélectionné, et on voit qui reçoit quoi avant de valider. */
export function ApplyPlanForm({ orgId, plan, onClose }: { orgId: string; plan: TrainingPlan; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [who, setWho] = useState<string | null>(null);
  const [start, setStart] = useState(nextMonday);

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
  const targets = athletes.filter((a) => (kind === "a" ? a.uid === id : kind === "g" && a.group_ids?.includes(id)));

  const offsets = plan.items.map((it) => it.day_offset);
  const first = start && offsets.length ? shift(start, Math.min(...offsets)) : "";
  const last = start && offsets.length ? shift(start, Math.max(...offsets)) : "";

  /* Déjà des séances de ce plan sur ces dates ? */
  const { data: existing, isFetching: checking } = useQuery<CalendarResponse>({
    queryKey: ["calendar", orgId, first, last, kind === "a" ? id : "", kind === "g" ? id : ""],
    queryFn: () => {
      const q = new URLSearchParams({ from: first, to: last, [kind === "a" ? "uid" : "group_id"]: id });
      return apiFetch<CalendarResponse>(`/v1/orgs/${orgId}/calendar?${q.toString()}`);
    },
    enabled: Boolean(who && first),
  });
  const already = targets.filter((a) =>
    existing?.planned_workouts.some((w) => w.uid === a.uid && w.plan_id === plan.id)
  );

  const mutation = useMutation({
    mutationFn: () =>
      apiFetch<{ created_count: number }>(`/v1/orgs/${orgId}/plans/${plan.id}/apply`, {
        method: "POST",
        body: JSON.stringify({
          uid: kind === "a" ? id : null,
          group_id: kind === "g" ? id : null,
          start_date: start,
        }),
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["calendar", orgId] });
      queryClient.invalidateQueries({ queryKey: ["pmc", orgId] });
      notifications.show({ color: "teal", message: `${res.created_count} séances ajoutées au calendrier.` });
      onClose();
    },
    onError: (err) => {
      notifications.show({ color: "red", message: err instanceof ApiError ? err.detail : "Erreur d'application du plan." });
    },
  });

  const count = plan.items.length;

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
          { group: "Sportifs", items: athletes.map((m) => ({ value: `a:${m.uid}`, label: memberName(m) })) },
        ]}
      />
      <TextInput
        label="Semaine du lundi"
        title="Le plan commence le lundi de la semaine choisie"
        type="date"
        value={start}
        onChange={(e) => setStart(e.currentTarget.value ? mondayOf(e.currentTarget.value) : "")}
      />

      {!count && (
        <Text size="sm" c="dimmed">
          Ce plan ne contient aucune séance.
        </Text>
      )}
      {who && !targets.length && (
        <Text size="sm" c="dimmed">
          Aucun sportif dans ce groupe.
        </Text>
      )}
      {targets.length > 0 && first && count > 0 && (
        <div>
          <Text size="sm">
            Plan du <b>{label(first)}</b>
            {first !== last && (
              <>
                {" "}
                au <b>{label(last)}</b>
              </>
            )}
            ,{" "}
            <b>
              {count} séance{count > 1 ? "s" : ""} prévue{count > 1 ? "s" : ""}
            </b>{" "}
            {targets.length > 1 ? "pour chacun" : "pour"} :
          </Text>
          <List size="sm" mt={4}>
            {targets.map((t) => (
              <List.Item key={t.uid}>{memberName(t)}</List.Item>
            ))}
          </List>
        </div>
      )}
      {targets.length > 0 && first && first < iso(new Date()) && (
        <Text size="sm" c="orange">
          Certaines séances seront à des dates déjà passées.
        </Text>
      )}
      {already.length > 0 && (
        <Alert color="yellow" variant="light" icon={<TriangleAlert size={16} />}>
          {listNames(already.map(memberName))} {already.length > 1 ? "ont" : "a"} déjà des séances de ce plan sur ces dates.
          Appliquer les ajoutera une seconde fois.
        </Alert>
      )}

      <Group justify="flex-end" gap="xs">
        <Button variant="default" size="xs" onClick={onClose}>
          Annuler
        </Button>
        <Button
          size="xs"
          color={already.length ? "yellow" : undefined}
          disabled={!targets.length || !first || checking}
          loading={mutation.isPending}
          onClick={() => mutation.mutate()}
        >
          {already.length ? "Ajouter quand même" : "Appliquer"}
        </Button>
      </Group>
    </Stack>
  );
}
