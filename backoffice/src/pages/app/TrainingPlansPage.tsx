import { useState } from "react";
import {
  ActionIcon,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Layers, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useAuth } from "../../auth/AuthProvider";
import { ApplyPlanForm } from "../../components/planning/ApplyPlanForm";
import { PlanWeekEditor, type PlanDraftItem } from "../../components/planning/PlanWeekEditor";
import { apiFetch } from "../../lib/api";
import { SPORTS, formatSportLabel } from "../../lib/constants";
import type { TrainingPlan, WorkoutTemplate } from "../../types";
import { confirmAction } from "../../components/ui/confirm";

export function TrainingPlansPage() {
  const { activeMembership } = useAuth();
  const orgId = activeMembership?.org_id ?? "";
  const role = activeMembership?.role ?? "athlete";
  const isStaff = role === "owner" || role === "admin" || role === "coach";
  const queryClient = useQueryClient();

  const [modalOpened, { open: openModal, close: closeModal }] = useDisclosure(false);
  const [editingPlanId, setEditingPlanId] = useState<string | null>(null);
  const [applyPlanId, setApplyPlanId] = useState<string | null>(null);

  const [planName, setPlanName] = useState("");
  const [planSport, setPlanSport] = useState<string | null>(null);
  const [planWeeks, setPlanWeeks] = useState<number>(1);
  const [itemsDraft, setItemsDraft] = useState<PlanDraftItem[]>([]);

  const { data: plansData } = useQuery<{ items: TrainingPlan[] }>({
    queryKey: ["training-plans", orgId],
    queryFn: () => apiFetch<{ items: TrainingPlan[] }>(`/v1/orgs/${orgId}/plans`),
    enabled: Boolean(orgId),
  });

  const { data: templatesData } = useQuery<{ items: WorkoutTemplate[] }>({
    queryKey: ["workout-templates", orgId],
    queryFn: () =>
      apiFetch<{ items: WorkoutTemplate[] }>(`/v1/orgs/${orgId}/workouts/templates`),
    enabled: Boolean(orgId),
  });

  const handleOpenCreate = () => {
    setEditingPlanId(null);
    setPlanName("");
    setPlanSport(null);
    setPlanWeeks(1);
    setItemsDraft([]);
    openModal();
  };

  const handleOpenEdit = (plan: TrainingPlan) => {
    setEditingPlanId(plan.id);
    setPlanName(plan.name);
    setPlanSport(plan.sport ?? null);
    setPlanWeeks(plan.weeks);
    setItemsDraft(
      plan.items.map((it) => ({
        day_offset: it.day_offset,
        template_id: it.template_id ?? null,
        title: it.title,
        sport: it.sport,
        description: it.description ?? null,
        steps: it.steps,
      }))
    );
    openModal();
  };

  const saveMutation = useMutation({
    mutationFn: () =>
      apiFetch(
        editingPlanId
          ? `/v1/orgs/${orgId}/plans/${editingPlanId}`
          : `/v1/orgs/${orgId}/plans`,
        {
          method: editingPlanId ? "PATCH" : "POST",
          body: JSON.stringify({
            name: planName.trim(),
            sport: planSport,
            weeks: planWeeks,
            items: itemsDraft,
          }),
        }
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["training-plans", orgId] });
      closeModal();
      setEditingPlanId(null);
      setPlanName("");
      setItemsDraft([]);
      notifications.show({
        color: "teal",
        message: editingPlanId ? "Plan mis à jour." : "Plan créé.",
      });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) =>
      apiFetch(`/v1/orgs/${orgId}/plans/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["training-plans", orgId] });
    },
  });

  const plans = plansData?.items ?? [];
  const templates = templatesData?.items ?? [];
  const applyPlan = plans.find((p) => p.id === applyPlanId) ?? null;

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center">
        <Group gap="xs">
          <Layers size={24} color="#18abf8" />
          <Title order={2}>Plans d&apos;entraînement</Title>
        </Group>
        {isStaff && (
          <Button leftSection={<Plus size={16} />} onClick={handleOpenCreate}>
            Nouveau plan
          </Button>
        )}
      </Group>

      {plans.length === 0 ? (
        <Card withBorder p="lg">
          <Text c="dimmed" style={{ textAlign: "center" }}>
            Aucun plan multi-semaines enregistré.
          </Text>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {plans.map((p) => (
            <Card key={p.id} withBorder radius="md" p="md">
              <Stack gap="xs">
                <Group justify="space-between">
                  <Text fw={700}>{p.name}</Text>
                  {isStaff && (
                    <Group gap={4}>
                      <Tooltip label="Modifier le plan">
                        <ActionIcon aria-label="Modifier le plan"
                          size="sm"
                          color="cyan"
                          variant="subtle"
                          onClick={() => handleOpenEdit(p)}
                        >
                          <Pencil size={14} />
                        </ActionIcon>
                      </Tooltip>
                      <Tooltip label="Supprimer le plan">
                        <ActionIcon aria-label="Supprimer le plan"
                          size="sm"
                          color="red"
                          variant="subtle"
                          onClick={() =>
 confirmAction({ title: "Supprimer le plan", message: "Ce plan d'entraînement sera supprimé.", confirmLabel: "Supprimer le plan", onConfirm: () => deleteMutation.mutate(p.id) })
}
                        >
                          <Trash2 size={14} />
                        </ActionIcon>
                      </Tooltip>
                    </Group>
                  )}
                </Group>
                <Group gap="xs">
                  {p.sport && <Badge size="xs" color="cyan">{formatSportLabel(p.sport)}</Badge>}
                  <Badge size="xs" variant="outline">{p.weeks} semaine(s)</Badge>
                  <Badge size="xs" variant="outline" color="gray">
                    {p.items.length} séance(s)
                  </Badge>
                </Group>
                {isStaff && (
                  <Button
                    size="xs"
                    variant="light"
                    leftSection={<Play size={12} />}
                    onClick={() => setApplyPlanId(p.id)}
                  >
                    Appliquer au calendrier
                  </Button>
                )}
              </Stack>
            </Card>
          ))}
        </SimpleGrid>
      )}

      <Modal
        opened={modalOpened}
        onClose={closeModal}
        title={editingPlanId ? "Modifier le plan multi-semaines" : "Créer un plan multi-semaines"}
        size="lg"
      >
        <Stack gap="sm">
          <Group grow>
            <TextInput
              label="Nom du plan"
              value={planName}
              onChange={(e) => setPlanName(e.currentTarget.value)}
              required
            />
            <Select
              label="Sport"
              placeholder="Facultatif"
              searchable
              clearable
              value={planSport}
              onChange={setPlanSport}
              data={SPORTS}
            />
            <NumberInput
              label="Semaines"
              min={itemsDraft.length ? Math.floor(Math.max(...itemsDraft.map((it) => it.day_offset)) / 7) + 1 : 1}
              max={52}
              clampBehavior="strict"
              value={planWeeks}
              onChange={(v) => typeof v === "number" && v >= 1 && setPlanWeeks(v)}
            />
          </Group>

          <PlanWeekEditor weeks={planWeeks} items={itemsDraft} templates={templates} onChange={setItemsDraft} />

          <Group justify="flex-end" mt="md">
            <Button variant="default" onClick={closeModal}>
              Annuler
            </Button>
            <Button
              loading={saveMutation.isPending}
              disabled={!planName.trim()}
              onClick={() => saveMutation.mutate()}
            >
              {editingPlanId ? "Enregistrer" : "Créer le plan"}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal opened={Boolean(applyPlan)} onClose={() => setApplyPlanId(null)} title={applyPlan?.name ?? ""} size="sm">
        {applyPlan && (
          <ApplyPlanForm key={applyPlan.id} orgId={orgId} plan={applyPlan} onClose={() => setApplyPlanId(null)} />
        )}
      </Modal>
    </Stack>
  );
}
