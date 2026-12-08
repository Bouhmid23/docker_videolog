import { useState } from "react";
import {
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
  ThemeIcon,
  Title,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Layers, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useAuth } from "../../auth/AuthProvider";
import { ApplyPlanForm } from "../../components/planning/ApplyPlanForm";
import { PlanWeekEditor, type PlanDraftItem } from "../../components/planning/PlanWeekEditor";
import { RemovePlanForm } from "../../components/planning/RemovePlanForm";
import { apiFetch } from "../../lib/api";
import { planColor } from "../../lib/planColor";
import { SPORTS, formatSportLabel } from "../../lib/constants";
import type { TrainingPlan, WorkoutTemplate } from "../../types";
import { confirmAction } from "../../components/ui/confirm";

const DAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];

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

  const [detailId, setDetailId] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);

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
  const detail = plans.find((p) => p.id === detailId) ?? null;
  const openDetail = (id: string) => {
    setRemoving(false);
    setDetailId(id);
  };
  const summary = (p: TrainingPlan) =>
    `${p.weeks} semaine${p.weeks > 1 ? "s" : ""} · ${p.items.length} séance${p.items.length > 1 ? "s" : ""}`;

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
            Aucun plan. Un plan réunit des séances types sur plusieurs semaines, à appliquer à un sportif ou à un groupe.
          </Text>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {plans.map((p) => {
            const color = planColor(plans, p.id);
            return (
              <Card
                key={p.id}
                withBorder
                radius="md"
                p="md"
                className="vl-row vl-row-bordered"
                role="button"
                tabIndex={0}
                aria-label={`Voir le plan ${p.name}`}
                onClick={() => openDetail(p.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    openDetail(p.id);
                  }
                }}
                style={{ borderLeft: `4px solid ${color}` }}
              >
                <Group gap="sm" wrap="nowrap">
                  <ThemeIcon variant="light" size={38} radius="md" style={{ color, backgroundColor: `${color}26` }}>
                    <Layers size={20} aria-hidden />
                  </ThemeIcon>
                  <div style={{ minWidth: 0 }}>
                    <Text fw={700} lineClamp={2}>
                      {p.name}
                    </Text>
                    <Text size="xs" c="dimmed">
                      {summary(p)}
                      {p.sport ? ` · ${formatSportLabel(p.sport)}` : ""}
                    </Text>
                  </div>
                </Group>
              </Card>
            );
          })}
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

      <Modal opened={Boolean(detail)} onClose={() => setDetailId(null)} title={detail?.name ?? ""} size="sm">
        {detail && removing && (
          <RemovePlanForm
            orgId={orgId}
            plan={detail}
            onCancel={() => setRemoving(false)}
            onDone={() => setDetailId(null)}
          />
        )}
        {detail && !removing && (
          <Stack gap="sm">
            <Text size="sm" c="dimmed">
              {summary(detail)}
              {detail.sport ? ` · ${formatSportLabel(detail.sport)}` : ""}
            </Text>
            {Array.from({ length: detail.weeks }, (_, week) => {
              const items = detail.items
                .filter((it) => Math.floor(it.day_offset / 7) === week)
                .sort((a, b) => a.day_offset - b.day_offset);
              return (
                <div key={week}>
                  <Text size="sm" fw={700}>
                    Semaine {week + 1}
                  </Text>
                  {items.length === 0 && (
                    <Text size="sm" c="dimmed">
                      Repos
                    </Text>
                  )}
                  {items.map((it, i) => (
                    <Group key={i} gap="xs" wrap="nowrap">
                      <Text size="sm" c="dimmed" w={70} style={{ flexShrink: 0 }}>
                        {DAYS[it.day_offset % 7]}
                      </Text>
                      <Text size="sm">{it.title}</Text>
                    </Group>
                  ))}
                </div>
              );
            })}
            {isStaff && (
              <>
                <Button
                  leftSection={<Play size={14} />}
                  onClick={() => {
                    setDetailId(null);
                    setApplyPlanId(detail.id);
                  }}
                >
                  Appliquer au calendrier
                </Button>
                <Button size="xs" variant="subtle" color="gray" onClick={() => setRemoving(true)}>
                  Retirer ce plan d&apos;un calendrier
                </Button>
                <Group justify="space-between">
                  <Button
                    size="xs"
                    variant="subtle"
                    color="red"
                    leftSection={<Trash2 size={14} />}
                    onClick={() =>
                      confirmAction({
                        title: "Supprimer le plan",
                        message: `« ${detail.name} » sera supprimé. Les séances déjà planifiées restent dans le calendrier : retirez-les avant si besoin.`,
                        confirmLabel: "Supprimer le plan",
                        onConfirm: () => {
                          deleteMutation.mutate(detail.id);
                          setDetailId(null);
                        },
                      })
                    }
                  >
                    Supprimer
                  </Button>
                  <Button
                    size="xs"
                    variant="default"
                    leftSection={<Pencil size={14} />}
                    onClick={() => {
                      setDetailId(null);
                      handleOpenEdit(detail);
                    }}
                  >
                    Modifier
                  </Button>
                </Group>
              </>
            )}
          </Stack>
        )}
      </Modal>

      <Modal opened={Boolean(applyPlan)} onClose={() => setApplyPlanId(null)} title={applyPlan?.name ?? ""} size="sm">
        {applyPlan && (
          <ApplyPlanForm key={applyPlan.id} orgId={orgId} plan={applyPlan} onClose={() => setApplyPlanId(null)} />
        )}
      </Modal>
    </Stack>
  );
}
